@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ==============================================
echo   Leitor Virtual (MD, TXT, DOCX e PDF Offline)
echo ==============================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERRO] Ambiente virtual .venv nao encontrado.
    echo Execute: python -m venv .venv
    echo Depois:  .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

if not exist "models\kokoro-v1.0.onnx" (
    echo [INFO] Modelos de voz offline nao encontrados. Iniciando download...
    ".venv\Scripts\python.exe" "scripts\download_models.py"
    if errorlevel 1 (
        echo [ERRO] Falha ao baixar modelos offline.
        pause
        exit /b 1
    )
)

set LEITOR_AUTO_SHUTDOWN=1
set LEITOR_SHUTDOWN_GRACE_SECONDS=5

echo [INFO] Iniciando servidor em http://127.0.0.1:8000 ...
echo [INFO] Ao fechar a aba do navegador, esta janela sera encerrada automaticamente.
echo.

start "" cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:8000"
".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000

endlocal
