"""
=============================================================================
Suíte de QA & Verificação — Redesign Dashboard Desktop ("Modo Essencial Desktop")
=============================================================================
Cobre obrigatoriamente:
1. Auditoria recursiva Anti-Gray-Box (Flet 1.0.1 / Flutter) na árvore completa
   do Dashboard Desktop e do Shell Desktop (Dark & Light Mode) nos 3 estados:
   - Cenário real completo (Dezembro/2026 com DemBox negativa -R$ 74,00);
   - Usuário zerado / mês vazio (entradas=0, despesas=0, sem faturas/DemBoxes);
   - Usuário com saldo negativo (livre_gastar < 0 e saldo < 0).
2. Design Tokens Stitch (Dark & Light, incluindo WCAG AA+ #FFFFFF sobre #059669).
3. Interatividade real:
   - Carrossel de Mini-Dashboards (< / >) pelos 3 slides;
   - Categorias do Mês (Despesas | Receitas) recalculando total, Donut e lista;
   - Faturas & Contas Próximas (Próximas | Abertas);
   - Histórico Financeiro (3M | 6M | 1A);
   - Paginação DemBoxes, badges canônicas de Pote e preservação de saldo negativo;
   - Toggle de Privacidade (Olhinho -> "R$ ••••") isolado por sessão;
   - Toggle de Recolher Sidebar Desktop (224px <-> 72px) isolado por sessão.
4. Isolamento e Zero Regressão:
   - Ausência de Ritmo Diário, Ações Rápidas, Plano de Ondas e Entregador no Desktop;
   - Home Mobile (360px) 100% preservada sem regressão.
"""
from __future__ import annotations

import asyncio
from datetime import date
import math
from types import SimpleNamespace

import flet as ft
import flet.canvas as cv
import pytest

from core import storage
from core import theme as T
from core import theme_tokens as TT
from views import dashboard_view as dv
from views import shell_view
from views.widgets.desktop_kpi_strip import MASCARA_PRIVACIDADE


# =============================================================================
# INFRAESTRUTURA DE MOCKS E UTILITÁRIOS DE ÁRVORE FLET
# =============================================================================

class _FakeSession:
    def __init__(self):
        self._data: dict = {}

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        self._data[key] = value

    def remove(self, key):
        self._data.pop(key, None)

    def clear(self):
        self._data.clear()


class _FakePage:
    def __init__(self, *, web: bool = True, width: int = 1280, height: int = 800, is_dark: bool = True):
        self.web = web
        self.width = width
        self.height = height
        self.platform = ft.PagePlatform.ANDROID if width < 768 else ft.PagePlatform.WINDOWS
        self.session = _FakeSession()
        self.services = []
        self.overlay = []
        self.views = []
        self.route = "/dashboard"
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.bgcolor = T.PALETA_DARK["BG"] if is_dark else T.PALETA_LIGHT["BG"]
        self.theme = None
        self.dark_theme = None
        self.on_resize = None
        self.loop = None
        self._dialogs_abertos = []

    def update(self):
        pass

    def show_dialog(self, dlg):
        dlg.open = True
        self._dialogs_abertos.append(dlg)
        if dlg not in self.overlay:
            self.overlay.append(dlg)

    def pop_dialog(self):
        if self._dialogs_abertos:
            dlg = self._dialogs_abertos.pop()
            dlg.open = False
            if dlg in self.overlay:
                self.overlay.remove(dlg)
        elif self.overlay:
            self.overlay.pop()


def _percorrer_controles(ctrl):
    if ctrl is None:
        return
    yield ctrl
    for attr in ("content", "title", "subtitle", "leading", "trailing", "bottom_appbar", "floating_action_button"):
        filho = getattr(ctrl, attr, None)
        if isinstance(filho, ft.Control):
            yield from _percorrer_controles(filho)
    for attr_list in ("controls", "actions"):
        lista = getattr(ctrl, attr_list, None)
        if isinstance(lista, (list, tuple)):
            for c in lista:
                if isinstance(c, ft.Control):
                    yield from _percorrer_controles(c)


def _extrair_textos(ctrl) -> list[str]:
    achados: list[str] = []
    if ctrl is None:
        return achados
    if isinstance(ctrl, ft.Text) and ctrl.value is not None:
        achados.append(str(ctrl.value))
    content = getattr(ctrl, "content", None)
    if content is not None:
        if isinstance(content, str):
            achados.append(content)
        elif isinstance(content, ft.Control):
            achados.extend(_extrair_textos(content))
    for attr in ("title", "subtitle"):
        sub = getattr(ctrl, attr, None)
        if isinstance(sub, ft.Control):
            achados.extend(_extrair_textos(sub))
    for attr_list in ("controls", "actions"):
        lista = getattr(ctrl, attr_list, None)
        if isinstance(lista, (list, tuple)):
            for c in lista:
                if isinstance(c, ft.Control):
                    achados.extend(_extrair_textos(c))
    return achados


def _encontrar_por_data(raiz, data_id: str):
    for c in _percorrer_controles(raiz):
        if getattr(c, "data", None) == data_id:
            return c
    return None


def _encontrar_clicavel_por_texto(raiz, texto_alvo: str):
    encontrado = None
    for c in _percorrer_controles(raiz):
        if callable(getattr(c, "on_click", None)):
            txts = _extrair_textos(c)
            if any(texto_alvo == t.strip() for t in txts):
                encontrado = c
    if encontrado is not None:
        return encontrado
    for c in _percorrer_controles(raiz):
        if callable(getattr(c, "on_click", None)):
            if texto_alvo in " | ".join(_extrair_textos(c)):
                encontrado = c
    return encontrado


def _disparar_click(ctrl, evento=None):
    handler = getattr(ctrl, "on_click", None)
    assert callable(handler), f"Controle {ctrl!r} não possui handler on_click!"
    res = handler(evento or SimpleNamespace(control=ctrl))
    if asyncio.iscoroutine(res):
        return asyncio.run(res)
    return res


def _auditar_arvore_flet_anti_gray_box(root: ft.Control, caminho: str = "root") -> None:
    """
    Auditor recursivo estrito baseado nas 5 regras Anti-Gray-Box de regras_dembase.md:
    1) ZERO expand=True ou expand=<int> dentro de Row(wrap=True) / Column(wrap=True)
    2) ZERO expand dentro de Row/Column com scroll ativo (AUTO/ADAPTIVE/ALWAYS)
    3) ZERO expand numérico <= 0 ou float
    4) ZERO None dentro de .controls ou .actions
    5) ProgressBar.value obrigatoriamente em [0.0, 1.0] (finito) ou None
    6) Dimensões (width, height, spacing, run_spacing, border_radius numérico) finitas e >= 0
    """
    if root is None:
        raise AssertionError(f"Controle raiz None em {caminho}")

    nome_cls = type(root).__name__
    caminho_atual = f"{caminho}/{nome_cls}"

    # Regra 3: expand inválido (<= 0 ou float)
    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        if isinstance(exp, float):
            raise AssertionError(f"expand float proibido ({exp!r}) em {caminho_atual}")
        if isinstance(exp, int) and exp <= 0:
            raise AssertionError(f"expand numérico <= 0 proibido ({exp!r}) em {caminho_atual}")

    # Regra 4 (dimensões finitas e não-negativas)
    for attr_dim in ("width", "height", "spacing", "run_spacing"):
        val_dim = getattr(root, attr_dim, None)
        if isinstance(val_dim, (int, float)) and not isinstance(val_dim, bool):
            if not math.isfinite(val_dim) or val_dim < 0:
                raise AssertionError(f"{attr_dim} inválido ({val_dim!r}) em {caminho_atual}")

    br = getattr(root, "border_radius", None)
    if isinstance(br, (int, float)) and not isinstance(br, bool):
        if not math.isfinite(br) or br < 0:
            raise AssertionError(f"border_radius inválido ({br!r}) em {caminho_atual}")

    # Regra 4: ProgressBar.value clamped em [0.0, 1.0] ou None
    if isinstance(root, ft.ProgressBar):
        val_pb = getattr(root, "value", None)
        if val_pb is not None:
            if not isinstance(val_pb, (int, float)) or isinstance(val_pb, bool):
                raise AssertionError(f"ProgressBar.value não-numérico ({val_pb!r}) em {caminho_atual}")
            if not math.isfinite(val_pb) or not (0.0 <= float(val_pb) <= 1.0):
                raise AssertionError(f"ProgressBar.value fora de [0.0, 1.0] ({val_pb!r}) em {caminho_atual}")

    # Regra 1, 2 e 5: filhos em .controls
    filhos = getattr(root, "controls", None)
    if filhos is not None:
        eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
        scroll_mode = getattr(root, "scroll", None)
        tem_scroll = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in (
            ft.ScrollMode.AUTO,
            ft.ScrollMode.ADAPTIVE,
            ft.ScrollMode.ALWAYS,
            "auto",
            "adaptive",
            "always",
        )
        for idx, filho in enumerate(filhos):
            if filho is None:
                raise AssertionError(f"None encontrado em .controls[{idx}] de {caminho_atual}")
            exp_filho = getattr(filho, "expand", None)
            exp_ativo = (isinstance(exp_filho, bool) and exp_filho) or (
                isinstance(exp_filho, (int, float)) and not isinstance(exp_filho, bool)
            )
            if eh_wrap and exp_ativo:
                raise AssertionError(
                    f"ParentDataWidget inválido: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(wrap=True) em {caminho_atual}[{idx}]"
                )
            if tem_scroll and exp_ativo:
                raise AssertionError(
                    f"Unbounded BoxConstraints: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(scroll={scroll_mode!r}) em {caminho_atual}[{idx}]"
                )
            if isinstance(filho, ft.Control):
                _auditar_arvore_flet_anti_gray_box(filho, f"{caminho_atual}[{idx}]")

    # Sub-controles em atributos únicos
    for attr_single in ("content", "title", "subtitle", "leading", "trailing", "bottom_appbar", "floating_action_button"):
        sub = getattr(root, attr_single, None)
        if isinstance(sub, ft.Control):
            _auditar_arvore_flet_anti_gray_box(sub, f"{caminho_atual}.{attr_single}")

    # Sub-controles em listas auxiliares
    for attr_list in ("actions",):
        subs = getattr(root, attr_list, None)
        if isinstance(subs, (list, tuple)):
            for idx, sub in enumerate(subs):
                if sub is None:
                    raise AssertionError(f"None encontrado em .{attr_list}[{idx}] de {caminho_atual}")
                if isinstance(sub, ft.Control):
                    _auditar_arvore_flet_anti_gray_box(sub, f"{caminho_atual}.{attr_list}[{idx}]")


