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

COPY dembase_flet/ /app/

EXPOSE 8080

CMD ["python", "main.py"]
