"""
=============================================================================
Suíte de QA — Bottom Nav Mobile Contextual Unificada & Pull-to-Refresh Anti-Freeze
=============================================================================
Valida:
1. Bottom Nav Mobile Unificada (Fonte Única de Verdade em `views/shell_view.py`):
   - Rota Início (`/dashboard`): ["Início", "Cartões", "+", "Calendário", "Relatórios"],
     destaque ativo em `Início` (Dark & Light).
   - Demais rotas (`/contas-cartoes`, `/contas`, `/cartoes`, `/calendario`,
     `/relatorios`, `/caixinhas`, `/ondas`, `/configuracoes`):
     ["Início", "Cartões", "+", "Calendário", "Mais"], `Cartões` à esquerda do `+`,
     `Calendário` sempre visível, 5º slot (`Mais`) abre o drawer e destaque ativo
     correto (`Cartões`, `Calendário` ou `Mais`).
2. Pull-to-Refresh Mobile Anti-Freeze (`views/widgets/mobile_pull_to_refresh.py`):
   - Mecanismo nativo Flet 1.0.1 (`PULL_TO_REFRESH_MECHANISM == "on_scroll_overscroll"`),
     ZERO `GestureDetector` e ZERO `on_vertical_drag_update`.
   - Função pura `deve_disparar_pull_to_refresh` (limiar, meio da tela, reentrância,
     cooldown 1.5s, enum `ft.ScrollType.OVERSCROLL`).
   - Trava `is_refreshing`, cooldown 1.5s com clock injetável, liberação garantida
     no `finally` sob exceção (sync e async), e atualização isolada em `indicator`.
3. Integração E2E + Auditoria Recursiva Anti-Gray-Box em Início e Contas & Cartões
   (Mobile Dark & Light + Desktop sem regressão).
"""
from __future__ import annotations

import asyncio
import math

import flet as ft
import pytest

from core import constants as C
from core import router
from core import theme as T
from views import contas_cartoes_view as ccv
from views import dashboard_view as dv
from views import shell_view
from views.widgets.mobile_pull_to_refresh import (
    PULL_TO_REFRESH_MECHANISM,
    MobilePullToRefresh,
    deve_disparar_pull_to_refresh,
)


# =============================================================================
# INFRAESTRUTURA DE ÁRVORE FLET, DUMMY PAGE & AUDITOR ANTI-GRAY-BOX
# =============================================================================

class _DummySession:
    def __init__(self) -> None:
        self._store: dict = {}

    @property
    def store(self):
        return self

    def get(self, key: str, default=None):
        return self._store.get(key, default)

    def set(self, key: str, value) -> None:
        self._store[key] = value

    def remove(self, key: str) -> None:
        self._store.pop(key, None)


class _DummyPage:
    def __init__(self, *, width: float = 390.0, is_dark: bool = True, route: str = "/dashboard") -> None:
        self.width = width
        self.height = 844.0
        self.route = route
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.session = _DummySession()
        self.session.set("preferencia_tema", "dark" if is_dark else "light")
        self.overlay: list = []
        self.views: list = []
        self.loop = None
        self.on_resize = None
        self.update_calls = 0

    def update(self) -> None:
        self.update_calls += 1

    def show_dialog(self, dlg) -> None:
        self.overlay.append(dlg)

    def pop_dialog(self) -> None:
        if self.overlay:
            self.overlay.pop()


def _percorrer(ctrl):
    if ctrl is None:
        return
    yield ctrl
    for attr in ("content", "title", "subtitle", "leading", "trailing", "bottom_appbar", "floating_action_button"):
        filho = getattr(ctrl, attr, None)
        if isinstance(filho, ft.Control):
            yield from _percorrer(filho)
    for attr_list in ("controls", "actions"):
        lista = getattr(ctrl, attr_list, None)
        if isinstance(lista, (list, tuple)):
            for c in lista:
                if isinstance(c, ft.Control):
                    yield from _percorrer(c)


def _encontrar_por_data(raiz, data_id: str):
    for c in _percorrer(raiz):
        if getattr(c, "data", None) == data_id:
            return c
    return None


