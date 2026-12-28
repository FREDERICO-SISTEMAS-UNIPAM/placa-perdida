@echo off
chcp 65001 >nul
title Instalador Automático — Achou Placa Câmeras (Windows 10/11)
echo ====================================================================
echo   ACHOU PLACA CAMERAS — INSTALADOR AUTOMATICO (WINDOWS 10 / 11)
echo ====================================================================
echo.
echo Preparando ambiente seguro para conectar a camera do seu Wi-Fi...
echo (Nao precisa configurar roteador nem saber comandos tecnicos!)
echo.

set "APPDIR=%LOCALAPPDATA%\AchouPlacaCamera"
if not exist "%APPDIR%" mkdir "%APPDIR%"
cd /d "%APPDIR%"

REM 1. Baixa o cloudflared oficial para Windows caso ainda nao exista
if not exist "%APPDIR%\cloudflared.exe" (
    echo [1/4] Baixando conector seguro Cloudflare Tunnel...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' -OutFile '%APPDIR%\cloudflared.exe'"
)

REM 2. Instala gerenciador Python isolado (uv) sem exigir Administrador
set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"
where uv >nul 2>&1
if errorlevel 1 (
    echo [2/4] Instalando motor Python isolado...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"
)

REM 3. Baixa o motor atualizado do Conector Achou Placa
echo [3/4] Atualizando assistente Achou Placa Cameras...
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://www.achouplaca.com.br/cameras/downloads/conector_achouplaca.py' -OutFile '%APPDIR%\conector_achouplaca.py'"

REM 4. Prepara ambiente virtual isolado Python 3.12 + pacotes de video e criptografia
echo [4/4] Configurando bibliotecas de video RTSP e criptografia AES-256...
if not exist "%APPDIR%\.venv" (
    uv venv --python 3.12 "%APPDIR%\.venv"
)
uv pip install --python "%APPDIR%\.venv\Scripts\python.exe" av cryptography opencv-python-headless

REM Cria atalho na Area de Trabalho para abrir o painel local quando quiser
set "DESKTOP_URL=%USERPROFILE%\Desktop\Configurar Minha Camera - Achou Placa.url"
(
    echo [InternetShortcut]
    echo URL=http://127.0.0.1:8780
) > "%DESKTOP_URL%"

REM Configura inicializacao silenciosa em segundo plano junto com o Windows
set "STARTUP_VBS=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\AchouPlacaCamera.vbs"
(
    echo Set WshShell = CreateObject^("WScript.Shell"^)
    echo WshShell.CurrentDirectory = "%APPDIR%"
    echo WshShell.Run """%APPDIR%\.venv\Scripts\pythonw.exe"" ""%APPDIR%\conector_achouplaca.py"" --background", 0, False
) > "%STARTUP_VBS%"

REM Encerra instancia anterior caso esteja rodando e inicia em segundo plano
taskkill /F /IM pythonw.exe /FI "WINDOWTITLE eq AchouPlaca*" >nul 2>&1
wscript.exe "%STARTUP_VBS%"
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8780"

echo.
echo ====================================================================
echo   PRONTO! O Assistente abriu no seu navegador (http://127.0.0.1:8780)
echo   1. Clique em "Procurar Cameras no meu Wi-Fi"
echo   2. Digite seu E-mail Google e crie sua senha para o site!
echo ====================================================================
echo.
pause
