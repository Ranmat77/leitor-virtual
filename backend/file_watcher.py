"""Monitoramento em tempo real de arquivos Markdown locais."""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from backend.document_loader import is_supported_file, load_document_from_path
from backend.markdown_parser import parse_markdown

logger = logging.getLogger(__name__)

MARKDOWN_EXTENSIONS = {".md", ".markdown"}
READ_MAX_ATTEMPTS = 3
READ_RETRY_DELAY_SECONDS = 0.1
DEFAULT_DEBOUNCE_SECONDS = 0.3
SUPPORTED_WATCH_MESSAGE = (
    "Formatos suportados: Markdown (.md, .markdown), "
    "texto (.txt), Word (.docx) e PDF (.pdf)."
)


def is_markdown_file(path: str | Path) -> bool:
    """Retorna True se o caminho possuir extensão Markdown (.md ou .markdown)."""
    return Path(path).suffix.lower() in MARKDOWN_EXTENSIONS


def read_markdown_file(path: str | Path) -> str:
    """Lê um arquivo Markdown com retentativas para locks temporários e fallback cp1252."""
    file_path = Path(path)
    last_os_error: OSError | None = None

    for attempt in range(1, READ_MAX_ATTEMPTS + 1):
        try:
            raw_bytes = file_path.read_bytes()
            break
        except (PermissionError, OSError) as exc:
            last_os_error = exc
            if attempt < READ_MAX_ATTEMPTS:
                time.sleep(READ_RETRY_DELAY_SECONDS)
    else:
        assert last_os_error is not None
        raise last_os_error

    try:
        return raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw_bytes.decode("cp1252")


def _normalize_for_compare(path: str | Path) -> str | None:
    """Resolve e normaliza um caminho para comparação segura entre eventos."""
    try:
        resolved = Path(path).resolve()
    except OSError:
        return None
    return os.path.normcase(str(resolved))


