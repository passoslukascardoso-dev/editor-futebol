@echo off
title Editor de Futebol
cd /d "%~dp0"
set HF_HUB_DISABLE_XET=1
start "" http://localhost:8767
py -3.12 servidor.py
pause
