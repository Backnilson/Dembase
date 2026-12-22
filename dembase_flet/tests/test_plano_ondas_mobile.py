"""
=============================================================================
DemBase v3 — tests/test_plano_ondas_mobile.py  (Flet 1.0.1)
Suíte completa de QA & Verificação — Plano de Ondas Mobile (Dark & Light Mode).
=============================================================================
Cobre integralmente todos os requisitos obrigatórios:
1. Renderização Mobile (`width=390`) em Dark Mode & Light Mode:
   - Top Bar Mobile limpa (logo oficial `icons/icon-192.png`, título `Plano de Ondas`,
     sem hambúrguer, botões 32x32 Olhinho/Tema/Sininho, seletor perfil & mês);
   - Pílula `Ponte da Virada` + `ft.Switch` real + janela `1d..5d` com persistência
     e invalidação de cache;
   - Cards Executivos `Veredito de Hoje` (`Livre`, `✓ Cobertas`/alerta,
     `Liberdade 25%`, `Prazeres 75%`, retenção quando > 0) e `Projeção do Mês`
     (`Entradas`, `Comp.`, `Coberto`, `Pend.`), validando `build_kpi_subtle_gradient`
     100% opaco (`#RRGGBB`, ZERO `with_opacity`/alpha/hex-8);
   - Card assinatura interativo `Curva das 4 Ondas`: `height=175` finito,
     `ignore_interactions=True` no wrapper do `cv.Canvas`, nós luminosos
     (`cv.Circle`) alinhados EXATAMENTE em `(x_i, y_i)` de `compute_wave_chart_geometry`,
     4 chips seletoras (`O1`, `O2`, `O3`, `O4`), tag `Atual`, e todos os casos
     extremos (tudo zero, tudo positivo, tudo negativo, múltiplos cruzamentos do
     zero, `N != 4`, `N == 0`, `N == 1`, NaN/Inf/dimensões zero sem `ZeroDivisionError`);
   - Seleção inicial padrão na Onda Atual (`semana_atual == True` / `eh_onda_atual == True`)
     e fallback para Onda 1 quando nenhuma onda é atual + isolamento em `page.session`;
   - Troca interativa de ondas por toque (`O1` -> `O3` -> `O4`) tanto pelas colunas
     do gráfico quanto pelas chips inferiores, atualizando Raio-X e Contas & Lançamentos;
   - Raio-X completo: `Saldo trazido`, `Entradas`, `Já coberto`, `Retido p/ próximas`
     (destaque âmbar sempre que > 0, oculto quando == 0), `Pendente`, `Saldo final`;
   - Rodapé inteligente DemBox: botão sólido `Reservar R$ <valor> em DemBox` em onda
     com déficit (Dark `#10B981`/`#052E1E`, Light `#047857`/`#FFFFFF`) acionando o
     handler/modal real; faixa clicável `Ondas 1 e 2 com déficit · Toque para reservar em DemBox`
     em onda no azul saltando imediatamente para a primeira onda com déficit (`O1`);
   - `Contas & Lançamentos da Onda`: badge de contagem, pílulas de data, títulos
     truncados em 1 linha, tags de status, valores e `⇄ Mover` em itens elegíveis
     invocando persistência e invalidação de cache;
   - Modo Privacidade (Olhinho -> `R$ •••`) nos cards executivos, pílulas do gráfico,
     Raio-X e lista de itens (zero vazamento de valores);
   - `ScrollMode.HIDDEN` no scroll principal mobile e `padding.bottom >= 104`;
   - Paleta exata Light Mode (`#F4F6F9`, `#FFFFFF`, `#E5E7EB`, `#047857`/`#FFFFFF`, etc.).
2. Anti-regressão:
   - `Plano de Ondas` Desktop (`width=1366 >= 1024`) intacto;
   - Desktop Sidebar (7 itens oficiais na ordem exata) intacta;
   - Mobile Bottom Nav (`[Início, Cartões, +, Análises, Mais]`) intacta com `Mais`
     ativo em `/ondas` e zero duplicação no corpo mobile.
3. Validador recursivo Flet 1.0.1 Anti-Gray-Box em Mobile Dark & Light Mode nos
   estados extremos (`saldo == 0`, `saldo < 0`, `saldo > 0`), vazio, loading e
   privacidade, incluindo verificação de `Container(alignment=...)` sem `width`
   explícito em badges/chips/rows, zero `expand` em `wrap=True`, zero `expand`
   vertical sob scroll, zero `None` em `controls`, dimensões finitas e `ProgressBar`.
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import date
import math
import re
from types import SimpleNamespace
from typing import Any

import flet as ft
import flet.canvas as cv
import pytest

from core import router
from core import storage
from core import theme as T
from services import ondas_service
from services import supabase_client as db
from views import ondas_view
from views import shell_view as sv
from views.widgets import ondas_chart_mobile as ocm
from views.widgets import ondas_mobile as om


_HEX6_RE = re.compile(r"^#[0-9A-F]{6}$")
_HEX8_RE = re.compile(r"^#[0-9a-fA-F]{8}$")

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


# =============================================================================
# INFRAESTRUTURA DE TESTE (DUMMY SESSION/PAGE, TRAVESSIA & ANTI-GRAY-BOX)
# =============================================================================
class _DummySession:
    def __init__(self) -> None:
        self._store: dict[str, Any] = {}

    @property
    def store(self):
        return self

    def get(self, key: str, default: Any = None) -> Any:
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
        route: str = "/ondas",
    ) -> None:
        self.web = True
        self.width = width
        self.height = height
        self.platform = ft.PagePlatform.ANDROID if width < 768 else ft.PagePlatform.WINDOWS
        self.platform_brightness = ft.Brightness.DARK if is_dark else ft.Brightness.LIGHT
        self.route = route
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.session = _DummySession()
        self.session.set("preferencia_tema", "dark" if is_dark else "light")
        self.overlay: list[Any] = []
        self.views: list[Any] = []
        self.services: list[Any] = []
        self.data: dict[str, Any] = {}
        self.loop = None
        self.on_resize = None
        self.update_calls = 0
        self.navigated_routes: list[str] = []
        self.tasks: list[tuple[Any, tuple, dict]] = []
        self.rebuild_calls = 0

    def _reconstruir_rota(self, forcar_rebuild: bool = False) -> None:
        self.rebuild_calls += 1

    def run_task(self, coro_fn, *args, **kwargs) -> None:
        self.tasks.append((coro_fn, args, kwargs))

    def flush_tasks(self) -> None:
        while self.tasks:
            pendentes = list(self.tasks)
            self.tasks.clear()
            for coro_fn, args, kwargs in pendentes:
                asyncio.run(coro_fn(*args, **kwargs))

    def update(self) -> None:
        self.update_calls += 1

    def navigate(self, rota: str) -> None:
        self.navigated_routes.append(rota)

    def show_dialog(self, dlg: Any) -> None:
        dlg.open = True
        self.overlay.append(dlg)

    def open(self, ctrl: Any) -> None:
        self.show_dialog(ctrl)

    def pop_dialog(self) -> None:
        if self.overlay:
            dlg = self.overlay.pop()
            try:
                dlg.open = False
            except Exception:
                pass


def _iter_controls(ctrl: Any):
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
        "appbar",
        "drawer",
    ):
        sub = getattr(ctrl, attr, None)
        if isinstance(sub, ft.Control):
            yield from _iter_controls(sub)
    for attr_list in ("controls", "actions", "items"):
        subs = getattr(ctrl, attr_list, None)
        if isinstance(subs, (list, tuple)):
            for c in subs:
                if isinstance(c, ft.Control):
                    yield from _iter_controls(c)


def _encontrar_por_data(root: Any, data_id: str) -> Any | None:
    for c in _iter_controls(root):
        if getattr(c, "data", None) == data_id:
            return c
    return None


def _extrair_textos(root: Any) -> list[str]:
    textos: list[str] = []
    for c in _iter_controls(root):
        if isinstance(c, ft.Text) and c.value is not None:
            textos.append(str(c.value))
    return textos


def _disparar_click(ctrl: Any, evento: Any = None) -> Any:
    assert ctrl is not None, "Controle alvo é None!"
    handler = getattr(ctrl, "on_click", None)
    assert callable(handler), (
        f"Controle {type(ctrl).__name__}(data={getattr(ctrl, 'data', None)!r}) não tem on_click!"
    )
    res = handler(evento)
    if asyncio.iscoroutine(res):
        return asyncio.run(res)
    return res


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
            txts = [c.value for c in _iter_controls(ctrl) if isinstance(c, ft.Text) and c.value]
            slots.append(str(txts[0]) if txts else str(data))
    return slots


def _aba_bottom_nav_ativa(tab_ctrl: ft.Control, *, is_dark: bool) -> bool:
    tk = T.obter_tokens_tema("dark" if is_dark else "light")
    icones = [c for c in _iter_controls(tab_ctrl) if isinstance(c, ft.Icon)]
    assert len(icones) == 1
    return str(icones[0].color).upper() == str(tk["PRIMARY"]).upper()


def _assert_opaque_hex6(color_str: Any, label: str = "") -> str:
    assert isinstance(color_str, str), f"[{label}] Cor deve ser str, obtido {type(color_str)}"
    s = color_str.strip().upper()
    assert "," not in s, f"[{label}] Proibida transparência ',alpha' no degradê KPI: {color_str}"
    assert "RGBA" not in s and "RGB(" not in s, f"[{label}] Proibido rgba/rgb no degradê KPI: {color_str}"
    assert not _HEX8_RE.match(s), f"[{label}] Proibido hex de 8 dígitos: {color_str}"
    assert "TRANSPARENT" not in s, f"[{label}] Proibida cor transparente no degradê KPI: {color_str}"
    assert len(s) == 7 and _HEX6_RE.match(s), (
        f"[{label}] Cor deve ser hex 100% opaco '#RRGGBB' (7 chars), obtido: {color_str!r}"
    )
    return s


def _assert_kpi_gradient(
    container: ft.Container,
    *,
    expected_accent_hex: str,
    is_dark: bool,
    label: str,
) -> None:
    grad = getattr(container, "gradient", None)
    assert isinstance(grad, ft.LinearGradient), f"[{label}] KPI deve possuir ft.LinearGradient!"
    assert grad.begin == ft.Alignment.TOP_CENTER, f"[{label}] begin deve ser TOP_CENTER"
    assert grad.end == ft.Alignment.BOTTOM_CENTER, f"[{label}] end deve ser BOTTOM_CENTER"
    assert grad.stops == [0.0, 0.36, 1.0], f"[{label}] stops esperados [0.0, 0.36, 1.0], obtido {grad.stops}"
    assert isinstance(grad.colors, list) and len(grad.colors) == 3

    c0 = _assert_opaque_hex6(grad.colors[0], f"{label}:top")
    c1 = _assert_opaque_hex6(grad.colors[1], f"{label}:mid")
    c2 = _assert_opaque_hex6(grad.colors[2], f"{label}:bot")

    expected_surface = "#141B26" if is_dark else "#FFFFFF"
    expected_ratio = T.KPI_GRADIENT_RATIO_DARK if is_dark else T.KPI_GRADIENT_RATIO_LIGHT
    expected_top = T.blend_hex(expected_surface, expected_accent_hex, expected_ratio)

    assert c0 == expected_top, f"[{label}] cor topo esperada {expected_top}, obtida {c0}"
    assert c1 == expected_surface, f"[{label}] cor do meio deve ser {expected_surface}"
    assert c2 == expected_surface, f"[{label}] cor da base deve ser {expected_surface}"
    assert getattr(container, "bgcolor", None) is not None, f"[{label}] bgcolor sólido obrigatório"
    assert getattr(container, "border", None) is not None, f"[{label}] border obrigatória"


def _assert_todos_gradientes_opacos(root: ft.Control, contexto: str = "root") -> int:
    qtd = 0
    for idx, c in enumerate(_iter_controls(root)):
        grad = getattr(c, "gradient", None)
        if isinstance(grad, ft.LinearGradient):
            qtd += 1
            assert grad.colors, f"[{contexto}] LinearGradient #{idx} sem cores"
            for ci, cor in enumerate(grad.colors):
                _assert_opaque_hex6(cor, f"{contexto}/grad[{idx}].colors[{ci}]")
    return qtd


def _expand_esta_ativo(ctrl: Any) -> bool:
    exp = getattr(ctrl, "expand", None)
    if isinstance(exp, bool):
        return exp
    if isinstance(exp, (int, float)):
        return True
    return False


def _validar_padding(pad_val: Any, caminho: str) -> None:
    if pad_val is None:
        return
    if isinstance(pad_val, (int, float)) and not isinstance(pad_val, bool):
        if not math.isfinite(pad_val) or pad_val < 0:
            raise AssertionError(f"[Anti-Gray-Box #4] padding inválido ({pad_val!r}) em {caminho}")
        return
    for lado in ("left", "right", "top", "bottom"):
        v = getattr(pad_val, lado, None)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if not math.isfinite(v) or v < 0:
                raise AssertionError(f"[Anti-Gray-Box #4] padding.{lado} inválido ({v!r}) em {caminho}")


def _auditar_anti_gray_box(
    root: ft.Control,
    caminho: str = "root",
    *,
    ancestral_scroll_vertical: bool = False,
    ancestral_wrap_ou_scroll_h: bool = False,
    verificar_alignment_sem_width: bool = True,
    em_stack_posicionado: bool = False,
) -> None:
    """
    Validador recursivo estrito Anti-Gray-Box (Flet 1.0.1 / Flutter):
      1) ZERO `expand` dentro de `Row(wrap=True)` / `Column(wrap=True)`.
      2) ZERO `expand` em filhos diretos de `Row`/`Column` com `scroll` ativo e
         ZERO `expand` vertical em `Column` sob ancestral rolável;
         `ListView`/`GridView` sob scroll vertical com `height` finito positivo.
      3) `expand` numérico estritamente `int >= 1` (nunca `0`, negativo ou `float`).
      4) Dimensões (`width`, `height`, `spacing`, `run_spacing`, `border_radius`,
         `padding`) sempre finitas e não-negativas (`>= 0`); `ProgressBar.value`
         estritamente clampado em `[0.0, 1.0]` (ou `None`).
      5) ZERO `None` em `.controls`, `.actions`, `.items`; ZERO hex 8 dígitos;
         ZERO `on_vertical_drag_update`.
      6) ZERO `Container(alignment=...)` sem `width` explícito (nem `expand`)
         em badges/pílulas/chips ou dentro de `Row(wrap=True)`/`Row(scroll=...)`.
    """
    if root is None:
        raise AssertionError(f"[Anti-Gray-Box #5] Controle None encontrado em {caminho}")

    nome_cls = type(root).__name__
    caminho_atual = f"{caminho}/{nome_cls}"

    if getattr(root, "on_vertical_drag_update", None) is not None:
        raise AssertionError(f"[Anti-Gray-Box] on_vertical_drag_update proibido em {caminho_atual}")

    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        if isinstance(exp, float):
            raise AssertionError(f"[Anti-Gray-Box #3] expand float proibido ({exp!r}) em {caminho_atual}")
        if isinstance(exp, int) and exp <= 0:
            raise AssertionError(f"[Anti-Gray-Box #3] expand numérico <= 0 proibido ({exp!r}) em {caminho_atual}")

    for attr_dim in ("width", "height", "spacing", "run_spacing"):
        val_dim = getattr(root, attr_dim, None)
        if isinstance(val_dim, (int, float)) and not isinstance(val_dim, bool):
            if not math.isfinite(val_dim) or val_dim < 0:
                raise AssertionError(f"[Anti-Gray-Box #4] {attr_dim} inválido ({val_dim!r}) em {caminho_atual}")

    _validar_padding(getattr(root, "padding", None), caminho_atual)

    br = getattr(root, "border_radius", None)
    if isinstance(br, (int, float)) and not isinstance(br, bool):
        if not math.isfinite(br) or br < 0:
            raise AssertionError(f"[Anti-Gray-Box #4] border_radius inválido ({br!r}) em {caminho_atual}")

    for attr_cor in ("bgcolor", "color"):
        c_val = getattr(root, attr_cor, None)
        if isinstance(c_val, str) and _HEX8_RE.match(c_val.strip()):
            raise AssertionError(
                f"[Anti-Gray-Box #5] Hex de 8 dígitos proibido em {caminho_atual}.{attr_cor}: {c_val}"
            )

    grad = getattr(root, "gradient", None)
    if isinstance(grad, ft.LinearGradient):
        for g_cor in (grad.colors or []):
            if isinstance(g_cor, str) and _HEX8_RE.match(g_cor.strip()):
                raise AssertionError(
                    f"[Anti-Gray-Box #5] Hex de 8 dígitos em gradiente de {caminho_atual}: {g_cor}"
                )

    # Regra crítica Flet 1.0.1: Container(alignment=...) sem width explícito em badges/chips/rows
    if verificar_alignment_sem_width and isinstance(root, ft.Container) and not em_stack_posicionado:
        al = getattr(root, "alignment", None)
        w = getattr(root, "width", None)
        if al is not None and w is None:
            if ancestral_wrap_ou_scroll_h or not _expand_esta_ativo(root):
                raise AssertionError(
                    f"[Anti-Gray-Box] Container(alignment={al!r}) sem width explícito "
                    f"em {caminho_atual} (data={getattr(root, 'data', None)!r})"
                )

    if isinstance(root, ft.ProgressBar):
        val_pb = getattr(root, "value", None)
        if val_pb is not None:
            if not isinstance(val_pb, (int, float)) or isinstance(val_pb, bool):
                raise AssertionError(f"[Anti-Gray-Box #4] ProgressBar.value não-numérico ({val_pb!r}) em {caminho_atual}")
            if not math.isfinite(val_pb) or not (0.0 <= float(val_pb) <= 1.0):
                raise AssertionError(
                    f"[Anti-Gray-Box #4] ProgressBar.value fora de [0.0, 1.0] ({val_pb!r}) em {caminho_atual}"
                )

    if isinstance(root, (ft.ListView, ft.GridView)):
        dim_h = getattr(root, "height", None)
        if ancestral_scroll_vertical:
            if not isinstance(dim_h, (int, float)) or isinstance(dim_h, bool) or not math.isfinite(dim_h) or dim_h <= 0:
                raise AssertionError(
                    f"[Anti-Gray-Box #2] {nome_cls} sem height finito/positivo ({dim_h!r}) em {caminho_atual}"
                )

    scroll_mode = getattr(root, "scroll", None)
    eh_scroll_ativo = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_row_scroll = isinstance(root, ft.Row) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_col_scroll = isinstance(root, ft.Column) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
    proximo_scroll_vertical = ancestral_scroll_vertical or eh_col_scroll
    proximo_wrap_ou_scroll_h = ancestral_wrap_ou_scroll_h or eh_wrap or eh_row_scroll

    filhos = getattr(root, "controls", None)
    if filhos is not None:
        for idx, filho in enumerate(filhos):
            if filho is None:
                raise AssertionError(f"[Anti-Gray-Box #5] None encontrado em .controls[{idx}] de {caminho_atual}")
            exp_filho = getattr(filho, "expand", None)
            exp_ativo = _expand_esta_ativo(filho)
            if eh_wrap and exp_ativo:
                raise AssertionError(
                    f"[Anti-Gray-Box #1] {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(wrap=True) em {caminho_atual}[{idx}]"
                )
            if eh_scroll_ativo and exp_ativo:
                raise AssertionError(
                    f"[Anti-Gray-Box #2] {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(scroll={scroll_mode!r}) em {caminho_atual}[{idx}]"
                )
            if isinstance(root, ft.Column) and ancestral_scroll_vertical and exp_ativo:
                raise AssertionError(
                    f"[Anti-Gray-Box #2] {type(filho).__name__}(expand={exp_filho!r}) "
                    f"em Column sob scroll vertical em {caminho_atual}[{idx}]"
                )
            if isinstance(filho, ft.Control):
                filho_stack_pos = isinstance(root, ft.Stack) and any(
                    getattr(filho, lado, None) is not None for lado in ("top", "bottom", "left", "right")
                )
                _auditar_anti_gray_box(
                    filho,
                    f"{caminho_atual}[{idx}]",
                    ancestral_scroll_vertical=proximo_scroll_vertical,
                    ancestral_wrap_ou_scroll_h=proximo_wrap_ou_scroll_h,
                    verificar_alignment_sem_width=verificar_alignment_sem_width,
                    em_stack_posicionado=filho_stack_pos,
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
                ancestral_wrap_ou_scroll_h=proximo_wrap_ou_scroll_h,
                verificar_alignment_sem_width=verificar_alignment_sem_width,
            )

    for attr_list in ("actions", "items"):
        lista_extra = getattr(root, attr_list, None)
        if isinstance(lista_extra, (list, tuple)):
            for idx, item in enumerate(lista_extra):
                if item is None:
                    raise AssertionError(
                        f"[Anti-Gray-Box #5] None encontrado em .{attr_list}[{idx}] de {caminho_atual}"
                    )
                if isinstance(item, ft.Control):
                    _auditar_anti_gray_box(
                        item,
                        f"{caminho_atual}.{attr_list}[{idx}]",
                        ancestral_scroll_vertical=proximo_scroll_vertical,
                        ancestral_wrap_ou_scroll_h=proximo_wrap_ou_scroll_h,
                        verificar_alignment_sem_width=verificar_alignment_sem_width,
                    )


# =============================================================================
# DATASETS REALISTAS (STITCH DEZEMBRO, RETENÇÃO, EXTREMOS & MOCKS)
# =============================================================================
def _make_plano_stitch_dezembro() -> dict[str, Any]:
    """
    Dataset espelho realista dos protótipos Stitch Mobile Dark & Light:
      - Onda 1 (01–07): saldo -129,65 (déficit 129,65), 1 receita + 2 itens (1 pendente movível)
      - Onda 2 (08–14): saldo -195,66 (déficit 195,66), 1 receita + 1 item pago
      - Onda 3 (15–21): Onda Atual (`semana_atual=True`), saldo +496,34 (no azul), 1 receita + 1 fatura coberta
      - Onda 4 (22–31): prevista, saldo +962,27 (no azul, pendente 18,07 movível)
    """
    ondas = [
        {
            "onda_id": "semana_1",
            "semana_id": "semana_1",
            "ordem": 1,
            "dia_inicio": 1,
            "dia_fim": 7,
            "label_data": "01–07",
            "titulo": "Semana 1 (01–07)",
            "status_entrada": "Recebida",
            "semana_atual": False,
            "eh_onda_atual": False,
            "receitas": [
                {"id": "r1", "descricao": "Salário", "valor": 2691.08, "data": "2026-12-04", "pago": True, "conta_nome": "Santander"},
            ],
            "entrada_total": 2691.08,
            "saldo_inicio": 0.0,
            "saldo_anterior": 0.0,
            "total_coberto_dembox_ou_pago": 2820.73,
            "total_pendente": 0.0,
            "cobertura_dembox_ponte": 0.0,
            "saldo_fim": -129.65,
            "saldo_final": -129.65,
            "deficit_liquido": 129.65,
            "falta_cobrir": 129.65,
            "retido_para_proximas_ondas": 0.0,
            "detalhes_retencao": [],
            "sobra_projetada": -129.65,
            "status_onda": "deficit",
            "badge_texto": "Falta R$ 129,65",
            "candidatos_abastecimento_direto": [
                {"caixinha_id": "bx-aluguel", "titulo": "DemBox · Aluguel", "valor_faltando": 129.65, "tipo_item": "dembox"}
            ],
            "itens": [
                {
                    "item_chave": "box:bx-aluguel",
                    "titulo": "DemBox · Aluguel",
                    "tipo_item": "dembox",
                    "data": "2026-12-05",
                    "valor_total": 1150.00,
                    "valor_coberto": 1150.00,
                    "valor_faltando": 0.0,
                    "status_cobertura": "coberto",
                    "status_label": "Já guardado no DemBox",
                    "subtitulo": "Já guardado no DemBox",
                },
                {
                    "item_chave": "lanc:d-internet",
                    "titulo": "Internet Fibra",
                    "tipo_item": "despesa",
                    "data": "2026-12-06",
                    "valor_total": 129.65,
                    "valor_coberto": 0.0,
                    "valor_faltando": 129.65,
                    "status_cobertura": "pendente",
                    "status_label": "Pendente",
                    "subtitulo": "Vence em 06/12",
                },
            ],
        },
        {
            "onda_id": "semana_2",
            "semana_id": "semana_2",
            "ordem": 2,
            "dia_inicio": 8,
            "dia_fim": 14,
            "label_data": "08–14",
            "titulo": "Semana 2 (08–14)",
            "status_entrada": "Recebida",
            "semana_atual": False,
            "eh_onda_atual": False,
            "receitas": [
                {"id": "r2", "descricao": "Renda Extra", "valor": 190.00, "data": "2026-12-10", "pago": True},
            ],
            "entrada_total": 190.00,
            "saldo_inicio": -129.65,
            "saldo_anterior": -129.65,
            "total_coberto_dembox_ou_pago": 256.01,
            "total_pendente": 0.0,
            "cobertura_dembox_ponte": 0.0,
            "saldo_fim": -195.66,
            "saldo_final": -195.66,
            "deficit_liquido": 195.66,
            "falta_cobrir": 195.66,
            "retido_para_proximas_ondas": 0.0,
            "detalhes_retencao": [],
            "sobra_projetada": -195.66,
            "status_onda": "deficit",
            "badge_texto": "Falta R$ 195,66",
            "candidatos_abastecimento_direto": [],
            "itens": [
                {
                    "item_chave": "lanc:d-energia",
                    "titulo": "Energia Elétrica",
                    "tipo_item": "despesa",
                    "data": "2026-12-12",
                    "valor_total": 256.01,
                    "valor_coberto": 256.01,
                    "valor_faltando": 0.0,
                    "status_cobertura": "pago",
                    "status_label": "Pago",
                    "subtitulo": "Pago",
                },
            ],
        },
        {
            "onda_id": "semana_3",
            "semana_id": "semana_3",
            "ordem": 3,
            "dia_inicio": 15,
            "dia_fim": 21,
            "label_data": "15–21",
            "titulo": "Semana 3 (15–21)",
            "status_entrada": "Prevista",
            "semana_atual": True,
            "eh_onda_atual": True,
            "receitas": [
                {"id": "r3", "descricao": "Receita / Salário", "valor": 692.00, "data": "2026-12-20", "pago": False, "conta_nome": "Santander"},
            ],
            "entrada_total": 692.00,
            "saldo_inicio": -195.66,
            "saldo_anterior": -195.66,
            "total_coberto_dembox_ou_pago": 0.0,
            "total_pendente": 0.0,
            "cobertura_dembox_ponte": 0.0,
            "saldo_fim": 496.34,
            "saldo_final": 496.34,
            "deficit_liquido": 0.0,
            "falta_cobrir": 0.0,
            "retido_para_proximas_ondas": 0.0,
            "detalhes_retencao": [],
            "sobra_projetada": 496.34,
            "status_onda": "coberta",
            "badge_texto": "Coberta · No azul",
            "candidatos_abastecimento_direto": [],
            "itens": [
                {
                    "item_chave": "fat:fat-mp",
                    "titulo": "Fatura MercadoPago",
                    "tipo_item": "fatura",
                    "data": "2026-12-19",
                    "valor_total": 110.16,
                    "valor_coberto": 110.16,
                    "valor_faltando": 0.0,
                    "status_cobertura": "coberto",
                    "status_label": "Já guardado no DemBox",
                    "subtitulo": "Vence em 19/12",
                    "permite_mover": True,
                },
            ],
        },
        {
            "onda_id": "semana_4",
            "semana_id": "semana_4",
            "ordem": 4,
            "dia_inicio": 22,
            "dia_fim": 31,
            "label_data": "22–31",
            "titulo": "Semana 4 (22–31)",
            "status_entrada": "Prevista",
            "semana_atual": False,
            "eh_onda_atual": False,
            "receitas": [
                {"id": "r4", "descricao": "Bônus Fim de Mês", "valor": 484.00, "data": "2026-12-30", "pago": False},
            ],
            "entrada_total": 484.00,
            "saldo_inicio": 496.34,
            "saldo_anterior": 496.34,
            "total_coberto_dembox_ou_pago": 0.0,
            "total_pendente": 18.07,
            "cobertura_dembox_ponte": 0.0,
            "saldo_fim": 962.27,
            "saldo_final": 962.27,
            "deficit_liquido": 0.0,
            "falta_cobrir": 0.0,
            "retido_para_proximas_ondas": 0.0,
            "detalhes_retencao": [],
            "sobra_projetada": 962.27,
            "status_onda": "coberta",
            "badge_texto": "Coberta · No azul",
            "candidatos_abastecimento_direto": [],
            "itens": [
                {
                    "item_chave": "fat:fat-santander",
                    "titulo": "Fatura Santander Visa",
                    "tipo_item": "fatura",
                    "data": "2026-12-28",
                    "valor_total": 18.07,
                    "valor_coberto": 0.0,
                    "valor_faltando": 18.07,
                    "status_cobertura": "pendente",
                    "status_label": "Pendente",
                    "subtitulo": "Vence em 28/12",
                },
            ],
        },
    ]
    return {
        "ano": 2026,
        "mes": 12,
        "tem_receitas": True,
        "ponte_virada_ativa": False,
        "ponte_virada_dias": 3,
        "ondas": ondas,
        "resumo": {
            "total_entradas": 4057.08,
            "total_compromissos": 3094.81,
            "total_coberto": 3076.74,
            "total_pendente": 18.07,
            "salario_puro_projetado": 962.27,
            "saldo_inicial": 0.0,
            "saldo_final_mes": 962.27,
            "sobra_onda_atual_bruta": 496.34,
            "retido_proximas_ondas_hoje": 0.0,
            "detalhes_retencao_hoje": [],
            "sobra_real_hoje": 496.34,
            "sugestao_liberdade_hoje": 124.08,
            "sugestao_prazeres_hoje": 372.26,
            "perc_liberdade": 25.0,
            "perc_prazeres": 75.0,
            "todas_futuras_cobertas": True,
            "cobertura_dembox_ponte_total": 0.0,
            "texto_trava_caixa_livre": "✅ Próximas semanas cobertas · sobra 100% livre",
            "texto_veredito_home": "Hoje: R$ 496,34 livre · Próx. (22–31): +R$ 962,27 livres",
        },
    }


def _make_plano_com_retencao() -> dict[str, Any]:
    """Plano real gerado por `calcular_plano_ondas` com `retido_para_proximas_ondas > 0`."""
    return ondas_service.calcular_plano_ondas(
        ano=2026,
        mes=12,
        receitas=[
            {"id": "r1", "descricao": "Salário", "valor": 2000.0, "data": "2026-12-05", "status": "Pago"},
            {"id": "r2", "descricao": "Vale", "valor": 600.0, "data": "2026-12-20", "status": "Pendente"},
        ],
        despesas=[
            {"id": "d1", "descricao": "Aluguel", "valor": 1000.0, "data": "2026-12-06", "status": "Pendente"},
            {"id": "d3", "descricao": "Condomínio", "valor": 750.0, "data": "2026-12-20", "status": "Pendente"},
        ],
        hoje=date(2026, 12, 6),
    )


def _mock_db_ondas(monkeypatch, plano: dict[str, Any]) -> None:
    monkeypatch.setattr(storage, "_ler_local_json", lambda page=None: {})
    monkeypatch.setattr(storage, "_salvar_local_json", lambda dados, page=None: None)
    monkeypatch.setattr(ondas_service, "carregar_plano_ondas_mes", lambda _db, _a, _m, _p=None: plano)
    monkeypatch.setattr(db, "listar_contas", lambda: [{"id": "c1", "nome": "Santander"}])
    if hasattr(db, "ler_perfil"):
        monkeypatch.setattr(db, "ler_perfil", lambda *_a, **_kw: {"nome": "Denilson"})
    if hasattr(db, "contar_notificacoes_nao_lidas"):
        monkeypatch.setattr(db, "contar_notificacoes_nao_lidas", lambda *_a, **_kw: 2)
    if hasattr(db, "contar_inbox_pendentes"):
        monkeypatch.setattr(db, "contar_inbox_pendentes", lambda *_a, **_kw: 0)
    if hasattr(db, "listar_membros"):
        monkeypatch.setattr(db, "listar_membros", lambda *_a, **_kw: [])
    if hasattr(db, "eh_modo_demo"):
        monkeypatch.setattr(db, "eh_modo_demo", lambda *_a, **_kw: False)


# =============================================================================
# 1. RENDERIZAÇÃO MOBILE 390px (DARK & LIGHT) + TOP BAR + GRADIENTES OPACOS
# =============================================================================
class TestRenderizacaoMobileDarkLight:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_mobile_390_completo_topbar_ponte_kpis_opacos_e_paleta(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        plano = _make_plano_stitch_dezembro()
        _mock_db_ondas(monkeypatch, plano)

        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark, route="/ondas")
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        ctrl = getattr(view, "_ondas_mobile_controller", None)
        assert ctrl is not None
        assert getattr(view, "_ondas_desktop_controller", None) is None
        assert ctrl.selected_wave_id == "semana_3"
        assert ctrl.selected_wave_index == 2

        # 1) Top Bar Mobile limpa (logo oficial icon-192.png, título Plano de Ondas, sem hambúrguer)
        assert _encontrar_por_data(view, "topbar_btn_menu") is None
        topbars = [c for c in _iter_controls(view) if getattr(c, "data", None) == "topbar_mobile"]
        assert len(topbars) == 1

        logo = _encontrar_por_data(view, "mobile_topbar_logo")
        assert logo is not None
        logo_img = logo if isinstance(logo, ft.Image) else getattr(logo, "content", None)
        assert isinstance(logo_img, ft.Image)
        assert "icon-192.png" in str(logo_img.src)

        titulo = _encontrar_por_data(view, "mobile_topbar_title")
        assert titulo is not None and titulo.value == "Plano de Ondas"

        for btn_id in ("mobile_btn_privacidade", "mobile_btn_tema", "topbar_btn_sininho"):
            b = _encontrar_por_data(view, btn_id)
            assert b is not None, f"Botão {btn_id} ausente na Top Bar Mobile"
            assert b.width == 32 and b.height == 32

        assert _encontrar_por_data(view, "topbar_seletor_mes_mobile_cc") is not None

        root = ctrl.root
        textos = " | ".join(_extrair_textos(root))

        # 2) Pílula Ponte da Virada + ft.Switch real
        ponte_card = _encontrar_por_data(root, "ondas_mobile_ponte_card")
        sw_ponte = _encontrar_por_data(root, "ondas_mobile_ponte_switch")
        assert isinstance(ponte_card, ft.Container)
        assert isinstance(sw_ponte, ft.Switch)
        assert sw_ponte.value is False
        assert "Ponte da Virada" in " | ".join(_extrair_textos(ponte_card))

        # 3) 2 Cards Executivos com build_kpi_subtle_gradient 100% opaco (ZERO with_opacity)
        kpi_ver = _encontrar_por_data(root, "ondas_mobile_kpi_veredito")
        kpi_proj = _encontrar_por_data(root, "ondas_mobile_kpi_projecao")
        assert isinstance(kpi_ver, ft.Container) and isinstance(kpi_proj, ft.Container)

        accent_green = "#10B981" if is_dark else "#059669"
        _assert_kpi_gradient(kpi_ver, expected_accent_hex=accent_green, is_dark=is_dark, label="mob_kpi_veredito")
        _assert_kpi_gradient(kpi_proj, expected_accent_hex=accent_green, is_dark=is_dark, label="mob_kpi_projecao")
        assert _assert_todos_gradientes_opacos(root, f"ondas_mobile_grads[dark={is_dark}]") == 2

        txt_ver = " | ".join(_extrair_textos(kpi_ver))
        for esperado in ("Veredito de Hoje", "✓ Cobertas", "Livre: R$ 496,34", "Liberdade 25%", "R$ 124,08", "Prazeres 75%", "R$ 372,26"):
            assert esperado in txt_ver, f"Texto esperado ausente no Veredito de Hoje: {esperado}"

        # Pílulas Liberdade 25% e Prazeres 75% com no_wrap=True para não espremer
        pill_lib = _encontrar_por_data(kpi_ver, "ondas_mobile_sugestao_liberdade")
        pill_praz = _encontrar_por_data(kpi_ver, "ondas_mobile_sugestao_prazeres")
        assert pill_lib is not None and pill_lib.expand == 1
        assert pill_praz is not None and pill_praz.expand == 1
        for t in _iter_controls(pill_lib):
            if isinstance(t, ft.Text):
                assert t.no_wrap is True

        txt_proj = " | ".join(_extrair_textos(kpi_proj))
        for esperado in ("Projeção do Mês", "R$ 962,27", "Entradas", "Comp.", "Coberto", "Pend."):
            assert esperado in txt_proj, f"Texto esperado ausente em Projeção do Mês: {esperado}"

        # 4) Card Curva das 4 Ondas
        assert "Curva das 4 Ondas" in textos
        assert "No azul" in textos and "Atenção" in textos
        for chip_lbl in ("O1 · 01–07", "O2 · 08–14", "O3 · 15–21", "O4 · 22–31"):
            assert chip_lbl in textos

        # 5) Raio-X da Onda 3 (Onda Atual)
        rx_card = _encontrar_por_data(root, "ondas_mobile_raio_x_card")
        assert isinstance(rx_card, ft.Container)
        txt_rx = " | ".join(_extrair_textos(rx_card))
        for esperado in ("Onda 3 · 15–21 Dez", "Atual", "No azul", "Saldo trazido", "-R$ 195,66", "Entradas", "+R$ 692,00", "Já coberto", "Pendente", "Saldo final", "+R$ 496,34"):
            assert esperado in txt_rx
        assert _encontrar_por_data(rx_card, "ondas_mobile_rx_retido") is None  # retido == 0 -> oculto

        # 6) Contas & Lançamentos da Onda 3
        itens_card = _encontrar_por_data(root, "ondas_mobile_itens_card")
        assert isinstance(itens_card, ft.Container)
        txt_itens = " | ".join(_extrair_textos(itens_card))
        for esperado in ("Contas & Lançamentos da Onda", "2 itens", "20/12", "Receita / Salário", "Entrada prevista", "+R$ 692,00", "19/12", "Fatura MercadoPago", "Coberta no DemBox", "-R$ 110,16", "⇄ Mover"):
            assert esperado in txt_itens
        assert "Fatura Santander Visa" not in txt_itens
        assert "Energia Elétrica" not in txt_itens

        # 7) Paleta Light Mode exata (#F4F6F9 bg, #FFFFFF cards, #E5E7EB borders, #047857 CTA/#FFFFFF text)
        if not is_dark:
            assert str(view.bgcolor).upper() == "#F4F6F9"
            assert str(ponte_card.bgcolor).upper() == "#FFFFFF"
            assert str(ponte_card.border.top.color).upper() == "#E5E7EB"
            assert str(rx_card.bgcolor).upper() == "#FFFFFF"
            assert str(rx_card.border.top.color).upper() == "#E5E7EB"
            assert str(itens_card.bgcolor).upper() == "#FFFFFF"
            assert str(itens_card.border.top.color).upper() == "#E5E7EB"

            # Chip ativa O3 no Light: #ECFDF5 bg, #059669 border, #047857 text
            chip_o3 = _encontrar_por_data(root, "onda_chip_semana_3")
            assert chip_o3 is not None
            assert str(chip_o3.bgcolor).upper() == "#ECFDF5"
            assert str(chip_o3.border.top.color).upper() == "#059669"
            txt_o3 = next(c for c in _iter_controls(chip_o3) if isinstance(c, ft.Text))
            assert str(txt_o3.color).upper() == "#047857"

            # Chip inativa O1 no Light: #F8FAFC bg, #E5E7EB border, #0F172A text
            chip_o1 = _encontrar_por_data(root, "onda_chip_semana_1")
            assert chip_o1 is not None
            assert str(chip_o1.bgcolor).upper() == "#F8FAFC"
            assert str(chip_o1.border.top.color).upper() == "#E5E7EB"
            txt_o1 = next(c for c in _iter_controls(chip_o1) if isinstance(c, ft.Text))
            assert str(txt_o1.color).upper() == "#0F172A"

            # Faixa de aviso discreta no Light: #F8FAFC bg, #E5E7EB border, #0F172A text
            banner = _encontrar_por_data(rx_card, "ondas_mobile_banner_outras_ondas_deficit")
            assert banner is not None
            assert str(banner.bgcolor).upper() == "#F8FAFC"
            assert str(banner.border.top.color).upper() == "#E5E7EB"
            txt_ban = next(c for c in _iter_controls(banner) if isinstance(c, ft.Text))
            assert str(txt_ban.color).upper() == "#0F172A"

            # Botão ⇄ Mover no Light: #F8FAFC bg, #E5E7EB border, #0F172A text
            btn_mover = _encontrar_por_data(itens_card, "ondas_mobile_btn_mover_0")
            assert isinstance(btn_mover, ft.PopupMenuButton)
            assert str(btn_mover.content.bgcolor).upper() == "#F8FAFC"
            assert str(btn_mover.content.border.top.color).upper() == "#E5E7EB"
            assert str(btn_mover.content.content.color).upper() == "#0F172A"

            # CTA sólido "Reservar R$ X em DemBox" em onda com déficit: #047857 bg + #FFFFFF text
            ctrl.select_wave("semana_1", atualizar_ui=False)
            btn_res = _encontrar_por_data(ctrl.root, "ondas_mobile_btn_reservar_dembox")
            assert btn_res is not None
            assert str(btn_res.bgcolor).upper() == "#047857"
            for sub in _iter_controls(btn_res):
                if isinstance(sub, (ft.Text, ft.Icon)):
                    assert str(sub.color).upper() == "#FFFFFF"

            # Estado vazio Light também usa #047857 + #FFFFFF
            vazio = om.construir_estado_vazio_ondas_mobile(is_dark=False)
            btn_lanc = _encontrar_por_data(vazio, "ondas_mobile_btn_lancar_receita")
            assert btn_lanc is not None
            assert str(btn_lanc.bgcolor).upper() == "#047857"
            txt_lanc = next(c for c in _iter_controls(btn_lanc) if isinstance(c, ft.Text))
            assert str(txt_lanc.color).upper() == "#FFFFFF"
        else:
            # Dark Mode CTA sólido: #10B981 bg + #052E1E text
            ctrl.select_wave("semana_1", atualizar_ui=False)
            btn_res = _encontrar_por_data(ctrl.root, "ondas_mobile_btn_reservar_dembox")
            assert btn_res is not None
            assert str(btn_res.bgcolor).upper() == "#10B981"
            for sub in _iter_controls(btn_res):
                if isinstance(sub, (ft.Text, ft.Icon)):
                    assert str(sub.color).upper() == "#052E1E"

    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_scroll_mode_hidden_e_padding_bottom_maior_igual_104(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_ondas(monkeypatch, _make_plano_stitch_dezembro())
        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark, route="/ondas")
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        cols_scroll = [
            c for c in _iter_controls(view)
            if isinstance(c, ft.Column) and getattr(c, "scroll", None) is not None
        ]
        assert len(cols_scroll) >= 1
        assert any(c.scroll == ft.ScrollMode.HIDDEN for c in cols_scroll), (
            f"Scroll principal mobile deve usar ScrollMode.HIDDEN; encontrado {[c.scroll for c in cols_scroll]}"
        )

        pad_box = _encontrar_por_data(view, "ondas_mobile_scroll_padding")
        assert isinstance(pad_box, ft.Container)
        assert pad_box.padding is not None
        assert float(pad_box.padding.bottom) >= 104.0


# =============================================================================
# 2. CARD INTERATIVO "CURVA DAS 4 ONDAS" MOBILE — GEOMETRIA EXATA & EDGE CASES
# =============================================================================
class TestCurvaOndasMobile:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_altura_finita_175_canvas_ignore_interactions_e_nos_exatos_em_xi_yi(self, is_dark):
        plano = _make_plano_stitch_dezembro()
        chart_w = 330.0
        card = ocm.construir_card_curva_ondas_mobile(
            None,
            plano,
            "semana_3",
            on_select_onda=lambda _oid: None,
            is_dark=is_dark,
            chart_width=chart_w,
        )
        assert isinstance(card, ft.Container)
        assert ocm.CHART_MOBILE_HEIGHT == pytest.approx(175.0)

        area = _encontrar_por_data(card, "ondas_chart_mobile_area")
        assert isinstance(area, ft.Container)
        assert area.height == pytest.approx(175.0)
        assert isinstance(area.content, ft.Stack)
        assert area.content.height == pytest.approx(175.0)

        # Wrapper do Canvas possui ignore_interactions=True para nunca bloquear toques nas colunas
        canvas_wrap = _encontrar_por_data(card, "ondas_chart_mobile_canvas_wrap")
        canvas_ctrl = _encontrar_por_data(card, "ondas_chart_mobile_canvas")
        assert isinstance(canvas_wrap, ft.Container)
        assert canvas_wrap.ignore_interactions is True
        assert isinstance(canvas_ctrl, cv.Canvas)
        assert canvas_ctrl.height == pytest.approx(175.0)

        # Verificação matemática exata: cada cv.Circle está cravado em (x_i, y_i) de compute_wave_chart_geometry
        saldos = [-129.65, -195.66, 496.34, 962.27]
        geom = ocm.compute_wave_chart_geometry(
            saldos,
            width=chart_w,
            height=ocm.CHART_MOBILE_HEIGHT,
            top_margin=ocm.CHART_MOBILE_TOP_MARGIN,
            bottom_margin=ocm.CHART_MOBILE_BOTTOM_MARGIN,
        )
        circles = [s for s in canvas_ctrl.shapes if isinstance(s, cv.Circle)]
        assert len(circles) == len(saldos) * 3  # 3 círculos (halo + recorte + núcleo) por nó

        for idx, nd in enumerate(geom["nodes"]):
            grupo = circles[idx * 3 : (idx + 1) * 3]
            for c_shape in grupo:
                assert float(c_shape.x) == pytest.approx(float(nd["x"]), abs=1e-6)
                assert float(c_shape.y) == pytest.approx(float(nd["y"]), abs=1e-6)

        # Linha tracejada R$ 0 + Paths da curva
        lines = [s for s in canvas_ctrl.shapes if isinstance(s, cv.Line)]
        assert len(lines) == 1
        assert float(lines[0].y1) == pytest.approx(float(geom["y_zero"]), abs=1e-6)
        assert float(lines[0].y2) == pytest.approx(float(geom["y_zero"]), abs=1e-6)
        if not is_dark:
            assert str(lines[0].paint.color).upper() == "#CBD5E1"
        assert any(isinstance(s, cv.Path) for s in canvas_ctrl.shapes)

        # 4 colunas clicáveis + 4 chips alinhadas + pílulas + tag "Atual"
        for oid in ("semana_1", "semana_2", "semana_3", "semana_4"):
            col = _encontrar_por_data(card, f"onda_chart_col_{oid}")
            chip = _encontrar_por_data(card, f"onda_chip_{oid}")
            pill = _encontrar_por_data(card, f"onda_chart_pill_{oid}")
            assert col is not None and callable(col.on_click) and col.height == pytest.approx(175.0)
            assert chip is not None and callable(chip.on_click)
            assert pill is not None

        assert "Atual" in _extrair_textos(_encontrar_por_data(card, "onda_chart_col_semana_3"))
        assert "Atual" not in _extrair_textos(_encontrar_por_data(card, "onda_chart_col_semana_1"))
        _auditar_anti_gray_box(card, f"curva_mobile[dark={is_dark}]", ancestral_scroll_vertical=True)

    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    @pytest.mark.parametrize(
        "cenario,valores",
        [
            ("todas_zero", [0.0, 0.0, 0.0, 0.0]),
            ("todas_positivas", [120.0, 480.0, 290.0, 910.0]),
            ("todas_negativas", [-80.0, -420.0, -210.0, -55.0]),
            ("multiplos_cruzamentos", [-180.0, 320.0, -150.0, 460.0]),
            ("n_zero", []),
            ("n_um", [350.0]),
            ("n_dois", [-90.0, 210.0]),
            ("n_tres", [-120.0, 250.0, -60.0]),
            ("n_cinco", [-100.0, 80.0, -40.0, 220.0, 510.0]),
            ("nan_inf", [float("nan"), float("inf"), -float("inf"), 150.0]),
        ],
    )
    def test_curva_mobile_casos_extremos_sem_zero_division_e_nos_exatos(self, is_dark, cenario, valores):
        ondas = [
            {
                "onda_id": f"semana_{i + 1}",
                "ordem": i + 1,
                "label_data": f"{i * 7 + 1:02d}–{min(31, (i + 1) * 7):02d}",
                "saldo_final": v,
                "falta_cobrir": max(0.0, -v) if isinstance(v, float) and math.isfinite(v) else 0.0,
                "semana_atual": i == 0,
            }
            for i, v in enumerate(valores)
        ]
        plano = {"tem_receitas": bool(ondas), "ondas": ondas}
        selecionadas: list[str] = []

        card = ocm.construir_card_curva_ondas_mobile(
            None,
            plano,
            None,
            on_select_onda=lambda oid: selecionadas.append(oid),
            is_dark=is_dark,
            chart_width=320.0,
        )
        assert isinstance(card, ft.Container)
        area = _encontrar_por_data(card, "ondas_chart_mobile_area")
        assert area is not None and area.height == pytest.approx(175.0)

        if len(ondas) == 0:
            assert _encontrar_por_data(card, "ondas_chart_mobile_canvas") is None
        else:
            canvas_ctrl = _encontrar_por_data(card, "ondas_chart_mobile_canvas")
            assert isinstance(canvas_ctrl, cv.Canvas)
            geom = ocm.compute_wave_chart_geometry(
                valores,
                width=320.0,
                height=ocm.CHART_MOBILE_HEIGHT,
                top_margin=ocm.CHART_MOBILE_TOP_MARGIN,
                bottom_margin=ocm.CHART_MOBILE_BOTTOM_MARGIN,
            )
            circles = [s for s in canvas_ctrl.shapes if isinstance(s, cv.Circle)]
            assert len(circles) == len(ondas) * 3
            for i, nd in enumerate(geom["nodes"]):
                assert math.isfinite(nd["x"]) and math.isfinite(nd["y"])
                for cs in circles[i * 3 : (i + 1) * 3]:
                    assert float(cs.x) == pytest.approx(float(nd["x"]), abs=1e-6)
                    assert float(cs.y) == pytest.approx(float(nd["y"]), abs=1e-6)

            # Testa clique na última chip e última coluna
            ultimo_id = f"semana_{len(ondas)}"
            _disparar_click(_encontrar_por_data(card, f"onda_chart_col_{ultimo_id}"))
            _disparar_click(_encontrar_por_data(card, f"onda_chip_{ultimo_id}"))
            assert selecionadas == [ultimo_id, ultimo_id]

        _auditar_anti_gray_box(card, f"curva_ext[{cenario}|dark={is_dark}]", ancestral_scroll_vertical=True)

    def test_compute_wave_chart_geometry_dimensoes_invalidas_sem_zero_division(self):
        for w, h in ((0.0, 175.0), (-200.0, -50.0), (float("nan"), float("inf"))):
            geom = ocm.compute_wave_chart_geometry([100.0, -50.0], width=w, height=h)
            assert geom["width"] > 0.0 and math.isfinite(geom["width"])
            assert geom["height"] > 0.0 and math.isfinite(geom["height"])
            assert math.isfinite(geom["y_zero"])


# =============================================================================
# 3. SELEÇÃO INICIAL, TROCA INTERATIVA POR TOQUE (COLUNA & CHIP) E SESSÃO
# =============================================================================
class TestSelecaoInterativaESessao:
    def test_selecao_inicial_onda_atual_e_fallback_onda_1_sem_semana_atual(self):
        plano_com_atual = _make_plano_stitch_dezembro()
        assert om.obter_onda_inicial_id(plano_com_atual["ondas"]) == "semana_3"

        # Testando especificamente com apenas `semana_atual=True` (sem `eh_onda_atual`)
        plano_so_semana_atual = _make_plano_stitch_dezembro()
        for o in plano_so_semana_atual["ondas"]:
            o.pop("eh_onda_atual", None)
            o["semana_atual"] = (o["onda_id"] == "semana_2")
        assert om.obter_onda_inicial_id(plano_so_semana_atual["ondas"]) == "semana_2"

        # Sem nenhuma onda atual -> fallback Onda 1
        plano_sem_atual = _make_plano_stitch_dezembro()
        for o in plano_sem_atual["ondas"]:
            o["semana_atual"] = False
            o["eh_onda_atual"] = False
        assert om.obter_onda_inicial_id(plano_sem_atual["ondas"]) == "semana_1"

        page = _DummyPage(width=390.0, is_dark=True)
        ctrl = om.construir_plano_ondas_mobile(page, is_dark=True)
        ctrl.set_data(plano_sem_atual, atualizar_ui=False)
        assert ctrl.selected_wave_id == "semana_1"
        assert ctrl.selected_wave_index == 0
        assert "Onda 1 · 01–07 Dez" in " | ".join(_extrair_textos(ctrl.root))

    def test_troca_ondas_o1_o3_o4_via_colunas_e_chips_atualiza_raio_x_e_itens_com_isolamento(self):
        plano = _make_plano_stitch_dezembro()
        page_a = _DummyPage(width=390.0, is_dark=True)
        page_b = _DummyPage(width=390.0, is_dark=False)

        ctrl_a = om.construir_plano_ondas_mobile(page_a, is_dark=True)
        ctrl_b = om.construir_plano_ondas_mobile(page_b, is_dark=False)
        ctrl_a.set_data(plano, atualizar_ui=False)
        ctrl_b.set_data(plano, atualizar_ui=False)

        assert ctrl_a.selected_wave_id == "semana_3"
        assert ctrl_b.selected_wave_id == "semana_3"

        # 1) Toque na COLUNA da Onda 1 no gráfico
        _disparar_click(_encontrar_por_data(ctrl_a.root, "onda_chart_col_semana_1"))
        assert ctrl_a.selected_wave_id == "semana_1"
        assert ctrl_a.selected_wave_index == 0
        assert ctrl_b.selected_wave_id == "semana_3"  # isolamento total em page.session

        txt_rx_1 = " | ".join(_extrair_textos(_encontrar_por_data(ctrl_a.root, "ondas_mobile_raio_x_card")))
        txt_it_1 = " | ".join(_extrair_textos(_encontrar_por_data(ctrl_a.root, "ondas_mobile_itens_card")))
        assert "Onda 1 · 01–07 Dez" in txt_rx_1
        assert "-R$ 129,65" in txt_rx_1
        assert "Falta R$ 129,65" in txt_rx_1
        assert "3 itens" in txt_it_1
        assert "DemBox · Aluguel" in txt_it_1
        assert "Internet Fibra" in txt_it_1

        # 2) Toque na CHIP inferior da Onda 3
        _disparar_click(_encontrar_por_data(ctrl_a.root, "onda_chip_semana_3"))
        assert ctrl_a.selected_wave_id == "semana_3"
        assert "Onda 3 · 15–21 Dez" in " | ".join(
            _extrair_textos(_encontrar_por_data(ctrl_a.root, "ondas_mobile_raio_x_card"))
        )
        assert "Fatura MercadoPago" in " | ".join(
            _extrair_textos(_encontrar_por_data(ctrl_a.root, "ondas_mobile_itens_card"))
        )

        # 3) Toque na COLUNA da Onda 4
        _disparar_click(_encontrar_por_data(ctrl_a.root, "onda_chart_col_semana_4"))
        assert ctrl_a.selected_wave_id == "semana_4"
        txt_rx_4 = " | ".join(_extrair_textos(_encontrar_por_data(ctrl_a.root, "ondas_mobile_raio_x_card")))
        txt_it_4 = " | ".join(_extrair_textos(_encontrar_por_data(ctrl_a.root, "ondas_mobile_itens_card")))
        assert "Onda 4 · 22–31 Dez" in txt_rx_4
        assert "+R$ 496,34" in txt_rx_4  # Saldo trazido da Onda 3
        assert "+R$ 962,27" in txt_rx_4  # Saldo final da Onda 4
        assert "R$ 18,07" in txt_rx_4    # Pendente
        assert "Fatura Santander Visa" in txt_it_4

        # 4) Troque para chip O2 e valide competência nova com menos ondas sem erro
        _disparar_click(_encontrar_por_data(ctrl_a.root, "onda_chip_semana_2"))
        assert ctrl_a.selected_wave_id == "semana_2"
        plano_jan = {**plano, "ano": 2027, "mes": 1, "ondas": [plano["ondas"][0]]}
        ctrl_a.set_data(plano_jan, atualizar_ui=False)
        assert ctrl_a.selected_wave_id == "semana_1"


# =============================================================================
# 4. RAIO-X RETIDO, RODAPÉ INTELIGENTE DEMBOX, ⇄ MOVER & PONTE DA VIRADA
# =============================================================================
class TestRaioXDemBoxMoverEPonte:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_retido_para_proximas_exibido_com_destaque_ambar_quando_maior_que_zero(self, is_dark):
        plano_ret = _make_plano_com_retencao()
        assert plano_ret["ondas"][0]["retido_para_proximas_ondas"] == pytest.approx(150.0)

        layout = om.construir_layout_ondas_mobile(
            plano_ret,
            onda_selecionada_id="semana_1",
            is_dark=is_dark,
        )
        ver_ret = _encontrar_por_data(layout, "ondas_mobile_veredito_retencao")
        rx_ret = _encontrar_por_data(layout, "ondas_mobile_rx_retido")
        assert isinstance(ver_ret, ft.Container)
        assert isinstance(rx_ret, ft.Container)

        expected_amber_bg = "#2A1F0D" if is_dark else "#FEF3C7"
        assert str(rx_ret.bgcolor).upper() == expected_amber_bg
        assert str(ver_ret.bgcolor).upper() == expected_amber_bg

        txt_rx_ret = " | ".join(_extrair_textos(rx_ret))
        assert "Retido p/ próximas" in txt_rx_ret
        assert "R$ 150,00" in txt_rx_ret
        assert "Retido p/ próximas" in " | ".join(_extrair_textos(ver_ret))

        # Em onda onde retido == 0 (ex.: semana_4), o bloco âmbar fica oculto
        layout_s4 = om.construir_layout_ondas_mobile(
            plano_ret,
            onda_selecionada_id="semana_4",
            is_dark=is_dark,
        )
        assert _encontrar_por_data(layout_s4, "ondas_mobile_rx_retido") is None
        _auditar_anti_gray_box(layout, f"retido_mobile[dark={is_dark}]", ancestral_scroll_vertical=True)

    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_rodape_inteligente_banner_salta_para_o1_e_botao_reservar_abre_modal(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        plano = _make_plano_stitch_dezembro()
        _mock_db_ondas(monkeypatch, plano)

        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark, route="/ondas")
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        ctrl = view._ondas_mobile_controller
        # Começa na Onda 3 (no azul) -> sem botão reservar, COM banner clicável de déficit em O1 e O2
        assert ctrl.selected_wave_id == "semana_3"
        assert _encontrar_por_data(ctrl.root, "ondas_mobile_btn_reservar_dembox") is None
        banner = _encontrar_por_data(ctrl.root, "ondas_mobile_banner_outras_ondas_deficit")
        assert banner is not None
        assert "Ondas 1 e 2 com déficit · Toque para reservar em DemBox" in " | ".join(_extrair_textos(banner))

        # Toque no banner seleciona imediatamente a primeira onda com déficit (O1)
        _disparar_click(banner)
        assert ctrl.selected_wave_id == "semana_1"

        # Agora na Onda 1 (déficit 129,65) exibe o botão sólido verde
        btn_res = _encontrar_por_data(ctrl.root, "ondas_mobile_btn_reservar_dembox")
        assert btn_res is not None
        assert "Reservar R$ 129,65 em DemBox" in " | ".join(_extrair_textos(btn_res))
        assert str(btn_res.bgcolor).upper() == ("#10B981" if is_dark else "#047857")
        for sub in _iter_controls(btn_res):
            if isinstance(sub, (ft.Text, ft.Icon)):
                assert str(sub.color).upper() == ("#052E1E" if is_dark else "#FFFFFF")

        # Clicar no botão abre o modal real de reserva em DemBox
        _disparar_click(btn_res)
        assert any(isinstance(d, ft.AlertDialog) for d in page.overlay)

        # Quando nenhuma onda tem déficit, não exibe botão nem banner
        plano_azul = ondas_service.calcular_plano_ondas(
            ano=2026,
            mes=12,
            receitas=[{"id": "r1", "descricao": "Salário", "valor": 4000.0, "data": "2026-12-05", "status": "Pago"}],
            despesas=[{"id": "d1", "descricao": "Luz", "valor": 200.0, "data": "2026-12-10", "status": "Pendente"}],
            hoje=date(2026, 12, 6),
        )
        layout_azul = om.construir_layout_ondas_mobile(plano_azul, onda_selecionada_id="semana_1", is_dark=is_dark)
        assert _encontrar_por_data(layout_azul, "ondas_mobile_btn_reservar_dembox") is None
        assert _encontrar_por_data(layout_azul, "ondas_mobile_banner_outras_ondas_deficit") is None

    def test_mover_item_elegivel_persiste_e_invalida_cache(self, monkeypatch):
        plano = _make_plano_stitch_dezembro()
        chamadas_mover: list[tuple] = []
        caches_invalidados: list[str] = []

        _mock_db_ondas(monkeypatch, plano)
        monkeypatch.setattr(
            ondas_service,
            "salvar_alocacao_manual_onda",
            lambda _db, a, m, chave, dest, _p=None: chamadas_mover.append((a, m, chave, dest)) or True,
        )
        monkeypatch.setattr(
            ondas_view,
            "_invalidar_caches_pos_reserva",
            lambda: caches_invalidados.append("invalidado"),
        )

        page = _DummyPage(width=390.0, height=844.0, is_dark=True, route="/ondas")
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        # Seleciona Onda 4 onde "Fatura Santander Visa" é pendente (elegível)
        ctrl = view._ondas_mobile_controller
        ctrl.select_wave("semana_4", atualizar_ui=False)

        btn_mover = _encontrar_por_data(ctrl.root, "ondas_mobile_btn_mover_0")
        assert isinstance(btn_mover, ft.PopupMenuButton)
        assert "⇄ Mover" in " | ".join(_extrair_textos(btn_mover.content))
        assert len(btn_mover.items) >= 4  # 3 outras ondas + Restaurar onda padrão

        item_o1 = next(
            it for it in btn_mover.items
            if "Onda 1" in " | ".join(_extrair_textos(it.content))
        )
        _disparar_click(item_o1)
        page.flush_tasks()

        assert len(chamadas_mover) == 1
        assert chamadas_mover[0][2] == "fat:fat-santander"
        assert chamadas_mover[0][3] == "semana_1"
        assert len(caches_invalidados) >= 1

        # Item pago não elegível (Onda 2: Energia Elétrica paga) não renderiza ⇄ Mover
        ctrl.select_wave("semana_2", atualizar_ui=False)
        assert _encontrar_por_data(ctrl.root, "ondas_mobile_btn_mover_0") is None

    def test_ponte_da_virada_switch_e_chips_dias_persistem_e_invalidam_cache(self, monkeypatch):
        plano = _make_plano_stitch_dezembro()
        chamadas_ponte: list[tuple] = []
        caches_invalidados: list[str] = []

        _mock_db_ondas(monkeypatch, plano)
        monkeypatch.setattr(
            ondas_service,
            "salvar_config_ponte_virada",
            lambda _db, a, m, ativa, dias, _p=None: chamadas_ponte.append((a, m, ativa, dias)) or True,
        )
        monkeypatch.setattr(
            ondas_view,
            "_invalidar_caches_pos_reserva",
            lambda: caches_invalidados.append("invalidado"),
        )

        page = _DummyPage(width=390.0, height=844.0, is_dark=False, route="/ondas")
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        ctrl = view._ondas_mobile_controller
        sw = _encontrar_por_data(ctrl.root, "ondas_mobile_ponte_switch")
        assert isinstance(sw, ft.Switch)
        assert sw.value is False
        assert _encontrar_por_data(ctrl.root, "ondas_mobile_ponte_dias_row") is None

        # Ativa o switch real
        sw.value = True
        sw.on_change(SimpleNamespace(control=sw))
        assert _encontrar_por_data(ctrl.root, "ondas_mobile_ponte_dias_row") is not None

        # Chip ativo (3d) no Light Mode usa #047857 com texto #FFFFFF
        chip_3d = _encontrar_por_data(ctrl.root, "ondas_mobile_ponte_dias_3")
        assert chip_3d is not None
        assert str(chip_3d.bgcolor).upper() == "#047857"
        assert str(chip_3d.content.color).upper() == "#FFFFFF"

        # Seleciona janela 5d
        chip_5d = _encontrar_por_data(ctrl.root, "ondas_mobile_ponte_dias_5")
        _disparar_click(chip_5d)
        page.flush_tasks()

        assert any(c[2] is True and c[3] == 3 for c in chamadas_ponte)
        assert any(c[2] is True and c[3] == 5 for c in chamadas_ponte)
        assert len(caches_invalidados) >= 1


# =============================================================================
# 5. MODO PRIVACIDADE (OLHINHO -> R$ •••) SEM VAZAMENTO
# =============================================================================
class TestPrivacidadeMobile:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_modo_privacidade_mascara_executivos_curva_raio_x_e_itens(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        plano = _make_plano_stitch_dezembro()
        _mock_db_ondas(monkeypatch, plano)

        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark, route="/ondas")
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        ctrl = view._ondas_mobile_controller
        # Liga privacidade pelo botão Olhinho real da Top Bar Mobile
        btn_priv = _encontrar_por_data(view, "mobile_btn_privacidade")
        assert btn_priv is not None
        _disparar_click(btn_priv)
        assert ctrl.ocultar_valores is True

        valores_sensiveis = (
            "962,27",
            "4.057,08",
            "3.094,81",
            "3.076,74",
            "18,07",
            "496,34",
            "124,08",
            "372,26",
            "129,65",
            "195,66",
            "692,00",
            "110,16",
            "1.150,00",
            "-R$ 129",
            "-R$ 196",
            "+R$ 496",
            "+R$ 962",
        )

        for oid in ("semana_1", "semana_3", "semana_4"):
            ctrl.select_wave(oid, atualizar_ui=False)
            txts = " | ".join(_extrair_textos(ctrl.root))
            assert "R$ •••" in txts
            # Pílula do gráfico também mascarada
            pill_txt = " | ".join(_extrair_textos(_encontrar_por_data(ctrl.root, f"onda_chart_pill_{oid}")))
            assert pill_txt == "R$ •••"
            for vaz in valores_sensiveis:
                assert vaz not in txts, f"Valor sensível {vaz!r} vazou em modo privacidade (onda={oid})!"

        # Também com retenção ativa
        plano_ret = _make_plano_com_retencao()
        layout_ret_priv = om.construir_layout_ondas_mobile(
            plano_ret,
            onda_selecionada_id="semana_1",
            is_dark=is_dark,
            ocultar_valores=True,
        )
        txts_ret = " | ".join(_extrair_textos(layout_ret_priv))
        assert "R$ •••" in txts_ret
        assert "150,00" not in txts_ret
        assert "850,00" not in txts_ret

        # Desliga privacidade pelo Olhinho -> valores retornam
        _disparar_click(btn_priv)
        assert ctrl.ocultar_valores is False
        txts_vis = " | ".join(_extrair_textos(ctrl.root))
        assert "R$ 962,27" in txts_vis


# =============================================================================
# 6. ANTI-REGRESSÃO: DESKTOP (1366px), SIDEBAR (7 ITENS) & MOBILE BOTTOM NAV
# =============================================================================
class TestAntiRegressaoDesktopSidebarEBottomNav:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_desktop_1366_e_sidebar_7_itens_intactos(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_ondas(monkeypatch, _make_plano_stitch_dezembro())

        page = _DummyPage(width=1366.0, height=900.0, is_dark=is_dark, route="/ondas")
        page.session.set("sidebar_recolhida", False)
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        # Desktop controller ativo, mobile controller ausente
        assert getattr(view, "_ondas_desktop_controller", None) is not None
        assert getattr(view, "_ondas_mobile_controller", None) is None
        assert _encontrar_por_data(view, "ondas_mobile_root") is None
        assert view.bottom_appbar is None

        # Layout Desktop preservado
        txts_desk = " | ".join(_extrair_textos(view._ondas_desktop_controller.root))
        assert "Curva das 4 Ondas" in txts_desk
        assert "Veredito de Hoje" in txts_desk
        assert "Projeção do Mês" in txts_desk
        assert "Onda 3 · 15 a 21 Dez" in txts_desk

        # Desktop Sidebar com os 7 itens oficiais na ordem exata
        esperado_nav = [
            "Início",
            "Contas & Cartões",
            "DemBoxes",
            "Investimentos",
            "Plano de Ondas",
            "Análises",
            "Relatórios",
        ]
        assert [item["label"] for item in sv._NAV_ITEMS] == esperado_nav

        sidebar = _encontrar_por_data(view, "desktop_sidebar")
        assert sidebar is not None
        txts_sb = _extrair_textos(sidebar)
        posicoes = [txts_sb.index(lbl) for lbl in esperado_nav]
        assert posicoes == sorted(posicoes), f"Ordem da Sidebar Desktop alterada: {txts_sb}"

    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_mobile_bottom_nav_intacta_com_mais_ativo_em_ondas_e_sem_duplicacao(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_ondas(monkeypatch, _make_plano_stitch_dezembro())

        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark, route=router.ROTA_ONDAS)
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        assert view.bottom_appbar is not None
        assert _extrair_slots_bottom_nav(view) == ["Início", "Cartões", "+", "Análises", "Mais"]
        assert view.floating_action_button is not None
        assert getattr(view.floating_action_button, "data", None) == "bottom_fab_novo_lancamento"

        abas = {
            tid: _encontrar_por_data(view.bottom_appbar, tid)
            for tid in ("bottom_tab_início", "bottom_tab_cartões", "bottom_tab_análises", "bottom_tab_mais")
        }
        assert all(ctrl is not None for ctrl in abas.values())
        assert _aba_bottom_nav_ativa(abas["bottom_tab_mais"], is_dark=is_dark) is True
        assert _aba_bottom_nav_ativa(abas["bottom_tab_início"], is_dark=is_dark) is False
        assert _aba_bottom_nav_ativa(abas["bottom_tab_cartões"], is_dark=is_dark) is False
        assert _aba_bottom_nav_ativa(abas["bottom_tab_análises"], is_dark=is_dark) is False

        # Tocar em Mais abre o drawer
        drawer = getattr(view, "_dembase_mobile_drawer", None)
        assert drawer is not None
        abriu = [0]
        drawer.abrir = lambda: abriu.__setitem__(0, abriu[0] + 1)
        _disparar_click(abas["bottom_tab_mais"])
        assert abriu[0] == 1

        # ZERO BottomAppBar/NavigationBar duplicado no corpo mobile
        for c in _iter_controls(view._ondas_mobile_controller.root):
            assert not isinstance(c, (ft.BottomAppBar, ft.NavigationBar))


# =============================================================================
# 7. AUDITORIA RECURSIVA ANTI-GRAY-BOX FLET 1.0.1 — DARK, LIGHT & EXTREMOS
# =============================================================================
class TestAuditoriaAntiGrayBoxMobile:
    def _build_plano_extremo(self, tipo: str) -> dict[str, Any]:
        if tipo == "saldo_zero":
            return ondas_service.calcular_plano_ondas(
                ano=2026,
                mes=12,
                receitas=[{"id": "r1", "descricao": "Salário", "valor": 1000.0, "data": "2026-12-05", "status": "Pago"}],
                despesas=[{"id": "d1", "descricao": "Aluguel", "valor": 1000.0, "data": "2026-12-06", "status": "Pago"}],
                hoje=date(2026, 12, 6),
            )
        if tipo == "saldo_negativo":
            return ondas_service.calcular_plano_ondas(
                ano=2026,
                mes=12,
                receitas=[{"id": "r1", "descricao": "Salário", "valor": 1000.0, "data": "2026-12-05", "status": "Pago"}],
                despesas=[
                    {"id": "d1", "descricao": "Aluguel", "valor": 1500.0, "data": "2026-12-06", "status": "Pendente"},
                    {"id": "d2", "descricao": "Fatura", "valor": 800.0, "data": "2026-12-20", "status": "Pendente"},
                ],
                hoje=date(2026, 12, 6),
            )
        if tipo == "saldo_positivo":
            return ondas_service.calcular_plano_ondas(
                ano=2026,
                mes=12,
                receitas=[
                    {"id": "r1", "descricao": "Salário", "valor": 3500.0, "data": "2026-12-05", "status": "Pago"},
                    {"id": "r2", "descricao": "Vale", "valor": 1200.0, "data": "2026-12-20", "status": "Pendente"},
                ],
                despesas=[{"id": "d1", "descricao": "Aluguel", "valor": 1200.0, "data": "2026-12-10", "status": "Pendente"}],
                hoje=date(2026, 12, 6),
            )
        if tipo == "stitch_rico":
            return _make_plano_stitch_dezembro()
        return ondas_service.calcular_plano_ondas(
            ano=2026, mes=12, receitas=[], despesas=[], hoje=date(2026, 12, 6)
        )

    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    @pytest.mark.parametrize(
        "estado_nome",
        ["saldo_zero", "saldo_negativo", "saldo_positivo", "stitch_rico", "vazio"],
    )
    def test_validador_recursivo_anti_gray_box_mobile_dark_e_light_todos_estados(
        self, monkeypatch, is_dark, estado_nome
    ):
        T.aplicar_paleta(is_dark)
        plano = self._build_plano_extremo(estado_nome)
        if estado_nome == "saldo_zero":
            assert plano["resumo"]["salario_puro_projetado"] == pytest.approx(0.0)
        elif estado_nome == "saldo_negativo":
            assert plano["resumo"]["salario_puro_projetado"] < 0.0
        elif estado_nome == "saldo_positivo":
            assert plano["resumo"]["salario_puro_projetado"] > 0.0

        _mock_db_ondas(monkeypatch, plano)
        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark, route="/ondas")
        view = ondas_view.criar_view_ondas(page)

        # 1) Estado intermediário de carregamento (antes do flush)
        ctrl = view._ondas_mobile_controller
        _auditar_anti_gray_box(
            ctrl.root,
            f"loading[{estado_nome}|dark={is_dark}]",
            ancestral_scroll_vertical=True,
            verificar_alignment_sem_width=True,
        )

        # 2) Após carregamento completo: Top Bar + corpo sob scroll vertical
        page.flush_tasks()
        topbar = _encontrar_por_data(view, "topbar_mobile")
        assert topbar is not None
        _auditar_anti_gray_box(
            topbar,
            f"topbar[{estado_nome}|dark={is_dark}]",
            ancestral_scroll_vertical=False,
            verificar_alignment_sem_width=True,
        )
        _auditar_anti_gray_box(
            ctrl.root,
            f"body[{estado_nome}|dark={is_dark}]",
            ancestral_scroll_vertical=True,
            verificar_alignment_sem_width=True,
        )

        # 3) Percorre todas as ondas disponíveis + modo privacidade + Ponte da Virada ativa
        for o in plano.get("ondas") or []:
            ctrl.select_wave(o["onda_id"], atualizar_ui=False)
            _auditar_anti_gray_box(
                ctrl.root,
                f"onda_{o['onda_id']}[{estado_nome}|dark={is_dark}]",
                ancestral_scroll_vertical=True,
                verificar_alignment_sem_width=True,
            )

        ctrl.set_privacidade(True, atualizar_ui=False)
        _auditar_anti_gray_box(
            ctrl.root,
            f"priv[{estado_nome}|dark={is_dark}]",
            ancestral_scroll_vertical=True,
            verificar_alignment_sem_width=True,
        )

        # 4) Árvore completa da View (Shell + Scroll + Bottom Nav)
        for rc in (view.controls or []):
            _auditar_anti_gray_box(
                rc,
                f"view[{estado_nome}|dark={is_dark}]",
                ancestral_scroll_vertical=False,
                verificar_alignment_sem_width=False,
            )
        if view.bottom_appbar is not None:
            _auditar_anti_gray_box(
                view.bottom_appbar,
                f"bottom_nav[{estado_nome}|dark={is_dark}]",
                ancestral_scroll_vertical=False,
                verificar_alignment_sem_width=False,
            )
