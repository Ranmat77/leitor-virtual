# Leitor Virtual

Leitor de voz (**Text-to-Speech**) **100% offline** para arquivos **Markdown (`.md`, `.markdown`), texto simples (`.txt`), Microsoft Word (`.docx`) e PDF (`.pdf`)**, projetado para reduzir o cansaço visual com leitura natural em português brasileiro (**Kokoro-ONNX**).

> **Apresentação ao vivo (GitHub Pages):**  
> • [Ver apresentação moderna do projeto](https://ranmat77.github.io/leitor-virtual/apresentacao.html)  
> • [Ver guia visual passo a passo para iniciantes](https://ranmat77.github.io/leitor-virtual/docs/apresentacao-guia-rapido.html)

## Recursos Principais

- **Vozes neurais locais (sem internet)**: PT-BR (`pf_dora`, `pm_alex`, `pm_santa`) e EN-US (`af_heart`, `am_michael`) via `kokoro-onnx` (sem necessidade de instalar `espeak-ng` manualmente).
- **Múltiplos formatos**: `.md`, `.markdown`, `.txt`, `.docx` (com preservação de títulos, listas e tabelas) e `.pdf` digital (com limpeza de quebras de linha e números de página).
- **Tabelas rápidas linha a linha**: tabelas Markdown e Word aparecem unidas visualmente, mas são sintetizadas e destacadas **uma linha por vez**.
- **Monitoramento ao vivo**: vincule um arquivo local — ao salvar (`Ctrl+S`), a interface atualiza automaticamente via WebSocket.
- **Comece de onde quiser**:
  - Clique em qualquer parágrafo ou linha de tabela.
  - Selecione um trecho com o mouse e clique em **Ler a partir daqui**.
  - Use **Ir para trecho** (`Ctrl+K`) para buscar palavras, pular para um parágrafo ou escolher um título.
  - Memória automática com faixa **Retomar daqui**.
- **Conforto visual e exportação**: tema escuro suave, ajuste de fonte (`A-`/`A+`), auto-scroll, prefetch de áudio, atalhos (`Espaço`, `←`/`→`, `↑`/`↓`) e exportação em **WAV** e **MP3**.

## Documentação e Apresentação

- **[Apresentação Visual para Iniciantes](docs/apresentacao-guia-rapido.html)** — também acessível dentro do programa pelo botão **Guia de uso** (`http://127.0.0.1:8000/guia`), com opção de imprimir/salvar em PDF.
- **[Guia Fácil do Usuário](docs/GUIA_DO_USUARIO.md)** — passo a passo simples e livre de termos técnicos.
- **[Documentação Técnica e Funcional](docs/DOCUMENTACAO.md)** — arquitetura, extração de formatos, API REST/WebSocket e solução de problemas.

## Requisitos

- Windows com **Python 3.12** (ou 3.10–3.13)
- **FFmpeg** no `PATH` (opcional, necessário apenas para exportação em `.mp3`)

## Instalação

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\download_models.py
```

O script `scripts/download_models.py` baixa os arquivos oficiais do Kokoro-ONNX (~337 MB ao todo) para `models/`:
- `models/kokoro-v1.0.onnx`
- `models/voices-v1.0.bin`

## Como usar

1. Dê um duplo clique em **`iniciar.bat`** (ou rode `.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000`).
2. O navegador abrirá em `http://127.0.0.1:8000`.
3. Escolha **Vincular arquivo ao vivo**, **Abrir arquivo** (ou arraste um `.md`, `.txt`, `.docx`, `.pdf` na janela) ou **Colar texto**.

## Testes

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

## Licença

O código-fonte deste projeto é distribuído sob a licença **[MIT](LICENSE)**.  
Bibliotecas de terceiros instaladas pelo `requirements.txt` (como `PyMuPDF` sob AGPL-3.0, `phonemizer` e `espeakng-loader` sob GPL-3.0) e o modelo **Kokoro-82M** (Apache-2.0) mantêm suas próprias licenças originais.

