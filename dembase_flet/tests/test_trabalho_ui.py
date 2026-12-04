"""
Testes de árvore de controles Flet 1.0.1 para o Painel do Trabalhador,
Calendário do Trabalhador e Card Resumo de Trabalho no Dashboard.

Previne regressões de "Grey Screen" no Flutter (RenderFlex unbounded height,
Expanded dentro de Wrap, ProgressBar com NaN/inf/negativo) em estados
vazios (perfil recém-criado) e populados, Desktop e Mobile, Dark e Light.
"""
from __future__ import annotations

import math
from unittest.mock import MagicMock, patch

import flet as ft
import pytest

from core import theme as T
from views import trabalho_view
from views.widgets.trabalho_calendario import construir_calendario_trabalho
from views.widgets.trabalho_dashboard_card import criar_card_resumo_trabalho


def _auditar_arvore_flet(
    ctrl: ft.Control | None,
    *,
    path: str = "",
    in_vertical_scroll: bool = False,
    parent_type: str | None = None,
    parent_wrap: bool = False,
    issues: list[str] | None = None,
    textos: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    if issues is None:
        issues = []
    if textos is None:
        textos = []
    if ctrl is None:
        return issues, textos

    cname = type(ctrl).__name__
    cur_path = f"{path}/{cname}" if path else cname

    exp = getattr(ctrl, "expand", None)
    exp_truthy = bool(exp) and exp is not False
    is_wrap = bool(getattr(ctrl, "wrap", False)) if isinstance(ctrl, (ft.Row, ft.Column)) else False

    if is_wrap and parent_wrap:
        issues.append(f"WRAP_IN_WRAP: {cur_path} (parent={parent_type}, wrap=True)")

    if (exp_truthy or exp is False) and parent_wrap:
        issues.append(f"EXPAND_IN_WRAP: {cur_path} (parent={parent_type}, expand={exp!r})")

    if exp_truthy and in_vertical_scroll and parent_type == "Column":
        issues.append(f"EXPAND_IN_SCROLL_COLUMN: {cur_path} (expand={exp!r})")

    if isinstance(ctrl, ft.ProgressBar):
        v = ctrl.value
        if v is not None and (
            not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0.0 or v > 1.0
        ):
            issues.append(f"INVALID_PROGRESSBAR_VALUE: {cur_path} value={v!r}")

    if isinstance(ctrl, ft.Text):
        val = str(ctrl.value or "")
        textos.append(val)
        lower_val = val.lower()
        if "nan" in lower_val.split() or "inf" in lower_val.split() or "-inf" in lower_val.split():
            issues.append(f"NAN_OR_INF_TEXT: {cur_path} value={val!r}")

    has_height = getattr(ctrl, "height", None) is not None
    child_in_vscroll = False if has_height else in_vertical_scroll
    if isinstance(ctrl, ft.Column) and getattr(ctrl, "scroll", None) is not None:
        child_in_vscroll = True
    if isinstance(ctrl, ft.ListView):
        child_in_vscroll = True

    is_wrap = bool(getattr(ctrl, "wrap", False)) if isinstance(ctrl, (ft.Row, ft.Column)) else False

    if hasattr(ctrl, "controls") and isinstance(ctrl.controls, list):
        for idx, ch in enumerate(ctrl.controls):
            _auditar_arvore_flet(
                ch,
                path=f"{cur_path}[{idx}]",
                in_vertical_scroll=child_in_vscroll,
                parent_type=cname,
                parent_wrap=is_wrap,
                issues=issues,
                textos=textos,
            )
    if hasattr(ctrl, "content") and isinstance(ctrl.content, ft.Control):
        _auditar_arvore_flet(
            ctrl.content,
            path=f"{cur_path}.content",
            in_vertical_scroll=child_in_vscroll,
            parent_type=cname,
            parent_wrap=False,
            issues=issues,
            textos=textos,
        )
    return issues, textos


def _make_page(width: int) -> MagicMock:
    p = MagicMock()
    p.width = width
    p.height = 800
    p.session = MagicMock()
    p.session.store = {}
    p.controls = []
    p.views = []
    p.overlay = []
    return p


def _perfil_exemplo(tipo: str = "veiculo_app", extras: dict | None = None) -> dict:
    return {
        "id": f"pt-{tipo}",
        "nome": "Entregado" if tipo == "veiculo_app" else "DJ Eventos",
        "tipo": tipo,
        "categoria_ancora_id": "cat-1",
        "cor": "#38BDF8" if tipo == "veiculo_app" else "#C084FC",
        "icone": "🏍️" if tipo == "veiculo_app" else "🎧",
        "ativo": True,
        "campos_extras_config": extras if extras is not None else {},
    }


def _painel_vazio(perfil: dict) -> dict:
    return {
        "perfil": perfil,
        "kpis": {
            "receita_bruta": 0.0,
            "receita_recebida": 0.0,
            "receita_pendente": 0.0,
            "despesas_operacionais": 0.0,
            "lucro_liquido": 0.0,
            "margem_liquida_pct": 0.0,
            "dias_trabalhados": 0,
        },
        "metricas_extras": {},
        "modulos_ativos": [],
        "por_fonte": [],
        "por_subcategoria": [],
        "repasses_pendentes": [],
        "serie_diaria": [],
    }


def _painel_populado(perfil: dict) -> dict:
    return {
        "perfil": perfil,
        "kpis": {
            "receita_bruta": 1850.0,
            "receita_recebida": 1350.0,
            "receita_pendente": 500.0,
            "despesas_operacionais": 420.0,
            "lucro_liquido": 1430.0,
            "margem_liquida_pct": 77.3,
            "dias_trabalhados": 8,
        },
        "metricas_extras": {
            "km_rodados": {"km_rodados": 640.0, "r_por_km_bruto": 2.89, "r_por_km_liquido": 2.23},
            "horas_trabalhadas": {"horas_trabalhadas": 48.0, "r_por_hora": 29.79, "r_por_minuto": 0.50},
            "qtd_corridas": {"qtd_corridas": 112, "ticket_medio": 16.52},
            "manutencao_km": {"reserva_manutencao_km": 96.0, "alerta_manutencao": False},
            "consumo_kml": {"consumo_kml": 34.5},
            "meta_diaria": {"meta_diaria_valor": 200.0, "realizado_medio": 231.25, "progresso_pct": 115.6},
            "meta_semanal": {"meta_semanal_valor": 1200.0, "realizado": 1850.0, "progresso_pct": 154.2},
        },
        "modulos_ativos": ["km_rodados", "horas_trabalhadas", "qtd_corridas", "manutencao_km", "consumo_kml", "meta_diaria", "meta_semanal"],
        "por_fonte": [
            {"nome": "iFood", "receita_bruta": 1200.0, "cor": "#EF4444"},
            {"nome": "99", "receita_bruta": 650.0, "cor": "#F59E0B"},
        ],
        "por_subcategoria": [
            {"nome": "Combustível", "total": 280.0, "cor": "#FB923C"},
            {"nome": "Manutenção", "total": 140.0, "cor": "#38BDF8"},
        ],
        "repasses_pendentes": [
            {
                "id": "lanc-p1",
                "fonte_nome": "iFood",
                "valor": 500.0,
                "data_trabalho": "2026-12-03",
                "data_repasse_prevista": "2026-12-10",
            }
        ],
        "serie_diaria": [
            {
                "data": "2026-12-04",
                "receita_bruta": 250.0,
                "receita_recebida": 150.0,
                "receita_pendente": 100.0,
                "despesas_operacionais": 55.0,
                "lucro_liquido": 195.0,
                "km_rodados": 92.0,
                "horas_trabalhadas": 6.5,
                "qtd_corridas": 15,
                "combustivel_litros": 2.7,
                "observacao": "Movimento forte no almoço",
                "lancamentos": [
                    {"id": "l1", "tipo": "Receita", "fonte_nome": "iFood", "valor": 150.0, "status": "Pago"},
                    {"id": "l2", "tipo": "Receita", "fonte_nome": "99", "valor": 100.0, "status": "Pendente"},
                    {"id": "l3", "tipo": "Despesa", "descricao": "Posto Shell", "subcategoria_nome": "Combustível", "valor": 55.0},
                ],
            }
        ],
    }


@pytest.mark.parametrize("tipo", ["veiculo_app", "servicos"])
@pytest.mark.parametrize("width", [390, 1280, 1920])
@pytest.mark.parametrize("escuro", [True, False])
def test_trabalho_view_perfil_vazio_sem_erros_layout(tipo, width, escuro):
    T.aplicar_paleta(escuro)
    perfil = _perfil_exemplo(tipo=tipo)
    painel = _painel_vazio(perfil)
    pg = _make_page(width)

    with patch("views.trabalho_view.trabalho_svc.listar_perfis_trabalho", return_value=[perfil]), \
         patch("views.trabalho_view.trabalho_svc.obter_painel_trabalho_periodo", return_value=painel), \
         patch("services.supabase_client.ler_perfil", return_value={"nome": "Denilson"}):
        view = trabalho_view.criar_trabalho_view(pg, perfil["id"])

    issues, textos = _auditar_arvore_flet(view)
    assert issues == [], f"Erros de layout encontrados ({tipo}, w={width}, dark={escuro}): {issues}"
    joined = " | ".join(textos)
    assert perfil["nome"] in joined
    assert "Faturamento Bruto" in joined
    assert "Despesas Operacionais" in joined
    assert "Lucro Real" in joined
    assert "Ganhos por App / Fonte" in joined
    assert "Despesas por Subcategoria" in joined
    assert "Calendário do Trabalhador" in joined


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("escuro", [True, False])
def test_trabalho_view_perfil_populado_com_extras_e_metas(width, escuro):
    T.aplicar_paleta(escuro)
    extras_cfg = {
        "km_rodados": True,
        "horas_trabalhadas": True,
        "qtd_corridas": True,
        "manutencao_km": True,
        "consumo_kml": True,
        "meta_diaria": True,
        "meta_semanal": True,
    }
    perfil = _perfil_exemplo(tipo="veiculo_app", extras=extras_cfg)
    painel = _painel_populado(perfil)
    pg = _make_page(width)

    with patch("views.trabalho_view.trabalho_svc.listar_perfis_trabalho", return_value=[perfil]), \
         patch("views.trabalho_view.trabalho_svc.obter_painel_trabalho_periodo", return_value=painel), \
         patch("services.supabase_client.ler_perfil", return_value={"nome": "Denilson"}):
        view = trabalho_view.criar_trabalho_view(pg, perfil["id"])

    issues, textos = _auditar_arvore_flet(view)
    assert issues == [], f"Erros de layout encontrados (populado, w={width}, dark={escuro}): {issues}"
    joined = " | ".join(textos)
    assert "iFood" in joined
    assert "Combustível" in joined
    assert "Repasses Pendentes" in joined
    assert "R$ / KM Bruto" in joined
    assert "Ticket Médio" in joined


def test_trabalho_view_valores_nan_inf_e_negativos_nao_quebram():
    T.aplicar_paleta(True)
    perfil = _perfil_exemplo(
        tipo="veiculo_app",
        extras={"km_rodados": True, "meta_diaria": True, "meta_semanal": True, "consumo_kml": True},
    )
    painel_corrompido = {
        "perfil": perfil,
        "kpis": {
            "receita_bruta": float("nan"),
            "receita_recebida": float("inf"),
            "receita_pendente": None,
            "despesas_operacionais": float("-inf"),
            "lucro_liquido": float("nan"),
            "margem_liquida_pct": float("inf"),
            "dias_trabalhados": 0,
        },
        "metricas_extras": {
            "r_por_km_bruto": float("nan"),
            "r_por_km_liquido": float("-inf"),
            "consumo_kml": float("inf"),
            "meta_diaria": {"meta": 150.0, "realizado_medio": -20.0, "progresso_pct": -15.0},
            "meta_semanal": {"meta": 800.0, "realizado": 1200.0, "progresso_pct": float("nan")},
        },
        "por_fonte": [{"nome": "App X", "receita_bruta": float("nan")}],
        "por_subcategoria": [],
        "repasses_pendentes": [],
        "serie_diaria": [],
    }
    pg = _make_page(390)

    with patch("views.trabalho_view.trabalho_svc.listar_perfis_trabalho", return_value=[perfil]), \
         patch("views.trabalho_view.trabalho_svc.obter_painel_trabalho_periodo", return_value=painel_corrompido), \
         patch("services.supabase_client.ler_perfil", return_value={"nome": "Denilson"}):
        view = trabalho_view.criar_trabalho_view(pg, perfil["id"])

    issues, _ = _auditar_arvore_flet(view)
    assert issues == [], f"Valores inválidos vazaram para a árvore Flet: {issues}"


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("escuro", [True, False])
def test_calendario_trabalho_vazio_e_populado_sem_erros(width, escuro):
    T.aplicar_paleta(escuro)
    perfil = _perfil_exemplo("veiculo_app")
    pg = _make_page(width)

    cal_vazio = construir_calendario_trabalho(pg, perfil, [], 2026, 12)
    iss_v, _ = _auditar_arvore_flet(cal_vazio, in_vertical_scroll=True)
    assert iss_v == []

    cal_pop = construir_calendario_trabalho(
        pg, perfil, _painel_populado(perfil)["serie_diaria"], 2026, 12
    )
    iss_p, _ = _auditar_arvore_flet(cal_pop, in_vertical_scroll=True)
    assert iss_p == []


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("escuro", [True, False])
def test_card_resumo_trabalho_dashboard_vazio_e_populado(width, escuro):
    T.aplicar_paleta(escuro)
    pg = _make_page(width)

    # Isolamento CLT
    card_clt = criar_card_resumo_trabalho(pg, {"tem_perfis": False, "perfis": []})
    assert card_clt.visible is False

    # 1 perfil vazio
    p1 = _perfil_exemplo("veiculo_app")
    card_1 = criar_card_resumo_trabalho(pg, {"tem_perfis": True, "perfis": [p1]})
    assert card_1.visible is not False
    iss_1, _ = _auditar_arvore_flet(card_1, in_vertical_scroll=True)
    assert iss_1 == []

    # Múltiplos perfis populados
    p2 = {**_perfil_exemplo("servicos"), "lucro_liquido": 800.0}
    card_2 = criar_card_resumo_trabalho(
        pg,
        {
            "tem_perfis": True,
            "perfis": [{**p1, "lucro_liquido": 1430.0}, p2],
            "total_receita": 2800.0,
            "total_despesa": 570.0,
            "total_lucro": 2230.0,
            "total_pendente": 300.0,
        },
    )
    iss_2, _ = _auditar_arvore_flet(card_2, in_vertical_scroll=True)
    assert iss_2 == []