# =============================================================================
# FIXTURES DE CENÁRIOS REAIS (COMPLETO DEZ/2026, ZERADO E SALDO NEGATIVO)
# =============================================================================

def _historico_12m_real() -> list[dict]:
    meses = [
        (1, 2026, "Jan/26", 4800.0, 3900.0),
        (2, 2026, "Fev/26", 5100.0, 4200.0),
        (3, 2026, "Mar/26", 4950.0, 4100.0),
        (4, 2026, "Abr/26", 5300.0, 4500.0),
        (5, 2026, "Mai/26", 5200.0, 4700.0),
        (6, 2026, "Jun/26", 5600.0, 4300.0),
        (7, 2026, "Jul/26", 5400.0, 4900.0),
        (8, 2026, "Ago/26", 5800.0, 5100.0),
        (9, 2026, "Set/26", 6100.0, 4800.0),
        (10, 2026, "Out/26", 6300.0, 5200.0),
        (11, 2026, "Nov/26", 7635.0, 7630.0),
        (12, 2026, "Dez/26", 5890.0, 3420.0),
    ]
    return [
        {"mes": m, "ano": a, "label": lbl, "receitas": r, "despesas": d, "saldo": round(r - d, 2)}
        for m, a, lbl, r, d in meses
    ]


def _estado_dezembro_2026_completo() -> dict:
    """Cenário real Dezembro/2026 com 6 potes, DemBox com saldo negativo -R$ 74,00, faturas e histórico 12M."""
    return dv.montar_estado_dashboard_desktop(
        rec=5890.0,
        desp=3420.0,
        overview={
            "receitas": 5890.0,
            "despesas": 3420.0,
            "qtd_receitas": 3,
            "qtd_despesas": 14,
            "total_faturas": 1150.50,
        },
        dados_sobra={
            "valor_livre_culpa": 1420.35,
            "teto_seguro": 1420.35,
            "teto_prazeres": 1800.0,
            "gasto_investimento": 650.0,
            "teto_investimento": 1178.0,
            "travar_pelo_pior_dia": True,
            "sugestao_guardar_pct": 20.0,
            "em_deficit": False,
            "deficit": 0.0,
        },
        r_potes_ui={
            "renda": 5890.0,
            "potes": [
                {"id": "p1", "posicao": 1, "nome": "Contas Fixas", "gasto": 1550.0, "previsto": 2061.5, "percentual": 35.0, "qtd_transacoes": 4},
                {"id": "p2", "posicao": 2, "nome": "Dia a Dia", "gasto": 720.0, "previsto": 883.5, "percentual": 15.0, "qtd_transacoes": 5},
                {"id": "p3", "posicao": 3, "nome": "Metas", "gasto": 250.0, "previsto": 589.0, "percentual": 10.0, "qtd_transacoes": 1},
                {"id": "p4", "posicao": 4, "nome": "Prazeres", "gasto": 200.0, "previsto": 1178.0, "percentual": 20.0, "qtd_transacoes": 2},
                {"id": "p5", "posicao": 5, "nome": "Evolução", "gasto": 50.0, "previsto": 294.5, "percentual": 5.0, "qtd_transacoes": 1},
                {"id": "p6", "posicao": 6, "nome": "Liberdade", "gasto": 650.0, "previsto": 883.5, "percentual": 15.0, "qtd_transacoes": 1},
            ],
        },
        ultimo_pacote={
            "despesas_por_categoria": {
                "total": 3420.0,
                "categorias": [
                    {"categoria_id": "cat-mor", "categoria": "Moradia", "total": 1550.0, "cor": "#3B82F6"},
                    {"categoria_id": "cat-ali", "categoria": "Alimentação", "total": 720.0, "cor": "#10B981"},
                    {"categoria_id": "cat-tra", "categoria": "Transporte", "total": 480.0, "cor": "#F59E0B"},
                    {"categoria_id": "cat-laz", "categoria": "Lazer", "total": 370.0, "cor": "#EC4899"},
                    {"categoria_id": "cat-sau", "categoria": "Saúde", "total": 300.0, "cor": "#A855F7"},
                ],
            },
            "receitas_por_categoria": {
                "total": 5890.0,
                "categorias": [
                    {"categoria_id": "cat-sal", "categoria": "Salário", "total": 4800.0, "cor": "#10B981"},
                    {"categoria_id": "cat-ext", "categoria": "Renda Extra", "total": 1090.0, "cor": "#06B6D4"},
                ],
            },
        },
        r_cart={
            "cartoes": [
                {
                    "id": "card-nubank",
                    "fatura_id": "fat-nubank-dez",
                    "nome": "Nubank",
                    "fatura_valor": 766.61,
                    "fatura_pago": 0.0,
                    "fatura_status": "aberta",
                    "data_vencimento": "2026-12-18",
                },
                {
                    "id": "card-itau",
                    "fatura_id": "fat-itau-dez",
                    "nome": "Itaú Click",
                    "fatura_valor": 383.89,
                    "fatura_pago": 0.0,
                    "fatura_status": "aberta",
                    "data_vencimento": "2026-12-22",
                },
            ]
        },
        pacote_cal={
            "mes": 12,
            "ano": 2026,
            "data_inicio": "2026-12-01",
            "data_fim": "2026-12-31",
            "kpis": {
                "receitas_mes": 5890.0,
                "despesas_mes": 3420.0,
                "despesas_consumo_mes": 2770.0,
                "investimentos_mes": 650.0,
                "resultado_mes": 2470.0,
                "teto_seguro": 1420.35,
                "pior_dia": "2026-12-18",
                "retido_pior_dia": 450.0,
            },
            "dias": [
                {
                    "data": "2026-12-03",
                    "dia": 3,
                    "mes": 12,
                    "ano": 2026,
                    "no_mes_atual": True,
                    "no_periodo_filtro": True,
                    "total_receitas": 0.0,
                    "total_despesas": 0.0,
                    "qtd_lancamentos": 1,
                    "lancamentos": [
                        {
                            "id": "l-moto-oleo",
                            "data": "2026-12-03",
                            "tipo": "Despesa",
                            "subtipo": "Consumo Caixinha",
                            "valor": 74.0,
                            "descricao": "Troca de óleo Moto",
                            "status": "Pago",
                            "caixinha_id": "cx-moto",
                            "caixinha_nome": "Moto",
                            "caixinha_cor": "#EC4899",
                            "neutro_caixinha": True,
                        }
                    ],
                },
                {
                    "data": "2026-12-05",
                    "dia": 5,
                    "mes": 12,
                    "ano": 2026,
                    "no_mes_atual": True,
                    "no_periodo_filtro": True,
                    "total_receitas": 4800.0,
                    "total_despesas": 1150.0,
                    "qtd_lancamentos": 2,
                    "lancamentos": [
                        {
                            "id": "l-sal",
                            "data": "2026-12-05",
                            "tipo": "Receita",
                            "valor": 4800.0,
                            "descricao": "Salário Mensal",
                            "status": "Pago",
                            "conta_nome": "Inter",
                        },
                        {
                            "id": "l-alug",
                            "data": "2026-12-15",
                            "tipo": "Despesa",
                            "valor": 1150.0,
                            "descricao": "Aluguel Apartamento",
                            "status": "Pendente",
                            "conta_nome": "Santander",
                        },
                    ],
                },
            ],
            "faturas_vencimentos": [],
            "acumulados_por_dia": {
                "2026-12-03": {"receitas_acum": 0.0, "despesas_total_acum": 0.0, "saldo_acum": 0.0, "teto_seguro_apos_dia": 1420.35},
                "2026-12-05": {"receitas_acum": 4800.0, "despesas_total_acum": 1150.0, "saldo_acum": 3650.0, "teto_seguro_apos_dia": 1420.35},
            },
        },
        r_caixinhas={
            "total_saldo": 2476.0,
            "total_guardado": 2550.0,
            "total_gasto": 474.0,
            "total_meta": 4000.0,
            "caixinhas": [
                {
                    "id": "cx-moto",
                    "nome": "Moto",
                    "pote_id": "p1",
                    "pote_nome": "Contas Fixas",
                    "cor": "#EC4899",
                    "saldo_atual": -74.0,
                    "valor_meta": 400.0,
                    "total_gasto": 74.0,
                    "valor_provisionado_periodo": 400.0,
                },
                {
                    "id": "cx-alug",
                    "nome": "Aluguel",
                    "pote_id": "p1",
                    "pote_nome": "Contas Fixas",
                    "cor": "#3B82F6",
                    "saldo_atual": 1150.0,
                    "valor_meta": 1150.0,
                    "total_gasto": 0.0,
                    "valor_provisionado_periodo": 1150.0,
                },
                {
                    "id": "cx-viagem",
                    "nome": "Viagem Férias",
                    "pote_id": "p3",
                    "pote_nome": "Metas",
                    "cor": "#A855F7",
                    "saldo_atual": 900.0,
                    "valor_meta": 1500.0,
                    "total_gasto": 0.0,
                    "valor_provisionado_periodo": 300.0,
                },
                {
                    "id": "cx-reserva",
                    "nome": "Reserva Emergência",
                    "pote_id": "p6",
                    "pote_nome": "Liberdade",
                    "cor": "#10B981",
                    "saldo_atual": 500.0,
                    "valor_meta": 950.0,
                    "total_gasto": 0.0,
                    "valor_provisionado_periodo": 500.0,
                },
            ],
        },
        historico_12m=_historico_12m_real(),
        mes=12,
        ano=2026,
        data_ini="2026-12-01",
        data_fim="2026-12-31",
    )


