"""
=============================================================================
DemBase v3 — tests/test_analises_ui.py
Suite de testes de UI, integração, acessibilidade Dark/Light e blindagem
Anti-Gray-Box para a tela unificada `Análises` (Fase 2).
=============================================================================
"""
from __future__ import annotations

import math
import pathlib
import re
from datetime import date

import flet as ft
import flet.canvas as cv
import pytest

try:
    import flet_charts as fch
except Exception:
    fch = None

from core import periodo
from core import router
from core import storage
from core import theme as T
from views import calendario_view as cal_view
from views import shell_view
from views.widgets import analises_charts as acharts
from views.widgets import analises_ui as aui
from views.widgets import calendario_dashboard_card as dash_cal


# =============================================================================
# INFRAESTRUTURA DE TESTE & AUDITOR ANTI-GRAY-BOX
# =============================================================================

class _FakeSession:
    def __init__(self):
        self._d: dict = {}

    def get(self, k, default=None):
        return self._d.get(k, default)

    def set(self, k, v):
        self._d[k] = v

    def remove(self, k):
        self._d.pop(k, None)

    def contains_key(self, k):
        return k in self._d


class _FakePage:
    def __init__(self, width: float = 1280.0, height: float = 840.0, is_dark: bool = True, route: str = "/analises"):
        self.width = width
        self.height = height
        self.web = True
        self.route = route
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.session = _FakeSession()
        self.session.set("preferencia_tema", "dark" if is_dark else "light")
        self.overlay: list = []
        self.views: list = []
        self.controls: list = []
        self.loop = None
        self.navigated: list[str] = []
        self.updated: int = 0
        self.dialog = None

    def navigate(self, r: str):
        self.navigated.append(r)
        self.route = r

    def update(self, *args, **kwargs):
        self.updated += 1

    def show_dialog(self, ctrl):
        if ctrl not in self.overlay:
            self.overlay.append(ctrl)
        setattr(ctrl, "open", True)

    def pop_dialog(self):
        if self.overlay:
            ctrl = self.overlay.pop()
            setattr(ctrl, "open", False)
            return ctrl
        return None

    def open(self, ctrl):
        self.show_dialog(ctrl)

    def close(self, ctrl):
        setattr(ctrl, "open", False)
        if ctrl in self.overlay:
            self.overlay.remove(ctrl)


def _set_mes(page: _FakePage, ano: int, mes: int):
    import calendar as _cal
    ult = _cal.monthrange(ano, mes)[1]
    periodo.persistir_estado_periodo(
        page,
        {
            "modo": "mes",
            "mes": mes,
            "ano": ano,
            "data_inicio": date(ano, mes, 1),
            "data_fim": date(ano, mes, ult),
        },
    )


def _percorrer(ctrl):
    if ctrl is None:
        return
    yield ctrl
    if isinstance(ctrl, ft.View):
        for c in (ctrl.controls or []):
            yield from _percorrer(c)
        if getattr(ctrl, "bottom_appbar", None) is not None:
            yield from _percorrer(ctrl.bottom_appbar)
        if getattr(ctrl, "floating_action_button", None) is not None:
            yield from _percorrer(ctrl.floating_action_button)
        return
    content = getattr(ctrl, "content", None)
    if content is not None and not isinstance(content, (str, int, float, bool)):
        yield from _percorrer(content)
    controls = getattr(ctrl, "controls", None)
    if isinstance(controls, (list, tuple)):
        for c in controls:
            yield from _percorrer(c)
    actions = getattr(ctrl, "actions", None)
    if isinstance(actions, (list, tuple)):
        for c in actions:
            yield from _percorrer(c)


def _encontrar_por_data(root, target_data):
    for c in _percorrer(root):
        if getattr(c, "data", None) == target_data:
            return c
    return None


def _encontrar_todos_por_data(root, target_data):
    return [c for c in _percorrer(root) if getattr(c, "data", None) == target_data]


def _extrair_textos(root) -> list[str]:
    out = []
    for c in _percorrer(root):
        if isinstance(c, ft.Text) and c.value is not None:
            out.append(str(c.value))
    return out


def _disparar_click(ctrl):
    assert ctrl is not None, "Controle alvo é None"
    fn = getattr(ctrl, "on_click", None)
    assert callable(fn), f"Controle {getattr(ctrl, 'data', ctrl)} não possui on_click chamável"
    fn(type("Ev", (), {"control": ctrl, "data": None})())


