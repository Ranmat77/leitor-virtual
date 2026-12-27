# Documentação Técnica e Funcional — Leitor Virtual

Versão: **1.1.0**  
Pasta do projeto: `d:\Leitor Virtual`

---

## 1. Visão Geral

O **Leitor Virtual** é uma aplicação web local **100% offline** para leitura em voz alta (*Text-to-Speech*) de documentos **Markdown (`.md`, `.markdown`), texto simples (`.txt`), Microsoft Word (`.docx`) e PDF (`.pdf`)**.

O sistema utiliza o modelo neural **Kokoro-ONNX** executado localmente via **ONNX Runtime** (com `espeakng-loader` embutido, dispensando instalação manual de `espeak-ng` no Windows) e **FFmpeg** para exportação opcional em MP3.

---

## 2. Arquitetura e Estrutura de Pastas

```text
Leitor Virtual/
├── backend/
│   ├── config.py             # Caminhos, vozes, limites e extensões suportadas
│   ├── markdown_parser.py    # Parser Markdown seguro + tabelas fragmentadas (table_row)
│   ├── document_loader.py    # Carregador unificado (.md, .txt, .docx, .pdf)
│   ├── tts_engine.py         # Motor Kokoro-ONNX thread-safe, cache LRU, WAV/MP3
│   ├── file_watcher.py       # Monitoramento ao vivo com watchdog e debounce
│   └── main.py               # API FastAPI REST + WebSocket /ws/watch
├── frontend/
│   ├── index.html            # Interface principal (100% offline, sem CDNs)
│   ├── styles.css            # Tema escuro suave para conforto ocular
│   └── app.js                # Player, prefetch, seleção, busca, retomada e WS
├── docs/
│   ├── apresentacao-guia-rapido.html  # Apresentação visual para iniciantes (/guia)
│   ├── GUIA_DO_USUARIO.md             # Guia passo a passo em linguagem simples
│   └── DOCUMENTACAO.md                # Esta documentação técnica e funcional
├── scripts/
│   └── download_models.py    # Download automático de kokoro-v1.0.onnx e voices-v1.0.bin
├── samples/
│   └── exemplo.md            # Documento de demonstração em PT-BR
├── tests/
│   ├── test_markdown_parser.py
│   ├── test_document_loader.py
│   └── test_api.py
├── models/                   # Modelos offline (ignorados no Git)
├── iniciar.bat               # Inicializador rápido para Windows
└── requirements.txt
```

---

## 3. Formatos Suportados e Estratégia de Extração

Todos os formatos são convertidos por `backend/document_loader.py` para o **mesmo contrato de blocos**, garantindo que player, prefetch, seleção de trecho, busca e exportação funcionem de forma idêntica:

| Extensão | Biblioteca | Comportamento |
| --- | --- | --- |
| `.md` / `.markdown` | Parser próprio (`markdown_parser.py`) | Limpa sintaxe, descarta URLs, anuncia imagens por `alt`, recolhe/pula blocos de código (`"Bloco de código."`), fragmenta tabelas linha a linha (`table_row`) e escapa HTML contra XSS. |
| `.txt` | Biblioteca padrão | Decodifica `utf-8-sig` (fallback `cp1252`), separa parágrafos por linhas em branco, remove URLs soltas da fala e fragmenta blocos > 550 chars. |
| `.docx` | `python-docx` | Percorre parágrafos e tabelas na ordem real do XML (`doc.element.body`). Preserva títulos (`Heading 1..6`, `Título 1..6`, `Title`), listas (`numPr` / estilos `List`/`Lista`), negrito/itálico seguros e fragmenta tabelas Word linha a linha (`table_row`). |
| `.pdf` | `PyMuPDF` (`fitz`) | Extrai texto digital por página (`sort=True`), detecta títulos por tamanho de fonte relativo (≥ 1.22× mediana), ignora números de página soltos, corrige hifenização de fim de linha e fragmenta parágrafos > 550 chars. PDFs protegidos por senha ou escaneados (sem texto selecionável) retornam erro HTTP 400 claro em PT-BR. |

> **Observação sobre `.doc` legado (pré-2007):** não é lido nativamente por ser formato binário proprietário. Recomenda-se converter para `.docx` no Word ou LibreOffice.

---

## 4. Contrato do Documento (Schema de Blocos)

