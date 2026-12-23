"""
=============================================================================
Suíte de Regressão & QA — Pipeline, Fonte Única de Verdade (DashboardSnapshot),
Cache Isolado por Sessão, Anti-Race-Condition, Loading Skeletons, Estado de Erro
e Blindagem Anti-Gray-Box (Flet 1.0.1 / Dark + Light / Desktop + Mobile).
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
import math
from types import SimpleNamespace
from unittest.mock import MagicMock

import flet as ft
import pytest

from core import loading as L
from core import security as sec
from core import storage
from core import theme as T
from services import alertas_service
from services import dashboard_service as ds
from services import inbox_service
from services import ondas_service
from services import potes_service
from services import supabase_client as db
from views import dashboard_view as dv
from views import shell_view
from views.widgets.dashboard_widgets import (
    obter_config_padrao_widgets,
    renderizar_widgets_home,
)


# =============================================================================
# INFRAESTRUTURA DE TESTE (FAKE PAGE/SESSION + AUDITOR RECURSIVO ANTI-GRAY-BOX)
# =============================================================================

class _FakeSession:
    def __init__(self) -> None:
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
    def __init__(
        self,
        *,
        web: bool = True,
        width: int = 1280,
        height: int = 800,
        is_dark: bool = True,
        loop=None,
    ) -> None:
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
        self.loop = loop
        self._dialogs_abertos = []
        self._tasks: list[asyncio.Task] = []

    def update(self) -> None:
        pass

    def run_task(self, handler, *args, **kwargs):
        if self.loop is not None and self.loop.is_running():
            t = self.loop.create_task(handler(*args, **kwargs))
            self._tasks.append(t)
            return t
        raise RuntimeError("Event loop não ativo")

    def show_dialog(self, dlg) -> None:
        dlg.open = True
        self._dialogs_abertos.append(dlg)
        if dlg not in self.overlay:
            self.overlay.append(dlg)

    def pop_dialog(self) -> None:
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


def _contar_por_data(raiz, data_id: str) -> int:
    return sum(1 for c in _percorrer_controles(raiz) if getattr(c, "data", None) == data_id)


def _disparar_click(ctrl, evento=None):
    handler = getattr(ctrl, "on_click", None)
    assert callable(handler), f"Controle {ctrl!r} não possui handler on_click!"
    res = handler(evento or SimpleNamespace(control=ctrl))
    if asyncio.iscoroutine(res):
        return asyncio.run(res)
    return res


def _auditar_arvore_anti_gray_box(root: ft.Control, caminho: str = "root", *, ancestral_scroll: bool = False) -> None:
    """
    Validador recursivo estrito das 5 regras Anti-Gray-Box de regras_dembase.md (Flet 1.0.1):
    1) ZERO expand=True ou expand=<int> em filhos diretos de Row(wrap=True) / Column(wrap=True)
    2) ZERO expand=True/<int> em filhos diretos de Row/Column com scroll ativo, e ZERO ListView/GridView
       sem height/width finito dentro de ancestral com scroll ativo
    3) ZERO expand numérico <= 0 ou float
    4) Dimensões numéricas (width, height, spacing, run_spacing, border_radius) finitas e >= 0;
       ProgressBar.value estritamente em [0.0, 1.0] (finito) ou None
    5) ZERO None em .controls ou .actions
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

    # Regra 2 (ListView / GridView sem dimensão finita em ancestral scrollável)
    if ancestral_scroll and isinstance(root, (ft.ListView, ft.GridView)):
        h = getattr(root, "height", None)
        w = getattr(root, "width", None)
        if h is None and w is None:
            raise AssertionError(f"{nome_cls} sem altura/largura finita em ancestral scrollável: {caminho_atual}")

    # Regra 4: dimensões finitas e não-negativas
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

    scroll_mode = getattr(root, "scroll", None)
    tem_scroll = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in (
        ft.ScrollMode.AUTO,
        ft.ScrollMode.ADAPTIVE,
        ft.ScrollMode.ALWAYS,
        "auto",
        "adaptive",
        "always",
    )
    prox_scroll = ancestral_scroll or tem_scroll

    filhos = getattr(root, "controls", None)
    if filhos is not None:
        eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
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
                _auditar_arvore_anti_gray_box(filho, f"{caminho_atual}[{idx}]", ancestral_scroll=prox_scroll)

    for attr_single in ("content", "title", "subtitle", "leading", "trailing", "bottom_appbar", "floating_action_button"):
        sub = getattr(root, attr_single, None)
        if isinstance(sub, ft.Control):
            _auditar_arvore_anti_gray_box(sub, f"{caminho_atual}.{attr_single}", ancestral_scroll=prox_scroll)

    for attr_list in ("actions",):
        subs = getattr(root, attr_list, None)
        if isinstance(subs, (list, tuple)):
            for idx, sub in enumerate(subs):
                if sub is None:
                    raise AssertionError(f"None encontrado em .{attr_list}[{idx}] de {caminho_atual}")
                if isinstance(sub, ft.Control):
                    _auditar_arvore_anti_gray_box(sub, f"{caminho_atual}.{attr_list}[{idx}]", ancestral_scroll=prox_scroll)


# =============================================================================
# FIXTURES DO INCIDENTE REAL DE 08/12/2026 (R$ 3.867,08 / R$ 2.538,80)
# =============================================================================

def _potes_dezembro_2026() -> list[dict]:
    return [
        {"id": "p1", "posicao": 1, "nome": "Contas Fixas", "gasto": 1180.00, "previsto": 1353.48, "percentual": 35.0, "qtd_transacoes": 3},
        {"id": "p2", "posicao": 2, "nome": "Dia a Dia", "gasto": 648.80, "previsto": 580.06, "percentual": 15.0, "qtd_transacoes": 4},
        {"id": "p3", "posicao": 3, "nome": "Metas", "gasto": 210.00, "previsto": 386.71, "percentual": 10.0, "qtd_transacoes": 1},
        {"id": "p4", "posicao": 4, "nome": "Prazeres", "gasto": 150.00, "previsto": 773.42, "percentual": 20.0, "qtd_transacoes": 1},
        {"id": "p5", "posicao": 5, "nome": "Evolução", "gasto": 50.00, "previsto": 193.35, "percentual": 5.0, "qtd_transacoes": 1},
        {"id": "p6", "posicao": 6, "nome": "Liberdade", "gasto": 300.00, "previsto": 580.06, "percentual": 15.0, "qtd_transacoes": 1},
    ]