def _auditar_anti_gray_box(root, contexto: str = "root"):
    """Audita recursivamente as 5 Regras Anti-Gray-Box de `regras_dembase.md`."""
    pat_hex8 = re.compile(r"^#[0-9a-fA-F]{8}$")

    def _walk(node, dentro_wrap: bool = False, dentro_scroll: bool = False):
        if node is None:
            return

        # 1) Nenhum None dentro de controls
        children = getattr(node, "controls", None)
        if isinstance(children, (list, tuple)):
            for idx, ch in enumerate(children):
                assert ch is not None, f"[{contexto}] None em controls[{idx}] de {type(node).__name__}"

        # 2) Nenhum expand=0 ou negativo ou float
        exp = getattr(node, "expand", None)
        if isinstance(exp, bool):
            if exp:
                assert not dentro_wrap, f"[{contexto}] expand=True dentro de wrap=True em {type(node).__name__} (data={getattr(node, 'data', None)})"
                assert not dentro_scroll, f"[{contexto}] expand=True direto em ancestral scroll em {type(node).__name__} (data={getattr(node, 'data', None)})"
        elif isinstance(exp, (int, float)):
            assert isinstance(exp, int) and exp >= 1, f"[{contexto}] expand inválido ({exp}) em {type(node).__name__}"
            assert not dentro_wrap, f"[{contexto}] expand={exp} dentro de wrap=True em {type(node).__name__}"
            assert not dentro_scroll, f"[{contexto}] expand={exp} direto em ancestral scroll em {type(node).__name__}"

        # 3) Dimensões numéricas finitas e não-negativas
        for attr in ("width", "height", "spacing", "run_spacing"):
            val = getattr(node, attr, None)
            if isinstance(val, (int, float)):
                assert math.isfinite(val) and val >= 0, f"[{contexto}] {attr}={val} inválido em {type(node).__name__}"

        # 4) ProgressBar value clamped [0.0, 1.0]
        if isinstance(node, ft.ProgressBar) and node.value is not None:
            assert 0.0 <= float(node.value) <= 1.0, f"[{contexto}] ProgressBar fora de [0,1]: {node.value}"

        # 5) Zero hex-8 (#RRGGBBAA) em cores
        for c_attr in ("bgcolor", "color", "icon_color"):
            c_val = getattr(node, c_attr, None)
            if isinstance(c_val, str):
                assert not pat_hex8.match(c_val.strip()), f"[{contexto}] Hex-8 proibido ({c_val}) em {type(node).__name__}.{c_attr}"

        # 6) LineChart sempre com height finita
        if fch is not None and isinstance(node, fch.LineChart):
            assert node.height is not None and math.isfinite(float(node.height)) and float(node.height) > 0

        # Propaga contexto para filhos
        eh_wrap_filho = bool(getattr(node, "wrap", False)) if isinstance(node, (ft.Row, ft.Column)) else False
        scroll_mode = getattr(node, "scroll", None)
        eh_scroll_filho = scroll_mode is not None and scroll_mode != ft.ScrollMode.HIDDEN and isinstance(node, ft.Column)

        content = getattr(node, "content", None)
        if content is not None and not isinstance(content, (str, int, float, bool)):
            # Um Container com height explícita cria novo contexto finito
            limita_h = isinstance(node, ft.Container) and getattr(node, "height", None) is not None
            _walk(content, dentro_wrap=False, dentro_scroll=(False if limita_h else dentro_scroll))

        if isinstance(children, (list, tuple)):
            for ch in children:
                _walk(
                    ch,
                    dentro_wrap=eh_wrap_filho,
                    dentro_scroll=eh_scroll_filho,
                )

    if isinstance(root, ft.View):
        for c in root.controls or []:
            _walk(c)
        if root.bottom_appbar is not None:
            _walk(root.bottom_appbar)
        if root.floating_action_button is not None:
            _walk(root.floating_action_button)
    else:
        _walk(root)


# =============================================================================
# FIXTURES RICAS (MÊS ATUAL + COMPARAÇÃO + EXTREMOS)
# =============================================================================

