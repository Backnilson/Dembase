"""
=============================================================================
DemBase v3 — tests/test_relatorios_mobile.py  (Flet 1.0.1)
Suíte completa de QA & Verificação — Nova Tela "Relatórios" Mobile
(Dark & Light Mode).
=============================================================================
Cobertura integral dos requisitos obrigatórios:
1. Renderização Mobile (`width=390`) em Dark Mode & Light Mode para todas as
   3 abas (`Extrato Geral`, `Saldo por Banco`, `Cartões & Parcelas`), estado
   vazio (`0` lançamentos / `0` contas / `0` cartões) e 3 estados extremos de
   saldo (`== 0.0`, `< 0.0`, `> 0.0`, incluindo `NaN`/`Inf` sanitizados).
2. Ausência explícita das abas removidas (`Empréstimos`, `Auditoria`,
   `Reembolsos`, `Balanço Semestral`) e do banner amarelo de pendências de
   auditoria no Mobile.
3. Top Bar Mobile limpa (logo oficial DemBase `icons/icon-192.png`, título
   `Relatórios`, Olhinho, Tema, Sininho, sem hambúrguer/mic), faixa de
   contexto (`Casa`, seletor de intervalo livre `01/12 – 31/12` sem `< >`,
   botão `↓ Exportar` com BottomSheet CSV/PDF), campo de busca
   (`Buscar lançamento...`), botão `Filtros` com badge numérico quando
   `filtros_ativos > 0` (paleta Light `#ECFDF5`/`#047857`), chips dinâmicos
   de bancos/contas da sessão (`Todos` + reais), card único de resumo usando
   `build_kpi_subtle_gradient` 100% opaco (sem `with_opacity`/alpha) e atalhos
   clicáveis `Entradas`/`Saídas`.
4. Aba `Extrato Geral`: dropdown `Ordenar` (4 critérios), agrupamento por data
   com faixa de data + saldo do dia, checkbox quadrado nítido `16×16` ativando
   barra de ações em lote (`bottom=42`) quando `>= 1` selecionado (Pagar, Pote,
   Excluir em lote + confirmação + invalidação de cache, Limpar seleção),
   ponto na cor oficial do pote, no máximo 2 mini-pílulas por linha e 3 botões
   diretos (`✓` com guarda de cartão, `✎`, `🗑` + confirmação + cache).
5. Modo Privacidade (`R$ ••••`), `ScrollMode.HIDDEN` no scroll vertical e nos
   trilhos horizontais, `padding.bottom >= 104` em todas as 3 abas, drill-down
   (`relatorio_filtro_inicial` / `ReportContext`), breakpoint `< 1024px` +
   `on_resize`, preservação intacta de `Relatórios` Desktop (`width >= 1024`),
   Sidebar Desktop (7 itens na ordem oficial) e Bottom Nav Mobile (`Mais ☰`
   ativo em verde esmeralda).
6. Validador recursivo estrito **Anti-Gray-Box** Flet 1.0.1 em Mobile Dark e
   Light Mode em todos os cenários (3 abas, vazio, extremos, barra de lote,
   BottomSheet de filtros e BottomSheet de exportação).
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
import pytest

from core import periodo as P_PER
from core import router, storage
from core import theme as T
from core import theme_tokens as TT
from core.relatorios_engine import RelatoriosFilterState
from core.report_context import ReportContext
from services import dashboard_service as dsvc
from services import supabase_client as db
from views import relatorios_view as rv
from views import shell_view
from views.relatorios import hub_view
from views.widgets import relatorios_mobile as rm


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
# INFRAESTRUTURA DE TESTE (FAKE PAGE, TRAVESSIA, GRADIENTE & ANTI-GRAY-BOX)
# =============================================================================
class _FakeSession:
    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    @property
    def store(self):
        return self

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value

    def remove(self, key: str) -> None:
        self._data.pop(key, None)

    def contains_key(self, key: str) -> bool:
        return key in self._data


class _FakePage:
    def __init__(
        self,
        *,
        width: float = 390.0,
        height: float = 844.0,
        is_dark: bool = True,
        route: str = "/relatorios",
        web: bool = True,
    ) -> None:
        self.width = width
        self.height = height
        self.web = web
        self.platform = ft.PagePlatform.ANDROID if width < 1024 else ft.PagePlatform.WINDOWS
        self.platform_brightness = ft.Brightness.DARK if is_dark else ft.Brightness.LIGHT
        self.route = route
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.session = _FakeSession()
        self.overlay: list[Any] = []
        self.services: list[Any] = []
        self.views: list[Any] = []
        self.loop = None
        self.on_resize = None
        self.dialogs_opened: list[Any] = []
        self.navigated: list[str] = []
        self.rebuild_calls = 0
        self.update_calls = 0
        self.session.set(
            getattr(storage, "KEY_PREFERENCIA_TEMA", "preferencia_tema"),
            "dark" if is_dark else "light",
        )
        T.aplicar_paleta(is_dark)

    def _reconstruir_rota(self, forcar_rebuild: bool = False) -> None:
        self.rebuild_calls += 1

    def update(self) -> None:
        self.update_calls += 1

    def show_dialog(self, dlg: Any) -> None:
        dlg.open = True
        self.dialogs_opened.append(dlg)

    def open(self, dlg: Any) -> None:
        self.show_dialog(dlg)

    def pop_dialog(self) -> None:
        if self.dialogs_opened:
            dlg = self.dialogs_opened.pop()
            try:
                dlg.open = False
            except Exception:
                pass

    def navigate(self, route: str) -> None:
        self.navigated.append(route)
        self.route = route

    def run_task(self, handler, *args, **kwargs):
        return None


def _iterar_controles(root: Any):
    if root is None:
        return
    yield root
    for attr in (
        "content",
        "leading",
        "trailing",
        "title",
        "subtitle",
        "bottom_appbar",
        "floating_action_button",
        "appbar",
    ):
        filho = getattr(root, attr, None)
        if isinstance(filho, ft.Control):
            yield from _iterar_controles(filho)
    for attr in ("controls", "actions", "items"):
        lista = getattr(root, attr, None)
        if isinstance(lista, (list, tuple)):
            for item in lista:
                if isinstance(item, ft.Control):
                    yield from _iterar_controles(item)


def _extrair_textos(root: Any) -> list[str]:
    out: list[str] = []
    for ctrl in _iterar_controles(root):
        if isinstance(ctrl, ft.Text) and ctrl.value is not None:
            out.append(str(ctrl.value))
    return out


def _encontrar_por_data(root: Any, data_id: str) -> Any | None:
    for ctrl in _iterar_controles(root):
        if getattr(ctrl, "data", None) == data_id:
            return ctrl
    return None


def _encontrar_todos_por_prefixo_data(root: Any, prefixo: str) -> list[Any]:
    encontrados: list[Any] = []
    for ctrl in _iterar_controles(root):
        d = getattr(ctrl, "data", None)
        if isinstance(d, str) and d.startswith(prefixo):
            encontrados.append(ctrl)
    return encontrados


def _assert_opaque_hex6(color_str: Any, label: str = "") -> str:
    assert isinstance(color_str, str), f"[{label}] Cor deve ser str, obtido {type(color_str)}"
    s = color_str.strip().upper()
    assert "," not in s, f"[{label}] Proibida transparência ',alpha' no gradiente: {color_str}"
    assert "RGBA" not in s and "RGB(" not in s, f"[{label}] Proibido rgba/rgb no gradiente: {color_str}"
    assert not _HEX8_RE.match(s), f"[{label}] Proibido hex de 8 dígitos: {color_str}"
    assert "TRANSPARENT" not in s, f"[{label}] Proibida cor transparente no gradiente: {color_str}"
    assert len(s) == 7 and _HEX6_RE.match(s), (
        f"[{label}] Cor deve ser hex 100% opaco '#RRGGBB' (7 chars), obtido: {color_str!r}"
    )
    return s


def _assert_kpi_subtle_gradient(
    container: ft.Container,
    *,
    expected_accent_hex: str,
    is_dark: bool,
    label: str,
) -> None:
    grad = getattr(container, "gradient", None)
    assert isinstance(grad, ft.LinearGradient), f"[{label}] Card deve usar ft.LinearGradient!"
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
    assert c1 == expected_surface, f"[{label}] cor do meio esperada {expected_surface}, obtida {c1}"
    assert c2 == expected_surface, f"[{label}] cor da base esperada {expected_surface}, obtida {c2}"
    assert getattr(container, "bgcolor", None) == expected_surface, (
        f"[{label}] bgcolor sólido de fallback esperado {expected_surface}, obtido {container.bgcolor!r}"
    )
    assert getattr(container, "border", None) is not None, f"[{label}] border obrigatória"


def _expand_ativo(ctrl: Any) -> bool:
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
        assert math.isfinite(pad_val) and pad_val >= 0, f"padding inválido ({pad_val!r}) em {caminho}"
        return
    for lado in ("left", "right", "top", "bottom"):
        v = getattr(pad_val, lado, None)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            assert math.isfinite(v) and v >= 0, f"padding.{lado} inválido ({v!r}) em {caminho}"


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
      1. ZERO `expand` dentro de `Row(wrap=True)` / `Column(wrap=True)`.
      2. ZERO `expand=True` vertical dentro de pai rolável; `ListView`/`GridView`
         sob scroll vertical com `height` finito positivo.
      3. `expand` numérico estritamente `int >= 1` (nunca `0`, negativo ou `float`).
      4. Dimensões (`width`, `height`, `spacing`, `run_spacing`, `padding`,
         `border_radius`) finitas e não-negativas; `ProgressBar.value` em `[0.0, 1.0]`.
      5. ZERO `None` em `controls`/`actions`/`items`, ZERO hex 8 dígitos `#RRGGBBAA`,
         ZERO `on_vertical_drag_update`.
      6. ZERO `Container(alignment=...)` sem `width` explícito em chips/badges ou
         containers não-expandidos (exceto indicador full-width do Pull-to-Refresh).
    """
    assert root is not None, f"Controle None em {caminho}"
    nome_cls = type(root).__name__
    caminho_atual = f"{caminho}/{nome_cls}"
    data_id = getattr(root, "data", None)

    assert getattr(root, "on_vertical_drag_update", None) is None, (
        f"on_vertical_drag_update proibido em {caminho_atual}"
    )

    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        assert isinstance(exp, int) and exp >= 1, (
            f"[Anti-Gray-Box #3] expand inválido ({exp!r}) em {caminho_atual}"
        )

    for attr_dim in ("width", "height", "spacing", "run_spacing"):
        val_dim = getattr(root, attr_dim, None)
        if isinstance(val_dim, (int, float)) and not isinstance(val_dim, bool):
            assert math.isfinite(val_dim) and val_dim >= 0, (
                f"[Anti-Gray-Box #4] {attr_dim}={val_dim!r} inválido em {caminho_atual}"
            )

    _validar_padding(getattr(root, "padding", None), caminho_atual)

    br = getattr(root, "border_radius", None)
    if isinstance(br, (int, float)) and not isinstance(br, bool):
        assert math.isfinite(br) and br >= 0, (
            f"[Anti-Gray-Box #4] border_radius={br!r} inválido em {caminho_atual}"
        )

    for cor_attr in ("bgcolor", "color", "icon_color", "fill_color", "border_color"):
        val_cor = getattr(root, cor_attr, None)
        if isinstance(val_cor, str) and _HEX8_RE.match(val_cor.strip()):
            raise AssertionError(
                f"[Anti-Gray-Box #5] Cor #RRGGBBAA proibida ({cor_attr}={val_cor!r}) em {caminho_atual}"
            )

    grad = getattr(root, "gradient", None)
    if isinstance(grad, ft.LinearGradient):
        for g_cor in (grad.colors or []):
            if isinstance(g_cor, str):
                _assert_opaque_hex6(g_cor, f"{caminho_atual}.gradient")

    if isinstance(root, ft.ProgressBar) and root.value is not None:
        assert isinstance(root.value, (int, float)) and not isinstance(root.value, bool)
        assert math.isfinite(root.value) and 0.0 <= float(root.value) <= 1.0, (
            f"[Anti-Gray-Box #4] ProgressBar.value fora de [0,1] ({root.value!r}) em {caminho_atual}"
        )

    if isinstance(root, (ft.ListView, ft.GridView)) and ancestral_scroll_vertical:
        fh = getattr(root, "height", None)
        assert isinstance(fh, (int, float)) and not isinstance(fh, bool) and math.isfinite(fh) and fh > 0, (
            f"[Anti-Gray-Box #2] {nome_cls} sem height finito/positivo sob scroll em {caminho_atual}"
        )

    # Regra crítica: Container(alignment=...) sem width em chips/badges/containers não-expandidos
    if (
        verificar_alignment_sem_width
        and isinstance(root, ft.Container)
        and not em_stack_posicionado
        and data_id != "mobile_pull_to_refresh_indicator"
    ):
        al = getattr(root, "alignment", None)
        w = getattr(root, "width", None)
        if al is not None and w is None and (ancestral_wrap_ou_scroll_h or not _expand_ativo(root)):
            raise AssertionError(
                f"[Anti-Gray-Box] Container(alignment={al!r}) sem width explícito em "
                f"{caminho_atual} (data={data_id!r})"
            )

    scroll_mode = getattr(root, "scroll", None)
    eh_scroll_ativo = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_row_scroll = isinstance(root, ft.Row) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_col_scroll = isinstance(root, ft.Column) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
    prox_scroll_v = ancestral_scroll_vertical or eh_col_scroll
    prox_wrap_ou_h = ancestral_wrap_ou_scroll_h or eh_wrap or eh_row_scroll

    filhos = getattr(root, "controls", None)
    if filhos is not None:
        eh_stack = isinstance(root, ft.Stack)
        for idx, filho in enumerate(filhos):
            assert filho is not None, f"[Anti-Gray-Box #5] None em .controls[{idx}] de {caminho_atual}"
            exp_f = getattr(filho, "expand", None)
            exp_on = _expand_ativo(filho)
            if eh_wrap and exp_on:
                raise AssertionError(
                    f"[Anti-Gray-Box #1] expand={exp_f!r} dentro de {nome_cls}(wrap=True) em {caminho_atual}[{idx}]"
                )
            if eh_scroll_ativo and exp_on:
                raise AssertionError(
                    f"[Anti-Gray-Box #2] expand={exp_f!r} em {nome_cls}(scroll={scroll_mode!r}) em {caminho_atual}[{idx}]"
                )
            if isinstance(root, ft.Column) and ancestral_scroll_vertical and exp_on:
                raise AssertionError(
                    f"[Anti-Gray-Box #2] expand={exp_f!r} em Column sob scroll vertical em {caminho_atual}[{idx}]"
                )
            if eh_stack and exp_on:
                raise AssertionError(
                    f"[Anti-Gray-Box] expand={exp_f!r} em Stack em {caminho_atual}[{idx}]"
                )
            if isinstance(filho, ft.Control):
                stack_pos = eh_stack and any(
                    getattr(filho, lado, None) is not None for lado in ("top", "bottom", "left", "right")
                )
                _auditar_anti_gray_box(
                    filho,
                    f"{caminho_atual}[{idx}]",
                    ancestral_scroll_vertical=prox_scroll_v,
                    ancestral_wrap_ou_scroll_h=prox_wrap_ou_h,
                    verificar_alignment_sem_width=verificar_alignment_sem_width,
                    em_stack_posicionado=stack_pos,
                )

    for attr_single in (
        "content",
        "leading",
        "trailing",
        "title",
        "subtitle",
        "bottom_appbar",
        "floating_action_button",
    ):
        sub = getattr(root, attr_single, None)
        if isinstance(sub, ft.Control):
            _auditar_anti_gray_box(
                sub,
                f"{caminho_atual}.{attr_single}",
                ancestral_scroll_vertical=prox_scroll_v,
                ancestral_wrap_ou_scroll_h=prox_wrap_ou_h,
                verificar_alignment_sem_width=verificar_alignment_sem_width,
            )

    for attr_list in ("actions", "items"):
        lista_extra = getattr(root, attr_list, None)
        if isinstance(lista_extra, (list, tuple)):
            for idx, item in enumerate(lista_extra):
                assert item is not None, f"[Anti-Gray-Box #5] None em .{attr_list}[{idx}] de {caminho_atual}"
                if isinstance(item, ft.Control):
                    _auditar_anti_gray_box(
                        item,
                        f"{caminho_atual}.{attr_list}[{idx}]",
                        ancestral_scroll_vertical=prox_scroll_v,
                        ancestral_wrap_ou_scroll_h=prox_wrap_ou_h,
                        verificar_alignment_sem_width=verificar_alignment_sem_width,
                    )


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
            txts = [c.value for c in _iterar_controles(ctrl) if isinstance(c, ft.Text) and c.value]
            slots.append(str(txts[0]) if txts else str(data))
    return slots