def _estado_zerado_vazio() -> dict:
    """Usuário novo / mês completamente vazio."""
    return dv.montar_estado_dashboard_desktop(
        rec=0.0,
        desp=0.0,
        overview={"receitas": 0.0, "despesas": 0.0, "qtd_receitas": 0, "qtd_despesas": 0, "total_faturas": 0.0},
        dados_sobra={"valor_livre_culpa": 0.0, "gasto_investimento": 0.0, "teto_investimento": 0.0},
        r_potes_ui={"renda": 0.0, "potes": []},
        ultimo_pacote={"despesas_por_categoria": {"total": 0.0, "categorias": []}, "receitas_por_categoria": {"total": 0.0, "categorias": []}},
        r_cart={"cartoes": []},
        pacote_cal={"mes": 12, "ano": 2026, "data_inicio": "2026-12-01", "data_fim": "2026-12-31", "kpis": {}, "dias": [], "faturas_vencimentos": [], "acumulados_por_dia": {}},
        r_caixinhas={"total_saldo": 0.0, "total_guardado": 0.0, "total_gasto": 0.0, "total_meta": 0.0, "caixinhas": []},
        historico_12m=[],
        mes=12,
        ano=2026,
        data_ini="2026-12-01",
        data_fim="2026-12-31",
    )


def _estado_saldo_negativo() -> dict:
    """Usuário no vermelho (despesas > receitas, livre_gastar < 0, faturas abertas, DemBox negativa)."""
    return dv.montar_estado_dashboard_desktop(
        rec=1800.0,
        desp=2950.0,
        overview={"receitas": 1800.0, "despesas": 2950.0, "qtd_receitas": 1, "qtd_despesas": 9, "total_faturas": 980.0},
        dados_sobra={
            "valor_livre_culpa": -1150.0,
            "teto_seguro": -1150.0,
            "gasto_investimento": 0.0,
            "teto_investimento": 360.0,
            "em_deficit": True,
            "deficit": 1150.0,
        },
        r_potes_ui={
            "renda": 1800.0,
            "potes": [
                {"id": "p1", "posicao": 1, "nome": "Contas Fixas", "gasto": 1950.0, "previsto": 630.0, "percentual": 35.0, "qtd_transacoes": 4},
                {"id": "p2", "posicao": 2, "nome": "Dia a Dia", "gasto": 1000.0, "previsto": 270.0, "percentual": 15.0, "qtd_transacoes": 5},
            ],
        },
        ultimo_pacote={
            "despesas_por_categoria": {
                "total": 2950.0,
                "categorias": [
                    {"categoria_id": "cat-mor", "categoria": "Moradia", "total": 1950.0},
                    {"categoria_id": "cat-ali", "categoria": "Alimentação", "total": 1000.0},
                ],
            },
            "receitas_por_categoria": {
                "total": 1800.0,
                "categorias": [{"categoria_id": "cat-sal", "categoria": "Salário", "total": 1800.0}],
            },
        },
        r_cart={
            "cartoes": [
                {"id": "c1", "fatura_id": "f1", "nome": "Santander", "fatura_valor": 980.0, "fatura_pago": 0.0, "fatura_status": "aberta", "data_vencimento": "2026-12-10"}
            ]
        },
        pacote_cal={"mes": 12, "ano": 2026, "data_inicio": "2026-12-01", "data_fim": "2026-12-31", "kpis": {"receitas_mes": 1800.0, "despesas_mes": 2950.0, "resultado_mes": -1150.0, "teto_seguro": -1150.0}, "dias": [], "faturas_vencimentos": [], "acumulados_por_dia": {}},
        r_caixinhas={
            "total_saldo": -250.0,
            "total_guardado": 0.0,
            "total_gasto": 250.0,
            "total_meta": 500.0,
            "caixinhas": [
                {"id": "cx-neg", "nome": "Oficina", "pote_id": "p2", "pote_nome": "Dia a Dia", "saldo_atual": -250.0, "valor_meta": 500.0, "total_gasto": 250.0}
            ],
        },
        historico_12m=[
            {"mes": 10, "ano": 2026, "label": "Out/26", "receitas": 1800.0, "despesas": 2200.0, "saldo": -400.0},
            {"mes": 11, "ano": 2026, "label": "Nov/26", "receitas": 1800.0, "despesas": 2400.0, "saldo": -600.0},
            {"mes": 12, "ano": 2026, "label": "Dez/26", "receitas": 1800.0, "despesas": 2950.0, "saldo": -1150.0},
        ],
        mes=12,
        ano=2026,
        data_ini="2026-12-01",
        data_fim="2026-12-31",
    )


# =============================================================================
# 1. DESIGN TOKENS DARK & LIGHT (STITCH)
# =============================================================================

def test_tokens_desktop_dark_e_light_stitch():
    tk_dark = T.get_desktop_tokens(True)
    tk_light = T.get_desktop_tokens(False)

    # Re-export em theme_tokens.py
    assert TT.get_desktop_tokens(True)["surface"] == "#0B0F17"
    assert TT.get_theme_tokens(False)["surface"] == "#F4F6F9"

    # Dark Mode Stitch
    assert tk_dark["surface"] == "#0B0F17"
    assert tk_dark["surface_container"] == "#141B26"
    assert tk_dark["surface_container_high"] == "#1C2534"
    assert tk_dark["outline"] == "#222D3D"
    assert tk_dark["on_surface"] == "#F3F4F6"
    assert tk_dark["on_surface_variant"] == "#9CA3AF"
    assert tk_dark["primary"] == "#10B981"
    assert tk_dark["on_primary"] == "#052E1E"
    assert tk_dark["secondary"] == "#F59E0B"
    assert tk_dark["error"] == "#EF4444"

    # Light Mode Stitch (incluindo contraste WCAG AA+ #FFFFFF sobre #059669)
    assert tk_light["surface"] == "#F4F6F9"
    assert tk_light["surface_container"] == "#FFFFFF"
    assert tk_light["surface_container_high"] == "#F1F5F9"
    assert tk_light["outline"] == "#E5E7EB"
    assert tk_light["on_surface"] == "#0F172A"
    assert tk_light["primary"] == "#059669"
    assert tk_light["on_primary"] == "#FFFFFF"
    assert tk_light["secondary"] == "#D97706"
    assert tk_light["error"] == "#DC2626"
    assert tk_light["pot_pink_pill"] == "#DB2777"
    assert tk_light["font_family"] == "Plus Jakarta Sans"