def _make_dataset_mes(ano: int, mes: int, *, fator: float = 1.0, saldo_contas: float = 2400.0):
    rec = round(5000.0 * fator, 2)
    desp_1 = round(1200.0 * fator, 2)
    desp_2 = round(800.0 * fator, 2)
    desp_3 = round(650.0 * fator, 2)
    desp_tot = round(desp_1 + desp_2 + desp_3, 2)
    res = round(rec - desp_tot, 2)

    d05 = f"{ano:04d}-{mes:02d}-05"
    d10 = f"{ano:04d}-{mes:02d}-10"
    d16 = f"{ano:04d}-{mes:02d}-16"

    lancs = [
        {
            "id": f"l-rec-{ano}-{mes}",
            "tipo": "Receita",
            "valor": rec,
            "data": d05,
            "descricao": "Salário Mensal",
            "status": "Pago",
            "forma_movimentacao": "Pix",
            "categoria_id": "cat-sal",
            "categorias": {"id": "cat-sal", "nome": "Salário", "cor": "#10B981"},
            "subcategorias": {"id": "sub-sal", "nome": "CLT"},
        },
        {
            "id": f"l-mor-{ano}-{mes}",
            "tipo": "Despesa",
            "valor": desp_1,
            "data": d10,
            "descricao": "Aluguel Apartamento",
            "status": "Pago",
            "forma_movimentacao": "Pix",
            "categoria_id": "cat-mor",
            "pote_id": "pote-1",
            "pote_posicao": 1,
            "categorias": {"id": "cat-mor", "nome": "Moradia", "cor": "#3B82F6"},
            "subcategorias": {"id": "sub-alu", "nome": "Aluguel"},
        },
        {
            "id": f"l-ali-{ano}-{mes}",
            "tipo": "Despesa",
            "valor": desp_2,
            "data": d16,
            "descricao": "Supermercado Atacadão",
            "status": "Pendente",
            "forma_movimentacao": "Débito",
            "categoria_id": "cat-ali",
            "pote_id": "pote-2",
            "pote_posicao": 2,
            "categorias": {"id": "cat-ali", "nome": "Alimentação", "cor": "#10B981"},
            "subcategorias": {"id": "sub-mer", "nome": "Mercado"},
        },
        {
            "id": f"l-cred-{ano}-{mes}",
            "tipo": "Despesa",
            "valor": desp_3,
            "data": d16,
            "descricao": "Notebook Parcelado",
            "status": "Pendente",
            "forma_movimentacao": "Crédito",
            "cartao_id": "card-1",
            "parcela_atual": 2,
            "total_parcelas": 6,
            "categoria_id": "cat-ali",
            "pote_id": "pote-2",
            "pote_posicao": 2,
            "categorias": {"id": "cat-ali", "nome": "Alimentação", "cor": "#10B981"},
            "subcategorias": {"id": "sub-rest", "nome": "Restaurante"},
        },
    ]

    pacote = {
        "mes": mes,
        "ano": ano,
        "saldo_contas_consolidado": saldo_contas,
        "saldo_base_inicial": 0.0,
        "modo_saldo": "isolado",
        "kpis": {
            "receitas_mes": rec,
            "despesas_mes": desp_tot,
            "resultado_mes": res,
            "investimentos_mes": 500.0,
            "dias_com_entrada": 1,
            "dias_com_saida": 2,
            "maior_saida_dia": round(desp_2 + desp_3, 2),
        },
        "dias": [
            {
                "data": d05,
                "dia": 5,
                "mes": mes,
                "ano": ano,
                "no_mes_atual": True,
                "total_receitas": rec,
                "total_despesas": 0.0,
                "total_investimentos": 0.0,
                "qtd_lancamentos": 1,
                "lancamentos": [lancs[0]],
            },
            {
                "data": d10,
                "dia": 10,
                "mes": mes,
                "ano": ano,
                "no_mes_atual": True,
                "total_receitas": 0.0,
                "total_despesas": desp_1,
                "total_investimentos": 0.0,
                "qtd_lancamentos": 1,
                "lancamentos": [lancs[1]],
            },
            {
                "data": d16,
                "dia": 16,
                "mes": mes,
                "ano": ano,
                "no_mes_atual": True,
                "total_receitas": 0.0,
                "total_despesas": round(desp_2 + desp_3, 2),
                "total_investimentos": 0.0,
                "qtd_lancamentos": 2,
                "lancamentos": [lancs[2], lancs[3]],
            },
        ],
        "acumulados_por_dia": {
            d05: {"saldo_acum": rec},
            d10: {"saldo_acum": round(rec - desp_1, 2)},
            d16: {"saldo_acum": res},
        },
        "cartoes_faturas": [
            {
                "cartao_id": "card-1",
                "cartao_nome": "Nubank Ultravioleta",
                "valor_total": desp_3,
                "limite_total": 5000.0,
                "limite_disponivel": 5000.0 - desp_3,
                "dia_vencimento_efetivo": 16,
                "data_vencimento": d16,
                "status": "aberta",
            },
            {
                "cartao_id": "card-zero",
                "cartao_nome": "Cartão Zerado",
                "valor_total": 0.0,
                "limite_total": 2000.0,
                "limite_disponivel": 2000.0,
                "dia_vencimento_efetivo": 20,
                "data_vencimento": f"{ano:04d}-{mes:02d}-20",
                "status": "aberta",
            },
        ],
        "protecao_fluxo": {
            "sobra_projetada": res,
            "menor_saldo_futuro": round(res - 400.0, 2),
            "data_gargalo": d16,
            "teto_seguro_gasto": max(0.0, round(res - 600.0, 2)),
            "sobra_falsa_travada": 600.0,
            "proxima_entrada_data": d05,
            "proxima_entrada_valor": rec,
            "tem_armadilha_fluxo": True,
            "fica_negativo_no_meio": False,
            "pct_investimento": 20.0,
            "janelas_sobrevivencia": [
                {
                    "data_inicio": d05,
                    "data_fim": d16,
                    "teto_livre_janela": 1200.0,
                    "menor_saldo_janela": 950.0,
                    "despesas_janela": desp_tot,
                    "receita_inicio": rec,
                    "eh_gargalo_do_mes": True,
                    "status": "atencao",
                }
            ],
        },
    }
    return pacote, lancs