```json
{
  "title": "Nome do documento",
  "source_type": "paste | upload | watch",
  "file_path": "D:\\Caminho\\arquivo.md | null",
  "blocks": [
    {
      "id": 0,
      "type": "heading | paragraph | list_item | blockquote | code | table_row",
      "level": 1,
      "raw_markdown": "texto bruto",
      "display_html": "HTML escapado seguro",
      "spoken_text": "texto limpo para síntese",
      "is_code": false,
      "code_language": null,
      "table_id": 1,
      "table_row_index": 1,
      "table_row_count": 4,
      "table_headers_html": ["Coluna A", "Coluna B"],
      "table_cells_html": ["Valor 1", "Valor 2"]
    }
  ],
  "stats": {
    "total_blocks": 10,
    "total_words": 180,
    "estimated_minutes": 1.2
  }
}
```

Os campos `table_*` estão presentes apenas quando `type === "table_row"`.

---

## 5. API REST e WebSocket

| Método | Rota | Descrição |
| --- | --- | --- |
| `GET` | `/` | Interface principal do Leitor Virtual (`frontend/index.html`). |
| `GET` | `/guia` | Apresentação visual interativa para iniciantes (`docs/apresentacao-guia-rapido.html`). |
| `GET` | `/api/guide-document` | Retorna `docs/GUIA_DO_USUARIO.md` em blocos prontos para ouvir na tela inicial (`source_type="guide"`). |
| `POST` | `/api/client-closing` | Recebe aviso de fechamento de aba (`navigator.sendBeacon`) para auto-encerramento do servidor. |
| `GET` | `/static/*` | Arquivos estáticos (`styles.css`, `app.js`). |
| `GET` | `/api/health` | Retorna `{status, model_ready, ffmpeg_available, active_watch_path}`. |
| `GET` | `/api/voices` | Retorna `{default_voice, voices}`. |
| `POST` | `/api/parse` | Recebe `{markdown, title?}` e retorna o documento em blocos (`source_type="paste"`). |
| `POST` | `/api/upload` | Recebe arquivo via `multipart/form-data` (`.md`, `.markdown`, `.txt`, `.docx`, `.pdf`). |
| `POST` | `/api/watch/pick` | Abre seletor nativo Windows (`tkinter`) e inicia monitoramento ao vivo. |
| `POST` | `/api/watch/start` | Recebe `{file_path}`, valida extensão/existência e inicia monitoramento ao vivo. |
| `POST` | `/api/watch/stop` | Interrompe o monitoramento ativo. |
| `WS` | `/ws/watch` | Envia `{event: "file_updated", file_path, timestamp, document}` ao salvar o arquivo monitorado. |
| `POST` | `/api/tts` | Recebe `{text, voice, speed}` e retorna áudio `audio/wav` (PCM 16-bit). |
| `POST` | `/api/export` | Recebe `{blocks, voice, speed, format: "wav"\|"mp3", filename}` e retorna áudio completo para download. |

---

## 6. Motor TTS e Cache

- **Lazy-load thread-safe** do `Kokoro(kokoro-v1.0.onnx, voices-v1.0.bin)` com locks dedicados.
- **Vozes configuradas** (`backend/config.py`):
  - `pf_dora` — Dora (PT-BR • Feminina, padrão)
  - `pm_alex` — Alex (PT-BR • Masculina)
  - `pm_santa` — Santa (PT-BR • Masculina Grave)
  - `af_heart` — Heart (EN-US • Feminina)
  - `am_michael` — Michael (EN-US • Masculina)
- **Divisão automática**: sentenças longas são quebradas em trechos de até `340` caracteres com pausa de `180 ms` entre sub-chunks e `450 ms` entre blocos exportados.
- **Cache em duas camadas**:
  - Backend: LRU (`OrderedDict`, até `128` entradas) por `(texto, voz, velocidade)`.
  - Frontend: `Map` de `blobUrl` com prefetch dos próximos `2` blocos e revogação automática de memória (`URL.revokeObjectURL`).

---

## 7. Recursos de Usabilidade e Conforto Visual

