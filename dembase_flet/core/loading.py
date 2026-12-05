"""
DemBase v3 — core/loading.py
Placeholders de carregamento: evita exibir `R$ 0,00` falso antes do payload real.
"""
from __future__ import annotations

from typing import Any

PLACEHOLDER_CARREGANDO = "Carregando dados..."
PLACEHOLDER_INDISPONIVEL = "—"


def esta_carregando(texto: Any) -> bool:
    return str(getattr(texto, "value", texto) or "") == PLACEHOLDER_CARREGANDO


def finalizar_placeholders(*textos: Any) -> None:
    """Se a carga falhou (valor ainda é o placeholder), troca por '—' (nunca zero falso)."""
    for t in textos:
        try:
            if esta_carregando(t):
                t.value = PLACEHOLDER_INDISPONIVEL
        except Exception:
            pass