class _MarkdownEventHandler(FileSystemEventHandler):
    """Handler do watchdog filtrado para um único arquivo alvo."""

    def __init__(self, target_key: str, on_change: Callable[[], None]) -> None:
        super().__init__()
        self._target_key = target_key
        self._on_change = on_change

    def _matches_target(self, raw_path: str | bytes | None) -> bool:
        if not raw_path:
            return False
        decoded = os.fsdecode(raw_path)
        return _normalize_for_compare(decoded) == self._target_key

    def on_modified(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        if self._matches_target(event.src_path):
            self._on_change()

    def on_created(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        if self._matches_target(event.src_path):
            self._on_change()

    def on_moved(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        dest_path = getattr(event, "dest_path", None)
        if self._matches_target(dest_path):
            self._on_change()


class MarkdownFileWatcher:
    """Monitora um arquivo Markdown por vez e notifica clientes via filas asyncio."""

    def __init__(
        self,
        parser: Callable[..., dict[str, Any]] | None = None,
        debounce_seconds: float = DEFAULT_DEBOUNCE_SECONDS,
    ) -> None:
        self._custom_parser = parser
        self._parser = parser if parser is not None else parse_markdown
        self._debounce_seconds = debounce_seconds
        self._lock = threading.Lock()
        self._observer: Observer | None = None
        self._debounce_timer: threading.Timer | None = None
        self._active_target: Path | None = None
        self._generation = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._clients: set[asyncio.Queue[dict[str, Any]]] = set()

    @property
    def active_path(self) -> str | None:
        """Retorna o caminho absoluto do arquivo atualmente monitorado, se houver."""
        with self._lock:
            return str(self._active_target) if self._active_target is not None else None

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Associa o event loop principal usado para entrega thread-safe dos eventos."""
        with self._lock:
            self._loop = loop

    def register_client(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        """Inscreve uma fila de cliente WebSocket para receber atualizações."""
        with self._lock:
            self._clients.add(queue)

    def unregister_client(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        """Remove uma fila de cliente WebSocket das notificações."""
        with self._lock:
            self._clients.discard(queue)

    def start(self, file_path: str | Path) -> Path:
        """Inicia o monitoramento de um arquivo Markdown, encerrando qualquer anterior."""
        target = Path(file_path).expanduser().resolve()

        if not target.exists():
            raise FileNotFoundError(f"Arquivo não encontrado: {target}")
        if not target.is_file():
            raise ValueError(f"O caminho informado não é um arquivo: {target}")
        if not is_supported_file(target):
            raise ValueError(SUPPORTED_WATCH_MESSAGE)

        self.stop()

        target_key = os.path.normcase(str(target))
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._active_target = target

        handler = _MarkdownEventHandler(
            target_key=target_key,
            on_change=lambda: self._schedule_emit(target, generation),
        )

        observer = Observer()
        # Monitora o diretório pai para suportar salvamento atômico (arquivo temp + rename).
        observer.schedule(handler, path=str(target.parent), recursive=False)
        observer.start()

        with self._lock:
            if self._generation != generation:
                # stop() ou outro start() ocorreu em paralelo enquanto iniciávamos.
                observer.stop()
                observer.join(timeout=2.0)
                return target
            self._observer = observer

        logger.info("Monitorando arquivo Markdown: %s", target)
        return target

    def stop(self) -> None:
        """Cancela timers pendentes e encerra o observer ativo, se existir."""
        with self._lock:
            self._generation += 1
            timer = self._debounce_timer
            self._debounce_timer = None
            observer = self._observer
            self._observer = None
            previous_target = self._active_target
            self._active_target = None

        if timer is not None:
            timer.cancel()

        if observer is not None:
            try:
                observer.stop()
                observer.join(timeout=2.0)
            except Exception as exc:
                logger.warning("Erro ao encerrar o monitor de arquivos: %s", exc)

        if previous_target is not None:
            logger.info("Monitoramento encerrado para: %s", previous_target)

    def _schedule_emit(self, target: Path, generation: int) -> None:
        """Agenda leitura e envio com debounce para evitar múltiplos disparos seguidos."""
        with self._lock:
            if self._generation != generation or self._active_target != target:
                return
            if self._debounce_timer is not None:
                self._debounce_timer.cancel()
            timer = threading.Timer(
                self._debounce_seconds,
                self._handle_debounced_change,
                args=(target, generation),
            )
            timer.daemon = True
            self._debounce_timer = timer
            timer.start()

    def _handle_debounced_change(self, target: Path, generation: int) -> None:
        """Lê o arquivo atualizado, faz parse e envia o evento aos clientes conectados."""
        with self._lock:
            if self._generation != generation or self._active_target != target:
                return
            self._debounce_timer = None

        try:
            if self._custom_parser is not None and is_markdown_file(target):
                content = read_markdown_file(target)
                document = self._custom_parser(
                    content,
                    title=target.name,
                    source_type="watch",
                    file_path=str(target),
                )
            else:
                document = load_document_from_path(target, source_type="watch")
        except FileNotFoundError:
            logger.warning(
                "Arquivo monitorado temporariamente indisponível ou removido: %s",
                target,
            )
            return
        except (PermissionError, OSError) as exc:
            logger.warning(
                "Não foi possível ler o arquivo monitorado '%s': %s",
                target,
                exc,
            )
            return
        except (UnicodeDecodeError, ValueError) as exc:
            logger.warning(
                "Não foi possível processar o arquivo monitorado '%s': %s",
                target,
                exc,
            )
            return
        except Exception:
            logger.exception(
                "Falha ao processar o documento atualizado de '%s'.",
                target,
            )
            return

        payload: dict[str, Any] = {
            "event": "file_updated",
            "file_path": str(target),
            "timestamp": time.time(),
            "document": document,
        }
        self._broadcast(payload, generation)

    def _broadcast(self, payload: dict[str, Any], generation: int) -> None:
        """Enfileira o payload de atualização de forma thread-safe em todos os clientes."""
        with self._lock:
            if self._generation != generation:
                return
            loop = self._loop
            clients = list(self._clients)

        if loop is None or loop.is_closed() or not clients:
            return

        def _deliver() -> None:
            for queue in clients:
                try:
                    queue.put_nowait(payload)
                except asyncio.QueueFull:
                    logger.warning("Fila de cliente WebSocket cheia; evento descartado.")

        try:
            loop.call_soon_threadsafe(_deliver)
        except RuntimeError:
            logger.debug("Event loop já encerrado ao tentar notificar clientes.")