def _aba_bottom_nav_ativa(tab_ctrl: ft.Control, *, is_dark: bool) -> bool:
    tk = T.obter_tokens_tema("dark" if is_dark else "light")
    icones = [c for c in _iterar_controles(tab_ctrl) if isinstance(c, ft.Icon)]
    assert len(icones) == 1
    return str(icones[0].color).upper() == str(tk["PRIMARY"]).upper()


# =============================================================================
# DATASET REALISTA & HELPERS DE HIDRATAÇÃO
# =============================================================================
def _patch_shell_e_db(monkeypatch) -> dict[str, list[Any]]:
    invalidacoes: dict[str, list[Any]] = {"db": [], "dash": []}

    monkeypatch.setattr(storage, "_ler_local_json", lambda page=None: {})
    monkeypatch.setattr(storage, "_salvar_local_json", lambda dados, page=None: None)
    monkeypatch.setattr(db, "ler_perfil", lambda *_a, **_kw: {"nome": "Denilson"})
    monkeypatch.setattr(db, "listar_membros", lambda *_a, **_kw: [])
    if hasattr(db, "contar_notificacoes_nao_lidas"):
        monkeypatch.setattr(db, "contar_notificacoes_nao_lidas", lambda *_a, **_kw: 1)
    if hasattr(db, "contar_inbox_pendentes"):
        monkeypatch.setattr(db, "contar_inbox_pendentes", lambda *_a, **_kw: 1)
    monkeypatch.setattr(db, "invalidar_cache", lambda tipo=None: invalidacoes["db"].append(tipo))
    monkeypatch.setattr(
        dsvc,
        "invalidate_dashboard_cache",
        lambda page=None: invalidacoes["dash"].append(True),
    )
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)
    return invalidacoes


