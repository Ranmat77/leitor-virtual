"""Parser de Markdown para blocos de leitura visual segura e texto limpo para TTS."""

from __future__ import annotations

import html
import re
from typing import Any

from backend.config import WORDS_PER_MINUTE

_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
_HEADING_RE = re.compile(r"^[ ]{0,3}(#{1,6})(?:[ \t]+(.*)|[ \t]*)$")
_HR_RE = re.compile(r"^[ ]{0,3}(?:(\*[ \t]*){3,}|(-[ \t]*){3,}|(_[ \t]*){3,})$")
_LIST_ITEM_RE = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(.*)$")
_CHECKBOX_RE = re.compile(r"^\[([ xX])\][ \t]+(.*)$")
_BLOCKQUOTE_RE = re.compile(r"^[ ]{0,3}>[ \t]?(.*)$")
_TABLE_SEP_RE = re.compile(
    r"^[ ]{0,3}\|?[ \t]*:?-{1,}:?[ \t]*(?:\|[ \t]*:?-{1,}:?[ \t]*)+\|?[ \t]*$"
)
_TABLE_SINGLE_SEP_RE = re.compile(r"^[ ]{0,3}\|[ \t]*:?-{3,}:?[ \t]*\|[ \t]*$")

_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][a-zA-Z0-9:-]*(?:\s+[^<>]*)?/?>")
_BARE_URL_RE = re.compile(r"(?<!\S)(https?://[^\s<>\"')\]]+)([.,;:!?]*)")
_LANG_SANITIZE_RE = re.compile(r"[^a-zA-Z0-9_+#.-]+")
_ESCAPED_CHAR_RE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|>~])")

_STRONG_EM_RE = re.compile(r"\*\*\*(?=\S)(.+?)(?<=\S)\*\*\*")
_STRONG_STAR_RE = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_STRONG_UND_RE = re.compile(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)")
_DEL_RE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
_EM_STAR_RE = re.compile(r"(?<!\*)\*(?=\S)(.+?)(?<=\S)\*(?!\*)")
_EM_UND_RE = re.compile(r"(?<!\w)_(?=\S)(.+?)(?<=\S)_(?!\w)")

_SAFE_SCHEMES = ("http://", "https://", "mailto:")


class _TokenStore:
    """Armazena trechos HTML já escapados/seguros para restauração via placeholders."""

    def __init__(self) -> None:
        self._items: dict[str, str] = {}
        self._counter: int = 0

    def add(self, value: str) -> str:
        token = f"\x00MDT{self._counter}\x00"
        self._counter += 1
        self._items[token] = value
        return token

    def restore(self, text: str) -> str:
        # Restaura repetidamente para suportar tokens aninhados (ex.: código dentro de link).
        for _ in range(8):
            changed = False
            for token, value in self._items.items():
                if token in text:
                    text = text.replace(token, value)
                    changed = True
            if not changed:
                break
        return text


def _is_safe_url(url: str) -> bool:
    """Permite apenas URLs com esquemas seguros (http, https ou mailto)."""
    cleaned = "".join(ch for ch in url if ord(ch) >= 32).strip().lower()
    return cleaned.startswith(_SAFE_SCHEMES)


def _find_matching_delimiter(text: str, start: int, delim: str) -> int:
    """Encontra o fechamento exato de um delimitador (` ou crases múltiplas)."""
    pos = start + len(delim)
    while pos < len(text):
        idx = text.find(delim, pos)
        if idx == -1:
            return -1
        # Evita aceitar sequência mais longa como fechamento exato.
        before_ok = idx == 0 or text[idx - 1] != delim[0]
        after_pos = idx + len(delim)
        after_ok = after_pos >= len(text) or text[after_pos] != delim[0]
        if before_ok and after_ok:
            return idx
        pos = idx + 1
    return -1


