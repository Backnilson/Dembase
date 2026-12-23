@echo off
title DemBase Finanças - Servidor Local PWA (Flet 1.0.1)
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
echo ========================================================
echo   DemBase Finanças — Servidor Local de Testes PWA
echo ========================================================
echo.
echo Se ainda não compilou o PWA, execute primeiro: build_pwa.bat
echo.
echo Para testar no computador (loopback local):
echo http://127.0.0.1:8000
echo ========================================================
echo.
cd /d "%~dp0.."
flet serve dist --host 127.0.0.1 --port 8000
pause