# =============================================================================
# 2. AUDITORIA RECURSIVA ANTI-GRAY-BOX (DARK/LIGHT x COMPLETO/VAZIO/NEGATIVO)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
@pytest.mark.parametrize(
    "cenario_nome,estado_fn",
    [
        ("dez_2026_completo", _estado_dezembro_2026_completo),
        ("usuario_zerado_vazio", _estado_zerado_vazio),
        ("saldo_negativo", _estado_saldo_negativo),
    ],
)
def test_auditoria_anti_gray_box_dashboard_desktop_completa(is_dark: bool, cenario_nome: str, estado_fn):
    page = _FakePage(web=True, width=1280, height=800, is_dark=is_dark)
    estado = estado_fn()
    tk = T.get_desktop_tokens(is_dark)

    dash = dv.construir_dashboard_desktop(
        page,
        estado,
        privacy_hidden=False,
        is_dark=is_dark,
        tokens=tk,
    )
    assert isinstance(dash, ft.Container)
    assert dash.data == "desktop_dashboard_root"

    # Auditoria recursiva na árvore completa do Dashboard Desktop
    _auditar_arvore_flet_anti_gray_box(dash, f"dashboard[{cenario_nome}|dark={is_dark}]")

    # Também valida com privacy_hidden=True
    dash_priv = dv.construir_dashboard_desktop(
        page,
        estado,
        privacy_hidden=True,
        is_dark=is_dark,
        tokens=tk,
    )
    _auditar_arvore_flet_anti_gray_box(dash_priv, f"dashboard_priv[{cenario_nome}|dark={is_dark}]")


@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
@pytest.mark.parametrize("collapsed", [False, True], ids=["expanded_224", "collapsed_72"])
def test_auditoria_anti_gray_box_shell_desktop(monkeypatch, is_dark: bool, collapsed: bool):
    import services.supabase_client as db

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson Silva"})
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)

    page = _FakePage(web=True, width=1280, height=800, is_dark=is_dark)
    storage.salvar_sidebar_recolhida_sync(page, collapsed)

    estado = _estado_dezembro_2026_completo()
    dash = dv.construir_dashboard_desktop(page, estado, is_dark=is_dark, tokens=T.get_desktop_tokens(is_dark))
    view = shell_view.criar_shell(page, rota_ativa="/dashboard", conteudo=dash)

    _auditar_arvore_flet_anti_gray_box(view, f"shell_desktop[dark={is_dark}|collapsed={collapsed}]")


# =============================================================================
# 3. INTERATIVIDADE DOS COMPONENTES DESKTOP
# =============================================================================

def test_carrossel_mini_dashboards_alterna_2_slides_e_card_fixo_caixa_livre():
    page = _FakePage(width=1280, height=800, is_dark=True)
    estado = _estado_dezembro_2026_completo()
    dash = dv.construir_dashboard_desktop(page, estado, is_dark=True)
    carrossel = dash.carousel_card
    caixa_livre = dash.caixa_livre_card
    assert carrossel is not None
    assert caixa_livre is not None

    # Card fixo Caixa Livre / Prazeres na coluna esquerda
    txts_cl = " | ".join(_extrair_textos(caixa_livre))
    assert "Caixa Livre / Prazeres" in txts_cl
    assert "Ver detalhes ›" in txts_cl
    assert "Já gasto:" in txts_cl
    _auditar_arvore_flet_anti_gray_box(caixa_livre, "caixa_livre_prazeres_card")

    # Slide 0 inicial: Meta Guardar (Liberdade)
    assert carrossel.slide_index == 0
    titulo_0 = carrossel.slide_title
    assert "Meta" in titulo_0 or "Guardar" in titulo_0 or "Liberdade" in titulo_0
    _auditar_arvore_flet_anti_gray_box(carrossel, "carousel_slide_0")

    # Avançar para Slide 1: Pendências & Alertas
    carrossel.next_slide()
    assert carrossel.slide_index == 1
    titulo_1 = carrossel.slide_title
    assert titulo_1 != titulo_0
    assert "Pendências" in titulo_1 or "Alertas" in titulo_1
    _auditar_arvore_flet_anti_gray_box(carrossel, "carousel_slide_1")

    # Wrap-around de 1 -> 0 (2 slides apenas)
    carrossel.next_slide()
    assert carrossel.slide_index == 0

    # Voltar via prev_slide 0 -> 1 -> 0
    carrossel.prev_slide()
    assert carrossel.slide_index == 1
    carrossel.prev_slide()
    assert carrossel.slide_index == 0


def test_categorias_mes_alterna_despesas_e_receitas_recalculando_donut_e_lista():
    page = _FakePage(width=1280, height=800, is_dark=True)
    estado = _estado_dezembro_2026_completo()
    dash = dv.construir_dashboard_desktop(page, estado, is_dark=True)
    cat_card = dash.categorias_card
    assert cat_card is not None

    # Inicial: Despesas
    assert cat_card.modo_ativo == "despesas"
    assert cat_card.total_ativo == pytest.approx(3420.0)
    nomes_desp = [c.get("categoria") or c.get("nome") for c in cat_card.categorias_visiveis]
    assert "Moradia" in nomes_desp
    assert "Alimentação" in nomes_desp
    assert "Salário" not in nomes_desp

    # Deve conter Canvas nativo Flet 1.0.1 para o Donut
    canvases = [c for c in _percorrer_controles(cat_card) if isinstance(c, cv.Canvas)]
    assert len(canvases) >= 1
    shapes_desp = len(canvases[0].shapes or [])
    assert shapes_desp >= 5

    # Alternar para Receitas via clique na aba "Receitas"
    btn_receitas = _encontrar_clicavel_por_texto(cat_card, "Receitas")
    assert btn_receitas is not None
    _disparar_click(btn_receitas)

    assert cat_card.modo_ativo == "receitas"
    assert cat_card.total_ativo == pytest.approx(5890.0)
    nomes_rec = [c.get("categoria") or c.get("nome") for c in cat_card.categorias_visiveis]
    assert "Salário" in nomes_rec
    assert "Renda Extra" in nomes_rec
    assert "Moradia" not in nomes_rec

    txts_rec = " | ".join(_extrair_textos(cat_card))
    assert "5.890" in txts_rec
    _auditar_arvore_flet_anti_gray_box(cat_card, "categorias_receitas")

    # Voltar para Despesas via clique
    btn_despesas = _encontrar_clicavel_por_texto(cat_card, "Despesas")
    assert btn_despesas is not None
    _disparar_click(btn_despesas)
    assert cat_card.modo_ativo == "despesas"
    assert cat_card.total_ativo == pytest.approx(3420.0)


def test_faturas_contas_alterna_proximas_e_abertas():
    page = _FakePage(width=1280, height=800, is_dark=True)
    estado = _estado_dezembro_2026_completo()
    dash = dv.construir_dashboard_desktop(page, estado, is_dark=True)
    fat_card = dash.faturas_card
    assert fat_card is not None

    assert fat_card.aba_ativa == "proximas"
    qtd_prox = len(fat_card.itens_visiveis)
    assert qtd_prox >= 2  # faturas + Aluguel pendente

    btn_abertas = _encontrar_clicavel_por_texto(fat_card, "Abertas")
    assert btn_abertas is not None
    _disparar_click(btn_abertas)

    assert fat_card.aba_ativa == "abertas"
    txts_abertas = " | ".join(_extrair_textos(fat_card))
    assert "Nubank" in txts_abertas or "Itaú" in txts_abertas
    _auditar_arvore_flet_anti_gray_box(fat_card, "faturas_abertas")

    btn_prox = _encontrar_clicavel_por_texto(fat_card, "Próximas")
    assert btn_prox is not None
    _disparar_click(btn_prox)
    assert fat_card.aba_ativa == "proximas"


def test_historico_financeiro_alterna_3m_6m_1a():
    page = _FakePage(width=1280, height=800, is_dark=True)
    estado = _estado_dezembro_2026_completo()
    dash = dv.construir_dashboard_desktop(page, estado, is_dark=True)
    hist_card = dash.historico_card
    assert hist_card is not None

    # Padrão: 6M
    assert hist_card.periodo_ativo == "6M"
    assert len(hist_card.meses_visiveis) == 6

    # Alternar para 3M via clique
    btn_3m = _encontrar_clicavel_por_texto(hist_card, "3M")
    assert btn_3m is not None
    _disparar_click(btn_3m)
    assert hist_card.periodo_ativo == "3M"
    assert len(hist_card.meses_visiveis) == 3
    _auditar_arvore_flet_anti_gray_box(hist_card, "historico_3M")

    # Alternar para 1A via clique
    btn_1a = _encontrar_clicavel_por_texto(hist_card, "1A")
    assert btn_1a is not None
    _disparar_click(btn_1a)
    assert hist_card.periodo_ativo == "1A"
    assert len(hist_card.meses_visiveis) == 12
    _auditar_arvore_flet_anti_gray_box(hist_card, "historico_1A")