def _find_balanced_paren(text: str, open_idx: int) -> int:
    """Encontra o ')' correspondente a partir de '(' respeitando parênteses aninhados."""
    depth = 0
    i = open_idx
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            i += 2
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _find_closing_bracket(text: str, open_idx: int) -> int:
    """Encontra o ']' correspondente a partir de '[' respeitando colchetes aninhados."""
    depth = 0
    i = open_idx
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            i += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _extract_inline_structures(
    text: str,
    store: _TokenStore,
    *,
    for_html: bool,
) -> str:
    """Extrai código inline, imagens e links em uma única varredura segura."""
    out: list[str] = []
    i = 0
    n = len(text)

    while i < n:
        ch = text[i]

        # Caractere escapado fora de código
        if ch == "\\" and i + 1 < n and text[i + 1] in "\\`*_{}[]()#+-.!|>~":
            if for_html:
                out.append(store.add(html.escape(text[i + 1], quote=True)))
            else:
                out.append(text[i + 1])
            i += 2
            continue

        # Código inline (`...` ou ``...``)
        if ch == "`":
            j = i
            while j < n and text[j] == "`":
                j += 1
            delim = text[i:j]
            close_idx = _find_matching_delimiter(text, i, delim)
            if close_idx != -1:
                inner = text[j:close_idx]
                if len(inner) >= 2 and inner[0] == " " and inner[-1] == " " and inner.strip():
                    inner = inner[1:-1]
                if for_html:
                    out.append(store.add(f"<code>{html.escape(inner, quote=True)}</code>"))
                else:
                    out.append(store.add(inner))
                i = close_idx + len(delim)
                continue
            out.append(delim)
            i = j
            continue

        # Imagem: ![alt](url)
        if ch == "!" and i + 1 < n and text[i + 1] == "[":
            close_br = _find_closing_bracket(text, i + 1)
            if close_br != -1 and close_br + 1 < n and text[close_br + 1] == "(":
                close_par = _find_balanced_paren(text, close_br + 1)
                if close_par != -1:
                    alt = text[i + 2 : close_br].strip()
                    if for_html:
                        if alt:
                            escaped_alt = html.escape(alt, quote=True)
                            out.append(
                                store.add(f'<span class="md-image">[Imagem: {escaped_alt}]</span>')
                            )
                        else:
                            out.append("")
                    else:
                        if alt:
                            out.append(store.add(f"Imagem: {alt}"))
                        else:
                            out.append("")
                    i = close_par + 1
                    continue

        # Link: [rótulo](url)
        if ch == "[":
            close_br = _find_closing_bracket(text, i)
            if close_br != -1 and close_br + 1 < n and text[close_br + 1] == "(":
                close_par = _find_balanced_paren(text, close_br + 1)
                if close_par != -1:
                    label = text[i + 1 : close_br]
                    raw_url = text[close_br + 2 : close_par].strip()
                    # Remove título opcional em [texto](url "título")
                    url = raw_url.split(None, 1)[0] if raw_url else ""
                    if url.startswith("<") and url.endswith(">"):
                        url = url[1:-1]

                    if for_html:
                        rendered_label = _render_inline_html(label)
                        if _is_safe_url(url):
                            safe_url = html.escape(url, quote=True)
                            out.append(
                                store.add(
                                    f'<a href="{safe_url}" target="_blank" '
                                    f'rel="noopener noreferrer">{rendered_label}</a>'
                                )
                            )
                        else:
                            out.append(store.add(rendered_label))
                    else:
                        out.append(store.add(_clean_spoken_text(label)))
                    i = close_par + 1
                    continue

        out.append(ch)
        i += 1

    return "".join(out)


def _apply_emphasis_html(escaped_text: str) -> str:
    """Aplica tags semânticas de ênfase em texto já escapado com html.escape."""
    text = _DEL_RE.sub(r"<del>\1</del>", escaped_text)
    text = _STRONG_EM_RE.sub(r"<strong><em>\1</em></strong>", text)
    text = _STRONG_STAR_RE.sub(r"<strong>\1</strong>", text)
    text = _STRONG_UND_RE.sub(r"<strong>\1</strong>", text)
    text = _EM_STAR_RE.sub(r"<em>\1</em>", text)
    text = _EM_UND_RE.sub(r"<em>\1</em>", text)
    return text


def _render_inline_html(text: str) -> str:
    """Converte Markdown inline para HTML estritamente seguro contra XSS."""
    sanitized = text.replace("\x00", "")
    store = _TokenStore()
    tokenized = _extract_inline_structures(sanitized, store, for_html=True)
    escaped = html.escape(tokenized, quote=True)
    formatted = _apply_emphasis_html(escaped)
    return store.restore(formatted)


