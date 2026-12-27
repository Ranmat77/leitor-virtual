"""Motor TTS offline baseado em Kokoro ONNX com cache LRU e exportação WAV/MP3."""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import threading
from collections import OrderedDict
from typing import Any

from backend.config import (
    DEFAULT_VOICE,
    KOKORO_MODEL_PATH,
    KOKORO_VOICES_PATH,
    MAX_SPEED,
    MIN_SPEED,
    VOICE_LANG_MAP,
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?;:])\s+")
_COMMA_SPLIT_RE = re.compile(r"(?<=,)\s+")
_CHUNK_SILENCE_SECONDS = 0.18
_BLOCK_SILENCE_SECONDS = 0.45
_DEFAULT_CACHE_SIZE = 128


def _split_long_segment(segment: str, max_chars: int) -> list[str]:
    """Divide um trecho longo por vírgulas, espaços ou tamanho fixo como último recurso."""
    segment = segment.strip()
    if not segment:
        return []
    if len(segment) <= max_chars:
        return [segment]

    chunks: list[str] = []
    comma_parts = [p.strip() for p in _COMMA_SPLIT_RE.split(segment) if p.strip()]
    current = ""

    for part in comma_parts:
        candidate = f"{current} {part}".strip() if current else part
        if len(candidate) <= max_chars:
            current = candidate
            continue

        if current:
            chunks.append(current)
            current = ""

        if len(part) <= max_chars:
            current = part
            continue

        # Fallback: quebra por espaços
        words = part.split()
        word_buf = ""
        for word in words:
            word_candidate = f"{word_buf} {word}".strip() if word_buf else word
            if len(word_candidate) <= max_chars:
                word_buf = word_candidate
            else:
                if word_buf:
                    chunks.append(word_buf)
                # Palavra isolada maior que max_chars
                if len(word) > max_chars:
                    for start in range(0, len(word), max_chars):
                        chunks.append(word[start : start + max_chars])
                    word_buf = ""
                else:
                    word_buf = word
        if word_buf:
            current = word_buf

    if current:
        chunks.append(current)

    return chunks