def test_demboxes_paginacao_badges_canonicas_e_saldo_negativo_real():
    page = _FakePage(width=1280, height=800, is_dark=True)
    estado = _estado_dezembro_2026_completo()
    acoes: list[str] = []
    dash = dv.construir_dashboard_desktop(
        page,
        estado,
        is_dark=True,
        callbacks={
            "on_abastecer_dembox": lambda box: acoes.append(f"abastecer:{box.get('nome')}"),
            "on_gastar_dembox": lambda box: acoes.append(f"gastar:{box.get('nome')}"),
        },
    )
    box_card = dash.demboxes_card
    assert box_card is not None

    # 4 DemBoxes -> 2 páginas (3 + 1)
    assert box_card.total_paginas == 2
    assert box_card.pagina_atual == 0
    assert len(box_card.itens_pagina) == 3

    txts_p0 = " | ".join(_extrair_textos(box_card))
    # Saldo negativo real preservado (-R$ 74,00)
    assert "-R$ 74,00" in txts_p0
    # Badges canônicas obrigatórias; rótulos genéricos proibidos
    assert "Contas Fixas" in txts_p0
    assert "6 Potes" not in txts_p0
    assert "Pote Vinculado" not in txts_p0

    # Paginação -> página 1
    box_card.next_page()
    assert box_card.pagina_atual == 1
    assert len(box_card.itens_pagina) == 1
    txts_p1 = " | ".join(_extrair_textos(box_card))
    assert "Reserva Emergência" in txts_p1
    assert "Liberdade" in txts_p1
    _auditar_arvore_flet_anti_gray_box(box_card, "demboxes_page_1")


# =============================================================================
# 4. PRIVACIDADE (OLHINHO) E RECOLHER SIDEBAR (224px <-> 72px) + ISOLAMENTO
# =============================================================================

def test_privacidade_olhinho_mascara_valores_e_isola_sessoes(monkeypatch):
    import services.supabase_client as db

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson"})
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)

    page_a = _FakePage(web=True, width=1280, height=800, is_dark=True)
    page_b = _FakePage(web=True, width=1280, height=800, is_dark=True)

    assert storage.obter_modo_privacidade(page_a) is False
    assert storage.obter_modo_privacidade(page_b) is False

    eventos: list[bool] = []
    view_a = shell_view.criar_shell(
        page_a,
        rota_ativa="/dashboard",
        conteudo=ft.Text("Dash"),
        on_privacy_change=lambda oculto: eventos.append(oculto),
    )

    btn_olho = _encontrar_por_data(view_a, "desktop_btn_privacidade")
    assert btn_olho is not None

    # Clicar no olhinho oculta apenas na sessão A
    _disparar_click(btn_olho)
    assert storage.obter_modo_privacidade(page_a) is True
    assert storage.obter_modo_privacidade(page_b) is False
    assert eventos == [True]

    # Renderizar Dashboard Desktop com privacy_hidden=True mascara valores como R$ ••••
    estado = _estado_dezembro_2026_completo()
    dash_oculto = dv.construir_dashboard_desktop(page_a, estado, privacy_hidden=True, is_dark=True)
    txts = " | ".join(_extrair_textos(dash_oculto))
    assert MASCARA_PRIVACIDADE in txts
    assert "1.420,35" not in txts
    assert "5.890,00" not in txts
    assert "3.420,00" not in txts
    # Dados subjacentes permanecem intactos
    assert estado["receitas"] == 5890.0
    assert estado["despesas"] == 3420.0


def test_sidebar_desktop_recolher_alterna_224_e_72_com_isolamento(monkeypatch):
    import services.supabase_client as db

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson"})
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)

    page_a = _FakePage(web=True, width=1280, height=800, is_dark=True)
    page_b = _FakePage(web=True, width=1280, height=800, is_dark=True)

    view_a = shell_view.criar_shell(page_a, rota_ativa="/dashboard", conteudo=ft.Text("Dash A"))
    view_b = shell_view.criar_shell(page_b, rota_ativa="/dashboard", conteudo=ft.Text("Dash B"))

    sb_a = _encontrar_por_data(view_a, "desktop_sidebar")
    sb_b = _encontrar_por_data(view_b, "desktop_sidebar")
    btn_toggle_a = _encontrar_por_data(view_a, "desktop_sidebar_toggle")

    assert sb_a is not None and sb_b is not None and btn_toggle_a is not None
    assert sb_a.width == 224
    assert sb_b.width == 224

    # Recolher na sessão A -> 72px; sessão B permanece 224px
    _disparar_click(btn_toggle_a)
    assert sb_a.width == 72
    assert storage.obter_sidebar_recolhida(page_a) is True
    assert sb_b.width == 224
    assert storage.obter_sidebar_recolhida(page_b) is False

    # Expandir novamente na sessão A -> 224px
    _disparar_click(btn_toggle_a)
    assert sb_a.width == 224
    assert storage.obter_sidebar_recolhida(page_a) is False


# =============================================================================
# 5. EXCLUSÃO DE BLOCOS FORA DO ESCOPO E ZERO REGRESSÃO NA HOME MOBILE
# =============================================================================

def test_dashboard_desktop_nao_exibe_ritmo_acoes_ondas_nem_entregador_por_padrao():
    page = _FakePage(width=1280, height=800, is_dark=True)
    estado = _estado_dezembro_2026_completo()
    dash = dv.construir_dashboard_desktop(page, estado, is_dark=True)
    txts = " | ".join(_extrair_textos(dash))

    for proibido in ("Ritmo Diário", "Ações Rápidas", "Plano de Ondas", "Entregador"):
        assert proibido not in txts, f"Bloco proibido '{proibido}' apareceu no Dashboard Desktop!"

    # Rodapé "Gerenciar tela inicial" presente
    assert "Gerenciar tela inicial" in txts


def test_home_mobile_360px_zero_regressao(monkeypatch):
    import services.supabase_client as db

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson"})
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)

    page_m = _FakePage(web=True, width=360, height=780, is_dark=True)
    view_m = shell_view.criar_shell(page_m, rota_ativa="/dashboard", conteudo=ft.Text("Home Mobile"))

    assert _encontrar_por_data(view_m, "topbar_mobile") is not None
    assert _encontrar_por_data(view_m, "topbar_desktop") is None
    assert _encontrar_por_data(view_m, "desktop_sidebar") is None
    assert view_m.bottom_appbar is not None
    assert view_m.floating_action_button is not None
    _auditar_arvore_flet_anti_gray_box(view_m, "shell_mobile_360")


# =============================================================================
# 6. HOTFIX + POLIMENTO DESKTOP (BOOT HIDRATADO, RECENTES <= HOJE, SIDEBAR/TOPBAR)
# =============================================================================

def test_transacoes_recentes_exclui_datas_futuras_e_ordena_desc():
    """
    Dado hoje = 08/12/2026 com lançamentos em 04/12, 07/12, 26/12 e 30/12,
    retorna APENAS os de <= 08/12 em ordem decrescente (07/12, 04/12),
    excluindo 26/12 e 30/12 e preservando conta/cartão.
    """
    hoje_sim = date(2026, 12, 8)
    pacote_cal = {
        "dias": [
            {
                "data": "2026-12-04",
                "no_periodo_filtro": True,
                "lancamentos": [
                    {"id": "l-04", "descricao": "Mercado", "valor": 120.50, "tipo": "Despesa", "data": "2026-12-04", "conta_nome": "Itaú"},
                ],
            },
            {
                "data": "2026-12-07",
                "no_periodo_filtro": True,
                "lancamentos": [
                    {"id": "l-07", "descricao": "Restaurante", "valor": 65.00, "tipo": "Despesa", "data": "2026-12-07", "conta_nome": "Santander"},
                ],
            },
            {
                "data": "2026-12-26",
                "no_periodo_filtro": True,
                "lancamentos": [
                    {"id": "l-26", "descricao": "Seguro - Moto", "valor": 180.00, "tipo": "Despesa", "data": "2026-12-26", "conta_nome": "Santander"},
                ],
            },
            {
                "data": "2026-12-30",
                "no_periodo_filtro": True,
                "lancamentos": [
                    {"id": "l-30", "descricao": "Uber", "valor": 45.00, "tipo": "Despesa", "data": "2026-12-30", "conta_nome": "Santander"},
                ],
            },
        ]
    }
    rec = dv.extrair_transacoes_recentes_desktop(pacote_cal, None, limite=5, hoje_ref=hoje_sim)
    assert [r["id"] for r in rec] == ["l-07", "l-04"]
    assert rec[0]["data"] == "2026-12-07"
    assert rec[0]["subtitulo"] == "07/12 · Santander"
    assert rec[1]["data"] == "2026-12-04"
    assert rec[1]["subtitulo"] == "04/12 · Itaú"

    # Mês futuro sem movimentações realizadas -> lista vazia + estado amigável no card
    pacote_futuro = {
        "dias": [
            {
                "data": "2027-01-15",
                "no_periodo_filtro": True,
                "lancamentos": [
                    {"id": "l-fut", "descricao": "Aluguel", "valor": 1200.0, "tipo": "Despesa", "data": "2027-01-15", "conta_nome": "Santander"},
                ],
            }
        ]
    }
    rec_fut = dv.extrair_transacoes_recentes_desktop(pacote_futuro, None, limite=5, hoje_ref=hoje_sim)
    assert rec_fut == []

    from views.widgets.desktop_estrategico_historico import build_transacoes_recentes_card
    card_vazio = build_transacoes_recentes_card(transacoes=[], is_dark=True)
    assert "Nenhuma movimentação realizada ainda neste período." in " | ".join(_extrair_textos(card_vazio))