def _configurar_periodo_dez_2026(page: _FakePage) -> None:
    P_PER.atualizar_datas_periodo_global(page, date(2026, 12, 1), date(2026, 12, 31), 12, 2026)


def _dataset_dez_2026():
    contas = [
        {
            "id": "cta-santander",
            "nome": "Santander",
            "tipo_conta": "corrente",
            "saldo_atual": 1982.40,
            "saldo_inicial": 1200.00,
            "entradas_periodo": 4257.08,
            "saidas_periodo": 2967.96,
        },
        {
            "id": "cta-itau",
            "nome": "Itaú",
            "tipo_conta": "corrente",
            "saldo_atual": 510.12,
            "saldo_inicial": 800.00,
            "entradas_periodo": 0.0,
            "saidas_periodo": 289.88,
        },
        {
            "id": "cta-mp",
            "nome": "MercadoPago",
            "tipo_conta": "digital",
            "saldo_atual": 96.60,
            "saldo_inicial": 96.60,
            "entradas_periodo": 0.0,
            "saidas_periodo": 0.0,
        },
    ]
    cartoes = [
        {
            "id": "cc-inter",
            "nome": "Inter Black",
            "bandeira": "mastercard",
            "limite_total": 6000.0,
            "limite_disponivel": 5200.0,
        },
        {
            "id": "cc-itau",
            "nome": "Itaú Click",
            "bandeira": "visa",
            "limite_total": 4000.0,
            "limite_disponivel": 3699.0,
        },
    ]
    faturas = [
        {"id": "fat-inter", "cartao_id": "cc-inter", "valor_total": 420.90, "status": "Aberta"},
        {"id": "fat-itau", "cartao_id": "cc-itau", "valor_total": 301.00, "status": "Aberta"},
    ]
    categorias = [
        {"id": "cat-renda", "nome": "Renda", "cor": "#10B981"},
        {"id": "cat-transp", "nome": "Transporte", "cor": "#F472B6"},
        {"id": "cat-casa", "nome": "Casa", "cor": "#60A5FA"},
        {"id": "cat-lazer", "nome": "Alimentação", "cor": "#FB923C"},
    ]
    potes = [
        {"id": "pote-1", "posicao": 1, "nome": "Contas Fixas", "percentual": 50, "cor": "#007AFF"},
        {"id": "pote-2", "posicao": 2, "nome": "Dia a Dia", "percentual": 15, "cor": "#FF69B4"},
        {"id": "pote-3", "posicao": 3, "nome": "Metas", "percentual": 10, "cor": "#800080"},
        {"id": "pote-4", "posicao": 4, "nome": "Prazeres", "percentual": 10, "cor": "#FF7A00"},
        {"id": "pote-5", "posicao": 5, "nome": "Evolução", "percentual": 5, "cor": "#FFD60A"},
        {"id": "pote-6", "posicao": 6, "nome": "Liberdade", "percentual": 10, "cor": "#6C5CE7"},
    ]
    lancamentos = [
        {
            "id": "l-rec-vt",
            "tipo": "Receita",
            "descricao": "Vale Transporte - VT",
            "valor": 484.00,
            "data": "2026-12-30",
            "status": "Pendente",
            "conta_id": "cta-santander",
            "conta_nome": "Santander",
            "categoria_id": "cat-renda",
            "categoria_nome": "Renda",
            "subcategoria_nome": "Adiantamento & VT",
        },
        {
            "id": "l-seguro",
            "tipo": "Despesa",
            "descricao": "Seguro Carro",
            "valor": 120.90,
            "data": "2026-12-30",
            "status": "Pendente",
            "conta_id": "cta-santander",
            "conta_nome": "Santander",
            "categoria_id": "cat-transp",
            "categoria_nome": "Transporte",
            "subcategoria_nome": "Carro",
            "pote_id": "pote-2",
            "pote_posicao": 2,
            "pote_nome": "Dia a Dia",
        },
        {
            "id": "l-restaurante",
            "tipo": "Despesa",
            "descricao": "Almoço Domingo",
            "valor": 85.00,
            "data": "2026-12-30",
            "status": "Pago",
            "conta_id": "cta-itau",
            "conta_nome": "Itaú",
            "categoria_id": "cat-lazer",
            "categoria_nome": "Alimentação",
            "pote_id": "pote-4",
            "pote_posicao": 4,
            "pote_nome": "Prazeres",
        },
        {
            "id": "l-tv-sala",
            "tipo": "Despesa",
            "descricao": "Tv Sala",
            "valor": 301.00,
            "data": "2026-12-23",
            "data_vencimento": "2026-12-23",
            "status": "Pendente",
            "cartao_id": "cc-itau",
            "cartao_nome": "Itaú Click",
            "fatura_id": "fat-itau",
            "parcela_atual": 3,
            "total_parcelas": 10,
            "categoria_id": "cat-casa",
            "categoria_nome": "Casa",
            "subcategoria_nome": "Móveis & Eletro",
            "pote_id": "pote-3",
            "pote_posicao": 3,
            "pote_nome": "Metas",
        },
        {
            "id": "l-transf-int",
            "tipo": "Transferência",
            "descricao": "Transferência Santander → Itaú",
            "valor": 250.00,
            "data": "2026-12-23",
            "status": "Pago",
            "conta_id": "cta-santander",
            "conta_nome": "Santander",
            "destino_id": "cta-itau",
            "destino_nome": "Itaú",
        },
    ]
    relatorio_conta = {
        "kpis": {
            "saldo_inicial_periodo": 1200.00,
            "entradas": 484.00,
            "saidas": 120.90,
            "transferencias_recebidas": 0.0,
            "transferencias_enviadas": 250.00,
            "saldo_final_periodo": 1313.10,
        },
        "lancamentos": [
            {"id": "l-rec-vt", "tipo": "Receita", "descricao": "Vale Transporte - VT", "valor": 484.00, "data": "2026-12-30"},
            {"id": "l-seguro", "tipo": "Despesa", "descricao": "Seguro Carro", "valor": 120.90, "data": "2026-12-30"},
        ],
    }
    return contas, cartoes, faturas, categorias, potes, lancamentos, relatorio_conta


