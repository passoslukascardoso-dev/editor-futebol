@echo off
chcp 65001 >nul
title Instalando o Editor de Futebol
cd /d "%~dp0"
echo.
echo === 1/5  Python 3.12, FFmpeg e Ollama (winget) ===
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
rem atualiza o PATH desta janela com o que o winget acabou de instalar
for /f "tokens=2,*" %%a in ('reg query "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" /v Path 2^>nul') do set "PM=%%b"
for /f "tokens=2,*" %%a in ('reg query "HKCU\Environment" /v Path 2^>nul') do set "PU=%%b"
set "PATH=%PM%;%PU%;%LOCALAPPDATA%\Programs\Ollama"
echo.
echo === 2/5  Bibliotecas Python ===
py -3.12 -m pip install --upgrade pip
py -3.12 -m pip install -r requirements.txt || goto erro
echo.
echo === 3/5  Modelo de legenda (Whisper small, ~480 MB) ===
set HF_HUB_DISABLE_XET=1
py -3.12 -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8'); print('whisper ok')" || goto erro
echo.
echo === 4/5  IA local (qwen2.5:3b, ~1,9 GB) ===
start "" /min ollama serve
timeout /t 5 >nul
ollama pull qwen2.5:3b || echo (Ollama falhou: o editor funciona, mas a IA usa so as receitas prontas. Rode "ollama pull qwen2.5:3b" depois.)
echo.
echo === 5/5  Conferindo o FFmpeg ===
ffmpeg -hide_banner -filters 2>nul | findstr /c:" ass " >nul || echo AVISO: FFmpeg sem libass. Feche e abra de novo o INSTALAR.bat ou reinicie o PC.
echo.
echo Tudo pronto! Abra o INICIAR.bat
pause
exit /b 0
:erro
echo.
echo Deu erro na instalacao. Feche, abra de novo e rode o INSTALAR.bat outra vez.
pause
exit /b 1