def _strip_bare_urls(text: str) -> str:
    """Remove URLs soltas preservando pontuação de fechamento da frase."""

    def _replace(match: re.Match[str]) -> str:
        url = match.group(1)
        trailing = match.group(2)
        # Se a pontuação estava colada na URL (ex.: "https://x.com."), preserva-a.
        while url and url[-1] in ".,;:!?":
            trailing = url[-1] + trailing
            url = url[:-1]
        return trailing

    return _BARE_URL_RE.sub(_replace, text)


def _clean_spoken_text(text: str) -> str:
    """Converte Markdown inline em texto natural e limpo para síntese de voz (TTS)."""
    sanitized = text.replace("\x00", "")
    store = _TokenStore()
    tokenized = _extract_inline_structures(sanitized, store, for_html=False)

    # Remove comentários e tags HTML brutas
    cleaned = _HTML_COMMENT_RE.sub(" ", tokenized)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)

    # Remove URLs soltas
    cleaned = _strip_bare_urls(cleaned)

    # Remove marcadores de ênfase preservando snake_case
    for _ in range(2):
        cleaned = _DEL_RE.sub(r"\1", cleaned)
        cleaned = _STRONG_EM_RE.sub(r"\1", cleaned)
        cleaned = _STRONG_STAR_RE.sub(r"\1", cleaned)
        cleaned = _STRONG_UND_RE.sub(r"\1", cleaned)
        cleaned = _EM_STAR_RE.sub(r"\1", cleaned)
        cleaned = _EM_UND_RE.sub(r"\1", cleaned)

    # Remove barras de escape residuais
    cleaned = _ESCAPED_CHAR_RE.sub(r"\1", cleaned)

    # Restaura conteúdos de código/links/imagens
    cleaned = store.restore(cleaned)

    # Remove parênteses vazios eventualmente deixados após remoção de URL/imagem
    cleaned = re.sub(r"\(\s*\)", "", cleaned)
    # Normaliza espaços múltiplos e espaços antes de pontuação
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = re.sub(r"\s+([.,;:!?])", r"\1", cleaned)
    cleaned = re.sub(r"\(\s+", "(", cleaned)
    cleaned = re.sub(r"\s+\)", ")", cleaned)
    return cleaned.strip()


def _is_table_separator(line: str) -> bool:
    """Verifica se a linha é uma linha separadora de tabela GFM (ex.: |---|---|)."""
    stripped = line.strip()
    if "-" not in stripped or "|" not in stripped:
        return False
    return bool(_TABLE_SEP_RE.match(line) or _TABLE_SINGLE_SEP_RE.match(line))


def _looks_like_table_row(line: str) -> bool:
    """Verifica se a linha parece uma linha de tabela Markdown com '|'."""
    stripped = line.strip()
    return "|" in stripped and len(stripped) > 1