def _lancamentos_incidente_08_12_2026() -> list[dict]:
    """Soma exata: receitas = 3867.08 (2 entradas), despesas = 2538.80 (4 lançamentos)."""
    return [
        {
            "id": "tx-rec-1",
            "tipo": "Receita",
            "valor": 3200.00,
            "data": "2026-12-01",
            "descricao": "Salário Dezembro",
            "status": "Pago",
            "conta_nome": "Inter",
            "categoria_nome": "Salário",
            "categoria_cor": "#10B981",
        },
        {
            "id": "tx-rec-2",
            "tipo": "Receita",
            "valor": 667.08,
            "data": "2026-12-05",
            "descricao": "Freela DJ",
            "status": "Pago",
            "conta_nome": "Santander",
            "categoria_nome": "DJ",
            "categoria_cor": "#06B6D4",
        },
        {
            "id": "tx-desp-1",
            "tipo": "Despesa",
            "valor": 1180.00,
            "data": "2026-12-03",
            "descricao": "Aluguel",
            "status": "Pago",
            "conta_nome": "Inter",
            "categoria_nome": "Moradia",
            "categoria_cor": "#3B82F6",
            "pote_posicao": 1,
        },
        {
            "id": "tx-desp-2",
            "tipo": "Despesa",
            "valor": 648.80,
            "data": "2026-12-07",
            "descricao": "Supermercado Semanal",
            "status": "Pago",
            "conta_nome": "Santander",
            "categoria_nome": "Alimentação",
            "categoria_cor": "#10B981",
            "pote_posicao": 2,
        },
        {
            "id": "tx-desp-3",
            "tipo": "Despesa",
            "valor": 410.00,
            "data": "2026-12-08",
            "descricao": "Combustível e Lazer",
            "status": "Pago",
            "conta_nome": "Itaú",
            "categoria_nome": "Transporte",
            "categoria_cor": "#F59E0B",
            "pote_posicao": 4,
        },
        {
            "id": "tx-desp-4",
            "tipo": "Despesa",
            "valor": 300.00,
            "data": "2026-12-22",
            "descricao": "Aporte Tesouro (Futuro)",
            "status": "Pendente",
            "conta_nome": "Inter",
            "categoria_nome": "Investimento",
            "categoria_cor": "#6366F1",
            "pote_posicao": 6,
        },
    ]


def _instalar_mocks_supabase_padrao(
    monkeypatch,
    *,
    receitas: float = 3867.08,
    despesas: float = 2538.80,
    lancamentos: list[dict] | None = None,
    calendario_override=None,
    periodo_override=None,
    potes_override=None,
    contadores: dict[str, int] | None = None,
):
    """Instala mocks controlados em services.supabase_client com contagem de chamadas."""
    calls = contadores if contadores is not None else {}

    def _inc(nome: str):
        calls[nome] = calls.get(nome, 0) + 1

    txs = _lancamentos_incidente_08_12_2026() if lancamentos is None else lancamentos

    def _periodo(di, df):
        _inc("periodo")
        if callable(periodo_override):
            return periodo_override(di, df)
        return {
            "overview": {
                "receitas": receitas,
                "despesas": despesas,
                "saldo": round(receitas - despesas, 2),
                "saldo_contas": 1328.28,
                "total_faturas": 420.50 if despesas > 0 else 0.0,
                # Propositalmente omite qtd_receitas / qtd_despesas (como a RPC real!)
            },
            "despesas_por_categoria": {
                "total": despesas,
                "categorias": [
                    {"categoria_id": "cat-mor", "categoria": "Moradia", "total": min(1180.0, despesas), "cor": "#3B82F6"},
                    {"categoria_id": "cat-ali", "categoria": "Alimentação", "total": max(0.0, round(despesas - 1180.0, 2)), "cor": "#10B981"},
                ] if despesas > 0 else [],
            },
            "receitas_por_categoria": {
                "total": receitas,
                "categorias": [
                    {"categoria_id": "cat-sal", "categoria": "Salário", "total": receitas, "cor": "#10B981"},
                ] if receitas > 0 else [],
            },
            "frequencia_diaria": [],
        }

    def _calendario(m, a, di=None, df=None):
        _inc("calendario")
        if callable(calendario_override):
            return calendario_override(m, a, di, df)
        if not txs:
            return {
                "mes": m,
                "ano": a,
                "dias": [],
                "kpis": {"receitas_mes": 0.0, "despesas_mes": 0.0, "resultado_mes": 0.0},
                "acumulados_por_dia": {},
                "protecao_fluxo": {"menor_saldo_futuro": 0.0, "teto_seguro_gasto": 0.0, "sem_movimentos": True},
                "saldo_contas_consolidado": 0.0,
                "cartoes_faturas": [],
            }
        # Reconstrói um calendário íntegro a partir dos lançamentos
        pac = ds._reconstruir_calendario_de_lancamentos(
            txs,
            mes=m,
            ano=a,
            data_inicio=di or f"{a:04d}-{m:02d}-01",
            data_fim=df or f"{a:04d}-{m:02d}-31",
            saldo_contas=1328.28,
            modo_saldo="isolado",
        )
        pac["protecao_fluxo"] = {
            "menor_saldo_futuro": round(max(0.0, receitas - despesas), 2),
            "teto_seguro_gasto": round(max(0.0, receitas - despesas), 2),
            "tem_armadilha_fluxo": False,
            "fica_negativo_no_meio": (receitas - despesas) < 0,
            "sem_movimentos": False,
        }
        return pac

    def _potes(di, df, forcar_atualizacao=False, piso_custos_fixos=1150.0):
        _inc("potes")
        if callable(potes_override):
            return potes_override(di, df, forcar_atualizacao, piso_custos_fixos)
        return {
            "renda": receitas,
            "total_gasto": despesas,
            "saldo": round(receitas - despesas, 2),
            "potes": _potes_dezembro_2026() if despesas > 0 else [],
        }

    def _cartoes(m, a):
        _inc("cartoes")
        if despesas <= 0:
            return {"cartoes": [], "total_faturas": 0.0}
        return {
            "total_faturas": 420.50,
            "cartoes": [
                {
                    "id": "card-nubank",
                    "fatura_id": "fat-nubank-dez",
                    "nome": "Nubank",
                    "fatura_valor": 420.50,
                    "fatura_pago": 0.0,
                    "fatura_status": "aberta",
                    "data_vencimento": "2026-12-18",
                }
            ],
        }

    def _caixinhas(forcar_atualizacao=False, data_inicio=None, data_fim=None):
        _inc("caixinhas")
        if receitas <= 0 and despesas <= 0:
            return {"total_saldo": 0.0, "total_guardado": 0.0, "total_gasto": 0.0, "total_meta": 0.0, "caixinhas": []}
        return {
            "total_saldo": 1450.0,
            "total_guardado": 1450.0,
            "total_gasto": 120.0,
            "total_meta": 3000.0,
            "caixinhas": [
                {
                    "id": "cx-res",
                    "nome": "Reserva",
                    "pote_id": "p6",
                    "pote_nome": "Liberdade",
                    "saldo_atual": 1450.0,
                    "valor_meta": 3000.0,
                    "total_gasto": 120.0,
                }
            ],
        }

    def _historico(qtd=12, mes_ref=12, ano_ref=2026):
        _inc("historico")
        return [
            {"mes": 10, "ano": 2026, "label": "Out/26", "receitas": 3500.0, "despesas": 2400.0, "saldo": 1100.0},
            {"mes": 11, "ano": 2026, "label": "Nov/26", "receitas": 3700.0, "despesas": 2600.0, "saldo": 1100.0},
            {"mes": 12, "ano": 2026, "label": "Dez/26", "receitas": receitas, "despesas": despesas, "saldo": round(receitas - despesas, 2)},
        ]

    def _listar_lancamentos(*args, **kwargs):
        _inc("listar_lancamentos")
        return list(txs)

    monkeypatch.setattr(db, "obter_dashboard_periodo", _periodo)
    monkeypatch.setattr(db, "obter_calendario_financeiro_mes", _calendario)
    monkeypatch.setattr(db, "obter_resumo_potes", _potes)
    monkeypatch.setattr(db, "obter_resumo_cartoes", _cartoes)
    monkeypatch.setattr(db, "obter_resumo_caixinhas", _caixinhas)
    monkeypatch.setattr(db, "obter_balanco_ultimos_meses", _historico)
    monkeypatch.setattr(db, "obter_balanco_6_meses", lambda: _historico(6))
    monkeypatch.setattr(db, "listar_lancamentos", _listar_lancamentos)
    monkeypatch.setattr(db, "renovar_sessao_se_necessario", lambda *a, **kw: True)
    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson"})
    monkeypatch.setattr(db, "listar_potes", lambda *a, **kw: _potes_dezembro_2026())
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)

    return calls


