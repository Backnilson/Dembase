"""
=============================================================================
DemBase v3 — views/relatorios_view.py  (Flet 1.0.1)
Shim de compatibilidade que delega a Central de Relatórios (/relatorios)
para views/relatorios/hub_view.py e centraliza o contrato de sessão
`relatorio_filtro_inicial` (drill-down do Dashboard -> Relatórios).
=============================================================================
"""
from __future__ import annotations

from typing import Any

import flet as ft

from core.constants import MESES_NOMES, session_get, session_remove, session_set
from core.report_context import ReportContext

SESSION_KEY_FILTRO_RELATORIO = "relatorio_filtro_inicial"

_MESES_CURTOS = (
    "Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
    "Jul", "Ago", "Set", "Out", "Nov", "Dez",
)


def normalizar_filtro_inicial_relatorio(raw: Any) -> dict[str, Any] | None:
    """
    Valida e normaliza o payload da chave de sessão `relatorio_filtro_inicial`.
    Suporta:
      - Filtro de categoria/tipo: {"tipo": "despesa"|"receita", "categoria": ..., "categoria_id": ..., "mes": int, "ano": int}
      - Filtro de mês/ano (Histórico Financeiro): {"mes": int, "ano": int}
    """
    if not isinstance(raw, dict):
        return None

    out: dict[str, Any] = {}

    tipo_raw = str(raw.get("tipo") or "").strip().lower()
    if "rec" in tipo_raw:
        out["tipo"] = "receita"
    elif "desp" in tipo_raw:
        out["tipo"] = "despesa"

    cat_raw = raw.get("categoria")
    if cat_raw is not None and str(cat_raw).strip():
        out["categoria"] = str(cat_raw).strip()

    cat_id_raw = raw.get("categoria_id")
    if cat_id_raw is not None and str(cat_id_raw).strip():
        out["categoria_id"] = str(cat_id_raw).strip()
        if "categoria" not in out:
            out["categoria"] = out["categoria_id"]

    mes_raw = raw.get("mes")
    if mes_raw is not None and str(mes_raw).strip() != "":
        try:
            m = int(mes_raw)
            if 1 <= m <= 12:
                out["mes"] = m
        except Exception:
            pass

    ano_raw = raw.get("ano")
    if ano_raw is not None and str(ano_raw).strip() != "":
        try:
            a = int(ano_raw)
            if 2000 <= a <= 2100:
                out["ano"] = a
        except Exception:
            pass

    label_raw = raw.get("label")
    if label_raw is not None and str(label_raw).strip():
        out["label"] = str(label_raw).strip()

    chaves_filtro = ("tipo", "categoria", "categoria_id", "mes", "ano")
    if not any(k in out for k in chaves_filtro):
        return None
    return out


def formatar_rotulo_filtro_inicial(filtro: dict[str, Any] | None) -> str:
    """Formata um rótulo limpo e legível para a pílula 'Filtro: <rotulo>'."""
    f = normalizar_filtro_inicial_relatorio(filtro)
    if not f:
        return ""
    if f.get("label"):
        return str(f["label"])

    partes: list[str] = []
    if f.get("categoria"):
        cat_txt = str(f["categoria"])
        if f.get("tipo") == "receita":
            partes.append(f"{cat_txt} (Receitas)")
        elif f.get("tipo") == "despesa":
            partes.append(f"{cat_txt} (Despesas)")
        else:
            partes.append(cat_txt)
    elif f.get("tipo"):
        partes.append("Receitas" if f["tipo"] == "receita" else "Despesas")

    if f.get("mes") and f.get("ano"):
        m = int(f["mes"])
        a = int(f["ano"])
        if partes:
            partes.append(f"{_MESES_CURTOS[m - 1]}/{str(a)[-2:]}")
        else:
            partes.append(f"{MESES_NOMES[m - 1]}/{a}")
    elif f.get("mes"):
        partes.append(MESES_NOMES[int(f["mes"]) - 1])
    elif f.get("ano"):
        partes.append(str(f["ano"]))

    return " · ".join(partes)


def salvar_filtro_inicial_relatorio(
    page: ft.Page | None,
    *,
    tipo: str | None = None,
    categoria: str | None = None,
    categoria_id: str | None = None,
    mes: int | None = None,
    ano: int | None = None,
    label: str | None = None,
) -> dict[str, Any]:
    """
    Grava `relatorio_filtro_inicial` em `page.session` (isolado por sessão).
    Retorna o payload normalizado efetivamente gravado.
    """
    bruto: dict[str, Any] = {}
    if tipo is not None:
        bruto["tipo"] = tipo
    if categoria is not None:
        bruto["categoria"] = categoria
    if categoria_id is not None:
        bruto["categoria_id"] = categoria_id
    if mes is not None:
        bruto["mes"] = mes
    if ano is not None:
        bruto["ano"] = ano
    if label is not None:
        bruto["label"] = label

    payload = normalizar_filtro_inicial_relatorio(bruto)
    if payload and page is not None:
        session_set(page, SESSION_KEY_FILTRO_RELATORIO, dict(payload))
    return dict(payload) if payload else {}


def ler_filtro_inicial_relatorio(
    page: ft.Page | None,
    *,
    consumir: bool = False,
) -> dict[str, Any] | None:
    """
    Lê `relatorio_filtro_inicial` da sessão da página.
    Se `consumir=True`, remove a chave após a leitura para não vazar para visitas futuras.
    """
    if page is None:
        return None
    raw = session_get(page, SESSION_KEY_FILTRO_RELATORIO)
    if consumir and raw is not None:
        session_remove(page, SESSION_KEY_FILTRO_RELATORIO)
    return normalizar_filtro_inicial_relatorio(raw)


def limpar_filtro_inicial_relatorio(page: ft.Page | None) -> None:
    """Remove `relatorio_filtro_inicial` da sessão da página."""
    if page is not None:
        session_remove(page, SESSION_KEY_FILTRO_RELATORIO)


def abrir_relatorios_com_filtro(
    page: ft.Page | None,
    *,
    tipo: str | None = None,
    categoria: str | None = None,
    categoria_id: str | None = None,
    mes: int | None = None,
    ano: int | None = None,
    label: str | None = None,
) -> dict[str, Any]:
    """
    Contrato único de drill-down do Dashboard (Categorias do Mês / Histórico Financeiro)
    para a tela de Relatórios:
      1. Grava `relatorio_filtro_inicial` na sessão do usuário;
      2. Navega imediatamente para `/relatorios`.
    """
    payload = salvar_filtro_inicial_relatorio(
        page,
        tipo=tipo,
        categoria=categoria,
        categoria_id=categoria_id,
        mes=mes,
        ano=ano,
        label=label,
    )
    if page is not None:
        try:
            from core.nav import navegar
            navegar(page, "/relatorios")
        except Exception:
            if hasattr(page, "navigate") and callable(getattr(page, "navigate")):
                page.navigate("/relatorios")
            elif hasattr(page, "route"):
                try:
                    page.route = "/relatorios"
                except Exception:
                    pass
    return payload


def criar_view_relatorios(
    page: ft.Page,
    match: dict | None = None,
    ctx: ReportContext | None = None,
) -> ft.View:
    """Delega para a Central de Relatórios modular."""
    from views.relatorios.hub_view import criar_view_hub_relatorios

    return criar_view_hub_relatorios(page, match, ctx)
