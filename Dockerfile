# =============================================================================
# DemBase v3 — Dockerfile (Flet 1.0.1 em modo servidor web — Fly.io)
# O Python roda no servidor (porta 8080); o cliente acessa via navegador/PWA.
# =============================================================================
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    FLET_FORCE_WEB_SERVER=true \
    PORT=8080

WORKDIR /app

COPY dembase_flet/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Hardening: cria usuário non-root dedicado para executar o servidor Flet
RUN adduser --disabled-password --gecos "" --uid 10001 appuser

COPY --chown=appuser:appuser dembase_flet/ /app/

USER appuser

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8080') + '/', timeout=3)" || exit 1

CMD ["python", "main.py"]