def _mock_db_analises(monkeypatch, *, hoje_fixo: date = date(2026, 12, 16)):
    import services.supabase_client as db

    pac_dez, lancs_dez = _make_dataset_mes(2026, 12, fator=1.0)
    pac_nov, lancs_nov = _make_dataset_mes(2026, 11, fator=0.85)
    pac_out, lancs_out = _make_dataset_mes(2026, 10, fator=0.90)

    cartoes = [
        {"id": "card-1", "nome": "Nubank Ultravioleta", "limite": 5000.0, "dia_vencimento": 16, "cor": "#8B5CF6"},
        {"id": "card-zero", "nome": "Cartão Zerado", "limite": 2000.0, "dia_vencimento": 20, "cor": "#64748B"},
    ]
    faturas = [
        {"id": "fat-1", "cartao_id": "card-1", "valor_total": 650.0, "status": "aberta", "data_vencimento": "2026-12-16"},
        {"id": "fat-0", "cartao_id": "card-zero", "valor_total": 0.0, "status": "aberta", "data_vencimento": "2026-12-20"},
    ]
    potes_resumo = {
        "renda": 5000.0,
        "potes": [
            {"id": "pote-1", "posicao": 1, "nome": "Contas Fixas", "cor": "#3B82F6", "percentual": 40.0, "previsto": 2000.0, "gasto": 1200.0},
            {"id": "pote-2", "posicao": 2, "nome": "Dia a Dia", "cor": "#10B981", "percentual": 20.0, "previsto": 1000.0, "gasto": 1450.0},
            {"id": "pote-3", "posicao": 3, "nome": "Metas", "cor": "#A855F7", "percentual": 10.0, "previsto": 500.0, "gasto": 500.0},
            {"id": "pote-4", "posicao": 4, "nome": "Prazeres", "cor": "#EC4899", "percentual": 10.0, "previsto": 500.0, "gasto": 100.0},
            {"id": "pote-5", "posicao": 5, "nome": "Evolução", "cor": "#EAB308", "percentual": 10.0, "previsto": 500.0, "gasto": 0.0},
            {"id": "pote-6", "posicao": 6, "nome": "Liberdade Financeira", "cor": "#06B6D4", "percentual": 10.0, "previsto": 500.0, "gasto": 200.0},
        ],
    }

    calls: dict[str, list] = {
        "recalcular": [],
        "abrir_lancamento": [],
        "atualizar": [],
        "deletar": [],
        "invalidar": [],
    }

    def _obter_cal(mes, ano, **_kw):
        if (ano, mes) == (2026, 12):
            return dict(pac_dez)
        if (ano, mes) == (2026, 11):
            return dict(pac_nov)
        return dict(pac_out)

    def _listar_lancs(data_inicio=None, **_kw):
        s = str(data_inicio or "")
        if s.startswith("2026-12"):
            return list(lancs_dez)
        if s.startswith("2026-11"):
            return list(lancs_nov)
        return list(lancs_out)

    def _recalc(pac, modo, saldo_contas=None):
        calls["recalcular"].append((pac.get("mes"), modo))
        pac["modo_saldo"] = modo
        pac["saldo_base_inicial"] = float(saldo_contas or 0.0) if modo == "com_saldo" else 0.0
        return pac

    monkeypatch.setattr(cal_view, "hoje", lambda: hoje_fixo)
    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson"})
    monkeypatch.setattr(db, "obter_calendario_financeiro_mes", _obter_cal)
    monkeypatch.setattr(db, "recalcular_modo_calendario", _recalc)
    monkeypatch.setattr(db, "obter_saldo_consolidado_contas", lambda: 2400.0)
    monkeypatch.setattr(db, "listar_lancamentos", _listar_lancs)
    monkeypatch.setattr(db, "listar_cartoes", lambda **_kw: list(cartoes))
    monkeypatch.setattr(db, "listar_faturas", lambda **_kw: list(faturas))
    monkeypatch.setattr(db, "obter_resumo_potes", lambda *_a, **_kw: dict(potes_resumo))
    monkeypatch.setattr(db, "invalidar_cache", lambda k: calls["invalidar"].append(k))
    monkeypatch.setattr(db, "atualizar_lancamento", lambda lid, payload: calls["atualizar"].append((lid, payload)))
    monkeypatch.setattr(db, "deletar_lancamento", lambda lid: calls["deletar"].append(lid))
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *_a, **_kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        cal_view,
        "abrir_lancamento",
        lambda pg, **kw: calls["abrir_lancamento"].append(kw),
    )
    return calls