def _hidratar(
    view: ft.View,
    *,
    contas: list[dict],
    cartoes: list[dict],
    faturas: list[dict],
    categorias: list[dict],
    potes: list[dict],
    lancamentos: list[dict],
    relatorio_conta: dict | None = None,
) -> None:
    dbg = view._relatorios_debug
    dbg["dados"]["contas"] = list(contas)
    dbg["dados"]["contas_resumo"] = list(contas)
    dbg["dados"]["cartoes"] = list(cartoes)
    dbg["dados"]["faturas"] = list(faturas)
    dbg["dados"]["categorias"] = list(categorias)
    dbg["dados"]["potes"] = list(potes)
    dbg["dados"]["lancamentos_brutos"] = list(lancamentos)
    dbg["dados"]["relatorio_conta"] = relatorio_conta
    dbg["renderizar_tudo"]()


# =============================================================================
# 1. RENDERIZAÇÃO MOBILE (DARK & LIGHT), 3 ABAS, ESTADO VAZIO & SALDOS EXTREMOS
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_3_abas_paleta_exata_e_anti_gray_box_dark_light(monkeypatch, is_dark):
    _patch_shell_e_db(monkeypatch)
    contas, cartoes, faturas, cats, potes, lancs, rel_cta = _dataset_dez_2026()
    page = _FakePage(width=390.0, height=844.0, is_dark=is_dark)
    _configurar_periodo_dez_2026(page)

    view = hub_view.criar_view_hub_relatorios(page)
    _hidratar(
        view,
        contas=contas,
        cartoes=cartoes,
        faturas=faturas,
        categorias=cats,
        potes=potes,
        lancamentos=lancs,
        relatorio_conta=rel_cta,
    )

    # Paleta oficial Dark vs Light
    pal = rm.obter_paleta_relatorios_mobile(is_dark)
    if is_dark:
        assert pal["bg"] == "#0B0F17"
        assert pal["surface"] == "#141B26"
        assert pal["outline"] == "#222D3D"
        assert pal["primary"] == "#10B981"
        assert pal["primary_active_txt"] == "#052E1E"
        assert pal["date_header_bg"] == "#101620"
        assert pal["despesa"] == "#F87171"
    else:
        assert pal["bg"] == "#F4F6F9"
        assert pal["surface"] == "#FFFFFF"
        assert pal["outline"] == "#E5E7EB"
        assert pal["primary_active_bg"] == "#047857"
        assert pal["primary_active_txt"] == "#FFFFFF"
        assert pal["date_header_bg"] == "#F8FAFC"
        assert pal["despesa"] == "#DC2626"
        assert pal["receita"] == "#059669"

    # Top Bar Mobile limpa (logo oficial DemBase + título Relatórios + Olhinho/Tema/Sininho)
    topbar = _encontrar_por_data(view, "topbar_mobile")
    assert topbar is not None
    assert topbar.bgcolor == ("#0B0F17" if is_dark else "#FFFFFF")
    logo_box = _encontrar_por_data(view, "mobile_topbar_logo")
    assert logo_box is not None
    imgs = [c for c in _iterar_controles(logo_box) if isinstance(c, ft.Image)]
    assert len(imgs) == 1 and imgs[0].src == "icons/icon-192.png"
    titulo = _encontrar_por_data(view, "mobile_topbar_title")
    assert titulo is not None and titulo.value == "Relatórios"
    assert _encontrar_por_data(view, "mobile_btn_privacidade") is not None
    assert _encontrar_por_data(view, "mobile_btn_tema") is not None
    assert _encontrar_por_data(view, "topbar_btn_sininho") is not None
    assert _encontrar_por_data(view, "topbar_btn_mic") is None
    assert _encontrar_por_data(view, "topbar_seletor_mes_mobile") is None

    # Aba 1: Extrato Geral (ativa por padrão)
    txts_ext = " | ".join(_extrair_textos(view))
    assert "Extrato Detalhado" in txts_ext
    assert "Vale Transporte - VT" in txts_ext
    assert "Seguro Carro" in txts_ext
    assert "Tv Sala" in txts_ext
    assert "30 de Dez, 2026" in txts_ext
    assert "23 de Dez, 2026" in txts_ext
    _auditar_anti_gray_box(view, f"mobile_aba1_dark{is_dark}")

    # Scroll vertical HIDDEN e padding.bottom >= 104 na Aba 1
    scroll_wrap = _encontrar_por_data(view, "relatorios_mobile_scroll_padding")
    assert scroll_wrap is not None
    assert scroll_wrap.padding.bottom >= 104
    scroll_cols = [
        c for c in _iterar_controles(view)
        if isinstance(c, ft.Column) and getattr(c, "scroll", None) is not None
    ]
    assert scroll_cols, "Scroll vertical principal deve existir"
    for sc in scroll_cols:
        assert sc.scroll == ft.ScrollMode.HIDDEN

    # Aba 2: Saldo por Banco
    _encontrar_por_data(view, "relatorios_view_saldo_por_banco").on_click(None)
    txts_banco = " | ".join(_extrair_textos(view))
    assert "Santander" in txts_banco
    assert "Itaú" in txts_banco
    assert "MercadoPago" in txts_banco
    assert "Saldo Inicial" in txts_banco
    assert "Saldo Final" in txts_banco
    assert "Conciliação · Santander" in txts_banco
    assert _encontrar_por_data(view, "relatorios_mobile_scroll_padding").padding.bottom >= 104
    _auditar_anti_gray_box(view, f"mobile_aba2_dark{is_dark}")

    # Aba 3: Cartões & Parcelas
    _encontrar_por_data(view, "relatorios_view_cartoes_parcelas").on_click(None)
    txts_cc = " | ".join(_extrair_textos(view))
    assert "Total em Faturas" in txts_cc
    assert "Compras à Vista" in txts_cc
    assert "Compras Parceladas" in txts_cc
    assert "Parcelamentos Ativos" in txts_cc
    assert "Tv Sala · Itaú Click" in txts_cc
    assert _encontrar_por_data(view, "relatorios_mobile_scroll_padding").padding.bottom >= 104
    _auditar_anti_gray_box(view, f"mobile_aba3_dark{is_dark}")


