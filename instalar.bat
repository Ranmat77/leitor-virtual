@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ==============================================
echo   Instalador - Leitor Virtual
echo ==============================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [ERRO] Python nao encontrado neste computador.
    echo.
    echo Por favor, instale o Python 3.12 em:
    echo   https://www.python.org/downloads/
    echo.
    echo IMPORTANTE: na instalacao, marque a opcao
    echo   "Add Python to PATH"
    echo.
    echo Depois, execute este instalar.bat novamente.
    pause
    exit /b 1
)

echo [1/3] Criando ambiente virtual (.venv)...
if exist ".venv\Scripts\python.exe" (
    echo       Ambiente .venv ja existe. Pulando criacao.
) else (
    python -m venv .venv
    if errorlevel 1 (
        echo [ERRO] Nao foi possivel criar o ambiente virtual.
        pause
        exit /b 1
    )
)

echo.
echo [2/3] Instalando dependencias do Leitor Virtual...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERRO] Falha ao instalar dependencias. Verifique sua conexao com a internet.
    pause
    exit /b 1
)

echo.
echo [3/3] Verificando modelos de voz offline (Kokoro-ONNX)...
if exist "models\kokoro-v1.0.onnx" (
    if exist "models\voices-v1.0.bin" (
        echo       Modelos de voz ja estao presentes. Pulando download.
        goto :done
    )
)

".venv\Scripts\python.exe" "scripts\download_models.py"
if errorlevel 1 (
    echo [ERRO] Falha ao baixar os modelos de voz offline.
    echo       Voce pode tentar rodar novamente mais tarde.
    pause
    exit /b 1
)

:done
echo.
echo ==============================================
echo   Instalacao concluida com sucesso!
echo ==============================================
echo.
echo Agora basta dar duplo clique em LeitorVirtual.exe
echo para abrir o programa.
echo.
pause
endlocal
