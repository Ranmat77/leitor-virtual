"""API REST e WebSocket do Leitor Virtual."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import secrets
import signal
import threading
import unicodedata
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import (
    Depends,
    FastAPI,
    File,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.config import (
    DEFAULT_VOICE,
    DOCS_DIR,
    FRONTEND_DIR,
    MAX_EXPORT_BLOCKS,
    MAX_EXPORT_TOTAL_CHARS,
    MAX_PARSE_CHARS,
    MAX_TTS_CHARS,
    MAX_UPLOAD_BYTES,
    VOICES,
)
from backend.document_loader import (
    UNSUPPORTED_FORMAT_MESSAGE,
    is_supported_file,
    load_document_from_bytes,
    load_document_from_path,
)
from backend.file_watcher import MarkdownFileWatcher
from backend.markdown_parser import parse_markdown
from backend.tts_engine import tts_engine

logger = logging.getLogger(__name__)

MODEL_NOT_READY_MESSAGE = (
    "Modelos de voz offline não encontrados. "
    "Execute scripts/download_models.py para baixar o Kokoro-ONNX."
)
_KNOWN_EXTENSIONS_RE = re.compile(
    r"(?:\.(?:wav|mp3|md|markdown|txt|docx|pdf))+$",
    re.IGNORECASE,
)
_INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_ALLOWED_ORIGIN_RE = re.compile(
    r"^https?://(localhost|127\.0\.0\.1|\[\:\:1\])(:\d+)?$",
    re.IGNORECASE,
)
SESSION_COOKIE_NAME = "lv_session"
SESSION_HEADER_NAME = "X-LV-Token"
SESSION_TOKEN = secrets.token_urlsafe(32)
_UPLOAD_READ_CHUNK_SIZE = 1024 * 1024  # 1 MB

_APP_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "media-src 'self' blob:; "
    "connect-src 'self' ws://127.0.0.1:* ws://localhost:*; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)
_GUIDE_CSP = (
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "img-src 'self' data:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)

watcher = MarkdownFileWatcher()


class AutoShutdownManager:
    """Encerra o servidor automaticamente quando todas as abas do navegador forem fechadas."""

    def __init__(
        self,
        enabled: bool,
        grace_seconds: float = 5.0,
        on_shutdown: Callable[[], None] | None = None,
    ) -> None:
        self._enabled = enabled
        self._grace_seconds = max(0.05, float(grace_seconds))
        self._on_shutdown = on_shutdown
        self._lock = threading.Lock()
        self._active_connections = 0
        self._has_seen_client = False
        self._timer: threading.Timer | None = None
        self._shutdown_triggered = False

    def client_connected(self) -> None:
        """Registra abertura de uma aba/conexão WebSocket e cancela desligamento pendente."""
        with self._lock:
            self._has_seen_client = True
            self._active_connections += 1
            self._cancel_timer_locked()

    def client_disconnected(self) -> None:
        """Registra fechamento de aba e agenda desligamento se não restar nenhuma."""
        with self._lock:
            if self._active_connections > 0:
                self._active_connections -= 1
            if (
                self._enabled
                and self._has_seen_client
                and self._active_connections == 0
                and not self._shutdown_triggered
            ):
                self._schedule_timer_locked()

    def notify_client_closing(self) -> None:
        """Acelera verificação quando o navegador sinaliza fechamento via sendBeacon."""
        with self._lock:
            if (
                self._enabled
                and self._has_seen_client
                and self._active_connections == 0
                and not self._shutdown_triggered
            ):
                self._schedule_timer_locked()

    def cancel_pending(self) -> None:
        """Cancela desligamento pendente (ex.: durante recarregamento F5)."""
        with self._lock:
            self._cancel_timer_locked()

    def stop(self) -> None:
        """Cancela timers pendentes ao encerrar o servidor."""
        with self._lock:
            self._cancel_timer_locked()

    def _cancel_timer_locked(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _schedule_timer_locked(self) -> None:
        self._cancel_timer_locked()
        timer = threading.Timer(self._grace_seconds, self._trigger_shutdown)
        timer.daemon = True
        self._timer = timer
        timer.start()

    def _trigger_shutdown(self) -> None:
        with self._lock:
            self._timer = None
            if (
                not self._enabled
                or not self._has_seen_client
                or self._active_connections > 0
                or self._shutdown_triggered
            ):
                return
            self._shutdown_triggered = True
            callback = self._on_shutdown

        if callback is not None:
            callback()


def _default_shutdown_process() -> None:
    """Encerra o watcher e finaliza o processo uvicorn de forma limpa no Windows."""
    logger.info("Todas as abas foram fechadas. Encerrando o Leitor Virtual...")
    with contextlib.suppress(Exception):
        watcher.stop()

    def _force_exit() -> None:
        os._exit(0)

    fallback = threading.Timer(2.0, _force_exit)
    fallback.daemon = True
    fallback.start()

    try:
        os.kill(os.getpid(), signal.SIGINT)
    except Exception:
        os._exit(0)


_auto_shutdown_enabled = os.getenv("LEITOR_AUTO_SHUTDOWN", "").strip().lower() in {
    "1",
    "true",
    "yes",
    "sim",
}
try:
    _shutdown_grace_seconds = float(
        os.getenv("LEITOR_SHUTDOWN_GRACE_SECONDS", "5.0")
    )
except ValueError:
    _shutdown_grace_seconds = 5.0

auto_shutdown = AutoShutdownManager(
    enabled=_auto_shutdown_enabled,
    grace_seconds=_shutdown_grace_seconds,
    on_shutdown=_default_shutdown_process,
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Associa o event loop ao monitor de arquivos e garante encerramento limpo."""
    watcher.attach_loop(asyncio.get_running_loop())
    try:
        yield
    finally:
        auto_shutdown.stop()
        watcher.stop()