@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_estado_vazio_nas_3_abas_e_limpar_filtros(monkeypatch, is_dark):
    _patch_shell_e_db(monkeypatch)
    page = _FakePage(width=390.0, height=844.0, is_dark=is_dark)
    _configurar_periodo_dez_2026(page)

    view = hub_view.criar_view_hub_relatorios(page)
    _hidratar(
        view,
        contas=[],
        cartoes=[],
        faturas=[],
        categorias=[],
        potes=[],
        lancamentos=[],
        relatorio_conta=None,
    )

    # Aba 1 vazia
    txts_vazio = " | ".join(_extrair_textos(view))
    assert "0 lançamentos encontrados no período" in txts_vazio
    assert "Nenhum lançamento encontrado" in txts_vazio
    assert _encontrar_por_data(view, "relatorios_empty_state") is not None
    _auditar_anti_gray_box(view, f"vazio_aba1_dark{is_dark}")

    # Com filtro ativo, exibe botão Limpar filtros
    busca = _encontrar_por_data(view, "relatorios_busca_input")
    busca.value = "inexistente"
    busca.on_change(SimpleNamespace(control=busca))
    btn_limpar = _encontrar_por_data(view, "relatorios_empty_btn_limpar")
    assert btn_limpar is not None
    btn_limpar.on_click(None)
    assert busca.value == ""

    # Aba 2 vazia
    _encontrar_por_data(view, "relatorios_view_saldo_por_banco").on_click(None)
    assert "Nenhuma conta bancária cadastrada" in " | ".join(_extrair_textos(view))
    _auditar_anti_gray_box(view, f"vazio_aba2_dark{is_dark}")

    # Aba 3 vazia
    _encontrar_por_data(view, "relatorios_view_cartoes_parcelas").on_click(None)
    assert "Nenhum parcelamento ativo" in " | ".join(_extrair_textos(view))
    _auditar_anti_gray_box(view, f"vazio_aba3_dark{is_dark}")


@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("saldo_caso", [-850.55, 0.0, 2430.75])
def test_mobile_card_resumo_3_estados_extremos_saldo_e_gradiente_opaco(is_dark, saldo_caso):
    pal = rm.obter_paleta_relatorios_mobile(is_dark)
    entradas = 3000.0 if saldo_caso >= 0 else 500.0
    saidas = entradas - saldo_caso
    card = rm.construir_card_resumo_mobile(
        pal,
        metricas={
            "quantidade": 5,
            "total_entradas": entradas,
            "total_saidas": saidas,
            "saldo_recorte": saldo_caso,
        },
        preset_ativo=None,
        privacidade=False,
        on_click_entradas=lambda: None,
        on_click_saidas=lambda: None,
    )

    accent_esperado = (
        ("#EF4444" if is_dark else "#DC2626")
        if saldo_caso < -0.005
        else ("#10B981" if is_dark else "#059669")
    )
    _assert_kpi_subtle_gradient(
        card,
        expected_accent_hex=accent_esperado,
        is_dark=is_dark,
        label=f"resumo_dark{is_dark}_saldo{saldo_caso}",
    )
    _auditar_anti_gray_box(card, f"resumo_extremo_dark{is_dark}_s{saldo_caso}")

    # Sanitização contra NaN / Inf sem crash
    card_nan = rm.construir_card_resumo_mobile(
        pal,
        metricas={
            "quantidade": float("nan"),
            "total_entradas": float("inf"),
            "total_saidas": float("-inf"),
            "saldo_recorte": float("nan"),
        },
        preset_ativo=None,
        privacidade=False,
        on_click_entradas=lambda: None,
        on_click_saidas=lambda: None,
    )
    _auditar_anti_gray_box(card_nan, f"resumo_nan_dark{is_dark}")


# =============================================================================
# 2. AUSÊNCIA EXPLÍCITA DAS ABAS REMOVIDAS & BANNER AMARELO DE AUDITORIA
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_somente_3_abas_reais_sem_abas_removidas_ou_banner_auditoria(monkeypatch, is_dark):
    _patch_shell_e_db(monkeypatch)
    contas, cartoes, faturas, cats, potes, lancs, rel_cta = _dataset_dez_2026()
    page = _FakePage(width=390.0, height=844.0, is_dark=is_dark)
    _configurar_periodo_dez_2026(page)

    view = hub_view.criar_view_hub_relatorios(page)
    _hidratar(
        view,
        contas=contas,
        cartoes=cartoes,
        faturas=faturas,
        categorias=cats,
        potes=potes,
        lancamentos=lancs,
        relatorio_conta=rel_cta,
    )

    trilho_abas = _encontrar_por_data(view, "relatorios_mobile_tabs")
    assert trilho_abas is not None
    assert trilho_abas.scroll == ft.ScrollMode.HIDDEN
    assert len(trilho_abas.controls) == 3
    rotulos_abas = [" ".join(_extrair_textos(c)).strip() for c in trilho_abas.controls]
    assert rotulos_abas == ["Extrato Geral", "Saldo por Banco", "Cartões & Parcelas"]

    # Sem banner amarelo de pendências de auditoria nem abas removidas
    assert _encontrar_por_data(view, "relatorios_badge_pendentes") is None
    assert _encontrar_por_data(view, "relatorios_preset_pendentes") is None
    txts = " | ".join(_extrair_textos(view))
    for proibido in (
        "Empréstimos",
        "Auditoria",
        "Reembolsos",
        "Balanço Semestral",
        "Balanço dos Últimos 6 Meses",
        "Relatórios Especializados",
        "6 Potes",
        "Pote Vinculado",
    ):
        assert proibido not in txts, f"Rótulo proibido encontrado no Mobile: {proibido!r}"