# =============================================================================
# 1. ANTI-INCONSISTÊNCIA — REPRODUÇÃO EXATA DO INCIDENTE DE 08/12/2026
# =============================================================================

def test_anti_inconsistencia_incidente_08_12_2026_reconstrucao_calendario_vazio(monkeypatch):
    """
    Reproduz o incidente real de 08/12/2026:
    - `obter_dashboard_periodo` retorna receitas = 3867.08 e despesas = 2538.80
      (sem qtd_receitas / qtd_despesas);
    - `obter_calendario_financeiro_mes` falha/degrada retornando `dias: []` e
      `protecao_fluxo` com `teto_seguro_gasto: 0.0, sem_movimentos: True`.
    PROVA que o pipeline reconstrói a partir de `listar_lancamentos` e garante:
    - qtd_entradas > 0 (2), qtd_lancamentos > 0 (4);
    - Calendário possui marcações (dias > 0);
    - Teto Seguro / Livre para Gastar refletem os dados reais (jamais R$ 0,00 por lista vazia);
    - Transações Recentes contém movimentações <= 08/12/2026 (exclui 22/12/2026);
    - UI Desktop renderiza sem "0 entradas", "0 lançamentos" nem "Nenhuma movimentação".
    """
    def _calendario_quebrado(m, a, di=None, df=None):
        return {
            "mes": m,
            "ano": a,
            "dias": [],
            "kpis": {"receitas_mes": 0.0, "despesas_mes": 0.0, "resultado_mes": 0.0},
            "acumulados_por_dia": {},
            "protecao_fluxo": {
                "menor_saldo_futuro": 0.0,
                "teto_seguro_gasto": 0.0,
                "tem_armadilha_fluxo": True,
                "sem_movimentos": True,
            },
            "_fallback_erro": "simulated_rpc_timeout",
        }

    calls = _instalar_mocks_supabase_padrao(
        monkeypatch,
        receitas=3867.08,
        despesas=2538.80,
        calendario_override=_calendario_quebrado,
    )

    sess = {}
    snap = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-incidente",
        perfil_id="casa",
        session=sess,
        hoje_ref=date(2026, 12, 8),
    )

    assert calls.get("listar_lancamentos") == 1, "Fallback listar_lancamentos deveria ter reconstruído o calendário!"
    assert snap.receitas == pytest.approx(3867.08)
    assert snap.despesas == pytest.approx(2538.80)
    assert snap.saldo == pytest.approx(1328.28)
    assert snap.qtd_entradas == 2
    assert snap.qtd_lancamentos == 4
    assert len(snap.pacote_cal.get("dias") or []) == 6
    assert snap.teto_seguro > 0.0, "Teto Seguro jamais pode ser R$ 0,00 por lista vazia!"
    assert snap.livre_gastar > 0.0, "Livre para Gastar jamais pode travar em R$ 0,00 por lista vazia!"
    assert "Teto R$ 0,00" not in snap.protegido_texto

    # Transações Recentes <= 08/12/2026 (exclui tx-desp-4 de 22/12/2026)
    ids_rec = [t["id"] for t in snap.transacoes_recentes]
    assert "tx-desp-3" in ids_rec  # 08/12
    assert "tx-desp-2" in ids_rec  # 07/12
    assert "tx-rec-2" in ids_rec   # 05/12
    assert "tx-desp-4" not in ids_rec  # 22/12 futuro

    # Anti-cache-poisoning: como o calendário veio com `_fallback_erro`, NÃO deve ter entrado no cache!
    assert ds.peek_dashboard_snapshot_cache(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-incidente",
        perfil_id="casa",
        session=sess,
    ) is None

    # Renderização Desktop a partir do snapshot
    page = _FakePage(width=1280, height=800, is_dark=True)
    estado = snap.to_desktop_state()
    dash = dv.construir_dashboard_desktop(page, estado, is_dark=True)
    txts = " | ".join(_extrair_textos(dash))

    assert "3.867,08" in txts
    assert "2.538,80" in txts
    assert "0 entradas" not in txts
    assert "0 lançamentos" not in txts
    assert "Nenhuma movimentação realizada ainda neste período." not in txts
    assert "Teto R$ 0,00" not in txts
    _auditar_arvore_anti_gray_box(dash, "incidente_08_12_2026_desktop")


def test_invariante_matematica_sem_movimentos_nao_trava_teto_nem_zera_contadores(monkeypatch):
    """
    Mesmo no pior caso extremo (calendário vazio + listar_lancamentos vazio),
    `receitas=3867.08` e `despesas=2538.80` garantem:
    - `qtd_entradas >= 1` e `qtd_lancamentos >= 1`;
    - `protecao_fluxo` com `sem_movimentos=True` NÃO trava `Teto Seguro` em R$ 0,00;
    - Gastos reais dos 6 Potes preservados (Regra 7.2).
    """
    _instalar_mocks_supabase_padrao(
        monkeypatch,
        receitas=3867.08,
        despesas=2538.80,
        lancamentos=[],
    )

    snap = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-invariante",
        perfil_id="casa",
        session={},
        hoje_ref=date(2026, 12, 8),
    )

    assert snap.qtd_entradas >= 1
    assert snap.qtd_lancamentos >= 1
    assert snap.teto_seguro > 0.0
    assert snap.livre_gastar > 0.0
    # Regra 7.2: soma dos potes preserva gasto real (2538.80)
    soma_potes = round(sum(float(p.get("gasto", 0.0)) for p in snap.potes), 2)
    assert soma_potes == pytest.approx(2538.80)


# =============================================================================
# 2. TRANSAÇÕES RECENTES COM DATAS MISTAS (str ISO, date, datetime + tz)
# =============================================================================

def test_normalizar_data_segura_tipos_mistos():
    tz_br = timezone(timedelta(hours=-3))
    assert ds.normalizar_data_segura("2026-12-08") == date(2026, 12, 8)
    assert ds.normalizar_data_segura("2026-12-08T15:45:00Z") == date(2026, 12, 8)
    assert ds.normalizar_data_segura("2026-12-07T10:20:00-03:00") == date(2026, 12, 7)
    assert ds.normalizar_data_segura("04/12/2026") == date(2026, 12, 4)
    assert ds.normalizar_data_segura(date(2026, 12, 6)) == date(2026, 12, 6)
    assert ds.normalizar_data_segura(datetime(2026, 12, 5, 14, 0, tzinfo=tz_br)) == date(2026, 12, 5)
    assert ds.normalizar_data_segura(datetime(2026, 12, 3, 9, 30)) == date(2026, 12, 3)
    assert ds.normalizar_data_segura(None) is None
    assert ds.normalizar_data_segura("") is None
    assert ds.normalizar_data_segura(True) is None
    assert ds.normalizar_data_segura("data-invalida") is None