# =============================================================================
# 1. NAVEGAÇÃO, RENOMEAÇÃO `ANÁLISES`, ALIAS `/calendario` E MINI-CALENDÁRIO
# =============================================================================

def test_navegacao_analises_alias_calendario_e_mini_calendario_inicio(monkeypatch):
    # Sidebar Desktop e Títulos
    labels = [i["label"] for i in shell_view._NAV_ITEMS]
    assert "Análises" in labels and "Calendário" not in labels
    assert shell_view.resolver_titulo_topbar_desktop("/analises") == "Análises"
    assert shell_view.resolver_titulo_topbar_desktop("/calendario") == "Análises"

    # Roteador resolve ambos /analises e /calendario para o builder unificado
    d_an, _ = router.resolver_rota("/analises", logado=True)
    d_cal, _ = router.resolver_rota("/calendario", logado=True)
    assert d_an is not None and d_cal is not None
    assert d_an.builder is router._build_analises
    assert d_cal.builder is router._build_analises

    # Mini-calendário na Home (`Ver completo ›`) navega para `/analises`
    import services.supabase_client as db
    monkeypatch.setattr(db, "obter_saldo_consolidado_contas", lambda: 0.0)
    monkeypatch.setattr(db, "recalcular_modo_calendario", lambda p, *_a, **_kw: p)
    page = _FakePage(width=1280.0, is_dark=True, route="/dashboard")
    pac_dez, _ = _make_dataset_mes(2026, 12)
    card = dash_cal.secao_calendario_dashboard(page, pac_dez, mes=12, ano=2026)
    btn_ver = _encontrar_por_data(card, "dash_calendario_ver_completo")
    assert btn_ver is not None
    _disparar_click(btn_ver)
    assert page.navigated[-1] == "/analises"


# =============================================================================
# 2. DESKTOP & MOBILE — DARK & LIGHT + ANTI-GRAY-BOX + GUARDRAILS
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("largura", [1280.0, 390.0])
def test_analises_renderiza_desktop_e_mobile_dark_e_light_sem_gray_box(monkeypatch, is_dark, largura):
    _mock_db_analises(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=largura, is_dark=is_dark, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)

    _auditar_anti_gray_box(view, f"analises[w={largura}|dark={is_dark}]")

    textos = " | ".join(_extrair_textos(view))
    assert "Análises" in textos
    # Guardrails: NUNCA incluir Balanço 6 Meses ou Empréstimos & Reembolsos
    assert "Balanço 6 Meses" not in textos
    assert "Empréstimos & Reembolsos" not in textos
    # Guardrail PT-BR: zero meses em inglês
    for en_word in ("January", "February", "April", "August", "October", "December", "Monday", "Wednesday"):
        assert en_word not in textos


# =============================================================================
# 3. BLINDAGEM RECOLHIDA POR PADRÃO + EXPANSÃO / RECOLHIMENTO
# =============================================================================