# =============================================================================
# 3. INTERVALO LIVRE, EXPORTAR, BUSCA, FILTROS+BADGE, CHIPS & ATALHOS RESUMO
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_intervalo_livre_exportar_busca_filtros_chips_e_atalhos(monkeypatch, is_dark):
    _patch_shell_e_db(monkeypatch)
    contas, cartoes, faturas, cats, potes, lancs, rel_cta = _dataset_dez_2026()
    page = _FakePage(width=390.0, height=844.0, is_dark=is_dark)
    _configurar_periodo_dez_2026(page)

    # Mock do modal de período para validar abertura + confirmação de intervalo livre
    modal_periodo_chamadas: list[dict] = []

    def _fake_modal_periodo(*, page, estado_periodo, on_confirm):
        modal_periodo_chamadas.append(dict(estado_periodo))
        on_confirm({
            "modo": "personalizado",
            "data_inicio": date(2026, 12, 10),
            "data_fim": date(2026, 12, 25),
        })

    monkeypatch.setattr(hub_view, "abrir_modal_periodo_mobills", _fake_modal_periodo)

    view = hub_view.criar_view_hub_relatorios(page)
    _hidratar(
        view,
        contas=contas,
        cartoes=cartoes,
        faturas=faturas,
        categorias=cats,
        potes=potes,
        lancamentos=lancs,
        relatorio_conta=rel_cta,
    )

    # 1) Seletor de intervalo livre (01/12 – 31/12, SEM < Dez 2026 >)
    btn_periodo = _encontrar_por_data(view, "relatorios_btn_periodo")
    assert btn_periodo is not None
    assert "01/12 – 31/12" in " ".join(_extrair_textos(btn_periodo))
    assert "Dez 2026" not in " ".join(_extrair_textos(btn_periodo))
    btn_periodo.on_click(None)
    assert len(modal_periodo_chamadas) == 1
    assert "10/12 – 25/12" in " ".join(_extrair_textos(btn_periodo))
    # Restaura intervalo completo do mês para os próximos passos
    view._relatorios_debug["estado_ref"][0] = RelatoriosFilterState(
        data_inicio=date(2026, 12, 1),
        data_fim=date(2026, 12, 31),
    )
    view._relatorios_debug["renderizar_tudo"]()
    assert "01/12 – 31/12" in " ".join(_extrair_textos(btn_periodo))

    # 2) Botão ↓ Exportar abre BottomSheet de exportação CSV/PDF
    btn_exp = _encontrar_por_data(view, "relatorios_mobile_btn_exportar")
    assert btn_exp is not None
    assert "Exportar" in " ".join(_extrair_textos(btn_exp))
    btn_exp.on_click(None)
    assert len(page.dialogs_opened) >= 1
    sheet_exp = page.dialogs_opened[-1]
    assert isinstance(sheet_exp, ft.BottomSheet)
    assert _encontrar_por_data(sheet_exp.content, "relatorios_export_opt_csv") is not None
    assert _encontrar_por_data(sheet_exp.content, "relatorios_export_opt_pdf") is not None
    _auditar_anti_gray_box(sheet_exp.content, f"sheet_exportar_dark{is_dark}")
    page.pop_dialog()

    # 3) Busca textual instantânea (sem acento)
    busca = _encontrar_por_data(view, "relatorios_busca_input")
    assert busca is not None and busca.hint_text == "Buscar lançamento..."
    busca.value = "almoco"
    busca.on_change(SimpleNamespace(control=busca))
    txts_busca = " | ".join(_extrair_textos(view))
    assert "Almoço Domingo" in txts_busca
    assert "Seguro Carro" not in txts_busca
    busca.value = ""
    busca.on_change(SimpleNamespace(control=busca))

    # 4) Botão Filtros: sem badge quando 0 ativos; com badge numérico quando > 0
    assert _encontrar_por_data(view, "relatorios_mobile_badge_filtros") is None
    st_atual = view._relatorios_debug["estado_ref"][0]
    view._relatorios_debug["estado_ref"][0] = RelatoriosFilterState(
        data_inicio=st_atual.data_inicio,
        data_fim=st_atual.data_fim,
        categoria_id="cat-transp",
        status="pendente",
    )
    view._relatorios_debug["renderizar_tudo"]()
    badge_f = _encontrar_por_data(view, "relatorios_mobile_badge_filtros")
    btn_f = _encontrar_por_data(view, "relatorios_mobile_btn_filtros")
    assert badge_f is not None and "2" in _extrair_textos(badge_f)
    if not is_dark:
        assert btn_f.bgcolor == "#ECFDF5"
        assert badge_f.bgcolor == "#047857"
    # Abrir BottomSheet de filtros avançados
    btn_f.on_click(None)
    sheet_filtros = page.dialogs_opened[-1]
    assert isinstance(sheet_filtros, ft.BottomSheet)
    _auditar_anti_gray_box(sheet_filtros.content, f"sheet_filtros_dark{is_dark}")
    page.pop_dialog()
    # Limpa filtros avançados
    view._relatorios_debug["estado_ref"][0] = RelatoriosFilterState(
        data_inicio=date(2026, 12, 1),
        data_fim=date(2026, 12, 31),
    )
    view._relatorios_debug["renderizar_tudo"]()

    # 5) Chips dinâmicos de bancos/contas da sessão (Todos + reais, ScrollMode.HIDDEN)
    trilho_bancos = _encontrar_por_data(view, "relatorios_mobile_chips_bancos")
    assert trilho_bancos is not None
    assert trilho_bancos.scroll == ft.ScrollMode.HIDDEN
    chip_todos = _encontrar_por_data(view, "relatorios_chip_banco_todos")
    chip_sant = _encontrar_por_data(view, "relatorios_chip_banco_cta-santander")
    chip_itau = _encontrar_por_data(view, "relatorios_chip_banco_cta-itau")
    chip_cc = _encontrar_por_data(view, "relatorios_chip_banco_cc-itau")
    assert all(c is not None for c in (chip_todos, chip_sant, chip_itau, chip_cc))
    assert chip_todos.bgcolor == ("#10B981" if is_dark else "#047857")
    chip_itau.on_click(None)
    txts_itau = " | ".join(_extrair_textos(view))
    assert "Almoço Domingo" in txts_itau
    assert "Seguro Carro" not in txts_itau
    _encontrar_por_data(view, "relatorios_chip_banco_todos").on_click(None)

    # 6) Atalhos clicáveis Entradas / Saídas no card único de resumo (+ toggle-off)
    card_resumo = _encontrar_por_data(view, "relatorios_card_resumo_mobile")
    assert card_resumo is not None
    _assert_kpi_subtle_gradient(
        card_resumo,
        expected_accent_hex="#EF4444" if is_dark else "#DC2626",  # 484 - 506.90 = -22.90 < 0
        is_dark=is_dark,
        label=f"card_resumo_real_dark{is_dark}",
    )
    _encontrar_por_data(view, "relatorios_metric_entradas").on_click(None)
    assert view._relatorios_debug["estado_ref"][0].preset_ativo == "receitas"
    txts_ent = " | ".join(_extrair_textos(view))
    assert "Vale Transporte - VT" in txts_ent
    assert "Seguro Carro" not in txts_ent
    # Toggle-off
    _encontrar_por_data(view, "relatorios_metric_entradas").on_click(None)
    assert view._relatorios_debug["estado_ref"][0].preset_ativo is None

    _encontrar_por_data(view, "relatorios_metric_saidas").on_click(None)
    assert view._relatorios_debug["estado_ref"][0].preset_ativo == "despesas"
    txts_sai = " | ".join(_extrair_textos(view))
    assert "Seguro Carro" in txts_sai
    assert "Vale Transporte - VT" not in txts_sai


