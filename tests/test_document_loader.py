"""Testes unitários do carregador unificado de documentos (MD, TXT, DOCX e PDF)."""

from __future__ import annotations

import io
from pathlib import Path

import fitz
import pytest
from docx import Document

from backend.document_loader import (
    is_supported_file,
    load_document_from_bytes,
    load_document_from_path,
    parse_docx_bytes,
    parse_pdf_bytes,
    parse_plain_text,
)


def _make_sample_docx_bytes() -> bytes:
    doc = Document()
    doc.add_heading("Relatório Mensal", level=1)
    p = doc.add_paragraph()
    p.add_run("Resumo com ").bold = False
    p.add_run("destaque importante").bold = True
    p.add_run(" e ")
    p.add_run("ênfase").italic = True
    p.add_run(" veja https://exemplo.com/link.")
    doc.add_paragraph("Primeiro item da lista", style="List Bullet")

    table = doc.add_table(rows=3, cols=2)
    table.cell(0, 0).text = "Item"
    table.cell(0, 1).text = "Valor"
    table.cell(1, 0).text = "Caderno"
    table.cell(1, 1).text = "25 reais"
    table.cell(2, 0).text = "Caneta"
    table.cell(2, 1).text = "5 reais"

    doc.add_paragraph("Conclusão final do relatório.")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_sample_pdf_bytes() -> bytes:
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Capítulo de Teste", fontsize=20)
    page.insert_text(
        (72, 120),
        "Este é um parágrafo com pala-\nvra quebrada no meio da linha.",
        fontsize=11,
    )
    page.insert_text(
        (72, 175),
        "Segundo parágrafo com conteúdo digital normal.",
        fontsize=11,
    )
    page.insert_text((300, 780), "12", fontsize=10)
    data = pdf.tobytes()
    pdf.close()
    return data


def test_supported_extensions():
    for name in ("a.md", "b.MARKDOWN", "c.txt", "d.docx", "e.pdf"):
        assert is_supported_file(name) is True
    for name in ("f.doc", "g.png", "h.exe", "i.csv"):
        assert is_supported_file(name) is False


def test_plain_text_paragraphs_url_cleanup_and_xss():
    text = (
        "Primeiro parágrafo com https://exemplo.com/teste.\n\n"
        "Segundo <script>alert(1)</script> parágrafo."
    )
    doc = parse_plain_text(text, title="nota.txt")

    assert doc["title"] == "nota.txt"
    assert len(doc["blocks"]) == 2
    assert "https://" not in doc["blocks"][0]["spoken_text"]
    assert "<script>" not in doc["blocks"][1]["display_html"]
    assert "&lt;script&gt;" in doc["blocks"][1]["display_html"]


def test_docx_preserves_order_headings_lists_and_splits_table_rows():
    raw = _make_sample_docx_bytes()
    doc = parse_docx_bytes(raw, title="relatorio.docx")

    types = [b["type"] for b in doc["blocks"]]
    assert types == [
        "heading",
        "paragraph",
        "list_item",
        "table_row",
        "table_row",
        "paragraph",
    ]
    assert doc["blocks"][0]["level"] == 1
    assert doc["blocks"][0]["spoken_text"] == "Relatório Mensal"
    assert "<strong>destaque importante</strong>" in doc["blocks"][1]["display_html"]
    assert "<em>ênfase</em>" in doc["blocks"][1]["display_html"]
    assert "https://" not in doc["blocks"][1]["spoken_text"]

    row1, row2 = doc["blocks"][3], doc["blocks"][4]
    assert row1["table_id"] == row2["table_id"] == 1
    assert row1["table_headers_html"] == ["Item", "Valor"]
    assert "Caderno" in row1["spoken_text"]
    assert "25 reais" in row1["spoken_text"]
    assert "Caneta" not in row1["spoken_text"]
    assert "Caneta" in row2["spoken_text"]


def test_pdf_extraction_heading_hyphenation_and_page_number_filter():
    raw = _make_sample_pdf_bytes()
    doc = parse_pdf_bytes(raw, title="apostila.pdf")

    assert len(doc["blocks"]) >= 3
    heading = next(b for b in doc["blocks"] if b["type"] == "heading")
    assert "Capítulo de Teste" in heading["spoken_text"]

    joined_spoken = " ".join(b["spoken_text"] for b in doc["blocks"])
    assert "palavra quebrada" in joined_spoken
    assert "Segundo parágrafo" in joined_spoken
    assert all(b["spoken_text"] != "12" for b in doc["blocks"])


def test_pdf_without_selectable_text_raises_friendly_error():
    pdf = fitz.open()
    pdf.new_page()
    empty_bytes = pdf.tobytes()
    pdf.close()

    with pytest.raises(ValueError, match="texto selecionável"):
        parse_pdf_bytes(empty_bytes, title="scan.pdf")


def test_load_document_dispatch_and_invalid_extension(tmp_path: Path):
    txt_path = tmp_path / "nota.txt"
    txt_path.write_bytes("Atenção usuário!".encode("cp1252"))
    loaded = load_document_from_path(txt_path, source_type="watch")
    assert loaded["source_type"] == "watch"
    assert loaded["blocks"][0]["spoken_text"] == "Atenção usuário!"

    with pytest.raises(ValueError, match="Formato não suportado"):
        load_document_from_bytes(b"abc", "foto.png")
