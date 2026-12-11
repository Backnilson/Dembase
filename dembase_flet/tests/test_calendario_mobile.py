"""
=============================================================================
Suíte de QA & Verificação — Mobile "Calendário Financeiro" (Dark & Light)
=============================================================================
Cobre integralmente:
1. Formatação compacta sem truncamento (`format_compact_calendar_value`):
   `0`, `12`, `-59`, `300`, `692`, `-1846.78` (`"-1,8k"`), `2605.08` (`"+2,6k"`),
   milhões, com garantia estrita de ZERO `"R$ "` e ZERO `"..."`.
2. `Movimento` vs `Com Saldo` (Hero "Saldo do Mês"):
   Recálculo do saldo principal, `% comprometido`, clamping `[0.0, 1.0]` da
   barra em estados extremos (`saldo == 0`, `saldo < 0`, `saldo > 0`,
   `entradas == 0`) e totais `Entradas` / `Saídas` / `Guardado`.
3. 4 Filtros Combináveis (`Entradas`, `Saídas`, `Invest.`, `Cofrinhos`):
   Desativar `Saídas` mantendo `Invest.` + `Cofrinhos` filtra simultaneamente
   as células da grade (valores + pontinhos) e o card `Dia Selecionado`.
4. Modo `Calor` (Heatmap AUVP) + 3 Insights:
   4 níveis de intensidade (`0..3`) em Dark Mode e Light Mode com validação
   exata das cores da paleta, mais `Média / Dia`, `Maior Gasto` e
   `Dias Sem Gasto` (incluindo mês com gasto zero).
5. Modo `Extrato` + Seleção de Dia + `+ Lançar` + `Próximas Despesas` + `Hoje`:
   - Tocar um dia atualiza `Dia Selecionado`.
   - Clicar `+ Lançar` envia a data selecionada ao callback / modal.
   - Tocar um item de `Próximas Despesas` seleciona o dia no calendário e
     atualiza `Dia Selecionado`.
   - Clicar `Ver extrato completo do mês ›` muda para o modo `Extrato`.
   - Clicar `Hoje` reseta para o mês/dia atual.
6. Modo Privacidade (Olhinho):
   Mascara valores sensíveis (`R$ •••` / `•••`) no Hero, células/insights,
   `Dia Selecionado`, `Próximas Despesas` e `Extrato`.
7. Validador Recursivo Anti-Gray-Box (Flet 1.0.1 / Flutter):
   Zero `expand` em `wrap=True`, zero `expand=True` vertical ou
   `ListView`/`GridView` sem altura finita em ancestrais roláveis, dimensões
   finitas não-negativas, `ProgressBar` clamped, zero `None` em `controls`,
   testado em Mobile Dark e Light, nos 3 modos (`Fluxo`, `Calor`, `Extrato`),
   com dados ricos, mês vazio, skeleton e estados extremos de saldo.
8. Limpeza de Legado & Não-Regressão Desktop:
   Garante remoção total dos blocos legados no Mobile (`Modo de Cálculo`,
   Donut duplicado `Por Categorias / Tags`, bloco duplicado `Faturas do Mês`),
   Top Bar limpa sem hambúrguer + logo `ft.Image`, Bottom Nav 5 slots com
   `Calendário` ativo, Pull-to-Refresh nativo e Desktop (`>= 1024px`) intacto.
"""
from __future__ import annotations

import asyncio
from datetime import date
import math
import pathlib
import re
from typing import Any

import flet as ft
import flet.canvas as cv
import pytest

from core import calendario_mobile_logic as cml
from core import router
from core import storage
from core import theme as T
from views import calendario_view as cal_view
from views.widgets import calendario_mobile as cm
from views.widgets.mobile_pull_to_refresh import MobilePullToRefresh


# =============================================================================
# INFRAESTRUTURA DE TESTE (DUMMY PAGE / SESSION, TRAVESSIA & ANTI-GRAY-BOX)
# =============================================================================

class _DummySession:
    def __init__(self) -> None:
        self._store: dict[str, Any] = {}

    @property
    def store(self):
        return self

    def get(self, key: str, default=None):
        return self._store.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._store[key] = value

    def remove(self, key: str) -> None:
        self._store.pop(key, None)


class _DummyPage:
    def __init__(
        self,
        *,
        width: float = 390.0,
        height: float = 844.0,
        is_dark: bool = True,
        route: str = "/calendario",
    ) -> None:
        self.web = True
        self.width = width
        self.height = height
        self.platform = ft.PagePlatform.ANDROID if width < 768 else ft.PagePlatform.WINDOWS
        self.route = route
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.session = _DummySession()
        self.session.set("preferencia_tema", "dark" if is_dark else "light")
        self.overlay: list[Any] = []
        self.views: list[Any] = []
        self.services: list[Any] = []
        self.loop = None
        self.on_resize = None
        self.update_calls = 0

    def update(self) -> None:
        self.update_calls += 1

    def show_dialog(self, dlg: Any) -> None:
        dlg.open = True
        self.overlay.append(dlg)

    def pop_dialog(self) -> None:
        if self.overlay:
            self.overlay.pop()


def _percorrer(ctrl: Any):
    if ctrl is None:
        return
    yield ctrl
    for attr in (
        "content",
        "title",
        "subtitle",
        "leading",
        "trailing",
        "bottom_appbar",
        "floating_action_button",
    ):
        filho = getattr(ctrl, attr, None)
        if isinstance(filho, ft.Control):
            yield from _percorrer(filho)
    for attr_list in ("controls", "actions"):
        lista = getattr(ctrl, attr_list, None)
        if isinstance(lista, (list, tuple)):
            for c in lista:
                if isinstance(c, ft.Control):
                    yield from _percorrer(c)


def _extrair_textos(ctrl: Any) -> list[str]:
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


def _encontrar_por_data(raiz: Any, data_id: str):
    for c in _percorrer(raiz):
        if getattr(c, "data", None) == data_id:
            return c
    return None


def _disparar_click(ctrl: Any, evento: Any = None):
    assert ctrl is not None, "Controle alvo é None!"
    handler = getattr(ctrl, "on_click", None)
    assert callable(handler), f"Controle {type(ctrl).__name__}(data={getattr(ctrl, 'data', None)!r}) não tem on_click!"
    res = handler(evento)
    if asyncio.iscoroutine(res):
        return asyncio.run(res)
    return res


_SCROLL_MODES_ATIVOS = (
    ft.ScrollMode.AUTO,
    ft.ScrollMode.ADAPTIVE,
    ft.ScrollMode.ALWAYS,
    ft.ScrollMode.HIDDEN,
    "auto",
    "adaptive",
    "always",
    "hidden",
)


def _expand_esta_ativo(ctrl: Any) -> bool:
    exp = getattr(ctrl, "expand", None)
    if isinstance(exp, bool):
        return exp
    if isinstance(exp, (int, float)):
        return True
    return False