# =============================================================================
# 4. ORDENAR, AGRUPAMENTO, CHECKBOX, BARRA LOTE, MÁX 2 PÍLULAS & 3 BOTÕES DIRETOS
# =============================================================================
def test_mobile_extrato_ordenar_checkbox_lote_pilulas_e_3_acoes_diretas(monkeypatch):
    invalidacoes = _patch_shell_e_db(monkeypatch)
    contas, cartoes, faturas, cats, potes, lancs, rel_cta = _dataset_dez_2026()
    page = _FakePage(width=390.0, height=844.0, is_dark=True)
    _configurar_periodo_dez_2026(page)

    atualizacoes_single: list[tuple[str, dict]] = []
    exclusoes: list[str] = []
    edicoes_abertas: list[dict] = []

    monkeypatch.setattr(
        db,
        "atualizar_lancamento",
        lambda lid, payload: atualizacoes_single.append((lid, dict(payload))),
    )
    monkeypatch.setattr(
        db,
        "deletar_lancamento",
        lambda lid: exclusoes.append(str(lid)),
    )

    async def _fake_abrir_lanc(page_arg, lancamento=None, on_saved=None, **_kw):
        edicoes_abertas.append(dict(lancamento or {}))
        if callable(on_saved):
            on_saved()

    monkeypatch.setattr(hub_view, "abrir_lancamento_async", _fake_abrir_lanc)

    tarefas: list[tuple[Any, tuple]] = []
    page.run_task = lambda fn, *args, **kwargs: tarefas.append((fn, args))

    view = hub_view.criar_view_hub_relatorios(page)
    _hidratar(
        view,
        contas=contas,
        cartoes=cartoes,
        faturas=faturas,
        categorias=cats,
        potes=potes,
        lancamentos=lancs,
        relatorio_conta=rel_cta,
    )

    # 1) Dropdown Ordenar com 4 opções + troca para valor_desc (remove cabeçalho de dia)
    dd_ord = _encontrar_por_data(view, "relatorios_dd_ordenacao")
    assert isinstance(dd_ord, ft.Dropdown)
    assert [opt.key for opt in dd_ord.options] == ["data_desc", "data_asc", "valor_desc", "valor_asc"]
    assert _encontrar_por_data(view, "relatorios_grupo_dia_2026-12-30") is not None
    dd_ord.value = "valor_desc"
    dd_ord.on_select(SimpleNamespace(control=dd_ord))
    assert view._relatorios_debug["estado_ref"][0].ordenacao == "valor_desc"
    assert _encontrar_por_data(view, "relatorios_grupo_dia_2026-12-30") is None
    # Volta para data_desc
    dd_ord = _encontrar_por_data(view, "relatorios_dd_ordenacao")
    dd_ord.value = "data_desc"
    dd_ord.on_select(SimpleNamespace(control=dd_ord))
    grupo_30 = _encontrar_por_data(view, "relatorios_grupo_dia_2026-12-30")
    assert grupo_30 is not None
    assert "30 de Dez, 2026" in " ".join(_extrair_textos(grupo_30))
    assert "Saldo:" in " ".join(_extrair_textos(grupo_30))

    # 2) Verificação de cada linha: checkbox 16x16 nítido, máx 2 mini-pílulas, 3 botões diretos
    for lid in ("l-rec-vt", "l-seguro", "l-restaurante", "l-tv-sala"):
        row_item = _encontrar_por_data(view, f"relatorios_row_item_{lid}")
        assert row_item is not None
        chk = _encontrar_por_data(row_item, f"relatorios_chk_item_{lid}")
        assert isinstance(chk, ft.Checkbox)
        assert chk.width == 16 and chk.height == 16
        assert isinstance(chk.border_side, dict)
        assert chk.border_side[ft.ControlState.DEFAULT].width >= 1.5

        # Sublinha 3: lista de mini-pílulas <= 2 e 3 botões diretos
        sublinha_3 = row_item.content.controls[2]
        row_sub3 = sublinha_3.content
        pilulas_row = row_sub3.controls[0]
        assert len(pilulas_row.controls) <= 2, f"Item {lid} excedeu 2 mini-pílulas!"
        assert _encontrar_por_data(row_item, f"relatorios_acao_status_{lid}") is not None
        assert _encontrar_por_data(row_item, f"relatorios_acao_editar_{lid}") is not None
        assert _encontrar_por_data(row_item, f"relatorios_acao_excluir_{lid}") is not None

    # 3) Ações diretas: ✓ (com guarda de cartão), ✎ (editar), 🗑 (excluir com confirmação + cache)
    # Guarda de cartão em l-tv-sala NÃO chama db.atualizar_lancamento
    _encontrar_por_data(view, "relatorios_acao_status_l-tv-sala").on_click(None)
    assert atualizacoes_single == []

    # Efetivar item normal (l-seguro) chama db.atualizar_lancamento + invalida cache
    invalidacoes["db"].clear()
    invalidacoes["dash"].clear()
    _encontrar_por_data(view, "relatorios_acao_status_l-seguro").on_click(None)
    assert atualizacoes_single == [("l-seguro", {"status": "Pago"})]
    assert "lancamentos" in invalidacoes["db"] and invalidacoes["dash"]

    # Editar (✎) dispara abrir_lancamento_async com item correto
    tarefas.clear()
    _encontrar_por_data(view, "relatorios_acao_editar_l-seguro").on_click(None)
    assert len(tarefas) == 1
    asyncio.run(tarefas[0][0](*tarefas[0][1]))
    assert len(edicoes_abertas) == 1 and edicoes_abertas[0]["id"] == "l-seguro"

    # Excluir unitário (🗑) abre confirmação e ao confirmar deleta + invalida cache
    invalidacoes["db"].clear()
    _encontrar_por_data(view, "relatorios_acao_excluir_l-restaurante").on_click(None)
    dlg_del = page.dialogs_opened[-1]
    assert isinstance(dlg_del, ft.AlertDialog)
    btn_conf_del = next(
        a for a in dlg_del.actions if isinstance(a, ft.FilledButton) and "Excluir" in str(a.content or getattr(a, "text", ""))
    )
    btn_conf_del.on_click(None)
    assert "l-restaurante" in exclusoes
    assert "lancamentos" in invalidacoes["db"]

    # 4) Seleção em lote ativa barra de ações (bottom=42) e exclusão em lote funciona + invalida cache
    bulk_host = _encontrar_por_data(view, "relatorios_floating_bulk_host")
    assert bulk_host is not None and bulk_host.visible is False
    assert bulk_host.bottom == 42

    chk_vt = _encontrar_por_data(view, "relatorios_chk_item_l-rec-vt")
    chk_vt.value = True
    chk_vt.on_change(SimpleNamespace(control=chk_vt))
    assert bulk_host.visible is True
    assert _encontrar_por_data(bulk_host, "relatorios_bulk_btn_pago") is not None
    assert _encontrar_por_data(bulk_host, "relatorios_bulk_btn_pote") is not None
    assert _encontrar_por_data(bulk_host, "relatorios_bulk_btn_excluir") is not None
    assert _encontrar_por_data(bulk_host, "relatorios_bulk_btn_fechar") is not None
    _auditar_anti_gray_box(bulk_host, "mobile_bulk_bar_ativa", em_stack_posicionado=True)

    # Clicar Excluir na barra de lote abre confirmação e executa _excluir_selecionados_lote_async
    exclusoes.clear()
    invalidacoes["db"].clear()
    _encontrar_por_data(bulk_host, "relatorios_bulk_btn_excluir").on_click(None)
    dlg_bulk_del = page.dialogs_opened[-1]
    assert isinstance(dlg_bulk_del, ft.AlertDialog)
    asyncio.run(view._relatorios_debug["excluir_lote_async"]())
    assert exclusoes == ["l-rec-vt"]
    assert "lancamentos" in invalidacoes["db"]
    assert bulk_host.visible is False


