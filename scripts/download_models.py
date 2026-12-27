"""Script para baixar os modelos offline do Kokoro ONNX para a pasta models/."""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE_DIR: Path = Path(__file__).resolve().parent.parent
MODELS_DIR: Path = BASE_DIR / "models"

MODEL_FILES: tuple[tuple[str, str, str], ...] = (
    (
        "kokoro-v1.0.onnx",
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
        "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    ),
    (
        "voices-v1.0.bin",
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
        "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    ),
)

_CHUNK_SIZE = 256 * 1024  # 256 KB
_BYTES_PER_MB = 1024 * 1024


def _format_mb(size_bytes: int) -> str:
    return f"{size_bytes / _BYTES_PER_MB:.1f} MB"


def _compute_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _download_file(
    filename: str,
    url: str,
    expected_sha256: str,
    dest: Path,
    force: bool = False,
    verify_only: bool = False,
) -> bool:
    """Baixa um arquivo para `.part`, valida SHA-256 e renomeia atomicamente.

    Returns:
        True se o download ou verificação foi concluído com sucesso; False se houve erro.
    """
    if dest.is_file() and dest.stat().st_size > 0 and not force:
        if verify_only:
            actual = _compute_sha256(dest)
            if actual.lower() != expected_sha256.lower():
                print(
                    f"[ERRO] Integridade SHA-256 inválida para {filename}!\n"
                    f"  Esperado: {expected_sha256}\n"
                    f"  Obtido:   {actual}",
                    file=sys.stderr,
                )
                return False
            print(f"[OK] {filename} íntegro (SHA-256 verificado, {_format_mb(dest.stat().st_size)}).")
            return True
        size_mb = _format_mb(dest.stat().st_size)
        print(f"[OK] {filename} já existe ({size_mb}). Pulando download.")
        return True

    if verify_only:
        print(f"[ERRO] {filename} não encontrado em {dest}.", file=sys.stderr)
        return False

    part_path = dest.with_suffix(dest.suffix + ".part")
    is_tty = sys.stdout.isatty()
    print(f"[BAIXANDO] {filename}")
    print(f"  Origem: {url}")

    request = urllib.request.Request(
        url,
        headers={"User-Agent": "LeitorVirtual-ModelDownloader/1.0"},
    )

    try:
        sha256 = hashlib.sha256()
        with urllib.request.urlopen(request, timeout=60) as response:
            total_header = response.headers.get("Content-Length")
            total_bytes = int(total_header) if total_header and total_header.isdigit() else 0
            downloaded = 0
            last_reported_pct = -10
            last_reported_mb = -10

            with open(part_path, "wb") as output_file:
                while True:
                    chunk = response.read(_CHUNK_SIZE)
                    if not chunk:
                        break
                    output_file.write(chunk)
                    sha256.update(chunk)
                    downloaded += len(chunk)

                    if total_bytes > 0:
                        pct = int(downloaded * 100 / total_bytes)
                        msg = (
                            f"  Progresso: {_format_mb(downloaded)} / "
                            f"{_format_mb(total_bytes)} ({pct}%)"
                        )
                        if is_tty:
                            print(f"\r{msg}", end="", flush=True)
                        elif pct >= last_reported_pct + 10 or downloaded == total_bytes:
                            last_reported_pct = pct
                            print(msg, flush=True)
                    else:
                        mb_now = downloaded // _BYTES_PER_MB
                        msg = f"  Progresso: {_format_mb(downloaded)}"
                        if is_tty:
                            print(f"\r{msg}", end="", flush=True)
                        elif mb_now >= last_reported_mb + 10:
                            last_reported_mb = mb_now
                            print(msg, flush=True)

        if is_tty:
            print()

        if not part_path.is_file() or part_path.stat().st_size == 0:
            raise RuntimeError("O arquivo baixado está vazio.")

        actual_sha256 = sha256.hexdigest()
        if actual_sha256.lower() != expected_sha256.lower():
            raise RuntimeError(
                f"Falha de integridade SHA-256 para {filename} "
                f"(esperado {expected_sha256[:12]}..., obtido {actual_sha256[:12]}...)."
            )

        os.replace(part_path, dest)
        print(
            f"[CONCLUÍDO] {filename} salvo e verificado via SHA-256 "
            f"({_format_mb(dest.stat().st_size)})."
        )
        return True

    except KeyboardInterrupt:
        if is_tty:
            print()
        print(f"\n[CANCELADO] Download de {filename} interrompido pelo usuário.")
        if part_path.exists():
            part_path.unlink(missing_ok=True)
        raise
    except (urllib.error.URLError, urllib.error.HTTPError, OSError, RuntimeError) as exc:
        if is_tty:
            print()
        print(f"[ERRO] Falha ao baixar {filename}: {exc}", file=sys.stderr)
        if part_path.exists():
            part_path.unlink(missing_ok=True)
        return False


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Baixa os arquivos de modelo offline Kokoro ONNX para o Leitor Virtual."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Força novo download mesmo que os arquivos já existam.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Apenas verifica a integridade SHA-256 dos modelos já baixados.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Pasta de modelos: {MODELS_DIR}")
    all_ok = True

    try:
        for filename, url, expected_sha256 in MODEL_FILES:
            dest = MODELS_DIR / filename
            if not _download_file(
                filename,
                url,
                expected_sha256,
                dest,
                force=args.force,
                verify_only=args.verify,
            ):
                all_ok = False
    except KeyboardInterrupt:
        return 130

    if all_ok:
        print("Todos os modelos TTS offline estão prontos!")
        return 0

    print(
        "Um ou mais downloads falharam. Verifique sua conexão e tente novamente.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