def test_transacoes_recentes_datas_mistas_filtra_hoje_sem_zerar_nem_engolir_erro():
    """
    Mistura na mesma fonte `str` ISO, `str` ISO com timezone, `str` BR,
    `datetime.date`, `datetime.datetime` naive e aware com tz, incluindo datas
    futuras (> 08/12/2026). Valida tanto `dashboard_service.extrair_transacoes_recentes`
    quanto `dashboard_view.extrair_transacoes_recentes_desktop`.
    """
    hoje_ref = date(2026, 12, 8)
    tz_br = timezone(timedelta(hours=-3))

    txs_mistas = [
        {"id": "m-hoje-iso", "data": "2026-12-08", "descricao": "Padaria Hoje", "valor": 25.0, "tipo": "Despesa", "conta_nome": "Inter"},
        {"id": "m-ontem-dt-tz", "data": datetime(2026, 12, 7, 14, 30, tzinfo=tz_br), "descricao": "Almoço TZ", "valor": 48.90, "tipo": "Despesa", "conta_nome": "Santander"},
        {"id": "m-date-obj", "data": date(2026, 12, 6), "descricao": "Farmácia Date", "valor": 82.0, "tipo": "Despesa", "conta_nome": "Itaú"},
        {"id": "m-iso-tz-str", "data": "2026-12-05T18:00:00Z", "descricao": "Freela ISO TZ", "valor": 500.0, "tipo": "Receita", "conta_nome": "Inter"},
        {"id": "m-br-str", "data": "04/12/2026", "descricao": "Mercado BR", "valor": 195.40, "tipo": "Despesa", "conta_nome": "Santander"},
        {"id": "m-naive-dt", "data": datetime(2026, 12, 2, 10, 0), "descricao": "Uber Naive", "valor": 32.0, "tipo": "Despesa", "conta_nome": "Nubank"},
        # Datas futuras (> 08/12/2026) — todas devem ser excluídas!
        {"id": "f-dt-tz", "data": datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc), "descricao": "Futuro TZ", "valor": 300.0, "tipo": "Despesa", "conta_nome": "Inter"},
        {"id": "f-date", "data": date(2026, 12, 20), "descricao": "Futuro Date", "valor": 400.0, "tipo": "Despesa", "conta_nome": "Inter"},
        {"id": "f-str", "data": "2026-12-28", "descricao": "Futuro Str", "valor": 500.0, "tipo": "Despesa", "conta_nome": "Inter"},
    ]

    # 1) Serviço (`dashboard_service.extrair_transacoes_recentes`)
    rec_svc = ds.extrair_transacoes_recentes(txs_mistas, limite=5, hoje_ref=hoje_ref)
    assert [r["id"] for r in rec_svc] == [
        "m-hoje-iso",
        "m-ontem-dt-tz",
        "m-date-obj",
        "m-iso-tz-str",
        "m-br-str",
    ]
    assert [r["data"] for r in rec_svc] == [
        "2026-12-08",
        "2026-12-07",
        "2026-12-06",
        "2026-12-05",
        "2026-12-04",
    ]

    # 2) UI (`dashboard_view.extrair_transacoes_recentes_desktop`)
    pacote_cal_misto = {
        "dias": [
            {"data": item["data"], "no_periodo_filtro": True, "lancamentos": [item]}
            for item in txs_mistas
        ]
    }
    rec_ui = dv.extrair_transacoes_recentes_desktop(pacote_cal_misto, None, limite=5, hoje_ref=hoje_ref)
    assert [r["id"] for r in rec_ui] == [
        "m-hoje-iso",
        "m-ontem-dt-tz",
        "m-date-obj",
        "m-iso-tz-str",
        "m-br-str",
    ]
    assert all(r["data"] <= "2026-12-08" for r in rec_ui)


# =============================================================================
# 3. CACHE & INVALIDAÇÃO + ISOLAMENTO MULTI-USUÁRIO + ANTI-CACHE-POISONING
# =============================================================================

def test_cache_hit_zero_queries_e_isolamento_clone(monkeypatch):
    """
    1ª chamada busca os 6 blocos paralelos (`from_cache=False`, `query_count=6`);
    2ª chamada ao mesmo `(user_id, perfil_id, data_inicio, data_fim)` usa cache
    (`from_cache=True`, `query_count=0`, 0 novas queries no Supabase).
    Mutar o snapshot retornado não corrompe o cache.
    """
    calls = _instalar_mocks_supabase_padrao(monkeypatch)
    page = _FakePage(width=1280, height=800, is_dark=True)

    snap1 = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-cache",
        perfil_id="casa",
        page=page,
        hoje_ref=date(2026, 12, 8),
    )
    assert snap1.from_cache is False
    assert snap1.query_count == 6
    total_queries_1 = sum(calls.values())
    assert total_queries_1 == 6

    # Mutação local no snapshot retornado não pode contaminar o cache
    snap1.transacoes_recentes.clear()
    snap1.potes.clear()

    # 2ª chamada -> cache hit O(1) com 0 novas queries
    snap2 = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-cache",
        perfil_id="casa",
        page=page,
        hoje_ref=date(2026, 12, 8),
    )
    assert snap2.from_cache is True
    assert snap2.query_count == 0
    assert sum(calls.values()) == total_queries_1
    assert len(snap2.transacoes_recentes) >= 4
    assert len(snap2.potes) == 6

    # Peek O(1) também retorna sem tocar no banco
    snap_peek = ds.peek_dashboard_snapshot_cache(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-cache",
        perfil_id="casa",
        page=page,
    )
    assert snap_peek is not None
    assert snap_peek.from_cache is True
    assert sum(calls.values()) == total_queries_1


def test_troca_aba_reabertura_dashboard_usa_cache_zero_queries(monkeypatch):
    """
    Simula abrir o Dashboard, sair para outra aba (ex: DemBoxes) e voltar para
    `criar_view_dashboard(page)`: a 2ª abertura consome o cache da sessão com 0 novas queries.
    """
    calls = _instalar_mocks_supabase_padrao(monkeypatch)
    page = _FakePage(web=False, width=1280, height=800, is_dark=True)
    page.session.set("user_id", "user-nav-cache")

    v1 = dv.criar_view_dashboard(page)
    queries_apos_v1 = sum(calls.values())
    assert queries_apos_v1 == 6
    assert "3.867,08" in " | ".join(_extrair_textos(v1))

    # Volta da aba DemBoxes -> Início (recria view do Dashboard na mesma sessão)
    v2 = dv.criar_view_dashboard(page)
    assert sum(calls.values()) == queries_apos_v1, "Volta para a aba Início não deve fazer novas queries!"
    assert "3.867,08" in " | ".join(_extrair_textos(v2))
    assert "2.538,80" in " | ".join(_extrair_textos(v2))