def _auditar_anti_gray_box(
    root: ft.Control,
    caminho: str = "root",
    *,
    ancestral_scroll_vertical: bool = False,
) -> None:
    """
    Validador recursivo estrito Flet 1.0.1 / Flutter baseado em regras_dembase.md:
    1) ZERO `expand` dentro de `Row(wrap=True)` / `Column(wrap=True)`.
    2) ZERO `expand` em filhos diretos de `Row`/`Column` com `scroll` ativo.
    3) ZERO `ListView`/`GridView` sem `height` finito e positivo dentro de
       ancestral com rolagem vertical ativa.
    4) `expand` numérico estritamente `int >= 1` (nunca `0`, negativo ou `float`).
    5) Dimensões (`width`, `height`, `spacing`, `run_spacing`, `border_radius`)
       sempre finitas e não-negativas (`>= 0`).
    6) `ProgressBar.value` estritamente em `[0.0, 1.0]` e finito (ou `None`).
    7) ZERO `None` dentro de `.controls` ou `.actions`.
    """
    if root is None:
        raise AssertionError(f"Controle None em {caminho}")

    nome_cls = type(root).__name__
    caminho_atual = f"{caminho}/{nome_cls}"

    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        if isinstance(exp, float):
            raise AssertionError(f"expand float proibido ({exp!r}) em {caminho_atual}")
        if isinstance(exp, int) and exp <= 0:
            raise AssertionError(f"expand numérico <= 0 proibido ({exp!r}) em {caminho_atual}")

    for attr_dim in ("width", "height", "spacing", "run_spacing"):
        val_dim = getattr(root, attr_dim, None)
        if isinstance(val_dim, (int, float)) and not isinstance(val_dim, bool):
            if not math.isfinite(val_dim) or val_dim < 0:
                raise AssertionError(f"{attr_dim} inválido ({val_dim!r}) em {caminho_atual}")

    br = getattr(root, "border_radius", None)
    if isinstance(br, (int, float)) and not isinstance(br, bool):
        if not math.isfinite(br) or br < 0:
            raise AssertionError(f"border_radius inválido ({br!r}) em {caminho_atual}")

    if isinstance(root, ft.ProgressBar):
        val_pb = getattr(root, "value", None)
        if val_pb is not None:
            if not isinstance(val_pb, (int, float)) or isinstance(val_pb, bool):
                raise AssertionError(f"ProgressBar.value não-numérico ({val_pb!r}) em {caminho_atual}")
            if not math.isfinite(val_pb) or not (0.0 <= float(val_pb) <= 1.0):
                raise AssertionError(f"ProgressBar.value fora de [0.0, 1.0] ({val_pb!r}) em {caminho_atual}")

    if isinstance(root, (ft.ListView, ft.GridView)):
        dim_h = getattr(root, "height", None)
        if ancestral_scroll_vertical:
            if not isinstance(dim_h, (int, float)) or isinstance(dim_h, bool) or not math.isfinite(dim_h) or dim_h <= 0:
                raise AssertionError(
                    f"Unbounded {nome_cls} sem height finito/positivo ({dim_h!r}) dentro de scroll vertical em {caminho_atual}"
                )
        elif dim_h is not None:
            if not isinstance(dim_h, (int, float)) or isinstance(dim_h, bool) or not math.isfinite(dim_h) or dim_h <= 0:
                raise AssertionError(f"{nome_cls}.height inválido ({dim_h!r}) em {caminho_atual}")

    scroll_mode = getattr(root, "scroll", None)
    eh_scroll_ativo = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_col_scroll = isinstance(root, ft.Column) and scroll_mode in _SCROLL_MODES_ATIVOS
    proximo_scroll_vertical = ancestral_scroll_vertical or eh_col_scroll

    filhos = getattr(root, "controls", None)
    if filhos is not None:
        eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
        for idx, filho in enumerate(filhos):
            if filho is None:
                raise AssertionError(f"None encontrado em .controls[{idx}] de {caminho_atual}")
            exp_filho = getattr(filho, "expand", None)
            exp_ativo = _expand_esta_ativo(filho)
            if eh_wrap and exp_ativo:
                raise AssertionError(
                    f"ParentDataWidget inválido: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(wrap=True) em {caminho_atual}[{idx}]"
                )
            if eh_scroll_ativo and exp_ativo:
                raise AssertionError(
                    f"Unbounded BoxConstraints: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(scroll={scroll_mode!r}) em {caminho_atual}[{idx}]"
                )
            if isinstance(root, ft.Column) and ancestral_scroll_vertical and exp_ativo:
                raise AssertionError(
                    f"Unbounded BoxConstraints vertical: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"em Column filha de ancestral rolável em {caminho_atual}[{idx}]"
                )
            if isinstance(filho, ft.Control):
                _auditar_anti_gray_box(
                    filho,
                    f"{caminho_atual}[{idx}]",
                    ancestral_scroll_vertical=proximo_scroll_vertical,
                )

    for attr_single in (
        "content",
        "title",
        "subtitle",
        "leading",
        "trailing",
        "bottom_appbar",
        "floating_action_button",
    ):
        sub = getattr(root, attr_single, None)
        if isinstance(sub, ft.Control):
            _auditar_anti_gray_box(
                sub,
                f"{caminho_atual}.{attr_single}",
                ancestral_scroll_vertical=proximo_scroll_vertical,
            )

    lista_actions = getattr(root, "actions", None)
    if isinstance(lista_actions, (list, tuple)):
        for idx, item in enumerate(lista_actions):
            if item is None:
                raise AssertionError(f"None encontrado em .actions[{idx}] de {caminho_atual}")
            if isinstance(item, ft.Control):
                _auditar_anti_gray_box(
                    item,
                    f"{caminho_atual}.actions[{idx}]",
                    ancestral_scroll_vertical=proximo_scroll_vertical,
                )


# =============================================================================
# FIXTURES REALISTAS (DEZ 2026 — STITCH + REGRAS CONTÁBEIS DEMBASE)
# =============================================================================