def _split_table_row(line: str) -> list[str]:
    """Divide uma linha de tabela GFM em células respeitando pipes escapados ('\\|')."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]

    cells: list[str] = []
    buf: list[str] = []
    i = 0
    while i < len(stripped):
        if stripped[i] == "\\" and i + 1 < len(stripped) and stripped[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if stripped[i] == "|":
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(stripped[i])
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _ensure_period(text: str) -> str:
    """Garante pontuação final suave sem duplicar pontos."""
    cleaned = text.strip()
    if not cleaned:
        return ""
    if cleaned[-1] in ".!?":
        return cleaned
    return f"{cleaned}."


def _build_table_blocks(
    raw_header_lines: list[str],
    header_cells: list[str] | None,
    raw_body_lines: list[str],
    body_rows: list[list[str]],
    table_id: int,
) -> list[dict[str, Any]]:
    """Fragmenta uma tabela Markdown em blocos individuais por linha (`table_row`).

    Cada linha de dados vira um bloco independente para síntese rápida de áudio,
    prefetch e destaque linha a linha, mantendo metadados suficientes para o
    frontend agrupá-las visualmente em uma única `<table>`.
    """
    col_counts = [len(r) for r in body_rows]
    if header_cells is not None:
        col_counts.append(len(header_cells))
    num_cols = max(col_counts) if col_counts else 0

    def _pad_row(cells: list[str]) -> list[str]:
        if len(cells) >= num_cols:
            return list(cells)
        return list(cells) + [""] * (num_cols - len(cells))

    padded_headers: list[str] | None = _pad_row(header_cells) if header_cells is not None else None
    header_html: list[str] | None = (
        [_render_inline_html(c) for c in padded_headers] if padded_headers is not None else None
    )
    clean_headers: list[str] = (
        [_clean_spoken_text(c) for c in padded_headers] if padded_headers is not None else []
    )
    padded_rows = [_pad_row(r) for r in body_rows]

    thead_html = ""
    if header_html is not None:
        th_cells = "".join(f"<th>{c}</th>" for c in header_html)
        thead_html = f"<thead><tr>{th_cells}</tr></thead>"

    result: list[dict[str, Any]] = []

    if padded_rows:
        total_rows = len(padded_rows)
        for row_idx, (raw_line, row) in enumerate(zip(raw_body_lines, padded_rows), start=1):
            if padded_headers is not None:
                pairs: list[str] = []
                for col_idx, cell in enumerate(row):
                    val = _clean_spoken_text(cell)
                    if not val:
                        continue
                    hdr = clean_headers[col_idx] if col_idx < len(clean_headers) else ""
                    if hdr:
                        pairs.append(f"{hdr}: {val}")
                    else:
                        pairs.append(val)
                if pairs:
                    joined = "; ".join(pairs)
                    prefix = f"Linha {row_idx}: " if total_rows > 1 else ""
                    row_spoken = _ensure_period(f"{prefix}{joined}")
                else:
                    row_spoken = ""
            else:
                vals = [_clean_spoken_text(c) for c in row]
                vals = [v for v in vals if v]
                row_spoken = _ensure_period(", ".join(vals)) if vals else ""

            if not row_spoken:
                continue

            cells_html = [_render_inline_html(c) for c in row]
            td_cells = "".join(f"<td>{c}</td>" for c in cells_html)
            fallback_table_html = f"<table>{thead_html}<tbody><tr>{td_cells}</tr></tbody></table>"

            result.append(
                {
                    "type": "table_row",
                    "level": None,
                    "raw_markdown": raw_line,
                    "display_html": fallback_table_html,
                    "spoken_text": row_spoken,
                    "is_code": False,
                    "code_language": None,
                    "table_id": table_id,
                    "table_row_index": row_idx,
                    "table_row_count": total_rows,
                    "table_headers_html": header_html,
                    "table_cells_html": cells_html,
                }
            )
    elif padded_headers is not None:
        non_empty_headers = [h for h in clean_headers if h]
        header_spoken = _ensure_period(", ".join(non_empty_headers)) if non_empty_headers else ""
        if header_spoken:
            result.append(
                {
                    "type": "table_row",
                    "level": None,
                    "raw_markdown": "\n".join(raw_header_lines),
                    "display_html": f"<table>{thead_html}</table>",
                    "spoken_text": header_spoken,
                    "is_code": False,
                    "code_language": None,
                    "table_id": table_id,
                    "table_row_index": 0,
                    "table_row_count": 0,
                    "table_headers_html": header_html,
                    "table_cells_html": [],
                }
            )

    return result


def _starts_block(lines: list[str], idx: int) -> bool:
    """Informa se a linha em `idx` inicia uma estrutura de bloco especial."""
    line = lines[idx]
    if not line.strip():
        return True
    if _FENCE_OPEN_RE.match(line):
        return True
    if _HEADING_RE.match(line):
        return True
    if _HR_RE.match(line):
        return True
    if _BLOCKQUOTE_RE.match(line):
        return True
    if _LIST_ITEM_RE.match(line):
        return True
    if idx + 1 < len(lines) and _looks_like_table_row(line) and _is_table_separator(lines[idx + 1]):
        return True
    stripped = line.strip()
    if stripped.startswith("|") and stripped.endswith("|") and idx + 1 < len(lines):
        next_stripped = lines[idx + 1].strip()
        if next_stripped.startswith("|") and next_stripped.endswith("|"):
            return True
    return False


def parse_markdown(
    content: str,
    title: str | None = None,
    source_type: str = "paste",
    file_path: str | None = None,
) -> dict[str, Any]:
    """Converte um documento Markdown em blocos estruturados para exibição e leitura TTS.

    Args:
        content: Conteúdo textual em Markdown.
        title: Título opcional. Quando omitido, usa o primeiro H1 ou "Documento sem título".
        source_type: Origem do documento ("paste", "upload" ou "watch").
        file_path: Caminho do arquivo de origem, se aplicável.

    Returns:
        Dicionário contendo metadados, lista de blocos e estatísticas de leitura.
    """
    normalized = (content or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    blocks: list[dict[str, Any]] = []

    i = 0
    total_lines = len(lines)
    table_counter = 0

    while i < total_lines:
        line = lines[i]

        # Ignora linhas vazias
        if not line.strip():
            i += 1
            continue

        # 1. Bloco de código cercado (``` ou ~~~)
        fence_match = _FENCE_OPEN_RE.match(line)
        if fence_match:
            fence = fence_match.group(1)
            fence_char = fence[0]
            fence_len = len(fence)
            info_str = fence_match.group(2).strip()
            raw_lang = info_str.split()[0] if info_str else ""
            code_lang = _LANG_SANITIZE_RE.sub("", raw_lang) or None

            close_pattern = re.compile(
                rf"^[ ]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$"
            )
            code_lines: list[str] = []
            i += 1
            while i < total_lines and not close_pattern.match(lines[i]):
                code_lines.append(lines[i])
                i += 1
            if i < total_lines:
                i += 1  # Consome a linha de fechamento

            raw_code = "\n".join(code_lines)
            escaped_code = html.escape(raw_code, quote=True)
            if code_lang:
                display_html = f'<pre><code class="language-{code_lang}">{escaped_code}</code></pre>'
            else:
                display_html = f"<pre><code>{escaped_code}</code></pre>"

            blocks.append(
                {
                    "type": "code",
                    "level": None,
                    "raw_markdown": raw_code,
                    "display_html": display_html,
                    "spoken_text": "Bloco de código.",
                    "is_code": True,
                    "code_language": code_lang,
                }
            )
            continue

        # 2. Tabela GFM com cabeçalho + separador (fragmentada em blocos por linha)
        if (
            i + 1 < total_lines
            and _looks_like_table_row(line)
            and _is_table_separator(lines[i + 1])
        ):
            raw_header_lines = [line, lines[i + 1]]
            header_cells = _split_table_row(line)
            i += 2
            raw_body_lines: list[str] = []
            body_rows: list[list[str]] = []
            while i < total_lines and lines[i].strip() and _looks_like_table_row(lines[i]):
                raw_body_lines.append(lines[i])
                body_rows.append(_split_table_row(lines[i]))
                i += 1
            table_counter += 1
            table_blocks = _build_table_blocks(
                raw_header_lines,
                header_cells,
                raw_body_lines,
                body_rows,
                table_counter,
            )
            blocks.extend(table_blocks)
            continue

        # 3. Tabela sem cabeçalho explícito (linhas consecutivas cercadas por '|')
        stripped_line = line.strip()
        if (
            stripped_line.startswith("|")
            and stripped_line.endswith("|")
            and i + 1 < total_lines
            and lines[i + 1].strip().startswith("|")
            and lines[i + 1].strip().endswith("|")
            and not _is_table_separator(line)
        ):
            raw_body_lines = []
            body_rows = []
            while i < total_lines:
                cur_stripped = lines[i].strip()
                if cur_stripped.startswith("|") and cur_stripped.endswith("|"):
                    if not _is_table_separator(lines[i]):
                        raw_body_lines.append(lines[i])
                        body_rows.append(_split_table_row(lines[i]))
                    i += 1
                else:
                    break
            if body_rows:
                table_counter += 1
                table_blocks = _build_table_blocks(
                    [],
                    None,
                    raw_body_lines,
                    body_rows,
                    table_counter,
                )
                blocks.extend(table_blocks)
                continue

        # 4. Linha horizontal (ignorada)
        if _HR_RE.match(line):
            i += 1
            continue

        # 5. Cabeçalho (# até ######)
        heading_match = _HEADING_RE.match(line)
        if heading_match:
            level = len(heading_match.group(1))
            text = (heading_match.group(2) or "").strip()
            # Remove '#' de fechamento opcional em títulos ATX (ex.: "# Título #")
            text = re.sub(r"[ \t]+#+[ \t]*$", "", text).strip()
            spoken = _clean_spoken_text(text)
            if spoken:
                blocks.append(
                    {
                        "type": "heading",
                        "level": level,
                        "raw_markdown": line,
                        "display_html": _render_inline_html(text),
                        "spoken_text": spoken,
                        "is_code": False,
                        "code_language": None,
                    }
                )
            i += 1
            continue

        # 6. Citação (> ...), agrupando linhas consecutivas
        if _BLOCKQUOTE_RE.match(line):
            raw_quote_lines: list[str] = []
            inner_quote_lines: list[str] = []
            while i < total_lines:
                qm = _BLOCKQUOTE_RE.match(lines[i])
                if not qm:
                    break
                raw_quote_lines.append(lines[i])
                content_part = qm.group(1).strip()
                if content_part:
                    inner_quote_lines.append(content_part)
                i += 1

            joined_raw = " ".join(inner_quote_lines).strip()
            spoken = _clean_spoken_text(joined_raw)
            if spoken:
                display_html = "<br>".join(_render_inline_html(part) for part in inner_quote_lines)
                blocks.append(
                    {
                        "type": "blockquote",
                        "level": None,
                        "raw_markdown": "\n".join(raw_quote_lines),
                        "display_html": display_html,
                        "spoken_text": spoken,
                        "is_code": False,
                        "code_language": None,
                    }
                )
            continue

        # 7. Item de lista (-, *, +, 1., [x], [ ])
        list_match = _LIST_ITEM_RE.match(line)
        if list_match:
            item_text = list_match.group(1).strip()
            cb_match = _CHECKBOX_RE.match(item_text)
            if cb_match:
                is_checked = cb_match.group(1).lower() == "x"
                rest = cb_match.group(2).strip()
                rest_spoken = _clean_spoken_text(rest)
                rest_html = _render_inline_html(rest)
                if is_checked:
                    checkbox_html = (
                        '<span class="md-checkbox md-checkbox-checked" '
                        'aria-label="Concluído">☑</span> '
                    )
                    spoken = f"Concluído: {rest_spoken}" if rest_spoken else "Concluído."
                else:
                    checkbox_html = (
                        '<span class="md-checkbox md-checkbox-unchecked" '
                        'aria-label="Pendente">☐</span> '
                    )
                    spoken = f"Pendente: {rest_spoken}" if rest_spoken else "Pendente."
                display_html = f"{checkbox_html}{rest_html}"
            else:
                spoken = _clean_spoken_text(item_text)
                display_html = _render_inline_html(item_text)

            if spoken:
                blocks.append(
                    {
                        "type": "list_item",
                        "level": None,
                        "raw_markdown": line,
                        "display_html": display_html,
                        "spoken_text": spoken,
                        "is_code": False,
                        "code_language": None,
                    }
                )
            i += 1
            continue

        # 8. Parágrafo (agrupa linhas consecutivas de texto comum)
        para_lines: list[str] = [line.strip()]
        raw_para_lines: list[str] = [line]
        i += 1
        while i < total_lines and not _starts_block(lines, i):
            para_lines.append(lines[i].strip())
            raw_para_lines.append(lines[i])
            i += 1

        joined_para = " ".join(para_lines).strip()
        spoken = _clean_spoken_text(joined_para)
        if spoken:
            blocks.append(
                {
                    "type": "paragraph",
                    "level": None,
                    "raw_markdown": "\n".join(raw_para_lines),
                    "display_html": _render_inline_html(joined_para),
                    "spoken_text": spoken,
                    "is_code": False,
                    "code_language": None,
                }
            )

    # Atribui IDs sequenciais
    for block_id, block in enumerate(blocks):
        block["id"] = block_id

    # Determina título final
    resolved_title = (title or "").strip()
    if not resolved_title:
        for block in blocks:
            if block["type"] == "heading" and block["level"] == 1:
                resolved_title = block["spoken_text"]
                break
    if not resolved_title:
        resolved_title = "Documento sem título"

    total_words = sum(len(block["spoken_text"].split()) for block in blocks if not block["is_code"])
    estimated_minutes = round(total_words / float(WORDS_PER_MINUTE), 1) if total_words > 0 else 0.0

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