@pytest.mark.parametrize(
    "cenario,mutacao_fn",
    [
        ("criar_editar_excluir_lancamento", lambda page: db.invalidar_cache("lancamentos")),
        ("abastecer_gastar_mover_dembox", lambda page: db.invalidar_cache("caixinhas")),
        ("resumo_caixinhas", lambda page: db.invalidar_cache("resumo_caixinhas")),
        ("pagar_fatura", lambda page: db.invalidar_cache("faturas")),
        ("alterar_cartao", lambda page: db.invalidar_cache("cartoes")),
        ("alterar_metas_potes", lambda page: db.invalidar_cache("potes")),
        ("alterar_potes_resumo", lambda page: db.invalidar_cache("potes_resumo")),
        ("silenciar_notificacao_cache", lambda page: db.invalidar_cache("alertas")),
        ("trocar_perfil", lambda page: db.invalidar_cache("perfil")),
        ("trocar_membro", lambda page: db.invalidar_cache("membros")),
        ("logout_global", lambda page: db.invalidar_cache(None)),
        ("invalidate_dashboard_cache_direto", lambda page: ds.invalidate_dashboard_cache(page)),
    ],
)
def test_invalidacao_deterministica_cache_apos_mutacoes(monkeypatch, cenario: str, mutacao_fn):
    """
    Valida que toda mutação financeira/configuração invalida o cache do Dashboard
    e obriga a próxima leitura a buscar dados frescos no Supabase.
    """
    receita_atual = [3867.08]
    calls = _instalar_mocks_supabase_padrao(
        monkeypatch,
        periodo_override=lambda di, df: {
            "overview": {"receitas": receita_atual[0], "despesas": 2538.80, "saldo": round(receita_atual[0] - 2538.80, 2)},
            "despesas_por_categoria": {"categorias": [{"categoria": "Moradia", "total": 2538.80}]},
            "receitas_por_categoria": {"categorias": [{"categoria": "Salário", "total": receita_atual[0]}]},
        },
    )
    page = _FakePage(width=1280, height=800, is_dark=True)
    tok = sec.ativar_sessao_pagina(page)
    try:
        snap1 = ds.get_dashboard_snapshot(
            data_inicio="2026-12-01",
            data_fim="2026-12-31",
            mes=12,
            ano=2026,
            user_id="user-mut",
            perfil_id="casa",
            page=page,
        )
        assert snap1.from_cache is False
        assert snap1.receitas == pytest.approx(3867.08)
        queries_antes = sum(calls.values())

        # Simula mutação no banco + invalidação
        receita_atual[0] = 4500.00
        mutacao_fn(page)

        assert ds.peek_dashboard_snapshot_cache(
            data_inicio="2026-12-01",
            data_fim="2026-12-31",
            mes=12,
            ano=2026,
            user_id="user-mut",
            perfil_id="casa",
            page=page,
        ) is None, f"Cache não foi invalidado no cenário '{cenario}'!"

        snap2 = ds.get_dashboard_snapshot(
            data_inicio="2026-12-01",
            data_fim="2026-12-31",
            mes=12,
            ano=2026,
            user_id="user-mut",
            perfil_id="casa",
            page=page,
        )
        assert snap2.from_cache is False
        assert snap2.receitas == pytest.approx(4500.00)
        assert sum(calls.values()) > queries_antes
    finally:
        sec.restaurar_sessao_contexto(tok)


def test_servicos_de_dominio_invalidam_cache_dashboard_real(monkeypatch):
    """
    Testa as funções reais dos serviços de domínio:
    - `potes_service.salvar_pct_investimento_db` / `salvar_config_dinamica_db`
    - `alertas_service.dispensar_aviso` / `silenciar_avisos_em_lote`
    - `ondas_service.reservar_em_dembox_ponte`
    - `inbox_service.marcar_inbox_aprovado` / `descartar_inbox`
    garantindo que cada uma derruba o cache de `DashboardSnapshot`.
    """
    _instalar_mocks_supabase_padrao(monkeypatch)
    monkeypatch.setattr(db, "salvar_config_caixa_livre_mes", lambda *a, **kw: None)
    monkeypatch.setattr(db, "salvar_config_dinamica_potes_mes", lambda *a, **kw: {"ok": True})
    monkeypatch.setattr(db, "garantir_dembox_ponte", lambda **kw: {"id": "cx-ponte"})
    monkeypatch.setattr(alertas_service, "invalidar_cache_alertas", lambda: None)
    monkeypatch.setattr(inbox_service, "invalidar_cache_inbox", lambda: None)
    monkeypatch.setattr(inbox_service, "_obter_user_id", lambda: "user-svc")

    mock_table = MagicMock()
    mock_table.return_value.upsert.return_value.execute.return_value = MagicMock(data=[])
    mock_table.return_value.update.return_value.eq.return_value.eq.return_value.execute.return_value = MagicMock(data=[])
    monkeypatch.setattr(db, "supabase", SimpleNamespace(table=mock_table))

    page = _FakePage(width=1280, height=800, is_dark=True)
    tok = sec.ativar_sessao_pagina(page)
    try:
        def _popular():
            s = ds.get_dashboard_snapshot(
                data_inicio="2026-12-01",
                data_fim="2026-12-31",
                mes=12,
                ano=2026,
                user_id="user-svc",
                perfil_id="casa",
                page=page,
            )
            assert s.from_cache is False
            assert ds.peek_dashboard_snapshot_cache(
                data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
                user_id="user-svc", perfil_id="casa", page=page,
            ) is not None

        def _assert_invalidado(rotulo: str):
            assert ds.peek_dashboard_snapshot_cache(
                data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
                user_id="user-svc", perfil_id="casa", page=page,
            ) is None, f"{rotulo} não invalidou o cache do Dashboard!"

        _popular()
        potes_service.salvar_pct_investimento_db(12, 2026, 35.0)
        _assert_invalidado("potes_service.salvar_pct_investimento_db")

        _popular()
        potes_service.salvar_config_dinamica_db(12, 2026, pct_investimento=40.0)
        _assert_invalidado("potes_service.salvar_config_dinamica_db")

        _popular()
        monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id="user-svc", email="svc@exemplo.com"))
        alertas_service.dispensar_aviso(page, "user-svc", "aviso-123")
        _assert_invalidado("alertas_service.dispensar_aviso")

        _popular()
        alertas_service.silenciar_avisos_em_lote(page, "user-svc", ["aviso-a", "aviso-b"])
        _assert_invalidado("alertas_service.silenciar_avisos_em_lote")

        _popular()
        ondas_service.reservar_em_dembox_ponte(
            db, ano=2026, mes=12, onda_destino_id="o1", label_data="01/12", valor=100.0
        )
        _assert_invalidado("ondas_service.reservar_em_dembox_ponte")

        _popular()
        assert inbox_service.marcar_inbox_aprovado("inb-1", "tx-1") is True
        _assert_invalidado("inbox_service.marcar_inbox_aprovado")

        _popular()
        assert inbox_service.descartar_inbox("inb-2") is True
        _assert_invalidado("inbox_service.descartar_inbox")
    finally:
        sec.restaurar_sessao_contexto(tok)


