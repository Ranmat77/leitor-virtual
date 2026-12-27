"""Testes da API FastAPI e do monitoramento ao vivo de arquivos Markdown."""

import io
import time
from pathlib import Path

import fitz
import pytest
from docx import Document
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend import main as main_module
from backend.config import MAX_PARSE_CHARS, MAX_TTS_CHARS
from backend.file_watcher import MarkdownFileWatcher, read_markdown_file


def _init_session(client: TestClient) -> None:
    """Abre '/' para receber o cookie HttpOnly de sessão local."""
    resp = client.get("/")
    assert resp.status_code == 200
    assert main_module.SESSION_COOKIE_NAME in client.cookies


def test_health_and_voices_endpoints():
    with TestClient(main_module.app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        data = health.json()
        assert data["status"] == "ok"
        assert isinstance(data["model_ready"], bool)
        assert isinstance(data["ffmpeg_available"], bool)

        voices = client.get("/api/voices")
        assert voices.status_code == 200
        vdata = voices.json()
        assert vdata["default_voice"] == "pf_dora"
        ids = {v["id"] for v in vdata["voices"]}
        assert {"pf_dora", "pm_alex", "pm_santa"}.issubset(ids)


def test_root_and_guide_serve_html():
    with TestClient(main_module.app) as client:
        resp = client.get("/")
        assert resp.status_code == 200
        assert "Leitor Virtual" in resp.text

        guide = client.get("/guia")
        assert guide.status_code == 200
        assert "Guia Visual para Iniciantes" in guide.text


def test_guide_document_endpoint():
    with TestClient(main_module.app) as client:
        _init_session(client)
        resp = client.get("/api/guide-document")
        assert resp.status_code == 200
        doc = resp.json()
        assert doc["source_type"] == "guide"
        assert len(doc["blocks"]) >= 5
        assert "Leitor Virtual" in doc["blocks"][0]["spoken_text"]

        closing = client.post("/api/client-closing")
        assert closing.status_code == 200
        assert closing.json() == {"ok": True}


def test_auto_shutdown_manager_grace_and_cancel():
    triggered = []

    # 1. Desligamento após período de graça
    mgr = main_module.AutoShutdownManager(
        enabled=True,
        grace_seconds=0.15,
        on_shutdown=lambda: triggered.append(True),
    )
    mgr.client_connected()
    mgr.client_disconnected()
    time.sleep(0.05)
    assert triggered == []
    time.sleep(0.25)
    assert triggered == [True]

    # 2. Reconexão (F5) dentro do prazo cancela o desligamento
    triggered_cancel = []
    mgr_cancel = main_module.AutoShutdownManager(
        enabled=True,
        grace_seconds=0.2,
        on_shutdown=lambda: triggered_cancel.append(True),
    )
    mgr_cancel.client_connected()
    mgr_cancel.client_disconnected()
    time.sleep(0.05)
    mgr_cancel.client_connected()
    time.sleep(0.25)
    assert triggered_cancel == []
    mgr_cancel.stop()

    # 3. Quando desabilitado nunca dispara
    triggered_off = []
    mgr_off = main_module.AutoShutdownManager(
        enabled=False,
        grace_seconds=0.1,
        on_shutdown=lambda: triggered_off.append(True),
    )
    mgr_off.client_connected()
    mgr_off.client_disconnected()
    time.sleep(0.2)
    assert triggered_off == []


def test_parse_and_upload_endpoints():
    with TestClient(main_module.app) as client:
        _init_session(client)
        parsed = client.post(
            "/api/parse",
            json={"markdown": "# Olá\n\nTexto de teste.", "title": None},
        )
        assert parsed.status_code == 200
        doc = parsed.json()
        assert doc["title"] == "Olá"
        assert doc["source_type"] == "paste"
        assert len(doc["blocks"]) == 2

        ok_upload = client.post(
            "/api/upload",
            files={"file": ("nota.md", "# Nota\n\nConteúdo.".encode("utf-8"), "text/markdown")},
        )
        assert ok_upload.status_code == 200
        up_doc = ok_upload.json()
        assert up_doc["source_type"] == "upload"
        assert up_doc["title"] == "nota.md"

        bad_upload = client.post(
            "/api/upload",
            files={"file": ("imagem.png", b"1234", "image/png")},
        )
        assert bad_upload.status_code == 400


def test_tts_and_export_with_mocked_engine(monkeypatch):
    fake_wav = b"RIFF" + b"\x00" * 40
    monkeypatch.setattr(main_module.tts_engine, "is_ready", lambda: True)
    monkeypatch.setattr(main_module.tts_engine, "ffmpeg_available", lambda: True)
    monkeypatch.setattr(
        main_module.tts_engine,
        "synthesize_wav_bytes",
        lambda text, voice, speed: fake_wav,
    )
    monkeypatch.setattr(
        main_module.tts_engine,
        "export_document_audio",
        lambda blocks, voice, speed, fmt: fake_wav if fmt == "wav" else b"ID3fake",
    )

    with TestClient(main_module.app) as client:
        _init_session(client)
        r_empty = client.post("/api/tts", json={"text": "   "})
        assert r_empty.status_code == 400

        r_tts = client.post(
            "/api/tts",
            json={"text": "Olá mundo", "voice": "pf_dora", "speed": 1.25},
        )
        assert r_tts.status_code == 200
        assert r_tts.headers["content-type"].startswith("audio/wav")
        assert r_tts.content == fake_wav

        r_wav = client.post(
            "/api/export",
            json={"blocks": ["Um", "Dois"], "format": "wav", "filename": "meu:arquivo?.md"},
        )
        assert r_wav.status_code == 200
        assert r_wav.headers["content-type"].startswith("audio/wav")
        assert ".wav" in r_wav.headers["content-disposition"]

        r_mp3 = client.post(
            "/api/export",
            json={"blocks": ["Um"], "format": "mp3", "filename": "leitura"},
        )
        assert r_mp3.status_code == 200
        assert r_mp3.headers["content-type"].startswith("audio/mpeg")
        assert ".mp3" in r_mp3.headers["content-disposition"]

        r_bad_fmt = client.post(
            "/api/export",
            json={"blocks": ["Um"], "format": "ogg"},
        )
        assert r_bad_fmt.status_code == 400


def test_read_markdown_file_cp1252_and_utf8_bom(tmp_path: Path):
    utf8_file = tmp_path / "bom.md"
    utf8_file.write_bytes("\ufeffOlá ação!".encode("utf-8"))
    assert read_markdown_file(utf8_file) == "Olá ação!"

    cp_file = tmp_path / "ansi.md"
    cp_file.write_bytes("Atenção Bloco de Notas".encode("cp1252"))
    assert read_markdown_file(cp_file) == "Atenção Bloco de Notas"


def test_watch_start_websocket_update_and_stop(tmp_path: Path):
    md_file = tmp_path / "teste_live.md"
    md_file.write_text("# Inicial\n\nPrimeiro texto.", encoding="utf-8")

    with TestClient(main_module.app) as client:
        _init_session(client)
        start = client.post("/api/watch/start", json={"file_path": f'"{md_file}"'})
        assert start.status_code == 200
        assert start.json()["document"]["source_type"] == "watch"

        with client.websocket_connect("/ws/watch") as ws:
            time.sleep(0.15)
            md_file.write_text("# Atualizado\n\nNovo texto salvo no bloco.", encoding="utf-8")
            event = ws.receive_json()
            assert event["event"] == "file_updated"
            assert event["document"]["title"] == md_file.name
            assert "Novo texto salvo no bloco." in event["document"]["blocks"][1]["spoken_text"]

        stop = client.post("/api/watch/stop")
        assert stop.status_code == 200
        assert stop.json()["watching"] is False


def test_upload_txt_docx_and_pdf():
    docx_obj = Document()
    docx_obj.add_heading("Título Word", level=1)
    docx_obj.add_paragraph("Conteúdo vindo do Word.")
    docx_buf = io.BytesIO()
    docx_obj.save(docx_buf)

    pdf_obj = fitz.open()
    page = pdf_obj.new_page()
    page.insert_text((72, 90), "Texto extraído do PDF.", fontsize=12)
    pdf_bytes = pdf_obj.tobytes()
    pdf_obj.close()

    empty_pdf = fitz.open()
    empty_pdf.new_page()
    empty_pdf_bytes = empty_pdf.tobytes()
    empty_pdf.close()

    with TestClient(main_module.app) as client:
        _init_session(client)
        r_txt = client.post(
            "/api/upload",
            files={"file": ("lista.txt", "Linha um.\n\nLinha dois.".encode("utf-8"), "text/plain")},
        )
        assert r_txt.status_code == 200
        assert len(r_txt.json()["blocks"]) == 2

        r_docx = client.post(
            "/api/upload",
            files={
                "file": (
                    "doc.docx",
                    docx_buf.getvalue(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert r_docx.status_code == 200
        assert r_docx.json()["blocks"][0]["type"] == "heading"

        r_pdf = client.post(
            "/api/upload",
            files={"file": ("livro.pdf", pdf_bytes, "application/pdf")},
        )
        assert r_pdf.status_code == 200
        assert "Texto extraído do PDF" in r_pdf.json()["blocks"][0]["spoken_text"]

        r_empty_pdf = client.post(
            "/api/upload",
            files={"file": ("scan.pdf", empty_pdf_bytes, "application/pdf")},
        )
        assert r_empty_pdf.status_code == 400
        assert "texto selecionável" in r_empty_pdf.json()["detail"]


def test_watcher_invalid_extension(tmp_path: Path):
    img_file = tmp_path / "imagem.png"
    img_file.write_bytes(b"123")
    watcher = MarkdownFileWatcher()
    try:
        try:
            watcher.start(img_file)
            assert False, "Deveria rejeitar extensão não suportada"
        except ValueError:
            pass
    finally:
        watcher.stop()


def test_security_headers_and_trusted_host():
    with TestClient(main_module.app) as client:
        resp = client.get("/")
        assert resp.status_code == 200
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["x-frame-options"] == "DENY"
        assert resp.headers["referrer-policy"] == "no-referrer"
        assert "frame-ancestors 'none'" in resp.headers["content-security-policy"]
        assert "script-src 'self'" in resp.headers["content-security-policy"]

        guide = client.get("/guia")
        assert guide.status_code == 200
        assert "default-src 'none'" in guide.headers["content-security-policy"]

        bad_host = client.get("/api/health", headers={"host": "evil.example.com"})
        assert bad_host.status_code == 400


def test_security_session_token_required_and_health_privacy(tmp_path: Path):
    md_file = tmp_path / "segredo.md"
    md_file.write_text("# Privado", encoding="utf-8")

    # Cliente SEM cookie de sessão deve receber 403 nos endpoints sensíveis
    with TestClient(main_module.app) as anon:
        assert anon.post("/api/parse", json={"markdown": "oi"}).status_code == 403
        assert anon.post("/api/tts", json={"text": "oi"}).status_code == 403
        assert anon.post("/api/export", json={"blocks": ["oi"], "format": "wav"}).status_code == 403
        assert anon.post("/api/watch/start", json={"file_path": str(md_file)}).status_code == 403
        assert anon.post("/api/client-closing").status_code == 403
        assert (
            anon.post(
                "/api/upload",
                files={"file": ("a.md", b"# oi", "text/markdown")},
            ).status_code
            == 403
        )

    # Inicia watch autenticado e verifica que /api/health oculta caminho para anônimo
    with TestClient(main_module.app) as authed, TestClient(main_module.app) as anon:
        _init_session(authed)
        assert authed.post("/api/watch/start", json={"file_path": str(md_file)}).status_code == 200

        h_authed = authed.get("/api/health").json()
        h_anon = anon.get("/api/health").json()
        assert h_authed["active_watch_path"] is not None
        assert h_anon["active_watch_path"] is None

        # Origem externa mesmo com cookie deve ser bloqueada
        bad_origin = authed.post(
            "/api/parse",
            json={"markdown": "teste"},
            headers={"origin": "https://evil.example.com"},
        )
        assert bad_origin.status_code == 403

        authed.post("/api/watch/stop")


def test_security_websocket_rejects_unauthorized_and_bad_origin():
    # Sem cookie de sessão -> rejeitado (code 1008)
    with TestClient(main_module.app) as anon:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with anon.websocket_connect("/ws/watch"):
                pass
        assert exc_info.value.code == 1008

    # Com cookie válido, mas Origin externa -> rejeitado (code 1008)
    with TestClient(main_module.app) as authed:
        _init_session(authed)
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with authed.websocket_connect(
                "/ws/watch",
                headers={"origin": "https://evil.example.com"},
            ):
                pass
        assert exc_info.value.code == 1008


def test_security_payload_size_limits():
    with TestClient(main_module.app) as client:
        _init_session(client)
        r_tts = client.post("/api/tts", json={"text": "a" * (MAX_TTS_CHARS + 1)})
        assert r_tts.status_code == 413

        r_parse = client.post("/api/parse", json={"markdown": "x" * (MAX_PARSE_CHARS + 1)})
        assert r_parse.status_code == 413

        r_export = client.post(
            "/api/export",
            json={"blocks": ["x"] * 5001, "format": "wav"},
        )
        assert r_export.status_code == 413