def test_sidebar_desktop_sem_6_potes_e_topbar_dinamica(monkeypatch):
    """
    Confirma que '6 Potes' foi removido da Sidebar Desktop e que o título
    da Top Bar acompanha dinamicamente a rota ativa (ex.: Configurações).
    """
    import services.supabase_client as db

    labels_sidebar = [i["label"] for i in shell_view._NAV_ITEMS]
    assert "6 Potes" not in labels_sidebar
    assert labels_sidebar == [
        "Início",
        "Contas & Cartões",
        "DemBoxes",
        "Investimentos",
        "Plano de Ondas",
        "Análises",
        "Relatórios",
    ]

    assert shell_view.resolver_titulo_topbar_desktop("/dashboard", nome_curto="Denilson") == "Olá, Denilson!"
    assert shell_view.resolver_titulo_topbar_desktop("/configuracoes", nome_curto="Denilson") == "Configurações"
    assert shell_view.resolver_titulo_topbar_desktop("/configuracoes?aba=potes", nome_curto="Denilson") == "Configurações"
    assert shell_view.resolver_titulo_topbar_desktop("/caixinhas", nome_curto="Denilson") == "DemBoxes"
    assert shell_view.resolver_titulo_topbar_desktop("/ondas", nome_curto="Denilson") == "Plano de Ondas"
    assert shell_view.resolver_titulo_topbar_desktop("/contas-cartoes", nome_curto="Denilson") == "Contas & Cartões"
    assert shell_view.resolver_titulo_topbar_desktop("/contas", nome_curto="Denilson") == "Contas & Cartões"
    assert shell_view.resolver_titulo_topbar_desktop("/cartoes", nome_curto="Denilson") == "Contas & Cartões"
    assert shell_view.resolver_titulo_topbar_desktop("/calendario", nome_curto="Denilson") == "Análises"
    assert shell_view.resolver_titulo_topbar_desktop("/analises", nome_curto="Denilson") == "Análises"
    assert shell_view.resolver_titulo_topbar_desktop("/relatorios", nome_curto="Denilson") == "Relatórios & Auditoria"

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson"})
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)

    page = _FakePage(web=True, width=1280, height=800, is_dark=True)
    view_cfg = shell_view.criar_shell(page, rota_ativa="/configuracoes", conteudo=ft.Text("Config"))
    topbar_title = _encontrar_por_data(view_cfg, "desktop_topbar_greeting")
    assert topbar_title is not None
    assert topbar_title.value == "Configurações"
    _auditar_arvore_flet_anti_gray_box(view_cfg, "shell_config_desktop")


def test_seis_potes_exibe_rodape_resumo_sem_gray_box():
    """Confirma que o card Seus 6 Potes exibe o rodapé de resumo e passa no validador Anti-Gray-Box."""
    page = _FakePage(width=1280, height=800, is_dark=True)
    estado = _estado_dezembro_2026_completo()
    dash = dv.construir_dashboard_desktop(page, estado, is_dark=True)
    txts = " | ".join(_extrair_textos(dash.potes_card))
    assert "Base do mês:" in txts
    assert "Comprometido:" in txts
    _auditar_arvore_flet_anti_gray_box(dash.potes_card, "seis_potes_com_rodape")


def test_dashboard_desktop_boot_hidratado_nao_inicia_zerado(monkeypatch):
    """
    Na primeira carga de `criar_view_dashboard` em Desktop com usuário autenticado
    e dados reais mockados, os KPIs já renderizam hidratados (receitas > 0, despesas > 0),
    nunca presos em R$ 0,00.
    """
    import services.supabase_client as db

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson"})
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)
    monkeypatch.setattr(
        db,
        "obter_dashboard_periodo",
        lambda di, df: {
            "overview": {"receitas": 4200.0, "despesas": 1850.0, "total_faturas": 614.95, "qtd_receitas": 3, "qtd_despesas": 12},
            "despesas_por_categoria": {"categorias": [{"categoria": "Moradia", "total": 1200.0}]},
            "receitas_por_categoria": {"categorias": [{"categoria": "Salário", "total": 4200.0}]},
            "frequencia_diaria": [],
        },
    )
    monkeypatch.setattr(db, "obter_resumo_caixinhas", lambda *a, **kw: {"caixinhas": [], "demboxes": []})
    monkeypatch.setattr(db, "obter_balanco_6_meses", lambda *a, **kw: [])
    monkeypatch.setattr(db, "obter_resumo_cartoes", lambda *a, **kw: {"cartoes": [], "total_faturas_mes": 614.95})
    monkeypatch.setattr(db, "obter_resumo_potes", lambda *a, **kw: {"total_gasto": 1850.0, "potes": _estado_dezembro_2026_completo()["potes"]})
    monkeypatch.setattr(db, "obter_calendario_financeiro_mes", lambda *a, **kw: {"dias": [], "kpis": {}, "saldo_contas_consolidado": 398.85})
    monkeypatch.setattr(db, "recalcular_modo_calendario", lambda *a, **kw: None)
    monkeypatch.setattr(db, "obter_saldo_consolidado_contas", lambda *a, **kw: 398.85)

    page = _FakePage(web=False, width=1280, height=800, is_dark=True)
    view = dv.criar_view_dashboard(page)
    txts = " | ".join(_extrair_textos(view))

    assert "4.200,00" in txts
    assert "1.850,00" in txts
    assert _encontrar_por_data(view, "desktop_loading_banner") is None
    _auditar_arvore_flet_anti_gray_box(view, "dashboard_desktop_boot_hidratado")


# =============================================================================
# 7. REFINAMENTO DESKTOP — CALENDÁRIO 4 FILTROS, LAYOUT NIVELADO, PALETA, LOGO
#    E DRILL-DOWN CLICÁVEL (CATEGORIAS DO MÊS + HISTÓRICO -> RELATÓRIOS)
# =============================================================================

def _encontrar_chip_calendario(raiz, chave: str):
    for c in _percorrer_controles(raiz):
        d = getattr(c, "data", None)
        if isinstance(d, dict) and d.get("filtro_calendario") == chave:
            return c
    return None


def _encontrar_seletor_saldo_calendario(raiz, modo_id: str):
    for c in _percorrer_controles(raiz):
        d = getattr(c, "data", None)
        if isinstance(d, dict) and d.get("modo_saldo_calendario") == modo_id:
            return c
    return None