def _auditar_anti_gray_box(root: ft.Control, caminho: str = "root") -> None:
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

    if isinstance(root, ft.ProgressBar):
        val_pb = getattr(root, "value", None)
        if val_pb is not None:
            if not isinstance(val_pb, (int, float)) or isinstance(val_pb, bool):
                raise AssertionError(f"ProgressBar.value não-numérico ({val_pb!r}) em {caminho_atual}")
            if not math.isfinite(val_pb) or not (0.0 <= float(val_pb) <= 1.0):
                raise AssertionError(f"ProgressBar.value fora de [0.0, 1.0] ({val_pb!r}) em {caminho_atual}")

    filhos = getattr(root, "controls", None)
    if filhos is not None:
        eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
        scroll_mode = getattr(root, "scroll", None)
        tem_scroll = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in (
            ft.ScrollMode.AUTO,
            ft.ScrollMode.ADAPTIVE,
            ft.ScrollMode.ALWAYS,
            ft.ScrollMode.HIDDEN,
            "auto",
            "adaptive",
            "always",
            "hidden",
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
                _auditar_anti_gray_box(filho, f"{caminho_atual}[{idx}]")

    for attr_single in ("content", "title", "subtitle", "leading", "trailing", "bottom_appbar", "floating_action_button"):
        sub = getattr(root, attr_single, None)
        if isinstance(sub, ft.Control):
            _auditar_anti_gray_box(sub, f"{caminho_atual}.{attr_single}")


def _extrair_slots_bottom_nav(view: ft.View) -> list[str]:
    assert view.bottom_appbar is not None
    row = view.bottom_appbar.content
    assert isinstance(row, ft.Row)
    slots: list[str] = []
    for ctrl in row.controls:
        data = getattr(ctrl, "data", None)
        if data is None and isinstance(ctrl, ft.Container) and getattr(ctrl, "width", None) == 56:
            slots.append("+")
        else:
            txts = [c.value for c in _percorrer(ctrl) if isinstance(c, ft.Text) and c.value]
            slots.append(str(txts[0]) if txts else str(data))
    return slots


def _aba_esta_ativa(tab_ctrl: ft.Control, *, is_dark: bool) -> bool:
    tk = T.obter_tokens_tema("dark" if is_dark else "light")
    icones = [c for c in _percorrer(tab_ctrl) if isinstance(c, ft.Icon)]
    assert len(icones) == 1
    return str(icones[0].color).upper() == str(tk["PRIMARY"]).upper()


def _mock_shell_db(monkeypatch) -> None:
    import services.supabase_client as db

    monkeypatch.setattr(db, "listar_membros", lambda *_a, **_kw: [])
    if hasattr(db, "contar_notificacoes_nao_lidas"):
        monkeypatch.setattr(db, "contar_notificacoes_nao_lidas", lambda *_a, **_kw: 0)
    if hasattr(db, "contar_inbox_pendentes"):
        monkeypatch.setattr(db, "contar_inbox_pendentes", lambda *_a, **_kw: 0)


# =============================================================================
# 1. BOTTOM NAV CONTEXTUAL UNIFICADA (FONTE ÚNICA DE VERDADE)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_bottom_nav_rota_inicio_slots_e_destaque(monkeypatch, is_dark):
    _mock_shell_db(monkeypatch)
    page = _DummyPage(width=390.0, is_dark=is_dark, route=router.ROTA_DASHBOARD)
    view = shell_view.criar_shell(
        page,
        rota_ativa=router.ROTA_DASHBOARD,
        rota_view=router.ROTA_DASHBOARD,
        titulo="Início",
        conteudo=ft.Container(content=ft.Text("Dashboard")),
        on_refresh=lambda: None,
    )

    assert _extrair_slots_bottom_nav(view) == ["Início", "Cartões", "+", "Análises", "Relatórios"]
    assert view.floating_action_button is not None
    assert getattr(view.floating_action_button, "data", None) == "bottom_fab_novo_lancamento"

    tab_ini = _encontrar_por_data(view.bottom_appbar, "bottom_tab_início")
    tab_car = _encontrar_por_data(view.bottom_appbar, "bottom_tab_cartões")
    tab_cal = _encontrar_por_data(view.bottom_appbar, "bottom_tab_análises")
    tab_rel = _encontrar_por_data(view.bottom_appbar, "bottom_tab_relatórios")
    assert all(t is not None for t in (tab_ini, tab_car, tab_cal, tab_rel))
    assert _encontrar_por_data(view.bottom_appbar, "bottom_tab_mais") is None

    assert _aba_esta_ativa(tab_ini, is_dark=is_dark) is True
    assert _aba_esta_ativa(tab_car, is_dark=is_dark) is False
    assert _aba_esta_ativa(tab_cal, is_dark=is_dark) is False
    assert _aba_esta_ativa(tab_rel, is_dark=is_dark) is False


@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize(
    "rota,aba_esperada_ativa",
    [
        (router.ROTA_CONTAS_CARTOES, "bottom_tab_cartões"),
        (router.ROTA_CONTAS, "bottom_tab_cartões"),
        (router.ROTA_CARTOES, "bottom_tab_cartões"),
        (router.ROTA_ANALISES, "bottom_tab_análises"),
        (router.ROTA_CALENDARIO, "bottom_tab_análises"),
        (router.ROTA_RELATORIOS, "bottom_tab_mais"),
        (router.ROTA_CAIXINHAS, "bottom_tab_mais"),
        (router.ROTA_ONDAS, "bottom_tab_mais"),
        (router.ROTA_CONFIG, "bottom_tab_mais"),
    ],
)
def test_bottom_nav_rotas_nao_inicio_slots_destaque_e_drawer_mais(
    monkeypatch, is_dark, rota, aba_esperada_ativa
):
    _mock_shell_db(monkeypatch)
    page = _DummyPage(width=390.0, is_dark=is_dark, route=rota)
    view = shell_view.criar_shell(
        page,
        rota_ativa=rota,
        rota_view=rota,
        titulo="Tela",
        conteudo=ft.Container(content=ft.Text("Conteúdo")),
        on_refresh=lambda: None,
    )

    # Slots fixos: Cartões à esquerda do +, Análises sempre visível, 5º slot = Mais
    assert _extrair_slots_bottom_nav(view) == ["Início", "Cartões", "+", "Análises", "Mais"]
    assert _encontrar_por_data(view.bottom_appbar, "bottom_tab_relatórios") is None

    abas = {
        tid: _encontrar_por_data(view.bottom_appbar, tid)
        for tid in ("bottom_tab_início", "bottom_tab_cartões", "bottom_tab_análises", "bottom_tab_mais")
    }
    assert all(ctrl is not None for ctrl in abas.values())

    for tid, ctrl in abas.items():
        esperado = tid == aba_esperada_ativa
        assert _aba_esta_ativa(ctrl, is_dark=is_dark) is esperado, (
            f"Rota {rota}: aba {tid} deveria estar ativa={esperado}"
        )

    # Tocar em "Mais" aciona drawer.abrir()
    drawer = getattr(view, "_dembase_mobile_drawer", None)
    assert drawer is not None
    abriu = [0]
    drawer.abrir = lambda: abriu.__setitem__(0, abriu[0] + 1)
    assert callable(abas["bottom_tab_mais"].on_click)
    abas["bottom_tab_mais"].on_click(None)
    assert abriu[0] == 1


# =============================================================================
# 2. PULL-TO-REFRESH MOBILE (LÓGICA PURA, ANTI-FREEZE, COOLDOWN, ERRO E ZERO DRAG)
# =============================================================================

def test_pull_to_refresh_funcao_pura_limiar_reentrancia_cooldown_e_meio_da_tela():
    assert PULL_TO_REFRESH_MECHANISM == "on_scroll_overscroll"

    # Dispara no topo com overscroll <= -35
    assert deve_disparar_pull_to_refresh("overscroll", 0.0, -35.0) is True
    assert deve_disparar_pull_to_refresh("overscroll", 0.0, -52.0) is True
    assert deve_disparar_pull_to_refresh(ft.ScrollType.OVERSCROLL, 0.0, -40.0) is True

    # NÃO dispara no meio da tela (pixels > 0)
    assert deve_disparar_pull_to_refresh("overscroll", 12.0, -60.0) is False
    assert deve_disparar_pull_to_refresh("overscroll", 250.0, -80.0) is False

    # NÃO dispara se overscroll abaixo do limiar ou positivo
    assert deve_disparar_pull_to_refresh("overscroll", 0.0, -34.9) is False
    assert deve_disparar_pull_to_refresh("overscroll", 0.0, -10.0) is False
    assert deve_disparar_pull_to_refresh("overscroll", 0.0, 20.0) is False

    # NÃO dispara para outros tipos de evento de scroll
    for ev in ("update", "start", "end", "user", ft.ScrollType.UPDATE, ft.ScrollType.END):
        assert deve_disparar_pull_to_refresh(ev, 0.0, -60.0) is False

    # NÃO dispara durante reentrância (is_refreshing=True) nem dentro do cooldown 1.5s
    assert deve_disparar_pull_to_refresh("overscroll", 0.0, -60.0, is_refreshing=True) is False
    assert deve_disparar_pull_to_refresh("overscroll", 0.0, -60.0, elapsed_since_last=0.5, cooldown_s=1.5) is False
    assert deve_disparar_pull_to_refresh("overscroll", 0.0, -60.0, elapsed_since_last=1.49, cooldown_s=1.5) is False
    assert deve_disparar_pull_to_refresh("overscroll", 0.0, -60.0, elapsed_since_last=1.50, cooldown_s=1.5) is True


def test_pull_to_refresh_disparo_reentrancia_cooldown_noop_e_zero_vertical_drag():
    now_t = [100.0]
    page = _DummyPage(width=390.0, is_dark=True)
    reloads = [0]
    reentrancia_bloqueada = [False]
    indicator_updates = [0]

    ptr: MobilePullToRefresh

    def _on_refresh():
        reloads[0] += 1
        assert ptr.is_refreshing is True
        assert ptr.indicator.visible is True
        # Tentativa de disparo duplo durante execução deve ser bloqueada pela trava is_refreshing
        disparo_duplo = ptr.handle_scroll(
            type("SE", (), {"event_type": "overscroll", "pixels": 0.0, "overscroll": -60.0})()
        )
        reentrancia_bloqueada[0] = (disparo_duplo is False)

    ptr = MobilePullToRefresh(
        page=page,
        on_refresh=_on_refresh,
        is_dark=True,
        threshold=-35.0,
        cooldown_s=1.5,
        scroll_interval=150,
        clock=lambda: now_t[0],
    )
    ptr.indicator.update = lambda: indicator_updates.__setitem__(0, indicator_updates[0] + 1)

    scroll_col = ptr.wrap_scrollable(ft.Container(content=ft.Text("Lista")))
    assert scroll_col.scroll_interval == 150
    assert callable(scroll_col.on_scroll)

    # ZERO GestureDetector / on_vertical_drag_update no wrapper
    for ctrl in _percorrer(scroll_col):
        assert not isinstance(ctrl, ft.GestureDetector)
        assert getattr(ctrl, "on_vertical_drag_update", None) is None
        assert getattr(ctrl, "on_vertical_drag_start", None) is None
        assert getattr(ctrl, "on_vertical_drag_end", None) is None

    # 1) Rolagem normal no meio da tela e overscroll abaixo do limiar -> no-op (0 updates, 0 reloads)
    assert ptr.handle_scroll(type("SE", (), {"event_type": "update", "pixels": 120.0, "overscroll": 0.0})()) is False
    assert ptr.handle_scroll(type("SE", (), {"event_type": "overscroll", "pixels": 40.0, "overscroll": -50.0})()) is False
    assert ptr.handle_scroll(type("SE", (), {"event_type": "overscroll", "pixels": 0.0, "overscroll": -15.0})()) is False
    assert ptr.handle_scroll(type("SE", (), {"event_type": "end", "pixels": 0.0, "overscroll": 0.0})()) is False
    assert reloads[0] == 0
    assert indicator_updates[0] == 0
    assert page.update_calls == 0

    # 2) Puxar no topo além do limiar (-45 <= -35) -> dispara reload + bloqueia reentrância + atualiza só indicador
    disparou = ptr.handle_scroll(type("SE", (), {"event_type": "overscroll", "pixels": 0.0, "overscroll": -45.0})())
    assert disparou is True
    assert reloads[0] == 1
    assert reentrancia_bloqueada[0] is True
    assert ptr.is_refreshing is False
    assert ptr.indicator.visible is False
    assert indicator_updates[0] == 2  # show + hide exclusivamente no indicator
    assert page.update_calls == 0     # JAMAIS page.update()

    # 3) Cooldown de 1.5s: +0.8s bloqueia; +1.6s permite novo refresh
    now_t[0] = 100.8
    assert ptr.handle_scroll(type("SE", (), {"event_type": "overscroll", "pixels": 0.0, "overscroll": -50.0})()) is False
    assert reloads[0] == 1

    now_t[0] = 101.6
    assert ptr.handle_scroll(type("SE", (), {"event_type": "overscroll", "pixels": 0.0, "overscroll": -50.0})()) is True
    assert reloads[0] == 2
    assert ptr.is_refreshing is False
    assert ptr.indicator.visible is False


def test_pull_to_refresh_excecao_libera_trava_no_finally_sync_e_async(monkeypatch):
    feedbacks: list[tuple] = []
    monkeypatch.setattr(T, "mostrar_feedback", lambda page, msg, tipo="info": feedbacks.append((msg, tipo)))

    page = _DummyPage(width=390.0, is_dark=False)

    # 1) Callback síncrono lançando erro de rede -> finally libera is_refreshing e oculta indicador
    def _falha_sync():
        raise RuntimeError("Timeout Supabase")

    ptr_sync = MobilePullToRefresh(page=page, on_refresh=_falha_sync, is_dark=False)
    res_sync = ptr_sync.handle_scroll(
        type("SE", (), {"event_type": "overscroll", "pixels": 0.0, "overscroll": -50.0})()
    )
    assert res_sync is True
    assert ptr_sync.is_refreshing is False
    assert ptr_sync.indicator.visible is False
    assert ptr_sync.last_refresh_at is not None
    assert len(feedbacks) == 1 and feedbacks[0][1] == "erro"

    # 2) Callback assíncrono lançando erro -> finally libera is_refreshing e oculta indicador
    async def _falha_async():
        await asyncio.sleep(0)
        raise ConnectionError("Sem conexão")

    ptr_async = MobilePullToRefresh(page=page, on_refresh=_falha_async, is_dark=True)
    res_async = asyncio.run(ptr_async.trigger_refresh_async())
    assert res_async is True
    assert ptr_async.is_refreshing is False
    assert ptr_async.indicator.visible is False
    assert ptr_async.last_refresh_at is not None
    assert len(feedbacks) == 2 and feedbacks[1][1] == "erro"


# =============================================================================
# 3. E2E & VALIDADOR RECURSIVO ANTI-GRAY-BOX (INÍCIO + CONTAS & CARTÕES)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_e2e_anti_gray_box_inicio_e_contas_cartoes_mobile_e_desktop(monkeypatch, is_dark):
    import services.supabase_client as db
    from services import dashboard_service as dsvc

    _mock_shell_db(monkeypatch)
    invalidacoes: list[str] = []
    monkeypatch.setattr(db, "invalidar_cache", lambda tipo=None: invalidacoes.append(str(tipo)))
    monkeypatch.setattr(
        db,
        "obter_lista_contas_resumo",
        lambda *_a, **_kw: {
            "contas": [{"id": "c-1", "nome": "Santander", "tipo": "conta_corrente", "saldo_atual": 500.0}],
            "resumo": {"saldo_total_atual": 500.0},
        },
    )
    monkeypatch.setattr(
        db,
        "listar_cartoes",
        lambda *_a, **_kw: [
            {
                "id": "k-1",
                "nome": "Nubank",
                "ultimos_digitos": "1042",
                "bandeira": "mastercard",
                "conta_id": "c-1",
                "dia_fechamento": 10,
                "dia_vencimento": 17,
                "limite_total": 4000.0,
                "limite_disponivel": 3200.0,
                "fatura_atual": 800.0,
            }
        ],
    )
    monkeypatch.setattr(db, "listar_faturas", lambda *_a, **_kw: [])
    monkeypatch.setattr(db, "obter_resumo_cartoes", lambda *_a, **_kw: {"total_faturas_abertas": 800.0})
    monkeypatch.setattr(dsvc, "peek_dashboard_snapshot_cache", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        dsvc,
        "get_dashboard_snapshot",
        lambda *_a, **_kw: {
            "totais": {"receitas": 3000.0, "despesas": 1200.0, "saldo": 1800.0},
            "potes": {"potes": [], "renda": 3000.0, "total_gasto": 1200.0},
            "caixinhas": [],
            "lancamentos": [],
            "contas": [],
            "cartoes": [],
        },
    )
    monkeypatch.setattr(dsvc, "invalidate_dashboard_cache", lambda *_a, **_kw: invalidacoes.append("dash_session"))

    # 1) Contas & Cartões Mobile (390px) — PTR ativo, Bottom Nav unificada, Anti-Gray-Box limpo
    page_cc_m = _DummyPage(width=390.0, is_dark=is_dark, route=router.ROTA_CONTAS_CARTOES)
    view_cc_m = ccv.criar_view_contas_cartoes(page_cc_m)
    assert _extrair_slots_bottom_nav(view_cc_m) == ["Início", "Cartões", "+", "Análises", "Mais"]
    ptr_cc = getattr(view_cc_m, "_dembase_pull_to_refresh", None)
    assert isinstance(ptr_cc, MobilePullToRefresh)
    assert ptr_cc.handle_scroll(
        type("SE", (), {"event_type": "overscroll", "pixels": 0.0, "overscroll": -50.0})()
    ) is True
    assert "contas" in invalidacoes and "cartoes" in invalidacoes
    for rc in view_cc_m.controls:
        _auditar_anti_gray_box(rc, f"e2e_cc_mobile[dark={is_dark}]")
        for ctrl in _percorrer(rc):
            assert getattr(ctrl, "on_vertical_drag_update", None) is None
    _auditar_anti_gray_box(view_cc_m.bottom_appbar, f"e2e_cc_mobile_nav[dark={is_dark}]")

    # 2) Início Mobile (390px) — PTR ativo, Bottom Nav Home (Relatórios no 5º slot), Anti-Gray-Box limpo
    invalidacoes.clear()
    page_home_m = _DummyPage(width=390.0, is_dark=is_dark, route=router.ROTA_DASHBOARD)
    view_home_m = dv.criar_view_dashboard(page_home_m)
    assert _extrair_slots_bottom_nav(view_home_m) == ["Início", "Cartões", "+", "Análises", "Relatórios"]
    ptr_home = getattr(view_home_m, "_dembase_pull_to_refresh", None)
    assert isinstance(ptr_home, MobilePullToRefresh)
    assert ptr_home.handle_scroll(
        type("SE", (), {"event_type": "overscroll", "pixels": 0.0, "overscroll": -50.0})()
    ) is True
    assert "dashboard" in invalidacoes
    for rc in view_home_m.controls:
        _auditar_anti_gray_box(rc, f"e2e_home_mobile[dark={is_dark}]")
        for ctrl in _percorrer(rc):
            assert getattr(ctrl, "on_vertical_drag_update", None) is None
    _auditar_anti_gray_box(view_home_m.bottom_appbar, f"e2e_home_mobile_nav[dark={is_dark}]")

    # 3) Desktop (1280px) — ZERO regressão (sem bottom_appbar, sem PTR mobile, Anti-Gray-Box limpo)
    page_cc_d = _DummyPage(width=1280.0, is_dark=is_dark, route=router.ROTA_CONTAS_CARTOES)
    view_cc_d = ccv.criar_view_contas_cartoes(page_cc_d)
    assert view_cc_d.bottom_appbar is None
    assert getattr(view_cc_d, "_dembase_pull_to_refresh", None) is None
    for rc in view_cc_d.controls:
        _auditar_anti_gray_box(rc, f"e2e_cc_desktop[dark={is_dark}]")

    page_home_d = _DummyPage(width=1280.0, is_dark=is_dark, route=router.ROTA_DASHBOARD)
    view_home_d = dv.criar_view_dashboard(page_home_d)
    assert view_home_d.bottom_appbar is None
    assert getattr(view_home_d, "_dembase_pull_to_refresh", None) is None
    for rc in view_home_d.controls:
        _auditar_anti_gray_box(rc, f"e2e_home_desktop[dark={is_dark}]")