def test_blindagem_inicia_recolhida_e_expande_janelas_ao_clicar(monkeypatch):
    _mock_db_analises(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=1280.0, is_dark=True, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)

    body_antes = _encontrar_por_data(view, "analises_blindagem_body")
    assert body_antes is not None and body_antes.visible is False
    assert "Ver janelas" in " | ".join(_extrair_textos(_encontrar_por_data(view, "analises_blindagem_toggle")))

    # Expande
    _disparar_click(_encontrar_por_data(view, "analises_blindagem_toggle"))
    body_depois = _encontrar_por_data(view, "analises_blindagem_body")
    assert body_depois is not None and body_depois.visible is True
    textos_body = " | ".join(_extrair_textos(body_depois))
    assert "SOBRA PROJETADA" in textos_body
    assert "TETO SEGURO P/ GASTAR" in textos_body
    assert "SOBRA FALSA / RETIDA" in textos_body
    assert "Pior Trecho" in textos_body
    assert "Recolher" in " | ".join(_extrair_textos(_encontrar_por_data(view, "analises_blindagem_toggle")))


# =============================================================================
# 4. COMPARAÇÃO MÊS VS MÊS, SEM COMPARAÇÃO, CURVA E DRILL-DOWNS
# =============================================================================

def test_comparacao_curva_sem_comparacao_e_drilldowns_desktop(monkeypatch):
    calls = _mock_db_analises(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=1280.0, is_dark=True, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)

    # Control Bar sem texto auxiliar extra ao lado do dropdown
    cbar = _encontrar_por_data(view, "analises_control_bar")
    assert cbar is not None
    cbar_txts = " | ".join(_extrair_textos(cbar))
    assert "Modo de Cálculo:" in cbar_txts
    assert "Comparar com:" in cbar_txts
    assert "Modo Isolado:" not in cbar_txts

    # Troca para Curva vs Nov/26 -> renderiza LineChart com altura finita
    btn_curva = _encontrar_por_data(view, "analises_cal_modo_curva")
    assert btn_curva is not None
    _disparar_click(btn_curva)
    assert _encontrar_por_data(view, "analises_curva_container") is not None
    _auditar_anti_gray_box(view, "analises_curva_ativa")

    # Seleciona "Sem comparação" -> oculta badge e aba Curva graciosamente
    dd = _encontrar_por_data(view, "analises_dropdown_comparacao")
    assert dd is not None and callable(dd.on_select)
    dd.on_select(type("Ev", (), {"data": "nenhum", "control": dd})())
    assert _encontrar_por_data(view, "analises_cal_modo_curva") is None
    assert _encontrar_por_data(view, "analises_cal_badge_comp") is None

    # Troca Movimento Puro -> Com Saldo
    _disparar_click(_encontrar_por_data(view, "analises_btn_modo_com_saldo"))
    assert any(m == "com_saldo" for _, m in calls["recalcular"])

    # Drill-downs KPIs
    _disparar_click(_encontrar_por_data(view, "analises_kpi_receitas"))
    assert "preset=receitas" in page.navigated[-1]
    _disparar_click(_encontrar_por_data(view, "analises_kpi_despesas"))
    assert "preset=despesas" in page.navigated[-1]
    _disparar_click(_encontrar_por_data(view, "analises_kpi_resultado"))
    assert "view=extrato_geral" in page.navigated[-1]

    # Raio-X Categorias: accordion inline + Ver tudo ›
    item_ali = _encontrar_por_data(view, "analises_cat_item_cat-ali")
    assert item_ali is not None
    _disparar_click(item_ali)
    acc = _encontrar_por_data(view, "analises_cat_accordion_cat-ali")
    assert acc is not None
    acc_txts = " | ".join(_extrair_textos(acc))
    assert "Mercado" in acc_txts and "Restaurante" in acc_txts
    _disparar_click(_encontrar_por_data(view, "analises_cat_ver_tudo_cat-ali"))
    assert "cat=cat-ali" in page.navigated[-1]

    # Raio-X Crédito: filtra cartão zerado + drill-downs
    assert _encontrar_por_data(view, "analises_credito_card_card-1") is not None
    assert _encontrar_por_data(view, "analises_credito_card_card-zero") is None
    _disparar_click(_encontrar_por_data(view, "analises_credito_ver_todos"))
    assert "view=cartoes_parcelas" in page.navigated[-1]
    _disparar_click(_encontrar_por_data(view, "analises_credito_card_card-1"))
    assert "cartao=card-1" in page.navigated[-1]

    # 6 Potes: Ajustar metas e drill-down pote
    _disparar_click(_encontrar_por_data(view, "analises_potes_ajustar_metas"))
    assert page.navigated[-1] == "/configuracoes?aba=potes"
    _disparar_click(_encontrar_por_data(view, "analises_pote_card_pote-1"))
    assert "pote=pote-1" in page.navigated[-1]


# =============================================================================
# 5. MARCADOR VERTICAL "HOJE" NOS 6 POTES (DARK / LIGHT / PASSADO / FUTURO)
# =============================================================================

