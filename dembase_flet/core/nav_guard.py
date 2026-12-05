"""
=============================================================================
DemBase v3 — core/nav_guard.py  (Flet 1.0.1)
Guarda de navegação por versão (nav_token) e limpeza de overlays órfãos.

Cada troca de rota incrementa `page._dembase_nav_token`. Carregamentos
assíncronos capturam o token ao iniciar e DEVEM descartar o resultado se o
token mudou (usuário já está em outra tela) — evita a sobreposição
DemBoxes → Contas causada por callbacks atrasados.
=============================================================================
"""
from __future__ import annotations

from typing import Any

import flet as ft


def token_atual(page: Any) -> int:
    return int(getattr(page, "_dembase_nav_token", 0) or 0)


def nova_navegacao(page: Any) -> int:
    """Invalida todos os carregamentos pendentes das telas anteriores."""
    tok = token_atual(page) + 1
    try:
        page._dembase_nav_token = tok
    except Exception:
        pass
    return tok


def capturar(page: Any) -> int:
    """Chamar ao iniciar um carregamento assíncrono de uma view."""
    return token_atual(page)


def vigente(page: Any, token: int) -> bool:
    """True se nenhuma navegação ocorreu desde que `token` foi capturado."""
    return token_atual(page) == token


_TIPOS_ORFAOS = tuple(
    getattr(ft, n) for n in ("AlertDialog", "BottomSheet", "Banner") if hasattr(ft, n)
)


def limpar_overlays_orfaos(page: Any) -> int:
    """
    Fecha diálogos abertos e remove do `page.overlay` controles efêmeros da tela
    anterior (diálogos/bottom sheets/banners/SnackBars encerrados). Preserva o
    overlay global do click_guard e quaisquer outros controles de infraestrutura.
    Retorna a quantidade removida/fechada.
    """
    removidos = 0
    try:
        dialogs = getattr(getattr(page, "_dialogs", None), "controls", None) or []
        for dlg in list(dialogs):
            if getattr(dlg, "open", False):
                try:
                    dlg.open = False
                    dlg.update()
                    removidos += 1
                except Exception:
                    pass
    except Exception:
        pass
    try:
        estado = getattr(page, "_dembase_click_guard", None)
        protegido = getattr(estado, "overlay", None)
        mantidos = []
        for ctrl in list(page.overlay):
            if ctrl is protegido:
                mantidos.append(ctrl)
                continue
            efemero = isinstance(ctrl, _TIPOS_ORFAOS) or (
                isinstance(ctrl, ft.SnackBar) and not getattr(ctrl, "open", False)
            )
            if efemero:
                removidos += 1
            else:
                mantidos.append(ctrl)
        if len(mantidos) != len(page.overlay):
            page.overlay[:] = mantidos
    except Exception:
        pass
    return removidos
