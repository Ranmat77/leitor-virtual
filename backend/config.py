"""Configurações centrais do backend do Leitor Virtual."""

from pathlib import Path

BASE_DIR: Path = Path(__file__).resolve().parent.parent
MODELS_DIR: Path = BASE_DIR / "models"
FRONTEND_DIR: Path = BASE_DIR / "frontend"
DOCS_DIR: Path = BASE_DIR / "docs"
SUPPORTED_EXTENSIONS: set[str] = {".md", ".markdown", ".txt", ".docx", ".pdf"}

KOKORO_MODEL_PATH: Path = MODELS_DIR / "kokoro-v1.0.onnx"
KOKORO_VOICES_PATH: Path = MODELS_DIR / "voices-v1.0.bin"

DEFAULT_VOICE: str = "pf_dora"

VOICES: list[dict[str, str]] = [
    {"id": "pf_dora", "name": "Dora (PT-BR • Feminina)", "lang": "pt-br"},
    {"id": "pm_alex", "name": "Alex (PT-BR • Masculina)", "lang": "pt-br"},
    {"id": "pm_santa", "name": "Santa (PT-BR • Masculina Grave)", "lang": "pt-br"},
    {"id": "af_heart", "name": "Heart (EN-US • Feminina)", "lang": "en-us"},
    {"id": "am_michael", "name": "Michael (EN-US • Masculina)", "lang": "en-us"},
]

VOICE_LANG_MAP: dict[str, str] = {v["id"]: v["lang"] for v in VOICES}

MIN_SPEED: float = 0.75
MAX_SPEED: float = 2.0
WORDS_PER_MINUTE: int = 155

MAX_UPLOAD_BYTES: int = 50 * 1024 * 1024  # 50 MB
MAX_PARSE_CHARS: int = 2_000_000
MAX_TTS_CHARS: int = 10_000
MAX_EXPORT_BLOCKS: int = 5_000
MAX_EXPORT_TOTAL_CHARS: int = 1_000_000