def test_isolamento_estrito_multi_usuario_user_a_vs_user_b(monkeypatch):
    """
    Garante isolamento estrito entre `user_A` e `user_B`:
    1) Em páginas/sessões distintas (`page_a` vs `page_b`), cada usuário recebe seus próprios
       valores e invalidar `page_a` não apaga o cache de `page_b`.
    2) Mesmo compartilhando um dict de sessão com `user_id` diferente, as chaves nunca colidem
       e `invalidate_dashboard_cache(sess, user_id='user_A')` preserva `user_B`.
    """
    valor_por_chamada = iter([1000.0, 9500.0])

    def _periodo_por_usuario(di, df):
        val = next(valor_por_chamada)
        return {
            "overview": {"receitas": val, "despesas": 200.0, "saldo": val - 200.0},
            "despesas_por_categoria": {"categorias": []},
            "receitas_por_categoria": {"categorias": []},
        }

    _instalar_mocks_supabase_padrao(monkeypatch, periodo_override=_periodo_por_usuario)

    # 1) Páginas separadas (multi-usuário simultâneo Web)
    page_a = _FakePage(width=1280, height=800, is_dark=True)
    page_b = _FakePage(width=1280, height=800, is_dark=True)

    snap_a = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user_A", perfil_id="casa", page=page_a,
    )
    snap_b = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user_B", perfil_id="casa", page=page_b,
    )
    assert snap_a.receitas == pytest.approx(1000.0)
    assert snap_b.receitas == pytest.approx(9500.0)

    # Releitura via cache mantém dados isolados
    peek_a = ds.peek_dashboard_snapshot_cache(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user_A", perfil_id="casa", page=page_a,
    )
    peek_b = ds.peek_dashboard_snapshot_cache(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user_B", perfil_id="casa", page=page_b,
    )
    assert peek_a is not None and peek_a.receitas == pytest.approx(1000.0)
    assert peek_b is not None and peek_b.receitas == pytest.approx(9500.0)

    # Invalidar page_a NÃO afeta page_b
    ds.invalidate_dashboard_cache(page_a)
    assert ds.peek_dashboard_snapshot_cache(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user_A", perfil_id="casa", page=page_a,
    ) is None
    peek_b_pos = ds.peek_dashboard_snapshot_cache(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user_B", perfil_id="casa", page=page_b,
    )
    assert peek_b_pos is not None and peek_b_pos.receitas == pytest.approx(9500.0)

    # 2) Mesmo objeto `session` com user_id distintos
    valor_por_chamada_2 = iter([2222.0, 8888.0])
    monkeypatch.setattr(
        db,
        "obter_dashboard_periodo",
        lambda di, df: {"overview": {"receitas": next(valor_por_chamada_2), "despesas": 100.0}},
    )
    sess_compartilhada: dict = {}
    s_a = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user_A", perfil_id="casa", session=sess_compartilhada,
    )
    s_b = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user_B", perfil_id="casa", session=sess_compartilhada,
    )
    assert s_a.receitas == pytest.approx(2222.0)
    assert s_b.receitas == pytest.approx(8888.0)

    ds.invalidate_dashboard_cache(sess_compartilhada, user_id="user_A")
    assert ds.peek_dashboard_snapshot_cache(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user_A", perfil_id="casa", session=sess_compartilhada,
    ) is None
    assert ds.peek_dashboard_snapshot_cache(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user_B", perfil_id="casa", session=sess_compartilhada,
    ).receitas == pytest.approx(8888.0)


def test_anti_cache_poisoning_erro_rede_nao_envenena_cache(monkeypatch):
    """
    Erro real de rede/Supabase levanta `DashboardLoadError` (com `raise_on_error=True`)
    ou retorna `error_msg` (com `raise_on_error=False`) e JAMAIS grava no cache.
    Na tentativa seguinte após a rede voltar, busca dados frescos e cacheia corretamente.
    """
    falhar = [True]

    def _periodo_flaky(di, df):
        if falhar[0]:
            raise RuntimeError("Supabase 503 Service Unavailable")
        return {
            "overview": {"receitas": 3867.08, "despesas": 2538.80},
            "despesas_por_categoria": {"categorias": []},
            "receitas_por_categoria": {"categorias": []},
        }

    def _cal_flaky(m, a, di=None, df=None):
        if falhar[0]:
            raise RuntimeError("Supabase connection reset by peer")
        return ds._reconstruir_calendario_de_lancamentos(
            _lancamentos_incidente_08_12_2026(),
            mes=m, ano=a, data_inicio=di or "2026-12-01", data_fim=df or "2026-12-31",
        )

    _instalar_mocks_supabase_padrao(
        monkeypatch,
        periodo_override=_periodo_flaky,
        calendario_override=_cal_flaky,
    )
    # Evita sleep no retry transitório durante o teste
    monkeypatch.setattr(ds.time, "sleep", lambda _: None)

    sess: dict = {}

    # 1) Com raise_on_error=True -> levanta DashboardLoadError e não cacheia
    with pytest.raises(ds.DashboardLoadError):
        ds.get_dashboard_snapshot(
            data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
            user_id="user-poison", perfil_id="casa", session=sess, raise_on_error=True,
        )
    assert ds.peek_dashboard_snapshot_cache(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user-poison", perfil_id="casa", session=sess,
    ) is None

    # 2) Com raise_on_error=False -> retorna error_msg e não cacheia
    snap_err = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user-poison", perfil_id="casa", session=sess, raise_on_error=False,
    )
    assert snap_err.error_msg is not None and len(snap_err.error_msg) > 5
    assert ds.peek_dashboard_snapshot_cache(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user-poison", perfil_id="casa", session=sess,
    ) is None

    # 3) Rede volta -> busca real com sucesso e popula cache
    falhar[0] = False
    snap_ok = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user-poison", perfil_id="casa", session=sess, raise_on_error=True,
    )
    assert snap_ok.error_msg is None
    assert snap_ok.receitas == pytest.approx(3867.08)
    assert ds.peek_dashboard_snapshot_cache(
        data_inicio="2026-12-01", data_fim="2026-12-31", mes=12, ano=2026,
        user_id="user-poison", perfil_id="casa", session=sess,
    ) is not None


# =============================================================================
# 4. RACE CONDITION (request_id OBSOLETO IGNORADO)
# =============================================================================

def test_request_tracker_descarta_request_id_obsoleto():
    tracker = ds.DashboardRequestTracker()
    assert tracker.current_id == 0
    assert tracker.is_current(0) is False

    r1 = tracker.next_id()
    assert r1 == 1
    assert tracker.is_current(r1) is True

    r2 = tracker.next_id()
    assert r2 == 2
    assert tracker.is_current(r1) is False
    assert tracker.is_current(r2) is True

    r3 = tracker.invalidate()
    assert r3 == 3
    assert tracker.is_current(r2) is False
    assert tracker.is_current(r3) is True