# =============================================================================
# 5. PRIVACIDADE, DRILL-DOWN, BREAKPOINT, DESKTOP, SIDEBAR 7 ITENS & BOTTOM NAV
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_privacidade_mascara_todas_as_3_abas_e_barra_lote(monkeypatch, is_dark):
    _patch_shell_e_db(monkeypatch)
    contas, cartoes, faturas, cats, potes, lancs, rel_cta = _dataset_dez_2026()
    page = _FakePage(width=390.0, height=844.0, is_dark=is_dark)
    _configurar_periodo_dez_2026(page)

    view = hub_view.criar_view_hub_relatorios(page)
    _hidratar(
        view,
        contas=contas,
        cartoes=cartoes,
        faturas=faturas,
        categorias=cats,
        potes=potes,
        lancamentos=lancs,
        relatorio_conta=rel_cta,
    )

    # Seleciona 1 item para validar privacidade na barra de lote também
    chk = _encontrar_por_data(view, "relatorios_chk_item_l-seguro")
    chk.value = True
    chk.on_change(SimpleNamespace(control=chk))

    # Ativa Modo Privacidade
    view._relatorios_debug["ao_mudar_privacidade"](True)

    # Aba 1 + Resumo + Barra Lote
    txts_1 = " | ".join(_extrair_textos(view))
    assert "R$ ••••" in txts_1
    assert "484,00" not in txts_1
    assert "120,90" not in txts_1
    assert "4 lançamentos encontrados no período" in txts_1
    bulk_host = _encontrar_por_data(view, "relatorios_floating_bulk_host")
    assert "R$ ••••" in " ".join(_extrair_textos(bulk_host))

    # Aba 2 (Saldo por Banco)
    _encontrar_por_data(view, "relatorios_view_saldo_por_banco").on_click(None)
    txts_2 = " | ".join(_extrair_textos(view))
    assert "R$ ••••" in txts_2
    assert "1.982,40" not in txts_2
    assert "1.313,10" not in txts_2

    # Aba 3 (Cartões & Parcelas)
    _encontrar_por_data(view, "relatorios_view_cartoes_parcelas").on_click(None)
    txts_3 = " | ".join(_extrair_textos(view))
    assert "R$ ••••" in txts_3
    assert "301,00" not in txts_3
    assert "420,90" not in txts_3


def test_mobile_drill_down_filtro_inicial_e_report_context_preservados(monkeypatch):
    _patch_shell_e_db(monkeypatch)
    page = _FakePage(width=390.0, height=844.0, is_dark=True)

    # 1) relatorio_filtro_inicial na sessão
    rv.salvar_filtro_inicial_relatorio(
        page,
        tipo="despesa",
        categoria="Transporte",
        categoria_id="cat-transp",
        mes=12,
        ano=2026,
        label="Transporte · Dez/26",
    )
    view = rv.criar_view_relatorios(page)
    assert view.filtro_inicial_ativo is not None
    assert callable(view.limpar_filtro_inicial)
    assert "Filtro: Transporte · Dez/26" in " | ".join(_extrair_textos(view))
    view.limpar_filtro_inicial()
    assert view.filtro_inicial_ativo is None

    # 2) ReportContext via query string /relatorios?...
    cat_uuid = "11111111-1111-1111-1111-111111111111"
    pote_uuid = "22222222-2222-2222-2222-222222222222"
    defn, match = router.resolver_rota(
        f"/relatorios?tipo=Despesa&cat={cat_uuid}&pote={pote_uuid}&status=Pendente&q=seguro",
        logado=True,
    )
    assert defn is not None and defn.template == router.ROTA_RELATORIOS
    view_ctx = defn.builder(page, match)
    st = view_ctx._relatorios_debug["estado_ref"][0]
    assert st.tipo == "despesa"
    assert st.categoria_id == cat_uuid
    assert st.pote_id == pote_uuid
    assert st.status == "pendente"
    assert st.busca_texto == "seguro"
    _auditar_anti_gray_box(view_ctx, "mobile_drill_down_ctx")


@pytest.mark.parametrize("is_dark", [True, False])
def test_preservacao_desktop_sidebar_7_itens_bottom_nav_mais_e_resize(monkeypatch, is_dark):
    _patch_shell_e_db(monkeypatch)
    contas, cartoes, faturas, cats, potes, lancs, rel_cta = _dataset_dez_2026()

    # 1) Mobile (< 1024px): Bottom Nav intacta com Mais ativo em verde esmeralda
    page_m = _FakePage(width=390.0, height=844.0, is_dark=is_dark)
    _configurar_periodo_dez_2026(page_m)
    view_m = hub_view.criar_view_hub_relatorios(page_m)
    assert _extrair_slots_bottom_nav(view_m) == ["Início", "Cartões", "+", "Análises", "Mais"]
    tab_mais = _encontrar_por_data(view_m.bottom_appbar, "bottom_tab_mais")
    assert tab_mais is not None and _aba_bottom_nav_ativa(tab_mais, is_dark=is_dark) is True

    # Breakpoint tablet/mobile (< 1024px): width=900 ainda é Mobile e cruzar 1024px dispara rebuild
    page_tab = _FakePage(width=900.0, height=844.0, is_dark=is_dark)
    _configurar_periodo_dez_2026(page_tab)
    view_tab = hub_view.criar_view_hub_relatorios(page_tab)
    assert _encontrar_por_data(view_tab, "relatorios_card_resumo_mobile") is not None
    assert callable(page_tab.on_resize)
    page_tab.width = 1280.0
    page_tab.on_resize(None)
    assert page_tab.rebuild_calls == 1

    # 2) Desktop (>= 1024px): Relatórios Desktop 100% intacto + Sidebar com 7 itens oficiais
    page_d = _FakePage(width=1280.0, height=800.0, is_dark=is_dark)
    _configurar_periodo_dez_2026(page_d)
    view_d = hub_view.criar_view_hub_relatorios(page_d)
    _hidratar(
        view_d,
        contas=contas,
        cartoes=cartoes,
        faturas=faturas,
        categorias=cats,
        potes=potes,
        lancamentos=lancs,
        relatorio_conta=rel_cta,
    )
    assert view_d.bottom_appbar is None
    assert _encontrar_por_data(view_d, "desktop_seletor_mes") is None
    greeting = _encontrar_por_data(view_d, "desktop_topbar_greeting")
    assert greeting is not None and greeting.value == "Relatórios & Auditoria"
    txts_d = " | ".join(_extrair_textos(view_d))
    assert "Lançamentos Filtrados" in txts_d
    assert "Total Entradas" in txts_d
    assert "Total Saídas" in txts_d
    assert "Saldo do Recorte" in txts_d
    assert _encontrar_por_data(view_d, "relatorios_card_resumo_mobile") is None
    assert [item["label"] for item in shell_view._NAV_ITEMS] == [
        "Início",
        "Contas & Cartões",
        "DemBoxes",
        "Investimentos",
        "Plano de Ondas",
        "Análises",
        "Relatórios",
    ]
    _auditar_anti_gray_box(
        view_d,
        f"desktop_preservado_dark{is_dark}",
        verificar_alignment_sem_width=False,
    )
