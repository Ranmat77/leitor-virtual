"""Carregador unificado de documentos (MD, TXT, DOCX e PDF) para o Leitor Virtual."""

from __future__ import annotations

import html
import io
import re
import statistics
import time
from pathlib import Path
from typing import Any

from backend.config import MAX_UPLOAD_BYTES, SUPPORTED_EXTENSIONS, WORDS_PER_MINUTE
from backend.markdown_parser import (
    _build_table_blocks,
    _strip_bare_urls,
    parse_markdown,
)

MARKDOWN_EXTENSIONS = {".md", ".markdown"}
READ_MAX_ATTEMPTS = 3
READ_RETRY_DELAY_SECONDS = 0.1

UNSUPPORTED_FORMAT_MESSAGE = (
    "Formato não suportado. Use arquivos Markdown (.md, .markdown), "
    "texto (.txt), Word (.docx) ou PDF (.pdf)."
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_HYPHEN_WRAP_RE = re.compile(r"([A-Za-zÀ-ÖØ-öø-ÿ])-\s*\n\s*([a-zà-öø-ÿ])")
_PAGE_NUMBER_RE = re.compile(
    r"^(?:p[aá]g(?:ina)?\.?\s*)?\d{1,4}(?:\s*(?:de|/)\s*\d{1,4})?$",
    re.IGNORECASE,
)
_HEADING_STYLE_RE = re.compile(r"(?:heading|t[ií]tulo)\s*([1-6])", re.IGNORECASE)
_SPACE_RE = re.compile(r"[ \t]+")


def is_supported_file(path: str | Path) -> bool:
    """Retorna True se o caminho possuir extensão suportada (.md, .markdown, .txt, .docx, .pdf)."""
    return Path(path).suffix.lower() in SUPPORTED_EXTENSIONS


def decode_text_bytes(data: bytes) -> str:
    """Decodifica bytes de texto usando UTF-8 (com BOM opcional) ou Windows-1252."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return data.decode("cp1252")
        except UnicodeDecodeError as exc:
            raise ValueError(
                "Não foi possível decodificar o arquivo. "
                "Salve o documento em UTF-8 ou Windows-1252."
            ) from exc


def _clean_plain_spoken(text: str) -> str:
    """Limpa URLs soltas e normaliza espaços para síntese de voz."""
    cleaned = _strip_bare_urls(text or "")
    cleaned = re.sub(r"\(\s*\)", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = re.sub(r"\s+([.,;:!?])", r"\1", cleaned)
    return cleaned.strip()


def _split_long_paragraph(text: str, max_chars: int = 550) -> list[str]:
    """Divide parágrafos muito longos em grupos de frases para síntese mais ágil."""
    cleaned = re.sub(r"\s+", " ", text).strip()
    if len(cleaned) <= max_chars:
        return [cleaned] if cleaned else []

    sentences = _SENTENCE_SPLIT_RE.split(cleaned)
    chunks: list[str] = []
    current = ""

    for sentence in sentences:
        part = sentence.strip()
        if not part:
            continue
        if not current:
            current = part
        elif len(current) + 1 + len(part) <= max_chars:
            current = f"{current} {part}"
        else:
            chunks.append(current)
            current = part

    if current:
        chunks.append(current)

    return chunks


def _finalize_document(
    blocks: list[dict[str, Any]],
    *,
    title: str | None,
    source_type: str,
    file_path: str | None,
) -> dict[str, Any]:
    """Atribui IDs sequenciais, resolve título e calcula estatísticas de leitura."""
    for idx, block in enumerate(blocks):
        block["id"] = idx

    resolved_title = (title or "").strip()
    if not resolved_title:
        for block in blocks:
            if block.get("type") == "heading" and block.get("level") == 1:
                resolved_title = block["spoken_text"]
                break
    if not resolved_title:
        resolved_title = "Documento sem título"

    total_words = sum(
        len(block["spoken_text"].split())
        for block in blocks
        if not block.get("is_code", False)
    )
    estimated_minutes = (
        round(total_words / float(WORDS_PER_MINUTE), 1) if total_words > 0 else 0.0
    )

    return {
        "title": resolved_title,
        "source_type": source_type,
        "file_path": file_path,
        "blocks": blocks,
        "stats": {
            "total_blocks": len(blocks),
            "total_words": total_words,
            "estimated_minutes": estimated_minutes,
        },
    }


def parse_plain_text(
    content: str,
    title: str | None = None,
    source_type: str = "upload",
    file_path: str | None = None,
) -> dict[str, Any]:
    """Converte texto simples (.txt) em blocos de parágrafo seguros para tela e TTS."""
    normalized = (content or "").replace("\r\n", "\n").replace("\r", "\n")
    raw_groups = re.split(r"\n[ \t]*\n+", normalized)
    blocks: list[dict[str, Any]] = []

    for group in raw_groups:
        stripped_group = group.strip()
        if not stripped_group:
            continue

        lines = [line.strip() for line in stripped_group.split("\n") if line.strip()]
        if not lines:
            continue

        # Se um bloco contínuo tiver muitas linhas soltas e for longo, separa por linha.
        if len(lines) > 1 and len(stripped_group) > 600:
            segments = lines
        else:
            segments = [" ".join(lines)]

        for seg in segments:
            for chunk in _split_long_paragraph(seg, max_chars=550):
                spoken = _clean_plain_spoken(chunk)
                if not spoken:
                    continue
                blocks.append(
                    {
                        "type": "paragraph",
                        "level": None,
                        "raw_markdown": chunk,
                        "display_html": html.escape(chunk, quote=True),
                        "spoken_text": spoken,
                        "is_code": False,
                        "code_language": None,
                    }
                )

    return _finalize_document(
        blocks,
        title=title,
        source_type=source_type,
        file_path=file_path,
    )


def _render_docx_paragraph_html(paragraph: Any) -> str:
    """Renderiza runs de um parágrafo Word em HTML escapado seguro."""
    parts: list[str] = []
    for run in paragraph.runs:
        text = run.text or ""
        if not text:
            continue
        escaped = html.escape(text, quote=True)
        if run.bold:
            escaped = f"<strong>{escaped}</strong>"
        if run.italic:
            escaped = f"<em>{escaped}</em>"
        parts.append(escaped)

    if parts:
        return "".join(parts)
    return html.escape(paragraph.text or "", quote=True)


def _detect_docx_heading_level(paragraph: Any) -> int | None:
    """Detecta nível de título em parágrafos Word (Heading/Título/Title)."""
    style = getattr(paragraph, "style", None)
    style_name = (getattr(style, "name", None) or "").strip()
    if not style_name:
        return None
    if style_name.lower() in {"title", "título"}:
        return 1
    match = _HEADING_STYLE_RE.search(style_name)
    if match:
        return int(match.group(1))
    return None


def _is_docx_list_item(paragraph: Any) -> bool:
    """Verifica se um parágrafo Word é item de lista (por estilo ou numPr XML)."""
    style = getattr(paragraph, "style", None)
    style_name = (getattr(style, "name", None) or "").lower()
    if "list" in style_name or "lista" in style_name:
        return True
    p_pr = getattr(getattr(paragraph, "_p", None), "pPr", None)
    if p_pr is not None and getattr(p_pr, "numPr", None) is not None:
        return True
    return False


def parse_docx_bytes(
    data: bytes,
    title: str | None = None,
    source_type: str = "upload",
    file_path: str | None = None,
) -> dict[str, Any]:
    """Extrai conteúdo estruturado de um arquivo Word (.docx) em blocos de leitura."""
    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise ValueError(
            "Não foi possível abrir o arquivo .docx. "
            "Verifique se o documento não está corrompido ou protegido."
        ) from exc

    blocks: list[dict[str, Any]] = []
    table_counter = 0

    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            para = Paragraph(child, doc)
            raw_text = (para.text or "").strip()
            if not raw_text:
                continue

            heading_level = _detect_docx_heading_level(para)
            spoken = _clean_plain_spoken(raw_text)
            if not spoken:
                continue

            display_html = _render_docx_paragraph_html(para)

            if heading_level is not None:
                blocks.append(
                    {
                        "type": "heading",
                        "level": heading_level,
                        "raw_markdown": raw_text,
                        "display_html": display_html,
                        "spoken_text": spoken,
                        "is_code": False,
                        "code_language": None,
                    }
                )
            elif _is_docx_list_item(para):
                blocks.append(
                    {
                        "type": "list_item",
                        "level": None,
                        "raw_markdown": raw_text,
                        "display_html": display_html,
                        "spoken_text": spoken,
                        "is_code": False,
                        "code_language": None,
                    }
                )
            else:
                if len(raw_text) > 550:
                    for chunk in _split_long_paragraph(raw_text, max_chars=550):
                        chunk_spoken = _clean_plain_spoken(chunk)
                        if not chunk_spoken:
                            continue
                        blocks.append(
                            {
                                "type": "paragraph",
                                "level": None,
                                "raw_markdown": chunk,
                                "display_html": html.escape(chunk, quote=True),
                                "spoken_text": chunk_spoken,
                                "is_code": False,
                                "code_language": None,
                            }
                        )
                else:
                    blocks.append(
                        {
                            "type": "paragraph",
                            "level": None,
                            "raw_markdown": raw_text,
                            "display_html": display_html,
                            "spoken_text": spoken,
                            "is_code": False,
                            "code_language": None,
                        }
                    )

        elif child.tag == qn("w:tbl"):
            tbl = Table(child, doc)
            rows_data: list[list[str]] = []
            for row in tbl.rows:
                cells = [
                    re.sub(r"\s+", " ", (cell.text or "")).strip()
                    for cell in row.cells
                ]
                if any(cells):
                    rows_data.append(cells)

            if not rows_data:
                continue

            table_counter += 1
            if len(rows_data) >= 2:
                header_cells = rows_data[0]
                body_rows = rows_data[1:]
                raw_header_lines = [" | ".join(header_cells)]
                raw_body_lines = [" | ".join(r) for r in body_rows]
                table_blocks = _build_table_blocks(
                    raw_header_lines,
                    header_cells,
                    raw_body_lines,
                    body_rows,
                    table_counter,
                )
            else:
                body_rows = rows_data
                raw_body_lines = [" | ".join(r) for r in body_rows]
                table_blocks = _build_table_blocks(
                    [],
                    None,
                    raw_body_lines,
                    body_rows,
                    table_counter,
                )
            blocks.extend(table_blocks)

    if not blocks:
        raise ValueError("O arquivo Word (.docx) não contém texto legível.")

    return _finalize_document(
        blocks,
        title=title,
        source_type=source_type,
        file_path=file_path,
    )


def parse_pdf_bytes(
    data: bytes,
    title: str | None = None,
    source_type: str = "upload",
    file_path: str | None = None,
) -> dict[str, Any]:
    """Extrai texto digital de um arquivo PDF (.pdf) em blocos prontos para TTS."""
    import fitz

    try:
        pdf = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ValueError(
            "Não foi possível abrir o arquivo PDF. "
            "Verifique se o documento não está corrompido."
        ) from exc

    try:
        if pdf.needs_pass:
            raise ValueError(
                "Este PDF está protegido por senha e não pode ser aberto."
            )

        raw_entries: list[tuple[str, float]] = []
        font_sizes: list[float] = []

        for page in pdf:
            page_dict = page.get_text("dict", sort=True)
            for block in page_dict.get("blocks", []):
                if block.get("type") != 0:
                    continue
                lines_text: list[str] = []
                block_sizes: list[float] = []
                for line in block.get("lines", []):
                    span_texts: list[str] = []
                    for span in line.get("spans", []):
                        txt = span.get("text", "")
                        if txt:
                            span_texts.append(txt)
                            if txt.strip():
                                sz = float(span.get("size", 0.0) or 0.0)
                                if sz > 0:
                                    block_sizes.append(sz)
                                    font_sizes.extend([sz] * max(1, len(txt.strip()) // 6))
                    joined_line = _SPACE_RE.sub(" ", "".join(span_texts)).strip()
                    if joined_line:
                        lines_text.append(joined_line)

                if not lines_text:
                    continue

                raw_block = "\n".join(lines_text).strip()
                if not raw_block:
                    continue
                # Ignora linhas soltas que sejam apenas número de página.
                if _PAGE_NUMBER_RE.match(raw_block):
                    continue

                avg_size = statistics.median(block_sizes) if block_sizes else 0.0
                raw_entries.append((raw_block, avg_size))
    finally:
        pdf.close()

    if not raw_entries:
        raise ValueError(
            "Este PDF não contém texto selecionável "
            "(pode ser um arquivo escaneado como imagem)."
        )

    median_font = statistics.median(font_sizes) if font_sizes else 0.0
    blocks: list[dict[str, Any]] = []

    for raw_block, block_size in raw_entries:
        # Une palavras hifenizadas na quebra de linha e normaliza quebras internas.
        unwrapped = _HYPHEN_WRAP_RE.sub(r"\1\2", raw_block)
        normalized = re.sub(r"\s*\n\s*", " ", unwrapped).strip()
        normalized = _SPACE_RE.sub(" ", normalized).strip()
        if not normalized or _PAGE_NUMBER_RE.match(normalized):
            continue

        is_heading = (
            median_font > 0
            and block_size >= median_font * 1.22
            and len(normalized) <= 140
        )

        if is_heading:
            spoken = _clean_plain_spoken(normalized)
            if not spoken:
                continue
            level = 1 if block_size >= median_font * 1.45 else 2
            blocks.append(
                {
                    "type": "heading",
                    "level": level,
                    "raw_markdown": normalized,
                    "display_html": html.escape(normalized, quote=True),
                    "spoken_text": spoken,
                    "is_code": False,
                    "code_language": None,
                }
            )
        else:
            for chunk in _split_long_paragraph(normalized, max_chars=550):
                spoken = _clean_plain_spoken(chunk)
                if not spoken:
                    continue
                blocks.append(
                    {
                        "type": "paragraph",
                        "level": None,
                        "raw_markdown": chunk,
                        "display_html": html.escape(chunk, quote=True),
                        "spoken_text": spoken,
                        "is_code": False,
                        "code_language": None,
                    }
                )

    if not blocks:
        raise ValueError(
            "Este PDF não contém texto selecionável "
            "(pode ser um arquivo escaneado como imagem)."
        )

    return _finalize_document(
        blocks,
        title=title,
        source_type=source_type,
        file_path=file_path,
    )


def load_document_from_bytes(
    data: bytes,
    filename: str,
    source_type: str = "upload",
    file_path: str | None = None,
) -> dict[str, Any]:
    """Despacha a extração de bytes conforme a extensão do arquivo."""
    ext = Path(filename or "").suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(UNSUPPORTED_FORMAT_MESSAGE)

    resolved_title = Path(filename).name if filename else None

    if ext in MARKDOWN_EXTENSIONS:
        content = decode_text_bytes(data)
        return parse_markdown(
            content,
            title=resolved_title,
            source_type=source_type,
            file_path=file_path,
        )
    if ext == ".txt":
        content = decode_text_bytes(data)
        return parse_plain_text(
            content,
            title=resolved_title,
            source_type=source_type,
            file_path=file_path,
        )
    if ext == ".docx":
        return parse_docx_bytes(
            data,
            title=resolved_title,
            source_type=source_type,
            file_path=file_path,
        )
    if ext == ".pdf":
        return parse_pdf_bytes(
            data,
            title=resolved_title,
            source_type=source_type,
            file_path=file_path,
        )

    raise ValueError(UNSUPPORTED_FORMAT_MESSAGE)


def load_document_from_path(
    path: str | Path,
    source_type: str = "watch",
) -> dict[str, Any]:
    """Lê um arquivo local com retentativas (lock do Bloco de Notas/Word) e faz parse."""
    target = Path(path)
    if not is_supported_file(target):
        raise ValueError(UNSUPPORTED_FORMAT_MESSAGE)

    last_os_error: OSError | None = None
    for attempt in range(1, READ_MAX_ATTEMPTS + 1):
        try:
            if target.stat().st_size > MAX_UPLOAD_BYTES:
                raise ValueError(
                    "O arquivo excede o limite máximo permitido de 50 MB."
                )
            raw_bytes = target.read_bytes()
            break
        except (PermissionError, OSError) as exc:
            last_os_error = exc
            if attempt < READ_MAX_ATTEMPTS:
                time.sleep(READ_RETRY_DELAY_SECONDS)
    else:
        assert last_os_error is not None
        raise last_os_error

    return load_document_from_bytes(
        raw_bytes,
        filename=target.name,
        source_type=source_type,
        file_path=str(target),
    )