app = FastAPI(
    title="Leitor Virtual",
    description="Leitura em voz alta offline de documentos MD, TXT, DOCX e PDF com Kokoro-ONNX.",
    version="1.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"],
)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|\[\:\:1\])(:\d+)?$",
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", SESSION_HEADER_NAME],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next: Callable[..., Any]) -> Response:
    """Aplica cabeçalhos HTTP defensivos (CSP, clickjacking, nosniff e privacidade)."""
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = (
        _GUIDE_CSP if request.url.path == "/guia" else _APP_CSP
    )
    return response


def _is_valid_origin(origin: str | None) -> bool:
    """Valida o cabeçalho Origin contra origens loopback permitidas."""
    if not origin:
        return True
    return bool(_ALLOWED_ORIGIN_RE.match(origin.strip()))


def _has_valid_session_token(
    cookie_val: str | None,
    header_val: str | None,
) -> bool:
    """Verifica o token de sessão local usando comparação em tempo constante."""
    if cookie_val and secrets.compare_digest(cookie_val, SESSION_TOKEN):
        return True
    if header_val and secrets.compare_digest(header_val, SESSION_TOKEN):
        return True
    return False


def require_local_session(request: Request) -> None:
    """Exige origem local válida e token de sessão em endpoints sensíveis."""
    if not _is_valid_origin(request.headers.get("origin")):
        raise HTTPException(
            status_code=403,
            detail="Origem não autorizada para acessar o Leitor Virtual.",
        )
    if not _has_valid_session_token(
        request.cookies.get(SESSION_COOKIE_NAME),
        request.headers.get(SESSION_HEADER_NAME),
    ):
        raise HTTPException(
            status_code=403,
            detail="Sessão inválida ou expirada. Recarregue a página.",
        )

app.mount(
    "/static",
    StaticFiles(directory=str(FRONTEND_DIR), check_dir=False),
    name="static",
)


class ParseRequest(BaseModel):
    markdown: str
    title: str | None = None


class WatchStartRequest(BaseModel):
    file_path: str


class TTSRequest(BaseModel):
    text: str
    voice: str = DEFAULT_VOICE
    speed: float = 1.0


class ExportRequest(BaseModel):
    blocks: list[str] = Field(default_factory=list)
    voice: str = DEFAULT_VOICE
    speed: float = 1.0
    format: str = "wav"
    filename: str = "leitura"


def _clean_input_path(raw_path: str) -> str:
    """Remove espaços e aspas externas (ex.: 'Copiar como caminho' no Windows)."""
    return raw_path.strip().strip('"').strip("'").strip()