class TTSEngine:
    """Encapsula síntese de voz local usando Kokoro ONNX com cache em memória."""

    def __init__(self, max_cache_size: int = _DEFAULT_CACHE_SIZE) -> None:
        self._model: Any | None = None
        self._load_lock = threading.Lock()
        self._synth_lock = threading.Lock()
        self._cache_lock = threading.Lock()
        self._max_cache_size = max(1, int(max_cache_size))
        self._cache: OrderedDict[tuple[str, str, float], bytes] = OrderedDict()

    def is_ready(self) -> bool:
        """Verifica se os arquivos de modelo e vozes do Kokoro estão presentes e não vazios."""
        try:
            return (
                KOKORO_MODEL_PATH.is_file()
                and KOKORO_MODEL_PATH.stat().st_size > 0
                and KOKORO_VOICES_PATH.is_file()
                and KOKORO_VOICES_PATH.stat().st_size > 0
            )
        except OSError:
            return False

    def ffmpeg_available(self) -> bool:
        """Verifica se o executável ffmpeg está disponível no PATH do sistema."""
        return shutil.which("ffmpeg") is not None

    def _get_model(self) -> Any:
        """Carrega o modelo Kokoro sob demanda de forma thread-safe."""
        if not self.is_ready():
            raise RuntimeError(
                "Modelos TTS offline não encontrados em models/. "
                "Execute scripts/download_models.py."
            )

        if self._model is None:
            with self._load_lock:
                if self._model is None:
                    try:
                        from kokoro_onnx import Kokoro
                    except ImportError as exc:
                        raise RuntimeError(
                            "Biblioteca 'kokoro-onnx' não está instalada no ambiente."
                        ) from exc

                    self._model = Kokoro(
                        str(KOKORO_MODEL_PATH),
                        str(KOKORO_VOICES_PATH),
                    )
        return self._model

    @staticmethod
    def split_text_for_tts(text: str, max_chars: int = 340) -> list[str]:
        """Divide um texto em partes menores respeitando limites de frases e pontuação.

        Args:
            text: Texto limpo a ser sintetizado.
            max_chars: Tamanho máximo aproximado de cada trecho.

        Returns:
            Lista de trechos prontos para síntese sequencial.
        """
        cleaned = re.sub(r"\s+", " ", (text or "")).strip()
        if not cleaned:
            return []

        limit = max(20, int(max_chars))
        if len(cleaned) <= limit:
            return [cleaned]

        sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(cleaned) if s.strip()]
        chunks: list[str] = []
        current = ""

        for sentence in sentences:
            if len(sentence) > limit:
                if current:
                    chunks.append(current)
                    current = ""
                chunks.extend(_split_long_segment(sentence, limit))
                continue

            candidate = f"{current} {sentence}".strip() if current else sentence
            if len(candidate) <= limit:
                current = candidate
            else:
                if current:
                    chunks.append(current)
                current = sentence

        if current:
            chunks.append(current)

        return chunks

    @staticmethod
    def _resolve_voice_and_speed(voice: str, speed: float) -> tuple[str, str, float]:
        """Valida voz, resolve idioma e limita velocidade ao intervalo suportado."""
        resolved_voice = (voice or "").strip() or DEFAULT_VOICE
        if resolved_voice not in VOICE_LANG_MAP:
            valid = ", ".join(VOICE_LANG_MAP.keys())
            raise ValueError(
                f"Voz inválida: '{resolved_voice}'. Vozes disponíveis: {valid}."
            )
        lang = VOICE_LANG_MAP.get(resolved_voice, "pt-br")
        try:
            speed_value = float(speed)
        except (TypeError, ValueError) as exc:
            raise ValueError("A velocidade de leitura deve ser um número válido.") from exc
        clamped_speed = round(max(MIN_SPEED, min(MAX_SPEED, speed_value)), 2)
        return resolved_voice, lang, clamped_speed

    def _get_cached(self, key: tuple[str, str, float]) -> bytes | None:
        with self._cache_lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
            return cached

    def _put_cached(self, key: tuple[str, str, float], value: bytes) -> None:
        with self._cache_lock:
            self._cache[key] = value
            self._cache.move_to_end(key)
            while len(self._cache) > self._max_cache_size:
                self._cache.popitem(last=False)

    def clear_cache(self) -> None:
        """Limpa o cache LRU de áudios sintetizados."""
        with self._cache_lock:
            self._cache.clear()

    def synthesize_wav_bytes(
        self,
        text: str,
        voice: str = DEFAULT_VOICE,
        speed: float = 1.0,
    ) -> bytes:
        """Sintetiza um texto em áudio WAV (PCM_16) e retorna os bytes.

        Args:
            text: Texto a ser lido em voz alta.
            voice: Identificador da voz configurada em `backend.config.VOICES`.
            speed: Velocidade de fala (limitada entre 0.75 e 2.0).

        Returns:
            Conteúdo binário do arquivo WAV.
        """
        clean_text = re.sub(r"\s+", " ", (text or "")).strip()
        if not clean_text:
            raise ValueError("Texto vazio para síntese.")

        resolved_voice, lang, clamped_speed = self._resolve_voice_and_speed(voice, speed)
        cache_key = (clean_text, resolved_voice, clamped_speed)

        cached = self._get_cached(cache_key)
        if cached is not None:
            return cached

        model = self._get_model()

        import numpy as np
        import soundfile as sf

        chunks = self.split_text_for_tts(clean_text)
        segments: list[Any] = []
        sample_rate: int | None = None

        with self._synth_lock:
            for idx, chunk in enumerate(chunks):
                samples, sr = model.create(
                    chunk,
                    voice=resolved_voice,
                    speed=clamped_speed,
                    lang=lang,
                )
                sr_int = int(sr)
                if sample_rate is None:
                    sample_rate = sr_int
                audio_arr = np.asarray(samples, dtype=np.float32).reshape(-1)
                if audio_arr.size > 0:
                    segments.append(audio_arr)
                if idx < len(chunks) - 1 and sample_rate is not None:
                    pause = np.zeros(
                        int(sample_rate * _CHUNK_SILENCE_SECONDS),
                        dtype=np.float32,
                    )
                    segments.append(pause)

        if not segments or sample_rate is None:
            raise RuntimeError("Não foi possível gerar amostras de áudio para o texto informado.")

        combined = np.concatenate(segments) if len(segments) > 1 else segments[0]
        buffer = io.BytesIO()
        sf.write(buffer, combined, sample_rate, format="WAV", subtype="PCM_16")
        wav_bytes = buffer.getvalue()

        self._put_cached(cache_key, wav_bytes)
        return wav_bytes

    def export_document_audio(
        self,
        blocks: list[str],
        voice: str = DEFAULT_VOICE,
        speed: float = 1.0,
        fmt: str = "wav",
    ) -> bytes:
        """Concatena a síntese de múltiplos blocos em um único arquivo WAV ou MP3.

        Args:
            blocks: Lista de textos faláveis dos blocos do documento.
            voice: Identificador da voz configurada.
            speed: Velocidade de fala (limitada entre 0.75 e 2.0).
            fmt: Formato de saída desejado ("wav" ou "mp3").

        Returns:
            Conteúdo binário do áudio exportado.
        """
        normalized_fmt = (fmt or "").strip().lower()
        if normalized_fmt not in ("wav", "mp3"):
            raise ValueError(
                f"Formato de exportação inválido: '{fmt}'. Use 'wav' ou 'mp3'."
            )

        if normalized_fmt == "mp3" and not self.ffmpeg_available():
            raise RuntimeError("FFmpeg não encontrado no PATH para exportação MP3.")

        clean_blocks = [b.strip() for b in blocks if b and b.strip()]
        if not clean_blocks:
            raise ValueError("Nenhum texto disponível para exportação.")

        # Valida voz e velocidade antes de iniciar o processamento de todos os blocos.
        resolved_voice, _lang, clamped_speed = self._resolve_voice_and_speed(voice, speed)

        import numpy as np
        import soundfile as sf

        segments: list[Any] = []
        sample_rate: int | None = None

        for idx, block_text in enumerate(clean_blocks):
            block_wav = self.synthesize_wav_bytes(
                block_text,
                voice=resolved_voice,
                speed=clamped_speed,
            )
            audio_arr, sr = sf.read(io.BytesIO(block_wav), dtype="float32")
            audio_arr = np.asarray(audio_arr, dtype=np.float32).reshape(-1)
            sr_int = int(sr)
            if sample_rate is None:
                sample_rate = sr_int
            segments.append(audio_arr)
            if idx < len(clean_blocks) - 1 and sample_rate is not None:
                silence = np.zeros(
                    int(sample_rate * _BLOCK_SILENCE_SECONDS),
                    dtype=np.float32,
                )
                segments.append(silence)

        if not segments or sample_rate is None:
            raise RuntimeError("Falha ao concatenar o áudio dos blocos.")

        combined = np.concatenate(segments) if len(segments) > 1 else segments[0]
        wav_buffer = io.BytesIO()
        sf.write(wav_buffer, combined, sample_rate, format="WAV", subtype="PCM_16")
        wav_bytes = wav_buffer.getvalue()

        if normalized_fmt == "wav":
            return wav_bytes

        try:
            proc = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "wav",
                    "-i",
                    "pipe:0",
                    "-codec:a",
                    "libmp3lame",
                    "-b:a",
                    "192k",
                    "-f",
                    "mp3",
                    "pipe:1",
                ],
                input=wav_bytes,
                capture_output=True,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            stderr_msg = exc.stderr.decode("utf-8", errors="replace").strip()
            detail = stderr_msg.splitlines()[-1] if stderr_msg else "erro desconhecido"
            raise RuntimeError(
                f"Falha ao converter o áudio para MP3 com FFmpeg: {detail}"
            ) from exc

        return proc.stdout


tts_engine = TTSEngine()