@pytest.mark.parametrize(
    "mes_view,is_dark,espera_marcador,cor_esperada,subtitulo_esperado",
    [
        ((2026, 12), True, True, "#FFFFFF", "Comparado ao ritmo do mês"),
        ((2026, 12), False, True, "#0F172A", "Comparado ao ritmo do mês"),
        ((2026, 11), True, False, None, "Mês encerrado"),
        ((2027, 1), False, False, None, "Mês futuro"),
    ],
)
def test_marcador_hoje_seis_potes_tema_e_temporalidade(
    monkeypatch, mes_view, is_dark, espera_marcador, cor_esperada, subtitulo_esperado
):
    _mock_db_analises(monkeypatch, hoje_fixo=date(2026, 12, 16))
    a_v, m_v = mes_view
    page = _FakePage(width=1280.0, is_dark=is_dark, route="/analises")
    _set_mes(page, a_v, m_v)
    view = cal_view.criar_view_analises(page)

    card_potes = _encontrar_por_data(view, "analises_card_seis_potes")
    assert card_potes is not None
    assert subtitulo_esperado in " | ".join(_extrair_textos(card_potes))

    markers = _encontrar_todos_por_data(card_potes, "analises_pote_hoje_marker")
    if espera_marcador:
        assert len(markers) == 6
        assert all(str(m.bgcolor).upper() == cor_esperada for m in markers)
    else:
        assert len(markers) == 0


# =============================================================================
# 6. DAY DETAILS MODAL + PREFILL + AÇÕES RÁPIDAS + MOBILE 2 ABAS + PRIVACIDADE
# =============================================================================

def test_day_details_modal_acoes_rapidas_e_lancar_prefill(monkeypatch):
    calls = _mock_db_analises(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=1280.0, is_dark=True, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)

    # Dia 16 é o dia padrão (hoje_fixo) -> clica Ver detalhes
    _disparar_click(_encontrar_por_data(view, "analises_btn_ver_detalhes"))
    assert len(page.overlay) >= 1
    dlg = page.overlay[-1]
    assert isinstance(dlg, ft.AlertDialog)
    _auditar_anti_gray_box(dlg.content, "day_details_modal_desktop")
    dlg_txts = " | ".join(_extrair_textos(dlg.content))
    assert "16 de Dezembro, 2026" in dlg_txts
    assert "Supermercado Atacadão" in dlg_txts
    # Badge delta ▲/▼ presente no Checkpoint Strip do Modal de Dia
    delta_badge_modal = _encontrar_por_data(dlg.content, "analises_day_modal_delta_badge")
    assert delta_badge_modal is not None
    assert any(sym in " | ".join(_extrair_textos(delta_badge_modal)) for sym in ("▲", "▼", "="))

    # Toggle Pago em lançamento de débito (funciona)
    btn_pago = _encontrar_por_data(dlg.content, "analises_day_toggle_pago_l-ali-2026-12")
    assert btn_pago is not None
    _disparar_click(btn_pago)
    assert len(calls["atualizar"]) == 1 and calls["atualizar"][0][1]["status"] == "Pago"

    # Reabre modal -> clica "+ Lançar" -> prefill com data=2026-12-16
    _disparar_click(_encontrar_por_data(view, "analises_btn_ver_detalhes"))
    dlg2 = page.overlay[-1]
    _disparar_click(_encontrar_por_data(dlg2.content, "analises_day_modal_lancar"))
    assert calls["abrir_lancamento"][-1]["prefill"] == {"data": "2026-12-16"}


def test_mobile_segmented_2_abas_comparacao_e_privacidade(monkeypatch):
    _mock_db_analises(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=390.0, is_dark=False, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)

    # Aba 1 (Calendário) ativa por padrão: Calendário + Dia Selecionado + Blindagem + Próximas Despesas
    assert _encontrar_por_data(view, "analises_mobile_hero") is not None
    assert _encontrar_por_data(view, "analises_card_calendario") is not None
    assert _encontrar_por_data(view, "analises_mobile_selected_day_card") is not None
    assert _encontrar_por_data(view, "analises_blindagem_banner") is not None
    assert _encontrar_por_data(view, "analises_mobile_proximas_card") is not None
    assert _encontrar_por_data(view, "analises_card_raio_x_categorias") is None
    assert _encontrar_por_data(view, "analises_card_raio_x_credito") is None

    # Troca para Aba 2 (Gráficos): Raio-X Categorias (Donut) + 6 Potes + Raio-X do Crédito
    _disparar_click(_encontrar_por_data(view, "analises_mobile_tab_graficos"))
    assert _encontrar_por_data(view, "analises_card_raio_x_categorias") is not None
    assert _encontrar_por_data(view, "analises_card_seis_potes") is not None
    assert _encontrar_por_data(view, "analises_card_raio_x_credito") is not None
    assert any(isinstance(c, cv.Canvas) for c in _percorrer(view))
    _auditar_anti_gray_box(view, "analises_mobile_tab_graficos_light")

    # Abre picker de comparação pelo botão cyan no Hero
    _disparar_click(_encontrar_por_data(view, "analises_mobile_btn_comparar"))
    assert any(isinstance(o, ft.BottomSheet) for o in page.overlay)

    # Ativa modo privacidade -> mascara valores
    _disparar_click(_encontrar_por_data(view, "mobile_btn_privacidade"))
    assert _encontrar_por_data(view, "analises_mobile_hero_valor").value == "R$ ••••"