def _decode_markdown_bytes(data: bytes) -> str:
    """Decodifica bytes Markdown usando UTF-8 (com BOM opcional) ou Windows-1252."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return data.decode("cp1252")
        except UnicodeDecodeError as exc:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Não foi possível decodificar o arquivo. "
                    "Salve o documento em UTF-8 ou Windows-1252."
                ),
            ) from exc


def _sanitize_filename(filename: str) -> str:
    """Sanitiza o nome base para download seguro em Windows e cabeçalhos HTTP."""
    base = Path(filename.strip()).name if filename and filename.strip() else ""
    base = _KNOWN_EXTENSIONS_RE.sub("", base)
    base = _INVALID_FILENAME_CHARS_RE.sub("_", base)
    base = re.sub(r"\s+", " ", base).strip(" ._")
    return base or "leitura"


def _build_content_disposition(safe_name: str, fmt: str) -> str:
    """Monta cabeçalho Content-Disposition seguro mesmo com acentos no nome."""
    full_name = f"{safe_name}.{fmt}"
    ascii_stem = (
        unicodedata.normalize("NFKD", safe_name)
        .encode("ascii", "ignore")
        .decode("ascii")
        .strip(" ._")
    )
    ascii_name = f"{ascii_stem or 'leitura'}.{fmt}"
    if ascii_name == full_name:
        return f'attachment; filename="{ascii_name}"'
    return (
        f'attachment; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(full_name)}"
    )


def _validate_and_start_watch(raw_path: str) -> dict[str, Any]:
    """Valida o caminho informado, lê o documento e inicia o monitoramento."""
    cleaned = _clean_input_path(raw_path)
    if not cleaned:
        raise HTTPException(
            status_code=400,
            detail="Informe o caminho completo do arquivo.",
        )

    candidate = Path(cleaned).expanduser()
    if not candidate.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Arquivo não encontrado: {cleaned}",
        )
    if not candidate.is_file():
        raise HTTPException(
            status_code=400,
            detail="O caminho informado não corresponde a um arquivo válido.",
        )
    if not is_supported_file(candidate):
        raise HTTPException(
            status_code=400,
            detail=UNSUPPORTED_FORMAT_MESSAGE,
        )

    target = candidate.resolve()
    try:
        document = load_document_from_path(target, source_type="watch")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Não foi possível ler o arquivo selecionado: {exc}",
        ) from exc

    try:
        watcher.start(target)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Não foi possível iniciar o monitoramento do arquivo: {exc}",
        ) from exc

    return document


def _open_native_file_dialog() -> str:
    """Abre o seletor nativo de arquivos via tkinter em thread dedicada."""
    import tkinter as tk
    from tkinter import filedialog

    root: tk.Tk | None = None
    try:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        root.lift()
        root.update()
        selected = filedialog.askopenfilename(
            parent=root,
            title="Selecionar documento para leitura",
            filetypes=[
                ("Documentos suportados", "*.md *.markdown *.txt *.docx *.pdf"),
                ("Markdown", "*.md *.markdown"),
                ("Texto simples", "*.txt"),
                ("Microsoft Word", "*.docx"),
                ("PDF", "*.pdf"),
            ],
        )
        return selected or ""
    finally:
        if root is not None:
            with contextlib.suppress(Exception):
                root.destroy()


@app.get("/")
async def index() -> FileResponse:
    """Entrega a página principal do Leitor Virtual e inicia o cookie de sessão local."""
    auto_shutdown.cancel_pending()
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Interface web não encontrada em frontend/index.html.",
        )
    response = FileResponse(index_path)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=SESSION_TOKEN,
        httponly=True,
        samesite="strict",
        path="/",
    )
    return response


@app.get("/guia")
async def user_guide_presentation() -> FileResponse:
    """Entrega a apresentação visual interativa de uso para iniciantes."""
    auto_shutdown.cancel_pending()
    guide_path = DOCS_DIR / "apresentacao-guia-rapido.html"
    if not guide_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Apresentação não encontrada em docs/apresentacao-guia-rapido.html.",
        )
    return FileResponse(guide_path)


@app.get("/api/guide-document")
async def get_guide_document() -> dict[str, Any]:
    """Retorna o Guia do Usuário em blocos prontos para ouvir na tela inicial."""
    guide_md = DOCS_DIR / "GUIA_DO_USUARIO.md"
    if not guide_md.is_file():
        raise HTTPException(
            status_code=404,
            detail="Guia do usuário não encontrado em docs/GUIA_DO_USUARIO.md.",
        )
    content = await asyncio.to_thread(guide_md.read_text, "utf-8")
    return parse_markdown(
        content,
        title="Guia Rápido — Como usar o Leitor Virtual",
        source_type="guide",
        file_path=None,
    )


@app.post("/api/client-closing", dependencies=[Depends(require_local_session)])
async def client_closing() -> dict[str, bool]:
    """Recebe aviso do navegador ao fechar a aba (sendBeacon)."""
    auto_shutdown.notify_client_closing()
    return {"ok": True}


@app.get("/api/health")
async def health(request: Request) -> dict[str, Any]:
    """Retorna o status do servidor, do modelo TTS, do FFmpeg e (se autenticado) do watch."""
    auto_shutdown.cancel_pending()
    authorized = _has_valid_session_token(
        request.cookies.get(SESSION_COOKIE_NAME),
        request.headers.get(SESSION_HEADER_NAME),
    )
    return {
        "status": "ok",
        "model_ready": tts_engine.is_ready(),
        "ffmpeg_available": tts_engine.ffmpeg_available(),
        "active_watch_path": watcher.active_path if authorized else None,
    }


@app.get("/api/voices")
async def list_voices() -> dict[str, Any]:
    """Retorna as vozes disponíveis e a voz padrão."""
    return {
        "default_voice": DEFAULT_VOICE,
        "voices": VOICES,
    }


@app.post("/api/parse", dependencies=[Depends(require_local_session)])
async def parse_text(body: ParseRequest) -> dict[str, Any]:
    """Faz o parse de texto Markdown colado diretamente na interface."""
    if len(body.markdown) > MAX_PARSE_CHARS:
        raise HTTPException(
            status_code=413,
            detail="O texto enviado excede o limite máximo permitido.",
        )
    return parse_markdown(body.markdown, title=body.title, source_type="paste")


@app.post("/api/upload", dependencies=[Depends(require_local_session)])
async def upload_document(file: UploadFile = File(...)) -> dict[str, Any]:
    """Recebe um arquivo (.md, .txt, .docx ou .pdf) e retorna o documento em blocos."""
    filename = file.filename or ""
    if not filename or not is_supported_file(filename):
        raise HTTPException(status_code=400, detail=UNSUPPORTED_FORMAT_MESSAGE)

    chunks: list[bytes] = []
    total_size = 0
    try:
        while True:
            chunk = await file.read(_UPLOAD_READ_CHUNK_SIZE)
            if not chunk:
                break
            total_size += len(chunk)
            if total_size > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="O arquivo excede o limite máximo permitido de 50 MB.",
                )
            chunks.append(chunk)
    finally:
        await file.close()

    raw_bytes = b"".join(chunks)

    try:
        return await asyncio.to_thread(
            load_document_from_bytes,
            raw_bytes,
            filename,
            "upload",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/watch/pick", dependencies=[Depends(require_local_session)])
async def watch_pick() -> dict[str, Any]:
    """Abre seletor nativo para escolher e monitorar um arquivo local."""
    try:
        selected_path = await asyncio.to_thread(_open_native_file_dialog)
    except Exception as exc:
        logger.warning("Falha ao abrir seletor nativo de arquivos: %s", exc)
        raise HTTPException(
            status_code=500,
            detail=(
                "Não foi possível abrir o seletor de arquivos neste ambiente. "
                "Informe o caminho completo do arquivo manualmente."
            ),
        ) from exc

    if not selected_path:
        return {"cancelled": True}

    document = await asyncio.to_thread(_validate_and_start_watch, selected_path)
    return {"cancelled": False, "document": document}


@app.post("/api/watch/start", dependencies=[Depends(require_local_session)])
async def watch_start(body: WatchStartRequest) -> dict[str, Any]:
    """Inicia o monitoramento de um arquivo a partir do caminho informado."""
    document = await asyncio.to_thread(_validate_and_start_watch, body.file_path)
    return {"document": document}


@app.post("/api/watch/stop", dependencies=[Depends(require_local_session)])
async def watch_stop() -> dict[str, bool]:
    """Interrompe o monitoramento ativo de arquivos."""
    await asyncio.to_thread(watcher.stop)
    return {"watching": False}


@app.websocket("/ws/watch")
async def websocket_watch(websocket: WebSocket) -> None:
    """Envia notificações em tempo real quando o arquivo monitorado é atualizado."""
    origin = websocket.headers.get("origin")
    if not _is_valid_origin(origin) or not _has_valid_session_token(
        websocket.cookies.get(SESSION_COOKIE_NAME),
        websocket.headers.get(SESSION_HEADER_NAME),
    ):
        await websocket.close(code=1008)
        return

    await websocket.accept()
    auto_shutdown.client_connected()
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    watcher.register_client(queue)

    receive_task: asyncio.Task[str] | None = None
    queue_task: asyncio.Task[dict[str, Any]] | None = None

    try:
        receive_task = asyncio.create_task(websocket.receive_text())
        queue_task = asyncio.create_task(queue.get())

        while True:
            done, _pending = await asyncio.wait(
                {receive_task, queue_task},
                return_when=asyncio.FIRST_COMPLETED,
            )

            if receive_task in done:
                try:
                    message = receive_task.result()
                except WebSocketDisconnect:
                    break
                if message.strip().lower() == "ping":
                    await websocket.send_json({"event": "pong"})
                receive_task = asyncio.create_task(websocket.receive_text())

            if queue_task in done:
                payload = queue_task.result()
                await websocket.send_json(payload)
                queue_task = asyncio.create_task(queue.get())
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.debug("Conexão WebSocket encerrada com erro.", exc_info=True)
    finally:
        for task in (receive_task, queue_task):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect):
                    await task
        watcher.unregister_client(queue)
        auto_shutdown.client_disconnected()


@app.post("/api/tts", dependencies=[Depends(require_local_session)])
async def synthesize_tts(body: TTSRequest) -> Response:
    """Sintetiza áudio WAV para um trecho de texto usando o Kokoro-ONNX offline."""
    if not body.text.strip():
        raise HTTPException(status_code=400, detail="Texto vazio para leitura.")
    if len(body.text) > MAX_TTS_CHARS:
        raise HTTPException(
            status_code=413,
            detail=f"O trecho excede o limite de {MAX_TTS_CHARS} caracteres por requisição.",
        )

    if not tts_engine.is_ready():
        raise HTTPException(status_code=503, detail=MODEL_NOT_READY_MESSAGE)

    try:
        wav_bytes = await asyncio.to_thread(
            tts_engine.synthesize_wav_bytes,
            body.text,
            body.voice,
            body.speed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return Response(
        content=wav_bytes,
        media_type="audio/wav",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/export", dependencies=[Depends(require_local_session)])
async def export_audio(body: ExportRequest) -> Response:
    """Exporta o áudio completo dos blocos do documento em WAV ou MP3."""
    fmt = body.format.strip().lower()
    if fmt not in {"wav", "mp3"}:
        raise HTTPException(
            status_code=400,
            detail="Formato de exportação inválido. Escolha 'wav' ou 'mp3'.",
        )

    if not body.blocks or not any(block.strip() for block in body.blocks):
        raise HTTPException(
            status_code=400,
            detail="Não há conteúdo disponível para exportar áudio.",
        )

    if len(body.blocks) > MAX_EXPORT_BLOCKS:
        raise HTTPException(
            status_code=413,
            detail=f"A exportação excede o limite máximo de {MAX_EXPORT_BLOCKS} blocos.",
        )

    total_chars = sum(len(block) for block in body.blocks)
    if total_chars > MAX_EXPORT_TOTAL_CHARS:
        raise HTTPException(
            status_code=413,
            detail="O documento excede o limite máximo de tamanho para exportação de áudio.",
        )

    if not tts_engine.is_ready():
        raise HTTPException(status_code=503, detail=MODEL_NOT_READY_MESSAGE)

    if fmt == "mp3" and not tts_engine.ffmpeg_available():
        raise HTTPException(
            status_code=503,
            detail="FFmpeg não encontrado para exportação em MP3.",
        )

    safe_name = _sanitize_filename(body.filename)

    try:
        audio_bytes = await asyncio.to_thread(
            tts_engine.export_document_audio,
            body.blocks,
            body.voice,
            body.speed,
            fmt,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    media_type = "audio/wav" if fmt == "wav" else "audio/mpeg"
    content_disposition = _build_content_disposition(safe_name, fmt)

    return Response(
        content=audio_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": content_disposition,
            "Cache-Control": "no-store",
        },
    )