def _make_rich_pacote_dez_2026(
    *,
    saldo_contas: float = 1500.0,
    saldo_abertura: float = 1200.0,
) -> dict[str, Any]:
    """
    Fixture completa e fiel ao payload retornado por `db.obter_calendario_financeiro_mes`:
    - Entradas: 05/12 (+2605.08 Salário), 07/12 (+86.00 Freela), 10/12 (+1176.20 Bônus) = 3867.28
    - Saídas (consumo + fatura):
        * 04/12: -59.00 (Tier 1 - baixo)
        * 07/12: Fatura Santander (-1620.00) + Mercado (-226.78) = -1846.78 (Tier 3 - alto)
        * 12/12: -900.00 Aluguel Pendente (Tier 2 - médio)
        * 15/12: -119.90 Internet Fibra Pendente (Tier 1 - baixo)
        * 20/12: Fatura Nubank Aberta (-450.00) (Tier 1 - baixo)
      (Total saídas consumo/faturas = 3375.68)
    - Investimentos:
        * 02/12: 300.00 (Tesouro Selic, pote_posicao=6)
        * 07/12: 200.00 (ETF IVVB11, eh_investimento=True)
      (Total investimentos = 500.00)
    - Cofrinhos (DemBox):
        * 07/12: 114.00 Aporte Cofrinho Viagem (subtipo="Provisionamento" -> entra em Guardado)
        * 03/12: 74.00 Consumo Caixinha Moto (neutro_caixinha=True -> NÃO entra em Saídas nem Guardado)
    """
    return {
        "mes": 12,
        "ano": 2026,
        "inicio_mes": "2026-12-01",
        "fim_mes": "2026-12-31",
        "filtro_inicio": "2026-12-01",
        "filtro_fim": "2026-12-31",
        "modo_saldo": "isolado",
        "saldo_contas_consolidado": saldo_contas,
        "saldo_abertura_mes": saldo_abertura,
        "saldo_base_inicial": 0.0,
        "kpis": {
            "receitas_mes": 3867.28,
            "despesas_mes": 2550.99,
            "resultado_mes": 1316.29,
            "despesas_conta_mes": 930.99,
            "despesas_cartao_mes": 1620.00,
            "investimentos_mes": 500.00,
            "saldo_contas_consolidado": saldo_contas,
            "saldo_abertura_mes": saldo_abertura,
        },
        "cartoes_faturas": [
            {
                "id": "fat-santander-dez",
                "cartao_id": "card-santander",
                "cartao_nome": "Santander SX",
                "cartao_cor": "#88131A",
                "fatura_mes": 12,
                "fatura_ano": 2026,
                "data_vencimento": "2026-12-07",
                "data_pagamento": "2026-12-07",
                "valor_total": 1620.00,
                "valor_pago": 1620.00,
                "status": "paga",
            },
            {
                "id": "fat-nubank-dez",
                "cartao_id": "card-nubank",
                "cartao_nome": "Nubank",
                "cartao_cor": "#5B21B6",
                "fatura_mes": 12,
                "fatura_ano": 2026,
                "data_vencimento": "2026-12-20",
                "data_pagamento": None,
                "valor_total": 450.00,
                "valor_pago": 0.0,
                "status": "aberta",
            },
        ],
        "dias": [
            {
                "data": "2026-12-02",
                "dia": 2,
                "mes": 12,
                "ano": 2026,
                "no_mes_atual": True,
                "no_periodo_filtro": True,
                "lancamentos": [
                    {
                        "id": "l-inv-02",
                        "data": "2026-12-02",
                        "tipo": "Despesa",
                        "subtipo": "investimento",
                        "valor": 300.00,
                        "descricao": "Tesouro Selic",
                        "status": "Pago",
                        "pote_posicao": 6,
                        "eh_investimento": True,
                        "conta_nome": "Inter",
                    }
                ],
            },
            {
                "data": "2026-12-03",
                "dia": 3,
                "mes": 12,
                "ano": 2026,
                "no_mes_atual": True,
                "no_periodo_filtro": True,
                "lancamentos": [
                    {
                        "id": "l-cx-consumo-03",
                        "data": "2026-12-03",
                        "tipo": "Despesa",
                        "subtipo": "Consumo Caixinha",
                        "valor": 74.00,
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
                "data": "2026-12-04",
                "dia": 4,
                "mes": 12,
                "ano": 2026,
                "no_mes_atual": True,
                "no_periodo_filtro": True,
                "lancamentos": [
                    {
                        "id": "l-desp-04",
                        "data": "2026-12-04",
                        "tipo": "Despesa",
                        "valor": 59.00,
                        "descricao": "Padaria",
                        "status": "Pago",
                        "categoria_nome": "Alimentação",
                        "conta_nome": "Santander",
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
                "lancamentos": [
                    {
                        "id": "l-rec-05",
                        "data": "2026-12-05",
                        "tipo": "Receita",
                        "valor": 2605.08,
                        "descricao": "Salário Mensal",
                        "status": "Pago",
                        "categoria_nome": "Salário",
                        "conta_nome": "Santander",
                    }
                ],
            },
            {
                "data": "2026-12-07",
                "dia": 7,
                "mes": 12,
                "ano": 2026,
                "no_mes_atual": True,
                "no_periodo_filtro": True,
                "lancamentos": [
                    {
                        "id": "l-desp-07",
                        "data": "2026-12-07",
                        "tipo": "Despesa",
                        "valor": 226.78,
                        "descricao": "Supermercado Central",
                        "status": "Pago",
                        "categoria_nome": "Alimentação",
                        "conta_nome": "Santander",
                    },
                    {
                        "id": "l-rec-07",
                        "data": "2026-12-07",
                        "tipo": "Receita",
                        "valor": 86.00,
                        "descricao": "Cashback Freela",
                        "status": "Pago",
                        "categoria_nome": "Extras",
                        "conta_nome": "Nubank",
                    },
                    {
                        "id": "l-inv-07",
                        "data": "2026-12-07",
                        "tipo": "Despesa",
                        "subtipo": "aporte",
                        "valor": 200.00,
                        "descricao": "Aporte IVVB11",
                        "status": "Pago",
                        "pote_posicao": 6,
                        "eh_investimento": True,
                        "conta_nome": "Inter",
                    },
                    {
                        "id": "l-cx-aporte-07",
                        "data": "2026-12-07",
                        "tipo": "Despesa",
                        "subtipo": "Provisionamento",
                        "valor": 114.00,
                        "descricao": "Aporte Viagem",
                        "status": "Pago",
                        "caixinha_id": "cx-viagem",
                        "caixinha_nome": "Viagem",
                        "eh_aporte_cofrinho": True,
                    },
                ],
            },
            {
                "data": "2026-12-10",
                "dia": 10,
                "mes": 12,
                "ano": 2026,
                "no_mes_atual": True,
                "no_periodo_filtro": True,
                "lancamentos": [
                    {
                        "id": "l-rec-10",
                        "data": "2026-12-10",
                        "tipo": "Receita",
                        "valor": 1176.20,
                        "descricao": "Freela DJ",
                        "status": "Pago",
                        "categoria_nome": "DJ",
                        "conta_nome": "Itaú",
                    }
                ],
            },
            {
                "data": "2026-12-12",
                "dia": 12,
                "mes": 12,
                "ano": 2026,
                "no_mes_atual": True,
                "no_periodo_filtro": True,
                "lancamentos": [
                    {
                        "id": "l-desp-12",
                        "data": "2026-12-12",
                        "tipo": "Despesa",
                        "valor": 900.00,
                        "descricao": "Aluguel Apartamento",
                        "status": "Pendente",
                        "categoria_nome": "Moradia",
                        "conta_nome": "Santander",
                    }
                ],
            },
            {
                "data": "2026-12-15",
                "dia": 15,
                "mes": 12,
                "ano": 2026,
                "no_mes_atual": True,
                "no_periodo_filtro": True,
                "lancamentos": [
                    {
                        "id": "l-desp-15",
                        "data": "2026-12-15",
                        "tipo": "Despesa",
                        "valor": 119.90,
                        "descricao": "Internet Fibra",
                        "status": "Pendente",
                        "categoria_nome": "Moradia",
                        "conta_nome": "Santander",
                    }
                ],
            },
        ],
    }


def _make_empty_pacote(ano: int = 2026, mes: int = 12) -> dict[str, Any]:
    return {
        "mes": mes,
        "ano": ano,
        "inicio_mes": f"{ano:04d}-{mes:02d}-01",
        "fim_mes": f"{ano:04d}-{mes:02d}-31",
        "modo_saldo": "isolado",
        "saldo_contas_consolidado": 0.0,
        "saldo_abertura_mes": 0.0,
        "kpis": {
            "receitas_mes": 0.0,
            "despesas_mes": 0.0,
            "resultado_mes": 0.0,
            "investimentos_mes": 0.0,
        },
        "cartoes_faturas": [],
        "dias": [],
    }


def _mock_db_for_view(monkeypatch, pacote: dict[str, Any]) -> dict[str, Any]:
    """Mocka chamadas de banco/shell para instanciar `criar_view_calendario` sem rede."""
    import services.supabase_client as db

    state: dict[str, Any] = {
        "obter_calls": [],
        "recalc_calls": [],
        "invalidar_calls": [],
        "abrir_lancamento_calls": [],
        "pacote": pacote,
    }

    monkeypatch.setattr(db, "listar_membros", lambda *_a, **_kw: [])
    if hasattr(db, "ler_perfil"):
        monkeypatch.setattr(db, "ler_perfil", lambda *_a, **_kw: {"nome": "Denilson"})
    if hasattr(db, "contar_notificacoes_nao_lidas"):
        monkeypatch.setattr(db, "contar_notificacoes_nao_lidas", lambda *_a, **_kw: 2)
    if hasattr(db, "contar_inbox_pendentes"):
        monkeypatch.setattr(db, "contar_inbox_pendentes", lambda *_a, **_kw: 1)

    def _obter_cal(m, a, data_inicio=None, data_fim=None):
        state["obter_calls"].append((m, a, data_inicio, data_fim))
        p = dict(state["pacote"])
        p["mes"] = int(m)
        p["ano"] = int(a)
        return p

    def _recalc_modo(pac, modo, saldo_contas=None):
        state["recalc_calls"].append((modo, saldo_contas))
        if isinstance(pac, dict):
            pac["modo_saldo"] = modo
        return pac

    monkeypatch.setattr(db, "obter_calendario_financeiro_mes", _obter_cal)
    monkeypatch.setattr(db, "recalcular_modo_calendario", _recalc_modo)
    monkeypatch.setattr(db, "obter_saldo_consolidado_contas", lambda *_a, **_kw: pacote.get("saldo_contas_consolidado", 0.0))
    monkeypatch.setattr(db, "invalidar_cache", lambda tipo=None: state["invalidar_calls"].append(tipo))
    if hasattr(db, "listar_lancamentos"):
        monkeypatch.setattr(db, "listar_lancamentos", lambda *_a, **_kw: [])

    def _fake_abrir_lancamento(page, lancamento=None, on_saved=None, prefill=None, **_kw):
        state["abrir_lancamento_calls"].append(
            {"lancamento": lancamento, "prefill": prefill, "on_saved": on_saved}
        )

    monkeypatch.setattr(cal_view, "abrir_lancamento", _fake_abrir_lancamento)
    return state


# =============================================================================
# 1. FORMATAÇÃO COMPACTA SEM TRUNCAMENTO (ZERO "R$ " E ZERO "...")
# =============================================================================

@pytest.mark.parametrize(
    "valor,signed,zero_text,esperado",
    [
        (0, True, "", ""),
        (0.0, False, "-", "-"),
        (12, True, "", "+12"),
        (12, False, "", "12"),
        (-59, True, "", "-59"),
        (-59, False, "", "59"),
        (300, True, "", "+300"),
        (300, False, "", "300"),
        (692, True, "", "+692"),
        (692, False, "", "692"),
        (-1846.78, True, "", "-1,8k"),
        (-1846.78, False, "", "1,8k"),
        (2605.08, True, "", "+2,6k"),
        (2605.08, False, "", "2,6k"),
        (1_200_000, True, "", "+1,2M"),
        (1_200_000, False, "", "1,2M"),
        (float("nan"), True, "", ""),
        (float("inf"), True, "", ""),
    ],
)
def test_format_compact_calendar_value_exato_sem_rs_e_sem_reticencias(
    valor, signed, zero_text, esperado
):
    resultado = cml.format_compact_calendar_value(valor, signed=signed, zero_text=zero_text)
    assert resultado == esperado
    assert "R$" not in resultado
    assert "..." not in resultado
    assert "…" not in resultado


def test_celulas_fluxo_e_calor_renderizam_valores_compactos_sem_rs_ou_truncamento():
    pac = _make_rich_pacote_dez_2026()
    for modo in ("fluxo", "calor"):
        ctrl = cm.construir_calendario_mobile(
            ano=2026,
            mes=12,
            selected_date=date(2026, 12, 7),
            modo_calendario=modo,
            pacote_calendario=pac,
            reference_date=date(2026, 12, 7),
            is_dark=True,
        )
        for day_num in range(1, 32):
            iso = f"2026-12-{day_num:02d}"
            cell_ctrl = _encontrar_por_data(ctrl.root, f"cal_mobile_cell_{iso}")
            assert cell_ctrl is not None, f"Célula {iso} ausente no modo {modo}"
            for txt in _extrair_textos(cell_ctrl):
                assert "R$" not in txt, f"Célula {iso} ({modo}) exibiu 'R$': {txt!r}"
                assert "..." not in txt and "…" not in txt, f"Célula {iso} ({modo}) truncou com reticências: {txt!r}"

    # Verifica células específicas do modo Fluxo (02/12=300, 03/12=74, 04/12=-59, 05/12=+2,6k, 07/12=-1,8k)
    ctrl_fluxo = cm.construir_calendario_mobile(
        ano=2026,
        mes=12,
        selected_date=date(2026, 12, 7),
        modo_calendario="fluxo",
        pacote_calendario=pac,
        reference_date=date(2026, 12, 7),
    )
    assert "300" in _extrair_textos(_encontrar_por_data(ctrl_fluxo.root, "cal_mobile_cell_2026-12-02"))
    assert "74" in _extrair_textos(_encontrar_por_data(ctrl_fluxo.root, "cal_mobile_cell_2026-12-03"))
    assert "-59" in _extrair_textos(_encontrar_por_data(ctrl_fluxo.root, "cal_mobile_cell_2026-12-04"))
    assert "+2,6k" in _extrair_textos(_encontrar_por_data(ctrl_fluxo.root, "cal_mobile_cell_2026-12-05"))
    assert "-1,8k" in _extrair_textos(_encontrar_por_data(ctrl_fluxo.root, "cal_mobile_cell_2026-12-07"))


# =============================================================================
# 2. MOVIMENTO VS COM SALDO (HERO "SALDO DO MÊS", CLAMPING & TOTAIS)
# =============================================================================

def test_hero_movimento_vs_com_saldo_e_totais_entradas_saidas_guardado():
    pac = _make_rich_pacote_dez_2026(saldo_contas=1500.0, saldo_abertura=1200.0)

    # Modo Movimento (e alias legado "isolado")
    hero_mov = cml.compute_hero_summary(pac, modo_saldo="movimento")
    hero_iso = cml.compute_hero_summary(pac, modo_saldo="isolado")
    assert hero_mov == hero_iso
    assert hero_mov.modo_saldo == "movimento"
    assert hero_mov.entradas == pytest.approx(3867.28)
    assert hero_mov.saidas == pytest.approx(2550.99)
    # Guardado = investimentos (300 + 200 = 500) + aportes cofrinho (114) = 614 (consumo 74 excluído!)
    assert hero_mov.investimentos == pytest.approx(500.0)
    assert hero_mov.aportes_cofrinhos == pytest.approx(114.0)
    assert hero_mov.guardado == pytest.approx(614.0)
    assert hero_mov.saldo_movimento == pytest.approx(1316.29)
    assert hero_mov.saldo_principal == pytest.approx(1316.29)
    assert hero_mov.eh_positivo is True
    assert hero_mov.percentual_comprometido == 66
    assert 0.0 <= hero_mov.progress_ratio <= 1.0

    # Modo Com Saldo (usa saldo_contas_consolidado=1500 quando pac.modo_saldo="isolado")
    hero_cs = cml.compute_hero_summary(pac, modo_saldo="com_saldo")
    assert hero_cs.modo_saldo == "com_saldo"
    assert hero_cs.saldo_base_contas == pytest.approx(1500.0)
    assert hero_cs.saldo_principal == pytest.approx(1500.0 + 1316.29)
    # Com saldo base somado às entradas, comprometimento cai (2550.99 / (3867.28 + 1500) = 48%)
    assert hero_cs.percentual_comprometido == 48
    assert hero_cs.progress_ratio < hero_mov.progress_ratio

    # Quando pacote já recalculado em "com_saldo", prioriza saldo_abertura_mes (evita dupla contagem)
    pac_cs = dict(pac, modo_saldo="com_saldo")
    hero_cs_ab = cml.compute_hero_summary(pac_cs, modo_saldo="com_saldo")
    assert hero_cs_ab.saldo_base_contas == pytest.approx(1200.0)
    assert hero_cs_ab.saldo_principal == pytest.approx(1200.0 + 1316.29)

    # Interação real na UI via clique na chavinha [Movimento | Com Saldo]
    modos_persistidos: list[str] = []
    ctrl = cm.construir_calendario_mobile(
        ano=2026,
        mes=12,
        selected_date=date(2026, 12, 7),
        modo_saldo="movimento",
        pacote_calendario=pac,
        reference_date=date(2026, 12, 7),
        on_modo_saldo_change=lambda m: modos_persistidos.append(m),
    )
    assert _encontrar_por_data(ctrl.root, "cal_mobile_hero_valor").value == "+R$ 1.316,29"
    assert _encontrar_por_data(ctrl.root, "cal_mobile_hero_entradas").value == "R$ 3.867"
    assert _encontrar_por_data(ctrl.root, "cal_mobile_hero_saidas").value == "R$ 2.551"
    assert _encontrar_por_data(ctrl.root, "cal_mobile_hero_guardado").value == "R$ 614"
    assert "66% comprometido" in _extrair_textos(_encontrar_por_data(ctrl.root, "cal_mobile_hero_comprometido"))

    _disparar_click(_encontrar_por_data(ctrl.root, "cal_mobile_saldo_mode_com_saldo"))
    assert modos_persistidos == ["com_saldo"]
    assert ctrl.state.modo_saldo == "com_saldo"
    assert _encontrar_por_data(ctrl.root, "cal_mobile_hero_valor").value == "+R$ 2.816,29"
    assert "48% comprometido" in _extrair_textos(_encontrar_por_data(ctrl.root, "cal_mobile_hero_comprometido"))

    _disparar_click(_encontrar_por_data(ctrl.root, "cal_mobile_saldo_mode_movimento"))
    assert modos_persistidos == ["com_saldo", "movimento"]
    assert _encontrar_por_data(ctrl.root, "cal_mobile_hero_valor").value == "+R$ 1.316,29"


@pytest.mark.parametrize(
    "entradas,saidas,saldo_contas,modo,esperado_saldo,esperado_ratio,esperado_pct,esperado_pos",
    [
        # saldo == 0, entradas == 0, saidas == 0
        (0.0, 0.0, 0.0, "movimento", 0.0, 0.0, 0, True),
        # entradas == 0, saidas > 0 -> déficit total, progress_ratio clamped em 1.0
        (0.0, 850.0, 0.0, "movimento", -850.0, 1.0, 100, False),
        # saldo == 0 com entradas == saidas > 0 -> 100% comprometido
        (1000.0, 1000.0, 0.0, "movimento", 0.0, 1.0, 100, True),
        # saldo < 0 (saidas > entradas, ex: 250%) -> progress_ratio estritamente clamped em 1.0
        (1000.0, 2500.0, 0.0, "movimento", -1500.0, 1.0, 250, False),
        # saldo > 0 (saidas < entradas)
        (4000.0, 1000.0, 0.0, "movimento", 3000.0, 0.25, 25, True),
        # com_saldo negativo extremo (saldo_contas negativo) -> base clamped >= 0, ratio em [0, 1]
        (500.0, 800.0, -900.0, "com_saldo", -1200.0, 1.0, 100, False),
    ],
)
def test_hero_estados_extremos_e_progress_bar_clamped(
    entradas,
    saidas,
    saldo_contas,
    modo,
    esperado_saldo,
    esperado_ratio,
    esperado_pct,
    esperado_pos,
):
    hero = cml.compute_hero_summary(
        None,
        modo_saldo=modo,
        entradas=entradas,
        saidas=saidas,
        saldo_contas=saldo_contas,
    )
    assert hero.saldo_principal == pytest.approx(esperado_saldo)
    assert math.isfinite(hero.progress_ratio)
    assert 0.0 <= hero.progress_ratio <= 1.0
    assert hero.progress_ratio == pytest.approx(esperado_ratio)
    assert hero.percentual_comprometido == esperado_pct
    assert hero.eh_positivo is esperado_pos

    for is_dark in (True, False):
        card = cm.build_hero_card(hero, is_dark=is_dark)
        _auditar_anti_gray_box(card, f"hero_extremo[dark={is_dark}|saldo={esperado_saldo}]")
        bar = _encontrar_por_data(card, "cal_mobile_hero_progress_bar")
        assert bar is not None
        assert 0.0 <= bar._progress_ratio <= 1.0
        # Nenhum segmento da barra pode ter expand <= 0
        for seg in bar.content.controls:
            assert isinstance(seg.expand, int) and seg.expand >= 1


# =============================================================================
# 3. 4 FILTROS COMBINÁVEIS (CÉLULAS + PONTINHOS + DIA SELECIONADO)
# =============================================================================

def test_quatro_filtros_combinaveis_desativar_saidas_e_entradas_deixa_invest_e_cofrinhos():
    pac = _make_rich_pacote_dez_2026()
    ctrl = cm.construir_calendario_mobile(
        ano=2026,
        mes=12,
        selected_date=date(2026, 12, 7),  # Dia 07 tem todos os 4 buckets!
        modo_calendario="fluxo",
        pacote_calendario=pac,
        reference_date=date(2026, 12, 7),
        is_dark=True,
    )

    # Estado inicial (4 filtros ativos): dia 07 tem 4 pontinhos e todos os 5 itens (fatura + despesa + receita + invest + cofrinho)
    snap_full = ctrl.last_snapshot
    assert snap_full is not None
    cell_07_full = snap_full.cells_by_iso["2026-12-07"]
    assert cell_07_full.dot_types == ("entradas", "saidas", "investimentos", "cofrinhos")
    assert cell_07_full.primary_type == "saidas"
    assert cell_07_full.primary_text == "-1,8k"
    assert snap_full.selected_day.qtd_lancamentos == 5

    # Desativa "Saídas" pelo chip da UI -> saídas e faturas somem das células e do Dia Selecionado
    _disparar_click(_encontrar_por_data(ctrl.root, "cal_mobile_filter_saidas"))
    assert "saidas" not in ctrl.state.filtros_ativos

    snap_sem_saidas = ctrl.last_snapshot
    assert snap_sem_saidas.cells_by_iso["2026-12-04"].primary_text == ""
    assert snap_sem_saidas.cells_by_iso["2026-12-12"].primary_text == ""
    cell_07_ns = snap_sem_saidas.cells_by_iso["2026-12-07"]
    assert cell_07_ns.dot_types == ("entradas", "investimentos", "cofrinhos")
    assert cell_07_ns.primary_type == "investimentos"
    assert cell_07_ns.primary_text == "200"
    assert all(it.bucket != "saidas" for it in snap_sem_saidas.selected_day.items)
    txt_dia_ns = " | ".join(_extrair_textos(_encontrar_por_data(ctrl.root, "cal_mobile_selected_day_card")))
    assert "Supermercado Central" not in txt_dia_ns
    assert "Fatura Santander SX" not in txt_dia_ns
    assert "Aporte IVVB11" in txt_dia_ns
    assert "Aporte Viagem" in txt_dia_ns

    # Desativa também "Entradas" -> restam apenas "Invest." + "Cofrinhos" ativos
    _disparar_click(_encontrar_por_data(ctrl.root, "cal_mobile_filter_entradas"))
    assert ctrl.state.filtros_ativos == {"investimentos", "cofrinhos"}

    snap_ic = ctrl.last_snapshot
    # Dia 05 (só Salário) fica vazio; Dia 02 (Invest 300) e Dia 03 (Cofrinho 74) permanecem visíveis
    assert snap_ic.cells_by_iso["2026-12-05"].primary_text == ""
    assert snap_ic.cells_by_iso["2026-12-02"].primary_text == "300"
    assert snap_ic.cells_by_iso["2026-12-02"].dot_types == ()
    assert snap_ic.cells_by_iso["2026-12-03"].primary_text == "74"
    assert snap_ic.cells_by_iso["2026-12-03"].dot_types == ()

    # Dia 07 tem exatamente 2 pontinhos (investimentos + cofrinhos) e 2 itens no card Dia Selecionado
    cell_07_ic = snap_ic.cells_by_iso["2026-12-07"]
    assert cell_07_ic.dot_types == ("investimentos", "cofrinhos")
    assert cell_07_ic.primary_type == "investimentos"
    assert cell_07_ic.primary_text == "200"
    assert {it.bucket for it in snap_ic.selected_day.items} == {"investimentos", "cofrinhos"}
    assert snap_ic.selected_day.qtd_lancamentos == 2

    # Verifica os 2 dots renderizados na célula 07/12 na árvore Flet
    cell_07_ui = _encontrar_por_data(ctrl.root, "cal_mobile_cell_2026-12-07")
    dots_07 = [
        c for c in _percorrer(cell_07_ui)
        if isinstance(c, ft.Container) and c.width == 6 and c.height == 6
    ]
    assert len(dots_07) == 2
    txt_dia_ic = " | ".join(_extrair_textos(_encontrar_por_data(ctrl.root, "cal_mobile_selected_day_card")))
    assert "Aporte IVVB11" in txt_dia_ic
    assert "Aporte Viagem" in txt_dia_ic
    assert "Cashback Freela" not in txt_dia_ic
    assert "Supermercado Central" not in txt_dia_ic


# =============================================================================
# 4. MODO CALOR (HEATMAP AUVP DARK & LIGHT) + 3 INSIGHTS (COM MÊS ZERO)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_modo_calor_4_tiers_cores_exatas_dark_e_light_e_3_insights(is_dark):
    pac = _make_rich_pacote_dez_2026()
    # Gastos por dia (saidas de consumo + faturas):
    # - 01/12: 0.00      -> tier 0
    # - 04/12: 59.00     -> 59 / 1846.78 = 0.032 -> tier 1 (baixo)
    # - 12/12: 900.00    -> 900 / 1846.78 = 0.487 -> tier 2 (médio)
    # - 07/12: 1846.78   -> 1846.78 / 1846.78 = 1.000 -> tier 3 (alto)
    ctrl = cm.construir_calendario_mobile(
        ano=2026,
        mes=12,
        selected_date=date(2026, 12, 1),
        modo_calendario="calor",
        pacote_calendario=pac,
        reference_date=date(2026, 12, 7),
        is_dark=is_dark,
    )
    snap = ctrl.last_snapshot
    assert snap is not None

    esperados_tiers = {
        "2026-12-01": 0,
        "2026-12-04": 1,
        "2026-12-12": 2,
        "2026-12-07": 3,
    }
    paleta_esperada = cml.HEATMAP_PALETTE_DARK if is_dark else cml.HEATMAP_PALETTE_LIGHT

    for iso, tier_esp in esperados_tiers.items():
        assert snap.cells_by_iso[iso].heatmap_tier == tier_esp
        cell_ui = _encontrar_por_data(ctrl.root, f"cal_mobile_cell_{iso}")
        assert cell_ui is not None
        assert str(cell_ui.bgcolor).upper() == paleta_esperada[tier_esp]["bg"].upper()
        # Verifica cor de texto do valor na célula do Calor
        textos_ctrl = [c for c in _percorrer(cell_ui) if isinstance(c, ft.Text)]
        assert len(textos_ctrl) >= 2
        assert str(textos_ctrl[0].color).upper() == paleta_esperada[tier_esp]["day_text"].upper()
        assert str(textos_ctrl[-1].color).upper() == paleta_esperada[tier_esp]["text"].upper()

    # Confirma constantes exatas das paletas AUVP
    assert cml.HEATMAP_PALETTE_DARK[0]["bg"] == "#192130"
    assert cml.HEATMAP_PALETTE_DARK[1]["bg"] == "#2F1C24"
    assert cml.HEATMAP_PALETTE_DARK[2]["bg"] == "#5C232A"
    assert cml.HEATMAP_PALETTE_DARK[3]["bg"] == "#992B32"
    for t_spend in (1, 2, 3):
        assert cml.HEATMAP_PALETTE_DARK[t_spend]["text"] == "#FFFFFF"

    assert cml.HEATMAP_PALETTE_LIGHT[0]["bg"] == "#F3F4F6"
    assert cml.HEATMAP_PALETTE_LIGHT[1] == {"bg": "#FEE2E2", "text": "#7F1D1D", "day_text": "#7F1D1D"}
    assert cml.HEATMAP_PALETTE_LIGHT[2] == {"bg": "#FCA5A5", "text": "#7F1D1D", "day_text": "#7F1D1D"}
    assert cml.HEATMAP_PALETTE_LIGHT[3] == {"bg": "#DC2626", "text": "#FFFFFF", "day_text": "#FFFFFF"}

    # Confirma os 3 Insights exatos:
    # Total saídas mês = 59.00 + 1846.78 + 900.00 + 119.90 + 450.00 = 3375.68
    # Média/dia (31 dias) = round(3375.68 / 31, 2) = 108.89 -> "R$ 108,89"
    # Maior gasto = 07/12 · 1,8k
    # Dias sem gasto = 31 - 5 = 26 dias
    assert snap.insights.total_saidas_mes == pytest.approx(3375.68)
    assert snap.insights.media_dia == pytest.approx(108.89)
    assert snap.insights.media_dia_text == "R$ 108,89"
    assert snap.insights.maior_gasto_iso == "2026-12-07"
    assert snap.insights.maior_gasto_text == "07/12 · 1,8k"
    assert snap.insights.dias_sem_gasto == 26
    assert snap.insights.dias_sem_gasto_text == "26 dias"

    assert _encontrar_por_data(ctrl.root, "cal_mobile_insight_media").value == "R$ 108,89"
    assert _encontrar_por_data(ctrl.root, "cal_mobile_insight_maior").value == "07/12 · 1,8k"
    assert _encontrar_por_data(ctrl.root, "cal_mobile_insight_sem_gasto").value == "26 dias"


def test_modo_calor_e_insights_mes_sem_gastos_zero_spend():
    insights_zero = cml.compute_month_insights({}, 2026, 12)
    assert insights_zero.total_saidas_mes == 0.0
    assert insights_zero.media_dia == 0.0
    assert insights_zero.media_dia_text == "R$ 0,00"
    assert insights_zero.maior_gasto_date is None
    assert insights_zero.maior_gasto_iso is None
    assert insights_zero.maior_gasto_text == "—"
    assert insights_zero.dias_sem_gasto == 31
    assert insights_zero.dias_sem_gasto_text == "31 dias"

    ctrl = cm.construir_calendario_mobile(
        ano=2026,
        mes=12,
        selected_date=date(2026, 12, 1),
        modo_calendario="calor",
        pacote_calendario=_make_empty_pacote(2026, 12),
        reference_date=date(2026, 12, 1),
        is_dark=True,
    )
    assert _encontrar_por_data(ctrl.root, "cal_mobile_insight_media").value == "R$ 0,00"
    assert _encontrar_por_data(ctrl.root, "cal_mobile_insight_maior").value == "—"
    assert _encontrar_por_data(ctrl.root, "cal_mobile_insight_sem_gasto").value == "31 dias"
    # Todas as células do mês no modo Calor ficam no tier 0 com "-"
    for day_num in range(1, 32):
        iso = f"2026-12-{day_num:02d}"
        assert ctrl.last_snapshot.cells_by_iso[iso].heatmap_tier == 0
        assert ctrl.last_snapshot.cells_by_iso[iso].heatmap_text == "-"


# =============================================================================
# 5. EXTRATO + SELEÇÃO DE DIA + "+ LANÇAR" + PRÓXIMAS DESPESAS + "HOJE"
# =============================================================================

def test_interacoes_dia_selecionado_lancar_proximas_despesas_extrato():
    pac = _make_rich_pacote_dez_2026()
    lancar_dates: list[date] = []

    ctrl = cm.construir_calendario_mobile(
        ano=2026,
        mes=12,
        selected_date=date(2026, 12, 5),
        modo_calendario="fluxo",
        pacote_calendario=pac,
        reference_date=date(2026, 12, 7),
        on_add_lancamento=lambda dt: lancar_dates.append(dt),
    )

    # 1) Tocar um dia (07/12) atualiza Dia Selecionado
    assert _encontrar_por_data(ctrl.root, "cal_mobile_selected_day_title").value == "05 Dez · Sábado"
    _disparar_click(_encontrar_por_data(ctrl.root, "cal_mobile_cell_2026-12-07"))
    assert ctrl.state.selected_date == date(2026, 12, 7)
    assert _encontrar_por_data(ctrl.root, "cal_mobile_selected_day_title").value == "07 Dez · Segunda"
    assert "Supermercado Central" in " | ".join(
        _extrair_textos(_encontrar_por_data(ctrl.root, "cal_mobile_selected_day_card"))
    )

    # 2) Clicar "+ Lançar" passa a data selecionada (07/12/2026) ao callback
    _disparar_click(_encontrar_por_data(ctrl.root, "cal_mobile_btn_lancar"))
    assert lancar_dates == [date(2026, 12, 7)]

    # 3) Tocar um item de "Próximas Despesas" (12/12 Aluguel Pendente) seleciona 12/12 no calendário e atualiza Dia Selecionado
    up_item_0 = _encontrar_por_data(ctrl.root, "cal_mobile_upcoming_item_0")
    assert up_item_0 is not None
    assert "Aluguel Apartamento" in " | ".join(_extrair_textos(up_item_0))
    _disparar_click(up_item_0)
    assert ctrl.state.selected_date == date(2026, 12, 12)
    assert _encontrar_por_data(ctrl.root, "cal_mobile_selected_day_title").value == "12 Dez · Sábado"
    assert "Aluguel Apartamento" in " | ".join(
        _extrair_textos(_encontrar_por_data(ctrl.root, "cal_mobile_selected_day_card"))
    )

    # Clicar "+ Lançar" agora passa a nova data selecionada (12/12/2026)
    _disparar_click(_encontrar_por_data(ctrl.root, "cal_mobile_btn_lancar"))
    assert lancar_dates == [date(2026, 12, 7), date(2026, 12, 12)]

    # Tocar item de fatura em "Próximas Despesas" (20/12 Fatura Nubank) seleciona 20/12
    up_item_2 = _encontrar_por_data(ctrl.root, "cal_mobile_upcoming_item_2")
    assert up_item_2 is not None
    assert "Fatura Nubank" in " | ".join(_extrair_textos(up_item_2))
    _disparar_click(up_item_2)
    assert ctrl.state.selected_date == date(2026, 12, 20)
    assert _encontrar_por_data(ctrl.root, "cal_mobile_selected_day_title").value == "20 Dez · Domingo"

    # 4) Clicar "Ver extrato completo do mês ›" muda para modo Extrato
    link_ext = _encontrar_por_data(ctrl.root, "cal_mobile_link_extrato")
    assert link_ext is not None
    assert "Ver extrato completo do mês ›" in " | ".join(_extrair_textos(link_ext))
    _disparar_click(link_ext)
    assert ctrl.state.modo_calendario == "extrato"
    extrato_list = _encontrar_por_data(ctrl.root, "cal_mobile_extrato_list")
    assert extrato_list is not None
    txt_ext = " | ".join(_extrair_textos(extrato_list))
    assert "Salário Mensal" in txt_ext
    assert "Supermercado Central" in txt_ext
    assert "Fatura Nubank" in txt_ext

    # 5) Estados vazios: dia sem lançamento e mês sem próximas despesas
    _disparar_click(_encontrar_por_data(ctrl.root, "cal_mobile_mode_fluxo"))
    _disparar_click(_encontrar_por_data(ctrl.root, "cal_mobile_cell_2026-12-01"))
    assert "Nenhum lançamento neste dia" in " | ".join(
        _extrair_textos(_encontrar_por_data(ctrl.root, "cal_mobile_selected_day_card"))
    )

    ctrl_vazio = cm.construir_calendario_mobile(
        ano=2026,
        mes=12,
        selected_date=date(2026, 12, 1),
        pacote_calendario=_make_empty_pacote(2026, 12),
        reference_date=date(2026, 12, 1),
    )
    assert "Tudo quitado neste mês" in " | ".join(
        _extrair_textos(_encontrar_por_data(ctrl_vazio.root, "cal_mobile_upcoming_card"))
    )


def test_botao_hoje_e_lancar_prefill_integrados_na_view_mobile(monkeypatch):
    hoje_real = date.today()
    mes_ant = 12 if hoje_real.month == 1 else hoje_real.month - 1
    ano_ant = hoje_real.year - 1 if hoje_real.month == 1 else hoje_real.year

    pac = _make_rich_pacote_dez_2026()
    mock_state = _mock_db_for_view(monkeypatch, pac)

    page = _DummyPage(width=390.0, is_dark=True, route=router.ROTA_CALENDARIO)
    page.session.set("modo_saldo_calendario", "isolado")

    view = cal_view.criar_view_calendario(page)
    ctrl = view._calendario_mobile_controller

    # Navega para o mês anterior pelo botão `<` da Top Bar Mobile
    btn_ant = _encontrar_por_data(view, "mobile_mes_anterior")
    assert btn_ant is not None
    _disparar_click(btn_ant)
    assert ctrl.state.ano == ano_ant and ctrl.state.mes == mes_ant

    # Clicar "Hoje" na Top Bar Mobile reseta para o mês/dia atual
    btn_hoje = _encontrar_por_data(view, "mobile_btn_hoje")
    assert btn_hoje is not None
    _disparar_click(btn_hoje)

    assert ctrl.state.ano == hoje_real.year
    assert ctrl.state.mes == hoje_real.month
    assert ctrl.state.selected_date == hoje_real
    assert _encontrar_por_data(view, "cal_mobile_selected_day_title").value == cml.format_selected_day_header(hoje_real)

    # Seleciona outro dia do mês atual e clica "+ Lançar" -> chama `abrir_lancamento` com prefill={"data": iso}
    dia_alvo = date(hoje_real.year, hoje_real.month, 7 if hoje_real.day != 7 else 8)
    _disparar_click(_encontrar_por_data(view, f"cal_mobile_cell_{dia_alvo.isoformat()}"))
    assert ctrl.state.selected_date == dia_alvo
    _disparar_click(_encontrar_por_data(view, "cal_mobile_btn_lancar"))
    assert len(mock_state["abrir_lancamento_calls"]) == 1
    assert mock_state["abrir_lancamento_calls"][0]["prefill"] == {"data": dia_alvo.isoformat()}

    # Clicar "Hoje" novamente no mesmo mês volta imediatamente para hoje_real sem precisar recarregar DB
    chamadas_antes = len(mock_state["obter_calls"])
    _disparar_click(btn_hoje)
    assert ctrl.state.selected_date == hoje_real
    assert len(mock_state["obter_calls"]) == chamadas_antes


# =============================================================================
# 6. MODO PRIVACIDADE (OLHINHO)
# =============================================================================

def test_modo_privacidade_mascara_hero_celulas_insights_dia_e_proximas(monkeypatch):
    pac = _make_rich_pacote_dez_2026()
    valores_sensiveis = (
        "1.316,29",
        "3.867",
        "2.551",
        "614",
        "+2,6k",
        "-1,8k",
        "108,89",
        "226,78",
        "1.620,00",
        "900,00",
        "450,00",
    )

    for modo in ("fluxo", "calor", "extrato"):
        ctrl = cm.construir_calendario_mobile(
            ano=2026,
            mes=12,
            selected_date=date(2026, 12, 7),
            modo_calendario=modo,
            privacidade=True,
            pacote_calendario=pac,
            reference_date=date(2026, 12, 7),
            is_dark=True,
        )

        # Hero mascarado
        assert _encontrar_por_data(ctrl.root, "cal_mobile_hero_valor").value == "R$ •••"
        assert _encontrar_por_data(ctrl.root, "cal_mobile_hero_entradas").value == "R$ •••"
        assert _encontrar_por_data(ctrl.root, "cal_mobile_hero_saidas").value == "R$ •••"
        assert _encontrar_por_data(ctrl.root, "cal_mobile_hero_guardado").value == "R$ •••"

        # Insights mascarados
        assert _encontrar_por_data(ctrl.root, "cal_mobile_insight_media").value == "R$ •••"
        assert _encontrar_por_data(ctrl.root, "cal_mobile_insight_maior").value == "R$ •••"

        # Células com movimento mascaradas com "•••"
        if modo in ("fluxo", "calor"):
            cell_07_txts = _extrair_textos(_encontrar_por_data(ctrl.root, "cal_mobile_cell_2026-12-07"))
            assert "•••" in cell_07_txts

        # Dia Selecionado mascarado
        assert _encontrar_por_data(ctrl.root, "cal_mobile_selected_day_saldo").value == "R$ •••"
        dia_txts = " | ".join(_extrair_textos(_encontrar_por_data(ctrl.root, "cal_mobile_selected_day_card")))
        assert "R$ •••" in dia_txts

        # Próximas Despesas mascaradas
        prox_txts = " | ".join(_extrair_textos(_encontrar_por_data(ctrl.root, "cal_mobile_upcoming_card")))
        assert "R$ •••" in prox_txts

        # Nenhum valor monetário sensível vaza em toda a árvore
        todos_textos = " | ".join(_extrair_textos(ctrl.root))
        for sens in valores_sensiveis:
            assert sens not in todos_textos, f"Valor sensível {sens!r} vazou no modo {modo} com privacidade=True!"

    # Toggle pelo botão Olhinho na Top Bar Mobile integrada
    _mock_db_for_view(monkeypatch, pac)
    page = _DummyPage(width=390.0, is_dark=True, route=router.ROTA_CALENDARIO)
    page.session.set("modo_saldo_calendario", "isolado")
    page.session.set(
        "periodo_global",
        {"mes": 12, "ano": 2026, "data_inicio": date(2026, 12, 1), "data_fim": date(2026, 12, 31)},
    )
    view = cal_view.criar_view_calendario(page)
    assert storage.obter_modo_privacidade(page) is False
    assert _encontrar_por_data(view, "cal_mobile_hero_valor").value == "+R$ 1.316,29"

    btn_olho = _encontrar_por_data(view, "mobile_btn_privacidade")
    assert btn_olho is not None
    _disparar_click(btn_olho)
    assert storage.obter_modo_privacidade(page) is True
    assert _encontrar_por_data(view, "cal_mobile_hero_valor").value == "R$ •••"


# =============================================================================
# 7. VALIDADOR RECURSIVO ANTI-GRAY-BOX (DARK & LIGHT, 3 MODOS, VAZIO, EXTREMOS)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("modo_cal", ["fluxo", "calor", "extrato"])
@pytest.mark.parametrize("cenario", ["rico", "vazio", "saldo_zero", "saldo_negativo", "saldo_positivo"])
def test_auditoria_recursiva_anti_gray_box_mobile_dark_e_light(is_dark, modo_cal, cenario):
    if cenario == "vazio":
        pac = _make_empty_pacote(2026, 12)
    elif cenario == "saldo_zero":
        pac = _make_empty_pacote(2026, 12)
        pac["kpis"].update({"receitas_mes": 1500.0, "despesas_mes": 1500.0, "resultado_mes": 0.0})
    elif cenario == "saldo_negativo":
        pac = _make_rich_pacote_dez_2026(saldo_contas=-400.0, saldo_abertura=-400.0)
        pac["kpis"].update({"receitas_mes": 500.0, "despesas_mes": 2500.0, "resultado_mes": -2000.0})
    elif cenario == "saldo_positivo":
        pac = _make_rich_pacote_dez_2026(saldo_contas=5000.0, saldo_abertura=5000.0)
    else:
        pac = _make_rich_pacote_dez_2026()

    body = cm.build_calendario_mobile_body(
        pac,
        2026,
        12,
        selected_date=date(2026, 12, 7),
        modo_saldo="com_saldo" if cenario == "saldo_negativo" else "movimento",
        modo_calendario=modo_cal,
        privacidade=False,
        is_dark=is_dark,
        reference_date=date(2026, 12, 7),
    )

    # Simula envolvimento real no container rolável do shell_view (`ft.Column(scroll=AUTO)`)
    wrapper_scroll = ft.Column(scroll=ft.ScrollMode.AUTO, controls=[body])
    _auditar_anti_gray_box(
        wrapper_scroll,
        f"cal_mobile[dark={is_dark}|modo={modo_cal}|cenario={cenario}]",
    )


@pytest.mark.parametrize("is_dark", [True, False])
def test_auditoria_anti_gray_box_skeleton_loading_e_zero_hex8(is_dark):
    ctrl = cm.construir_calendario_mobile(ano=2026, mes=12, is_dark=is_dark)
    ctrl.set_loading(True, atualizar_ui=False)
    wrapper_scroll = ft.Column(scroll=ft.ScrollMode.AUTO, controls=[ctrl.root])
    _auditar_anti_gray_box(wrapper_scroll, f"cal_mobile_skeleton[dark={is_dark}]")

    # Zero literais hex 8 dígitos nos módulos novos
    root = pathlib.Path(__file__).resolve().parent.parent
    pat_hex8 = re.compile(r'["\']#[0-9a-fA-F]{8}["\']')
    for p in (
        root / "core" / "calendario_mobile_logic.py",
        root / "views" / "widgets" / "calendario_mobile.py",
    ):
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            assert not pat_hex8.search(line), f"Hex 8 dígitos encontrado em {p.name}:{i}: {line.strip()}"


# =============================================================================
# 8. LIMPEZA DE LEGADO MOBILE, SHELL/BOTTOM NAV/PTR & NÃO-REGRESSÃO DESKTOP
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_remove_blocos_legados_topbar_limpa_bottom_nav_e_ptr(monkeypatch, is_dark):
    pac = _make_rich_pacote_dez_2026()
    mock_state = _mock_db_for_view(monkeypatch, pac)

    page_m = _DummyPage(width=390.0, is_dark=is_dark, route=router.ROTA_CALENDARIO)
    page_m.session.set(
        "periodo_global",
        {"mes": 12, "ano": 2026, "data_inicio": date(2026, 12, 1), "data_fim": date(2026, 12, 31)},
    )
    view_m = cal_view.criar_view_calendario(page_m)

    # Anti-Gray-Box completo na ft.View Mobile (controles + bottom_appbar + FAB)
    for rc in view_m.controls:
        _auditar_anti_gray_box(rc, f"view_cal_mobile[dark={is_dark}]")
    assert view_m.bottom_appbar is not None
    _auditar_anti_gray_box(view_m.bottom_appbar, f"view_cal_mobile_nav[dark={is_dark}]")
    if view_m.floating_action_button is not None:
        _auditar_anti_gray_box(view_m.floating_action_button, f"view_cal_mobile_fab[dark={is_dark}]")

    # 1) Remoção completa dos blocos legados no Mobile
    todos_textos_m = " | ".join(_extrair_textos(view_m))
    assert "Modo de Cálculo" not in todos_textos_m
    assert "Por Categorias / Tags" not in todos_textos_m
    assert "Faturas do Mês" not in todos_textos_m
    assert not any(isinstance(c, cv.Canvas) for c in _percorrer(view_m)), (
        "Donut Chart (cv.Canvas) legado não deve ser renderizado no Mobile!"
    )

    # 2) Top Bar Mobile limpa: SEM hambúrguer, COM logo ft.Image + título "Calendário" + 3 botões + Hoje
    assert _encontrar_por_data(view_m, "topbar_btn_menu") is None
    logo = _encontrar_por_data(view_m, "mobile_topbar_logo")
    assert logo is not None
    logo_img = logo if isinstance(logo, ft.Image) else getattr(logo, "content", None)
    assert isinstance(logo_img, ft.Image)
    assert "icon-192.png" in str(logo_img.src)
    titulo = _encontrar_por_data(view_m, "mobile_topbar_title")
    assert titulo is not None and titulo.value == "Calendário"
    assert _encontrar_por_data(view_m, "mobile_btn_privacidade") is not None
    assert _encontrar_por_data(view_m, "mobile_btn_tema") is not None
    assert _encontrar_por_data(view_m, "mobile_btn_hoje") is not None

    # 3) Bottom Nav 5 slots (Início | Cartões | + | Calendário [ATIVO] | Mais)
    tk = T.obter_tokens_tema("dark" if is_dark else "light")
    tab_cal = _encontrar_por_data(view_m.bottom_appbar, "bottom_tab_calendário")
    assert tab_cal is not None
    assert _encontrar_por_data(view_m.bottom_appbar, "bottom_tab_início") is not None
    assert _encontrar_por_data(view_m.bottom_appbar, "bottom_tab_cartões") is not None
    assert _encontrar_por_data(view_m.bottom_appbar, "bottom_tab_mais") is not None
    icones_cal = [c for c in _percorrer(tab_cal) if isinstance(c, ft.Icon)]
    assert len(icones_cal) == 1
    assert str(icones_cal[0].color).upper() == str(tk["PRIMARY"]).upper()

    # Espaçamento inferior seguro (>= 100px combinando shell + spacer mobile)
    alturas_spacer = [
        float(c.height)
        for c in _percorrer(view_m)
        if isinstance(c, ft.Container)
        and getattr(c, "height", None) is not None
        and getattr(c, "content", None) is None
        and getattr(c, "bgcolor", None) is None
    ]
    assert sum(h for h in alturas_spacer if h >= 16) >= 100.0

    # 4) Pull-to-Refresh nativo ativo, ZERO GestureDetector/on_vertical_drag_update
    ptr = getattr(view_m, "_dembase_pull_to_refresh", None)
    assert isinstance(ptr, MobilePullToRefresh)
    for ctrl in _percorrer(view_m):
        assert getattr(ctrl, "on_vertical_drag_update", None) is None
    assert ptr.handle_scroll(
        type("SE", (), {"event_type": "overscroll", "pixels": 0.0, "overscroll": -50.0})()
    ) is True
    assert "calendario" in mock_state["invalidar_calls"]


@pytest.mark.parametrize("is_dark", [True, False])
def test_desktop_width_1024_ou_mais_preserva_builder_desktop_intacto(monkeypatch, is_dark):
    pac = _make_rich_pacote_dez_2026()
    _mock_db_for_view(monkeypatch, pac)

    page_d = _DummyPage(width=1280.0, height=800.0, is_dark=is_dark, route=router.ROTA_CALENDARIO)
    page_d.session.set(
        "periodo_global",
        {"mes": 12, "ano": 2026, "data_inicio": date(2026, 12, 1), "data_fim": date(2026, 12, 31)},
    )
    view_d = cal_view.criar_view_calendario(page_d)

    # Desktop NÃO usa o controller mobile, NÃO tem bottom_appbar e NÃO tem PTR mobile
    assert getattr(view_d, "_calendario_mobile_controller", None) is None
    assert view_d.bottom_appbar is None
    assert getattr(view_d, "_dembase_pull_to_refresh", None) is None
    assert _encontrar_por_data(view_d, "calendario_mobile_root") is None

    # Desktop preserva seus blocos próprios (sidebar + calendário desktop) e passa Anti-Gray-Box
    textos_d = " | ".join(_extrair_textos(view_d))
    assert "DemBase" in textos_d
    for rc in view_d.controls:
        _auditar_anti_gray_box(rc, f"view_cal_desktop[dark={is_dark}]")