- **Tema escuro quente** (`#121418`, texto `#e6e3dc`, destaque suave `#64b5f6`) com controle de fonte `A-` / `A+` persistido em `localStorage`.
- **Início em qualquer trecho**:
  - Clique direto em qualquer bloco ou linha de tabela.
  - Seleção de texto com popover flutuante **`Ler a partir daqui`** (sintetiza apenas do ponto selecionado até o fim do bloco e continua automaticamente no próximo).
  - Painel **`Ir para trecho`** (`Ctrl+K`) com busca normalizada (ignora acentos), pulo por número de parágrafo e sumário clicável (`H1`–`H3`).
  - Memória de posição por documento em `localStorage` com faixa **`Retomar daqui`**.
- **Atalhos globais**: `Espaço` (Play/Pause), `←`/`→` (Anterior/Próximo), `↑`/`↓` (Velocidade ±0.25x), `Ctrl+K` (Ir para trecho).

---

- **Auto-encerramento ao fechar a aba**: quando iniciado via `iniciar.bat` (`LEITOR_AUTO_SHUTDOWN=1`, tolerância padrão `LEITOR_SHUTDOWN_GRACE_SECONDS=5`), o `AutoShutdownManager` monitora as conexões WebSocket ativas. Ao fechar a última aba do navegador, aguarda 5 segundos (para suportar recarregamentos `F5` / `Ctrl+F5` sem desligar) e encerra o servidor e o watcher automaticamente.
- **Guia inicial audível**: ao abrir `/`, o frontend carrega automaticamente `GET /api/guide-document` para que o usuário já possa apertar **Play** e ouvir como usar o aplicativo.

## 8. Instalação, Execução e Testes

```powershell
# 1. Criar ambiente virtual e instalar dependências
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Baixar modelos offline (~337 MB)
.\.venv\Scripts\python.exe scripts\download_models.py

# 3. Iniciar aplicação (ou dar duplo clique em iniciar.bat)
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000

# 4. Executar suíte de testes
.\.venv\Scripts\python.exe -m pytest -v
```

---

## 9. Segurança e Privacidade

O Leitor Virtual foi blindado para uso local seguro no Windows:

- **100% local e somente loopback (`127.0.0.1:8000`)**: nenhum outro dispositivo na rede local ou internet acessa a porta, e o servidor fecha automaticamente 5 segundos após o fechamento da última aba (`LEITOR_AUTO_SHUTDOWN=1`).
- **Anti-DNS Rebinding (`TrustedHostMiddleware`)**: rejeita (`HTTP 400`) qualquer requisição com cabeçalho `Host` fora de `127.0.0.1` / `localhost` / `[::1]`.
- **Sessão efêmera e anti-CSWSH**: cada inicialização gera um token aleatório (`secrets.token_urlsafe(32)`) entregue em cookie `HttpOnly` + `SameSite=Strict` (`lv_session`). Todos os endpoints sensíveis (`/api/parse`, `/api/upload`, `/api/watch/*`, `/api/tts`, `/api/export`, `/api/client-closing`) e o WebSocket `/ws/watch` exigem origem local válida e token de sessão (rejeitando acessos não autorizados com `HTTP 403` ou fechamento WS `1008`). O endpoint `/api/health` também oculta `active_watch_path` para requisições não autenticadas.
- **Cabeçalhos defensivos**: todas as respostas incluem `Content-Security-Policy` restrita (bloqueando scripts e conexões externas), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` e `Permissions-Policy`.
- **Proteção contra excesso de memória (HTTP 413)**: limites de `50 MB` por arquivo, `10.000` caracteres por chamada `/api/tts`, `2.000.000` caracteres em `/api/parse` e `5.000` blocos em `/api/export`.
- **Integridade dos modelos offline (SHA-256)**: `scripts/download_models.py` valida o hash SHA-256 de `kokoro-v1.0.onnx` e `voices-v1.0.bin` ao baixar ou sob demanda com `--verify`.

---

## 10. Solução de Problemas

- **HTTP 503 em `/api/tts` ou `/api/export`**: os modelos em `models/` não foram encontrados. Execute `.\.venv\Scripts\python.exe scripts\download_models.py`.
- **Exportar MP3 desabilitado**: o executável `ffmpeg` não está no `PATH` do Windows.
- **PDF rejeitado (HTTP 400)**: arquivo protegido por senha, corrompido ou escaneado como imagem (sem camada de texto).
- **Edições no Bloco de Notas não atualizam**: verifique se a badge verde `Monitorando ao vivo` está visível e salve o arquivo (`Ctrl+S`). O watcher usa debounce de `300 ms` e retentativas de leitura para locks transitórios.
