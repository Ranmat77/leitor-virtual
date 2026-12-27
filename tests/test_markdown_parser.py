"""Testes unitários do parser e limpeza de Markdown."""

from backend.markdown_parser import parse_markdown


def test_headings_and_title_extraction():
    md = "# Título Principal\n\nPrimeiro parágrafo.\n\n## Subtítulo\n\nTexto final."
    doc = parse_markdown(md)

    assert doc["title"] == "Título Principal"
    assert doc["source_type"] == "paste"
    assert doc["file_path"] is None
    assert len(doc["blocks"]) == 4

    assert doc["blocks"][0]["type"] == "heading"
    assert doc["blocks"][0]["level"] == 1
    assert doc["blocks"][0]["spoken_text"] == "Título Principal"

    assert doc["blocks"][2]["type"] == "heading"
    assert doc["blocks"][2]["level"] == 2
    assert doc["blocks"][2]["spoken_text"] == "Subtítulo"
    assert doc["stats"]["total_blocks"] == 4
    assert doc["stats"]["total_words"] > 0
    assert doc["stats"]["estimated_minutes"] >= 0.0


def test_explicit_title_and_default_title():
    doc_explicit = parse_markdown("Sem heading aqui.", title="Meu Arquivo")
    assert doc_explicit["title"] == "Meu Arquivo"

    doc_default = parse_markdown("Apenas texto comum.")
    assert doc_default["title"] == "Documento sem título"


def test_code_block_skipped_with_short_notice():
    md = "Antes do código.\n\n```python\ndef soma(a, b):\n    return a + b\n```\n\nDepois do código."
    doc = parse_markdown(md)

    assert len(doc["blocks"]) == 3
    code_block = doc["blocks"][1]
    assert code_block["type"] == "code"
    assert code_block["is_code"] is True
    assert code_block["code_language"] == "python"
    assert code_block["spoken_text"] == "Bloco de código."
    assert "def soma" in code_block["raw_markdown"]
    assert "<pre>" in code_block["display_html"]


def test_links_images_and_bare_urls_cleaned():
    md = (
        "Veja [a documentação](https://exemplo.com/docs) e "
        "também https://site-muito-longo.com/caminho?a=1.\n\n"
        "![Gráfico de vendas](https://exemplo.com/grafico.png)"
    )
    doc = parse_markdown(md)

    p_spoken = doc["blocks"][0]["spoken_text"]
    assert "a documentação" in p_spoken
    assert "https://" not in p_spoken
    assert "exemplo.com" not in p_spoken

    img_spoken = doc["blocks"][1]["spoken_text"]
    assert "Imagem: Gráfico de vendas" in img_spoken


def test_inline_formatting_and_snake_case():
    md = "Use **negrito**, *itálico*, `codigo_inline` e o arquivo meu_arquivo_final.md."
    doc = parse_markdown(md)

    block = doc["blocks"][0]
    assert "**" not in block["spoken_text"]
    assert "`" not in block["spoken_text"]
    assert "meu_arquivo_final.md" in block["spoken_text"]
    assert "<strong>negrito</strong>" in block["display_html"]
    assert "<em>itálico</em>" in block["display_html"]
    assert "<code>codigo_inline</code>" in block["display_html"]


def test_xss_escaping_in_display_html():
    md = "Texto seguro <script>alert('xss')</script> fim."
    doc = parse_markdown(md)

    block = doc["blocks"][0]
    assert "<script>" not in block["display_html"]
    assert "&lt;script&gt;" in block["display_html"]
    assert "<script>" not in block["spoken_text"]


def test_lists_blockquote_hr_and_table():
    md = (
        "- Item um\n"
        "- [x] Tarefa feita\n"
        "- [ ] Tarefa pendente\n\n"
        "---\n\n"
        "> Uma citação importante\n"
        "> em duas linhas.\n\n"
        "| Nome | Papel |\n"
        "| --- | --- |\n"
        "| Ana | Revisora |\n"
        "| João | Autor |\n"
    )
    doc = parse_markdown(md)
    types = [b["type"] for b in doc["blocks"]]

    assert types.count("list_item") == 3
    assert "blockquote" in types
    assert types.count("table_row") == 2

    quote = next(b for b in doc["blocks"] if b["type"] == "blockquote")
    assert "Uma citação importante" in quote["spoken_text"]
    assert "em duas linhas." in quote["spoken_text"]

    table_rows = [b for b in doc["blocks"] if b["type"] == "table_row"]
    assert table_rows[0]["table_id"] == table_rows[1]["table_id"]
    assert table_rows[0]["table_row_index"] == 1
    assert table_rows[1]["table_row_index"] == 2
    assert table_rows[0]["table_row_count"] == 2
    assert table_rows[0]["table_headers_html"] == ["Nome", "Papel"]
    assert table_rows[0]["table_cells_html"] == ["Ana", "Revisora"]
    assert table_rows[1]["table_cells_html"] == ["João", "Autor"]
    assert "Ana" in table_rows[0]["spoken_text"]
    assert "Revisora" in table_rows[0]["spoken_text"]
    assert "João" not in table_rows[0]["spoken_text"]
    assert "João" in table_rows[1]["spoken_text"]
    assert "Autor" in table_rows[1]["spoken_text"]
    assert "Nome" in table_rows[0]["spoken_text"]
    assert "<table" in table_rows[0]["display_html"]


def test_large_table_multiple_tables_and_header_only():
    md = (
        "| Col | Val |\n"
        "| --- | --- |\n"
        "| A | 1 |\n"
        "| B | 2 |\n"
        "| C | 3 |\n"
        "| D | 4 |\n"
        "| E | 5 |\n\n"
        "Texto intermediário.\n\n"
        "| X | Y |\n"
        "| --- | --- |\n"
        "| 10 | 20 |\n\n"
        "| SoCabecalho | Col2 |\n"
        "| --- | --- |\n"
    )
    doc = parse_markdown(md)
    table_rows = [b for b in doc["blocks"] if b["type"] == "table_row"]
    assert len(table_rows) == 7

    t1 = [b for b in table_rows if b["table_id"] == 1]
    t2 = [b for b in table_rows if b["table_id"] == 2]
    t3 = [b for b in table_rows if b["table_id"] == 3]

    assert len(t1) == 5
    assert [b["table_row_index"] for b in t1] == [1, 2, 3, 4, 5]
    assert len(t2) == 1
    assert t2[0]["spoken_text"] == "X: 10; Y: 20."
    assert len(t3) == 1
    assert t3[0]["table_cells_html"] == []
    assert "SoCabecalho" in t3[0]["spoken_text"]
