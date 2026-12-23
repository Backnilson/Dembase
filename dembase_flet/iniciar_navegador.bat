@echo off
title DemBase - Flet Web
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
echo ========================================================
echo   Iniciando DemBase via Navegador Web
echo ========================================================
echo.
echo No navegador deste computador (Chrome/Edge/Firefox), acesse:
echo http://127.0.0.1:8550
echo.
flet run --web --host 127.0.0.1 --port 8550 main.py
pause