@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_calendario_4_filtros_movimento_saldo_cabecalho_1_linha_sem_heatmap_nem_teto(is_dark: bool):
    """
    Valida a reformulação do Calendário Financeiro no Dashboard Desktop:
    1) Cabeçalho em 1 única linha (`wrap=False` no Desktop);
    2) Mapa de Calor e banner 'Teto Seguro' completamente ausentes;
    3) Rodapé exibe 'Base do mês:' e 'Comprometido:' + seletor 'Movimento | Com Saldo';
    4) Desmarcar 'Cofrinhos' oculta só pílulas de DemBox mantendo Entradas/Saídas/Investimentos;
    5) Deixar só 'Cofrinhos' ativo exibe só pílulas de DemBox ocultando Entradas/Saídas/Investimentos;
    6) Alternar 'Movimento' | 'Com Saldo' alterna o modo e passa no auditor Anti-Gray-Box.
    """
    page = _FakePage(width=1280, height=800, is_dark=is_dark)
    estado = _estado_dezembro_2026_completo()
    # Injeta um lançamento de Investimento no dia 05/12 para validar os 4 filtros simultaneamente
    estado["pacote_cal"]["dias"][1]["lancamentos"].append(
        {
            "id": "l-inv-tesouro",
            "data": "2026-12-05",
            "tipo": "Despesa",
            "subtipo": "Investimento",
            "categoria_nome": "Investimento",
            "pote_posicao": 6,
            "valor": 650.0,
            "descricao": "Aporte Tesouro",
            "status": "Pago",
            "conta_nome": "Inter",
        }
    )

    dash = dv.construir_dashboard_desktop(page, estado, is_dark=is_dark, tokens=T.get_desktop_tokens(is_dark))
    cal = dash.calendario_card
    assert cal is not None

    # 1) Cabeçalho em 1 linha no Desktop (wrap=False)
    col_cal = cal.content
    assert isinstance(col_cal, ft.Column)
    cabecalho = col_cal.controls[0]
    assert isinstance(cabecalho, ft.Row)
    assert bool(getattr(cabecalho, "wrap", False)) is False

    # 2) Sem Mapa de Calor e sem banner Teto Seguro; rodapé consolidado presente
    txts_ini = " | ".join(_extrair_textos(cal))
    assert "Calendário Financeiro" in txts_ini
    assert "Mapa de Calor" not in txts_ini
    assert "Teto Seguro" not in txts_ini
    assert "Base do mês:" in txts_ini
    assert "Comprometido:" in txts_ini
    assert "Movimento" in txts_ini
    assert "Com Saldo" in txts_ini

    # Todos os 4 filtros presentes e ativos por padrão
    for chave in ("entradas", "saidas", "investimentos", "cofrinhos"):
        chip = _encontrar_chip_calendario(cal, chave)
        assert chip is not None, f"Chip '{chave}' ausente no cabeçalho do calendário"
        assert chip.data.get("ativo") is True

    def _contar_pilulas_tipo(ctrl, tipo: str) -> int:
        if tipo == "cofrinhos":
            return sum(
                1
                for c in _percorrer_controles(ctrl)
                if isinstance(c, ft.Icon) and getattr(c, "icon", None) == ft.Icons.SAVINGS_ROUNDED
            )
        return sum(
            1
            for c in _percorrer_controles(ctrl)
            if isinstance(getattr(c, "data", None), dict) and c.data.get("tipo_pilula") == tipo
        )

    # Inicialmente todos os 4 tipos de pílulas visíveis (entradas, saídas, investimentos, cofrinhos)
    assert _contar_pilulas_tipo(cal, "entradas") >= 1
    assert _contar_pilulas_tipo(cal, "saidas") >= 1
    assert _contar_pilulas_tipo(cal, "investimentos") >= 1
    assert _contar_pilulas_tipo(cal, "cofrinhos") >= 1
    assert "74" in txts_ini

    # 3) Desmarcar Cofrinhos oculta só pílulas de DemBox mantendo Entradas/Saídas/Investimentos
    chip_cof = _encontrar_chip_calendario(cal, "cofrinhos")
    _disparar_click(chip_cof)
    assert _encontrar_chip_calendario(cal, "cofrinhos").data.get("ativo") is False
    assert _contar_pilulas_tipo(cal, "cofrinhos") == 0
    assert _contar_pilulas_tipo(cal, "entradas") >= 1
    assert _contar_pilulas_tipo(cal, "saidas") >= 1
    assert _contar_pilulas_tipo(cal, "investimentos") >= 1
    _auditar_arvore_flet_anti_gray_box(cal, f"cal_sem_cofrinhos[dark={is_dark}]")

    # 4) Reativar Cofrinhos e desmarcar Entradas, Saídas e Investimentos -> exibe SÓ DemBox
    _disparar_click(_encontrar_chip_calendario(cal, "cofrinhos"))
    _disparar_click(_encontrar_chip_calendario(cal, "entradas"))
    _disparar_click(_encontrar_chip_calendario(cal, "saidas"))
    _disparar_click(_encontrar_chip_calendario(cal, "investimentos"))
    assert _contar_pilulas_tipo(cal, "cofrinhos") >= 1
    assert _contar_pilulas_tipo(cal, "entradas") == 0
    assert _contar_pilulas_tipo(cal, "saidas") == 0
    assert _contar_pilulas_tipo(cal, "investimentos") == 0
    _auditar_arvore_flet_anti_gray_box(cal, f"cal_so_cofrinhos[dark={is_dark}]")

    # 5) Alternar Movimento | Com Saldo no rodapé funciona
    btn_com_saldo = _encontrar_seletor_saldo_calendario(cal, "com_saldo")
    assert btn_com_saldo is not None
    _disparar_click(btn_com_saldo)
    assert _encontrar_seletor_saldo_calendario(cal, "com_saldo").data.get("ativo") is True
    assert storage.obter_modo_saldo_calendario(page) == "com_saldo"
    assert _contar_pilulas_tipo(cal, "saldo_acum") >= 1
    _auditar_arvore_flet_anti_gray_box(cal, f"cal_com_saldo[dark={is_dark}]")

    btn_mov = _encontrar_seletor_saldo_calendario(cal, "movimento")
    assert btn_mov is not None
    _disparar_click(btn_mov)
    assert _encontrar_seletor_saldo_calendario(cal, "movimento").data.get("ativo") is True
    assert storage.obter_modo_saldo_calendario(page) == "isolado"
    assert _contar_pilulas_tipo(cal, "saldo_acum") == 0


@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_layout_nivelado_faixa2_transacoes_recentes_e_faixa4_potes_meta_caixa_livre(is_dark: bool):
    """
    Valida o nivelamento das Faixas 2 e 4:
    - Faixa 2 (`desktop_faixa2_row`): Transações Recentes na coluna esquerda (`desktop_faixa2_operacional_col`)
      com lista de altura finita (`height > 0`) e `scroll=ft.ScrollMode.AUTO` (sem Unbounded height);
    - Faixa 4 (`desktop_faixa4_row`): Seus 6 Potes à esquerda (408px) nivelado com
      Meta: Guardar (212px) + gap (16px) + Caixa Livre / Prazeres (180px) = 408px à direita.
    """
    page = _FakePage(width=1280, height=800, is_dark=is_dark)
    estado = _estado_dezembro_2026_completo()
    # Popula 12 transações realizadas para exercitar o scroll finito na Faixa 2
    estado["transacoes_recentes"] = [
        {
            "id": f"tx-{i}",
            "descricao": f"Compra {i}",
            "valor": 45.0 + i,
            "tipo": "Despesa" if i % 3 else "Receita",
            "data": f"2026-12-{max(1, 12 - i):02d}",
            "conta_nome": "Inter",
        }
        for i in range(12)
    ]

    dash = dv.construir_dashboard_desktop(page, estado, is_dark=is_dark, tokens=T.get_desktop_tokens(is_dark))

    faixa2 = _encontrar_por_data(dash, "desktop_faixa2_row")
    faixa2_col = _encontrar_por_data(dash, "desktop_faixa2_operacional_col")
    faixa4 = _encontrar_por_data(dash, "desktop_faixa4_row")
    faixa4_col = _encontrar_por_data(dash, "desktop_faixa4_controle_col")

    assert faixa2 is not None and faixa2_col is not None
    assert faixa4 is not None and faixa4_col is not None

    # Faixa 2 contém Faturas & Contas Próximas + Transações Recentes
    txts_f2 = " | ".join(_extrair_textos(faixa2_col))
    assert "Faturas & Contas Próximas" in txts_f2
    assert "Transações Recentes" in txts_f2
    assert "Meta: Guardar" not in txts_f2

    # Lista rolável de Transações Recentes possui altura finita explícita e scroll AUTO
    scroll_cols_f2 = [
        c for c in _percorrer_controles(dash.transacoes_card)
        if isinstance(c, ft.Column) and getattr(c, "scroll", None) == ft.ScrollMode.AUTO
    ]
    assert len(scroll_cols_f2) >= 1
    assert isinstance(scroll_cols_f2[0].height, (int, float)) and scroll_cols_f2[0].height > 0

    # Faixa 4 contém Seus 6 Potes à esquerda e Meta: Guardar + Caixa Livre / Prazeres à direita
    txts_f4 = " | ".join(_extrair_textos(faixa4))
    assert "Seus 6 Potes" in txts_f4
    assert "Caixa Livre / Prazeres" in txts_f4
    assert "Transações Recentes" not in txts_f4
    assert _encontrar_por_data(faixa4_col, "desktop_mini_dashboards_carousel") is not None
    assert _encontrar_por_data(faixa4_col, "desktop_caixa_livre_prazeres_card") is not None

    # Nivelamento exato: 408px == 212px + 16px + 180px
    assert dash.potes_card.height == 408
    assert dash.carousel_card.height == 212
    assert dash.caixa_livre_card.height == 180

    _auditar_arvore_flet_anti_gray_box(dash, f"layout_nivelado_f2_f4[dark={is_dark}]")


def test_logo_oficial_sidebar_desktop_e_asset_real_em_disco(monkeypatch):
    """
    Confirma que a Sidebar Desktop carrega o logo oficial real do DemBase via ft.Image
    apontando para um arquivo existente em disco (`dembase_flet/assets/icons/icon-192.png`).
    """
    from pathlib import Path
    import services.supabase_client as db

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson"})
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)

    page = _FakePage(web=True, width=1280, height=800, is_dark=True)
    view = shell_view.criar_shell(page, rota_ativa="/dashboard", conteudo=ft.Text("Dash"))

    logo_box = _encontrar_por_data(view, "desktop_sidebar_logo_box")
    assert logo_box is not None
    imgs = [c for c in _percorrer_controles(logo_box) if isinstance(c, ft.Image)]
    assert len(imgs) == 1
    img = imgs[0]
    assert img.src == "icons/icon-192.png"
    assert img.fit == ft.BoxFit.CONTAIN

    # Verifica que o asset realmente existe em disco dentro de dembase_flet/assets/
    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    asset_path = assets_dir / img.src
    assert asset_path.is_file(), f"Asset de logo não encontrado em disco: {asset_path}"
    assert asset_path.stat().st_size > 0