def test_race_condition_async_resposta_antiga_nao_sobrescreve_mes_atual(monkeypatch):
    """
    Simula troca rápida de mês no Dashboard com event loop async ativo:
    - Request 1 (Nov/2026, R$ 1.111,11) demora e resolve DEPOIS;
    - Request 2 (Dez/2026, R$ 9.999,99) resolve PRIMEIRO.
    PROVA que a resposta antiga com `request_id` obsoleto é descartada e o
    Dashboard permanece exibindo Dez/2026 (`9.999,99`), jamais sobrescrito por Nov/2026.
    """
    _instalar_mocks_supabase_padrao(monkeypatch)

    async def _run():
        loop = asyncio.get_running_loop()
        page = _FakePage(web=True, width=1280, height=800, is_dark=True, loop=loop)
        page.session.set("user_id", "user-race")

        ev_liberar_nov = asyncio.Event()
        ev_dez_pronto = asyncio.Event()
        chamadas_mes: list[int] = []

        async def _fake_get_snapshot_async(**kwargs):
            m = int(kwargs.get("mes") or 12)
            req_id = int(kwargs.get("request_id") or 0)
            chamadas_mes.append(m)
            if m == 11:
                # Request antiga (lenta): só termina depois que Dezembro já renderizou
                await ev_liberar_nov.wait()
                return ds.DashboardSnapshot(
                    user_id="user-race",
                    perfil_id="casa",
                    data_inicio="2026-11-01",
                    data_fim="2026-11-30",
                    mes=11,
                    ano=2026,
                    mes_nome_lower="novembro",
                    request_id=req_id,
                    receitas=1111.11,
                    despesas=500.00,
                    saldo=611.11,
                    qtd_entradas=1,
                    qtd_lancamentos=1,
                    livre_gastar=611.11,
                    teto_seguro=611.11,
                )
            ev_dez_pronto.set()
            return ds.DashboardSnapshot(
                user_id="user-race",
                perfil_id="casa",
                data_inicio="2026-12-01",
                data_fim="2026-12-31",
                mes=12,
                ano=2026,
                mes_nome_lower="dezembro",
                request_id=req_id,
                receitas=9999.99,
                despesas=2000.00,
                saldo=7999.99,
                qtd_entradas=3,
                qtd_lancamentos=5,
                livre_gastar=7999.99,
                teto_seguro=7999.99,
            )

        monkeypatch.setattr(ds, "get_dashboard_snapshot_async", _fake_get_snapshot_async)
        monkeypatch.setattr(ds, "peek_dashboard_snapshot_cache", lambda **kw: None)

        # Captura o callback `on_periodo_change` entregue ao shell
        captured_on_periodo = []
        orig_criar_shell = dv.criar_shell

        def _spy_criar_shell(*args, **kwargs):
            if callable(kwargs.get("on_periodo_change")):
                captured_on_periodo.append(kwargs["on_periodo_change"])
            return orig_criar_shell(*args, **kwargs)

        monkeypatch.setattr(dv, "criar_shell", _spy_criar_shell)

        # Configura período inicial para Nov/2026 (vai disparar Request 1 lenta)
        monkeypatch.setattr(
            dv,
            "obter_estado_periodo_atual",
            lambda _p: {
                "data_inicio": date(2026, 11, 1),
                "data_fim": date(2026, 11, 30),
                "mes": 11,
                "ano": 2026,
            },
        )

        view = dv.criar_view_dashboard(page)
        await asyncio.sleep(0.02)

        # Usuário troca rapidamente para Dez/2026 (dispara Request 2 rápida)
        assert len(captured_on_periodo) == 1
        captured_on_periodo[0]("2026-12-01", "2026-12-31", 12, 2026)

        await asyncio.wait_for(ev_dez_pronto.wait(), timeout=2.0)
        await asyncio.sleep(0.02)

        txts_apos_dez = " | ".join(_extrair_textos(view))
        assert "9.999,99" in txts_apos_dez

        # Agora a Request 1 obsoleta (Nov/2026) chega atrasada -> DEVE SER IGNORADA
        ev_liberar_nov.set()
        if page._tasks:
            await asyncio.gather(*page._tasks, return_exceptions=True)

        txts_final = " | ".join(_extrair_textos(view))
        assert "9.999,99" in txts_final, "Mês atual (Dezembro) foi perdido!"
        assert "1.111,11" not in txts_final, "Resposta antiga obsoleta (Novembro) sobrescreveu o mês atual!"
        assert chamadas_mes == [11, 12]

    asyncio.run(_run())


# =============================================================================
# 5. ESTADO DE LOADING vs. CARREGADO vs. ERRO (DESKTOP E MOBILE)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_estado_loading_desktop_exibe_skeletons_sem_zero_sem_banner_amarelo(is_dark: bool):
    """
    Com `is_loading=True` (`carregando=True`), o Dashboard Desktop:
    - Renderiza placeholders/skeletons (`data="skeleton_placeholder"`);
    - NÃO exibe `R$ 0,00`;
    - NÃO exibe `"Nenhuma movimentação realizada ainda neste período."`;
    - NÃO exibe `"0 entradas"`, `"0 lançamentos"`, `"Teto Seguro: R$ 0,00"`;
    - NÃO possui o antigo banner amarelo (`desktop_loading_banner` / `"Carregando página..."`).
    """
    page = _FakePage(width=1280, height=800, is_dark=is_dark)
    estado_loading = {
        "carregando": True,
        "error_msg": None,
        "tem_dados": False,
        "mes": 12,
        "ano": 2026,
        "livre_gastar": 0.0,
        "receitas": 0.0,
        "despesas": 0.0,
        "faturas_abertas": 0.0,
        "qtd_receitas": 0,
        "qtd_despesas": 0,
        "qtd_cartoes": 0,
        "potes": [],
        "transacoes_recentes": [],
        "historico_mensal": [],
        "pacote_cal": {},
    }
    dash = dv.construir_dashboard_desktop(page, estado_loading, is_dark=is_dark, tokens=T.get_desktop_tokens(is_dark))
    txts = " | ".join(_extrair_textos(dash))

    assert _contar_por_data(dash, "skeleton_placeholder") >= 10
    assert _encontrar_por_data(dash, "desktop_loading_banner") is None
    assert "Carregando página" not in txts
    assert "Carregando dados do período" not in txts
    assert "R$ 0,00" not in txts
    assert "Nenhuma movimentação realizada ainda neste período" not in txts
    assert "0 entradas" not in txts
    assert "0 lançamentos" not in txts
    assert "Teto Seguro: R$ 0,00" not in txts
    _auditar_arvore_anti_gray_box(dash, f"desktop_loading[dark={is_dark}]")


@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_estado_loading_mobile_exibe_skeletons_sem_zero(is_dark: bool):
    """Com `carregando=True`, a Home Mobile exibe placeholders/skeletons e NUNCA `R$ 0,00`."""
    tk = T.obter_tokens_tema("dark" if is_dark else "light")
    ctx_loading = {
        "carregando": True,
        "error_msg": None,
        "livre_gastar": 0.0,
        "receitas": 0.0,
        "despesas": 0.0,
        "faturas": 0.0,
        "proximos_vencimentos": [],
        "potes": [],
        "despesas_por_categoria": [],
        "receitas_por_categoria": [],
        "categorias_aba": "despesas",
        "foco_indice": 0,
    }
    cards = renderizar_widgets_home(obter_config_padrao_widgets(), ctx_loading, tk)
    col = ft.Column(spacing=12, controls=cards)
    txts = " | ".join(_extrair_textos(col))

    assert "Carregando..." in txts
    assert "R$ 0,00" not in txts
    assert "Tudo em dia!" not in txts
    assert "Sem despesas categorizadas" not in txts
    _auditar_arvore_anti_gray_box(col, f"mobile_loading[dark={is_dark}]")


@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_estado_erro_desktop_exibe_card_erro_com_retry_sem_zero(is_dark: bool):
    """
    Com erro real de rede/Supabase (`error_msg`), o Dashboard Desktop exibe
    `dashboard_error_card` com botão `"Tentar novamente"` funcional e NUNCA `R$ 0,00`.
    """
    page = _FakePage(width=1280, height=800, is_dark=is_dark)
    retries = []
    estado_erro = {
        "carregando": False,
        "error_msg": "Falha ao conectar ao Supabase (timeout).",
        "tem_dados": False,
        "mes": 12,
        "ano": 2026,
    }
    dash = dv.construir_dashboard_desktop(
        page,
        estado_erro,
        is_dark=is_dark,
        tokens=T.get_desktop_tokens(is_dark),
        callbacks={"on_retry": lambda _=None: retries.append("retry")},
    )
    txts = " | ".join(_extrair_textos(dash))

    err_card = _encontrar_por_data(dash, "dashboard_error_card")
    btn_retry = _encontrar_por_data(dash, "dashboard_error_retry_btn")
    assert err_card is not None
    assert btn_retry is not None
    assert "Tentar novamente" in txts
    assert "Falha ao conectar ao Supabase" in txts
    assert "R$ 0,00" not in txts

    _disparar_click(btn_retry)
    assert retries == ["retry"]
    _auditar_arvore_anti_gray_box(dash, f"desktop_erro[dark={is_dark}]")