def test_subcategorias_preserva_delta_mom_e_query_params_mes_ano(monkeypatch):
    _mock_db_analises(monkeypatch, hoje_fixo=date(2026, 12, 16))

    # 1) Query params `/analises?mes=10&ano=2026` via router._build_analises
    defn, match = router.resolver_rota("/analises?mes=10&ano=2026", logado=True)
    assert defn is not None and match.query.get("mes") == "10" and match.query.get("ano") == "2026"
    page_q = _FakePage(width=1280.0, is_dark=True, route="/analises?mes=10&ano=2026")
    _set_mes(page_q, 2026, 12)  # sessão estava em Dezembro, mas query deve prevalecer!
    view_q = defn.builder(page_q, match)
    st_q = view_q._analises_state_ref[0]
    assert st_q.mes_principal == (2026, 10)
    est_pos = periodo.obter_estado_periodo_atual(page_q)
    assert est_pos["mes"] == 10 and est_pos["ano"] == 2026
    assert "Outubro 2026" in " | ".join(_extrair_textos(view_q))

    # 2) Modo `Subcategorias` no Raio-X preserva badges de delta MoM
    page = _FakePage(width=1280.0, is_dark=True, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)
    btn_sub = _encontrar_por_data(view, "analises_cat_modo_subcategorias")
    assert btn_sub is not None
    _disparar_click(btn_sub)
    card_cat = _encontrar_por_data(view, "analises_card_raio_x_categorias")
    assert card_cat is not None
    cat_txts = " | ".join(_extrair_textos(card_cat))
    assert "Mercado" in cat_txts
    assert "vs Nov/26" in cat_txts and any(sym in cat_txts for sym in ("▲", "▼"))
    _auditar_anti_gray_box(view, "analises_subcategorias_mom")


# =============================================================================
# 7. AUDITORIA ESTÁTICA: ZERO #RRGGBBAA E EXTREMOS DE BARRAS (0%, 100%, NEGATIVO)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_extremos_graficos_e_zero_hex8_nos_modulos_analises(is_dark):
    # Barra À vista vs Parcelado nos extremos: 0/0, 100/0, 0/100
    for av, pc in ((0.0, 0.0), (500.0, 0.0), (0.0, 500.0), (300.0, 700.0)):
        barra = acharts.construir_barra_avista_parcelado(av, pc, page_ou_dark=is_dark)
        _auditar_anti_gray_box(barra, f"barra_mix[{av}/{pc}|dark={is_dark}]")

    # Curva vazia, negativa, zerada
    for s_at, s_cp in (([], []), ([{"dia": 1, "saldo_acum": 0.0}], []), ([{"dia": 1, "saldo_acum": -500.0}, {"dia": 15, "saldo_acum": -1200.0}], [{"dia": 1, "saldo_acum": 200.0}])):
        curva = acharts.construir_grafico_curva_comparativa(
            s_at, s_cp, rotulo_atual="Dez/26", rotulo_comp="Nov/26", page_ou_dark=is_dark
        )
        _auditar_anti_gray_box(curva, f"curva_extremo[dark={is_dark}]")

    # Zero hex-8 literal nos arquivos novos/modificados de Análises
    root = pathlib.Path(__file__).resolve().parent.parent
    pat_hex8 = re.compile(r'["\']#[0-9a-fA-F]{8}["\']')
    for rel in (
        "views/widgets/analises_charts.py",
        "views/widgets/analises_ui.py",
        "views/calendario_view.py",
    ):
        p = root / rel
        for ln, txt in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            assert not pat_hex8.search(txt), f"Hex-8 encontrado em {rel}:{ln}: {txt.strip()}"