@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_categorias_paleta_donut_lista_exata_hover_e_drilldown_sessao(is_dark: bool):
    """
    Valida Categorias do Mês:
    1) Mesma cor exata entre fatia `cv.Arc` do Donut, bolinha da legenda e `ft.ProgressBar`;
    2) Hover (`set_hover_categoria`) atualiza centro do Donut com Nome + Valor + % e restaura ao sair;
    3) Clique em categoria grava `relatorio_filtro_inicial` correto em `page.session` e navega para `/relatorios`.
    """
    from views.relatorios_view import SESSION_KEY_FILTRO_RELATORIO, ler_filtro_inicial_relatorio
    from views.widgets.desktop_categorias_demboxes import PALETA_CATEGORIAS_MES

    page = _FakePage(width=1280, height=800, is_dark=is_dark)
    estado = _estado_dezembro_2026_completo()
    dash = dv.construir_dashboard_desktop(page, estado, is_dark=is_dark, tokens=T.get_desktop_tokens(is_dark))
    cat_card = dash.categorias_card
    assert cat_card is not None

    # 1) Cores batem exatamente entre Donut (cv.Arc), bolinha da legenda e ProgressBar
    canvases = [c for c in _percorrer_controles(cat_card) if isinstance(c, cv.Canvas)]
    assert len(canvases) == 1
    arcs = [s for s in (canvases[0].shapes or []) if isinstance(s, cv.Arc)]
    bars = [c for c in _percorrer_controles(cat_card) if isinstance(c, ft.ProgressBar)]
    assert len(arcs) == 5
    assert len(bars) == 5
    for idx in range(5):
        cor_esperada = PALETA_CATEGORIAS_MES[idx]
        assert arcs[idx].paint.color == cor_esperada
        assert bars[idx].color == cor_esperada
    assert list(cat_card.cores_categorias.values()) == list(PALETA_CATEGORIAS_MES[:5])

    # 2) Hover em Moradia (índice 0) atualiza centro do Donut e restaura ao sair
    cat_card.set_hover_categoria(0)
    assert isinstance(cat_card.categoria_em_foco, dict)
    assert cat_card.categoria_em_foco.get("categoria") == "Moradia"
    txts_hov = " | ".join(_extrair_textos(cat_card))
    assert "Moradia" in txts_hov
    assert "1.550,00" in txts_hov
    assert "total no mês" not in txts_hov
    _auditar_arvore_flet_anti_gray_box(cat_card, f"categorias_hover[dark={is_dark}]")

    cat_card.set_hover_categoria(None)
    assert cat_card.categoria_em_foco is None
    assert "total no mês" in " | ".join(_extrair_textos(cat_card))

    # 3) Clique na categoria Moradia grava relatorio_filtro_inicial na sessão
    linha_moradia = _encontrar_clicavel_por_texto(cat_card, "Moradia")
    assert linha_moradia is not None
    _disparar_click(linha_moradia)

    filtro_salvo = page.session.get(SESSION_KEY_FILTRO_RELATORIO)
    assert isinstance(filtro_salvo, dict)
    assert filtro_salvo["tipo"] == "despesa"
    assert filtro_salvo["categoria"] == "Moradia"
    assert filtro_salvo["mes"] == 12
    assert filtro_salvo["ano"] == 2026
    assert ler_filtro_inicial_relatorio(page, consumir=False)["categoria"] == "Moradia"


@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_historico_financeiro_hover_e_clique_mes_grava_filtro_sessao(is_dark: bool):
    """
    Valida Histórico Financeiro vivo e clicável:
    - Hover em um mês atualiza `.mes_em_foco` e exibe Entradas/Saídas/Saldo na faixa de inspeção;
    - Clique no mês grava `relatorio_filtro_inicial = {"mes": 10, "ano": 2026, ...}` na sessão.
    """
    from views.relatorios_view import SESSION_KEY_FILTRO_RELATORIO

    page = _FakePage(width=1280, height=800, is_dark=is_dark)
    estado = _estado_dezembro_2026_completo()
    dash = dv.construir_dashboard_desktop(page, estado, is_dark=is_dark, tokens=T.get_desktop_tokens(is_dark))
    hist_card = dash.historico_card
    assert hist_card is not None

    col_out = _encontrar_por_data(hist_card, "historico_mes_2026_10")
    assert col_out is not None
    assert callable(col_out.on_hover)
    assert callable(col_out.on_click)

    # Hover ativa foco e exibe Entradas/Saídas/Saldo
    col_out.on_hover(SimpleNamespace(data="true", control=col_out))
    assert hist_card.mes_em_foco is not None
    assert hist_card.mes_em_foco["mes"] == 10
    assert hist_card.mes_em_foco["ano"] == 2026
    txts_hov = " | ".join(_extrair_textos(hist_card.hover_info_host))
    assert "Out/26" in txts_hov
    assert "Entradas" in txts_hov
    assert "Saídas" in txts_hov
    assert "Saldo" in txts_hov
    _auditar_arvore_flet_anti_gray_box(hist_card, f"historico_hover[dark={is_dark}]")

    # Sair do hover limpa foco
    col_out.on_hover(SimpleNamespace(data="false", control=col_out))
    assert hist_card.mes_em_foco is None

    # Clique no mês grava relatorio_filtro_inicial na sessão
    _disparar_click(col_out)
    filtro = page.session.get(SESSION_KEY_FILTRO_RELATORIO)
    assert isinstance(filtro, dict)
    assert filtro["mes"] == 10
    assert filtro["ano"] == 2026


def test_relatorios_hub_consome_e_limpa_filtro_inicial_categoria_e_mes(monkeypatch):
    """
    Valida ponta a ponta que `views/relatorios_view.py` -> `views/relatorios/hub_view.py`:
    1) Consome `relatorio_filtro_inicial` de Categoria (tipo + categoria + mes/ano) e exibe pílula 'Filtro: ...';
    2) Limpar filtro via `× Limpar` remove o estado ativo sem erro;
    3) Consome `relatorio_filtro_inicial` de Mês/Ano vindo do Histórico Financeiro e limpa sem erro.
    """
    import services.supabase_client as db
    from views import relatorios_view as rv
    from views.relatorios import hub_view

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson"})
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)

    async def _noop_async(*a, **kw):
        return {}

    monkeypatch.setattr(db, "obter_dashboard_periodo_async", _noop_async, raising=False)
    monkeypatch.setattr(db, "obter_overview_dashboard_async", _noop_async, raising=False)
    monkeypatch.setattr(db, "obter_despesas_por_categoria_async", _noop_async, raising=False)
    monkeypatch.setattr(db, "obter_resumo_potes_async", _noop_async, raising=False)
    monkeypatch.setattr(db, "obter_balanco_6_meses_async", _noop_async, raising=False)

    # Evita erro de event loop inativo ao chamar carregar() dentro de criar_view_hub_relatorios
    class _SyncPage(_FakePage):
        def run_task(self, handler, *args, **kwargs):
            return None

    # 1) Cenário Categoria (vindo de Categorias do Mês)
    page_cat = _SyncPage(web=True, width=1280, height=800, is_dark=True)
    rv.salvar_filtro_inicial_relatorio(
        page_cat,
        tipo="despesa",
        categoria="Moradia",
        categoria_id="cat-mor",
        mes=12,
        ano=2026,
    )
    view_cat = rv.criar_view_relatorios(page_cat)
    # Chave foi consumida da sessão ao abrir
    assert page_cat.session.get(rv.SESSION_KEY_FILTRO_RELATORIO) is None
    assert view_cat.filtro_inicial_ativo is not None
    assert view_cat.filtro_inicial_ativo["categoria"] == "Moradia"
    txts_cat = " | ".join(_extrair_textos(view_cat))
    assert "Filtro:" in txts_cat
    assert "Moradia" in txts_cat
    assert "× Limpar" in txts_cat
    _auditar_arvore_flet_anti_gray_box(view_cat, "hub_relatorios_filtro_categoria")

    # Clicar em × Limpar limpa o filtro sem erro
    btn_limpar = _encontrar_clicavel_por_texto(view_cat, "× Limpar")
    assert btn_limpar is not None
    _disparar_click(btn_limpar)
    assert view_cat.filtro_inicial_ativo is None

    # 2) Cenário Mês/Ano (vindo do Histórico Financeiro)
    page_mes = _SyncPage(web=True, width=1280, height=800, is_dark=False)
    rv.salvar_filtro_inicial_relatorio(page_mes, mes=10, ano=2026, label="Out/26")
    view_mes = hub_view.criar_view_hub_relatorios(page_mes)
    assert page_mes.session.get(rv.SESSION_KEY_FILTRO_RELATORIO) is None
    assert view_mes.filtro_inicial_ativo is not None
    assert view_mes.filtro_inicial_ativo["mes"] == 10
    assert view_mes.filtro_inicial_ativo["ano"] == 2026
    txts_mes = " | ".join(_extrair_textos(view_mes))
    assert "Filtro: Out/26" in txts_mes
    assert "01/10/2026" in txts_mes
    _auditar_arvore_flet_anti_gray_box(view_mes, "hub_relatorios_filtro_mes")

    view_mes.limpar_filtro_inicial()
    assert view_mes.filtro_inicial_ativo is None