@pytest.mark.parametrize("width", [1280, 360], ids=["desktop", "mobile"])
def test_fluxo_completo_erro_para_retry_sucesso_em_criar_view_dashboard(monkeypatch, width: int):
    """
    End-to-end em `criar_view_dashboard` (Desktop e Mobile):
    1) Na 1ª carga, rede falha -> exibe card de erro com `"Tentar novamente"` (sem `R$ 0,00`);
    2) Ao clicar em `"Tentar novamente"` com a rede restabelecida -> carrega os dados reais (`3.867,08`).
    """
    falhar = [True]

    def _periodo(di, df):
        if falhar[0]:
            raise RuntimeError("Network timeout")
        return {
            "overview": {"receitas": 3867.08, "despesas": 2538.80, "saldo": 1328.28},
            "despesas_por_categoria": {"categorias": [{"categoria": "Moradia", "total": 1180.0}]},
            "receitas_por_categoria": {"categorias": [{"categoria": "Salário", "total": 3867.08}]},
        }

    def _cal(m, a, di=None, df=None):
        if falhar[0]:
            raise RuntimeError("Network timeout")
        return ds._reconstruir_calendario_de_lancamentos(
            _lancamentos_incidente_08_12_2026(),
            mes=m, ano=a, data_inicio=di or "2026-12-01", data_fim=df or "2026-12-31",
        )

    _instalar_mocks_supabase_padrao(monkeypatch, periodo_override=_periodo, calendario_override=_cal)
    monkeypatch.setattr(ds.time, "sleep", lambda _: None)

    page = _FakePage(web=False, width=width, height=800, is_dark=True)
    page.session.set("user_id", f"user-retry-{width}")

    view = dv.criar_view_dashboard(page)
    txts_erro = " | ".join(_extrair_textos(view))
    assert _encontrar_por_data(view, "dashboard_error_card") is not None
    btn_retry = _encontrar_por_data(view, "dashboard_error_retry_btn")
    assert btn_retry is not None
    assert "Tentar novamente" in txts_erro
    assert "R$ 0,00" not in txts_erro
    _auditar_arvore_anti_gray_box(view, f"view_erro[w={width}]")

    # Restaura rede e clica em "Tentar novamente"
    falhar[0] = False
    _disparar_click(btn_retry)

    txts_ok = " | ".join(_extrair_textos(view))
    assert _encontrar_por_data(view, "dashboard_error_card") is None
    assert "3.867,08" in txts_ok or "3.867" in txts_ok
    _auditar_arvore_anti_gray_box(view, f"view_pos_retry[w={width}]")


# =============================================================================
# 6. AUDITORIA RECURSIVA ANTI-GRAY-BOX (FLET 1.0.1) — MATRIZ COMPLETA
#    (Dark + Light) x (Desktop + Mobile) x (Loading, Erro, Saldo 0, Saldo < 0, Saldo > 0)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
@pytest.mark.parametrize("width", [1280, 360], ids=["desktop", "mobile"])
@pytest.mark.parametrize(
    "cenario,rec,desp",
    [
        ("saldo_zero", 0.0, 0.0),
        ("saldo_negativo", 1500.00, 2950.00),
        ("saldo_positivo_incidente", 3867.08, 2538.80),
    ],
)
def test_matriz_anti_gray_box_carregado_3_extremos_dark_light_desktop_mobile(
    monkeypatch,
    is_dark: bool,
    width: int,
    cenario: str,
    rec: float,
    desp: float,
):
    """
    Audita recursivamente toda a árvore Flet 1.0.1 (incluindo Shell + Dashboard)
    nos 3 estados extremos (`saldo == 0.0`, `saldo < 0.0`, `saldo > 0.0`) em
    Dark Mode e Light Mode, Desktop (1280px) e Mobile (360px).
    """
    txs_cenario = []
    if rec > 0:
        txs_cenario.append({"id": "r1", "tipo": "Receita", "valor": rec, "data": "2026-12-02", "descricao": "Entrada", "status": "Pago", "conta_nome": "Inter"})
    if desp > 0:
        txs_cenario.append({"id": "d1", "tipo": "Despesa", "valor": desp, "data": "2026-12-05", "descricao": "Saída", "status": "Pago", "conta_nome": "Santander", "pote_posicao": 1})

    _instalar_mocks_supabase_padrao(
        monkeypatch,
        receitas=rec,
        despesas=desp,
        lancamentos=txs_cenario,
    )

    page = _FakePage(web=False, width=width, height=800, is_dark=is_dark)
    page.session.set("user_id", f"user-gb-{cenario}-{width}-{is_dark}")

    view = dv.criar_view_dashboard(page)
    assert _encontrar_por_data(view, "desktop_loading_banner") is None
    _auditar_arvore_anti_gray_box(view, f"matriz_gb[{cenario}|w={width}|dark={is_dark}]")


@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_pipeline_completo_desktop_layout_nivelado_calendario_4_filtros_e_isolamento_filtro_relatorio(
    monkeypatch,
    is_dark: bool,
):
    """
    Integração completa do pipeline (`criar_view_dashboard` via `DashboardSnapshot`):
    - Confirma Faixa 2 (Transações Recentes com scroll finito + Calendário sem Teto Seguro/Mapa de Calor);
    - Confirma Faixa 4 (Seus 6 Potes + Meta: Guardar + Caixa Livre / Prazeres);
    - Confirma isolamento por sessão de `relatorio_filtro_inicial` entre 2 usuários simultâneos;
    - Passa integralmente no validador recursivo Anti-Gray-Box.
    """
    from views import relatorios_view as rv

    _instalar_mocks_supabase_padrao(monkeypatch)

    page_a = _FakePage(web=False, width=1280, height=800, is_dark=is_dark)
    page_b = _FakePage(web=False, width=1280, height=800, is_dark=is_dark)
    page_a.session.set("user_id", f"user-pipe-a-{is_dark}")
    page_b.session.set("user_id", f"user-pipe-b-{is_dark}")

    view_a = dv.criar_view_dashboard(page_a)
    _auditar_arvore_anti_gray_box(view_a, f"pipeline_desktop_refinado[dark={is_dark}]")

    faixa2 = _encontrar_por_data(view_a, "desktop_faixa2_row")
    faixa4 = _encontrar_por_data(view_a, "desktop_faixa4_row")
    logo_box = _encontrar_por_data(view_a, "desktop_sidebar_logo_box")
    assert faixa2 is not None
    assert faixa4 is not None
    assert logo_box is not None

    txts_f2 = " | ".join(_extrair_textos(faixa2))
    assert "Transações Recentes" in txts_f2
    assert "Calendário Financeiro" in txts_f2
    assert "Mapa de Calor" not in txts_f2
    assert "Teto Seguro" not in txts_f2
    assert "Base do mês:" in txts_f2
    assert "Movimento" in txts_f2
    assert "Com Saldo" in txts_f2

    txts_f4 = " | ".join(_extrair_textos(faixa4))
    assert "Seus 6 Potes" in txts_f4
    assert "Caixa Livre / Prazeres" in txts_f4

    # Isolamento multi-usuário do contrato relatorio_filtro_inicial
    rv.salvar_filtro_inicial_relatorio(page_a, tipo="despesa", categoria="Moradia", mes=12, ano=2026)
    assert rv.ler_filtro_inicial_relatorio(page_a, consumir=False)["categoria"] == "Moradia"
    assert rv.ler_filtro_inicial_relatorio(page_b, consumir=False) is None
    rv.limpar_filtro_inicial_relatorio(page_a)
    assert rv.ler_filtro_inicial_relatorio(page_a, consumir=False) is None
