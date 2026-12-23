"""
=============================================================================
DemBase v3 — tests/test_configuracoes_mobile.py  (Flet 1.0.1)
Suíte completa de QA & Verificação independente da tela `Configurações`
Mobile (`width < 1024px`, Dark & Light Mode):
  1. Top Bar Mobile limpa (logo oficial `icons/icon-192.png`, título,
     subtítulo, botões 32x32 Olhinho/Tema/Sininho, sem duplicação e sem
     hambúrguer) + 4 abas consolidadas (`Metas (6 Potes)`, `Categorias`,
     `Aparência`, `Conta`) sem `DemBoxes` e sem `Destinos`.
  2. Motor Dinâmico completo na aba `Metas (6 Potes)` em Dark & Light Mode:
     - Seletor de mês `< ... >` conectado ao serviço real
     - Switch `Simular receita` (revelando/ocultando input e recalculando)
     - Card Hero `Resumo · <Mês/Ano>` com `build_kpi_subtle_gradient` 100%
       opaco (sem canal alfa / `with_opacity` / hex 8 dígitos), 3 colunas
       e barra segmentada 6 cores com `expand` inteiro >= 1
     - Card único `Modos Inteligentes (4 Potes)` com divisores `1px`:
       `Contas Fixas` (Auto/Manual), `Dia a Dia` (badge `Colchão`, input `R$`,
       `Usar mês anterior`), `Metas` (Auto/Manual), `Evolução` (Auto/Manual)
     - Card `Divisão da Sobra`: slider degradê, 6 presets (`0%`..`100%`),
       badge `XX% Guardar / YY% Prazeres` e mini-cards `Liberdade`/`Prazeres`
     - Card `Distribuição Resultante`: Donut `cv.Canvas` + legenda 6 potes +
       abertura/fechamento do modal `Espelho do Dashboard`
     - Botões `Restaurar Auto` e `Salvar Metas` (persistência + invalidação
       de cache do Dashboard)
  3. Troca funcional entre as 4 abas (`Metas (6 Potes)` -> `Categorias` ->
     `Aparência` -> `Conta` -> `Metas (6 Potes)`) com verificação dos
     handlers reais de cada aba e zero dados hardcoded.
  4. Casos extremos em Dark & Light Mode: `Receita Base == 0` (sem
     `ZeroDivisionError`), `saldo < 0`, `saldo == 0` e `saldo > 0`.
  5. `ScrollMode.HIDDEN` no scroll principal e na faixa horizontal de abas +
     `padding.bottom >= 104` acima da Bottom Nav Mobile.
  6. Modo Privacidade (`R$ •••`) ocultando todos os valores sensíveis
     (Hero, 4 potes, Divisão da Sobra e modal Espelho do Dashboard).
  7. Preservação intacta da Bottom Nav Mobile (`Mais` ativo em `/configuracoes`,
     ordem exata `["Início", "Cartões", "+", "Análises", "Mais"]`) e de
     `Configurações` Desktop (`width >= 1024px`) + Sidebar Desktop (7 itens).
  8. Validador recursivo estrito Anti-Gray-Box (Flet 1.0.1 / Flutter) em
     Mobile Dark & Light Mode para todas as 4 abas, modal Espelho e estados
     extremos.
=============================================================================
"""
from __future__ import annotations

import asyncio
import math
import os
import re
import sys
from types import SimpleNamespace
from typing import Any

import flet as ft
import flet.canvas as cv
import pytest

DEMBASE_FLET_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if DEMBASE_FLET_DIR not in sys.path:
    sys.path.insert(0, DEMBASE_FLET_DIR)

from core import configuracoes_engine as E
from core import potes as P
from core import router
from core import storage
from core import theme as T
from services import demo_generator as demo_gen
from views import config_view
from views import shell_view
from views.widgets import configuracoes_mobile as cm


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
# INFRAESTRUTURA DE TESTE (FAKE SESSION/PAGE, TRAVESSIA & VALIDADOR ANTI-GRAY-BOX)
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

    def clear(self) -> None:
        self._data.clear()


class _FakePage:
    def __init__(
        self,
        *,
        width: float | None = 390.0,
        height: float = 844.0,
        is_dark: bool = True,
        route: str = "/configuracoes",
    ) -> None:
        self.web = True
        self.width = width
        self.height = height
        self.platform = (
            ft.PagePlatform.ANDROID
            if (width is not None and width < 768)
            else ft.PagePlatform.WINDOWS
        )
        self.platform_brightness = ft.Brightness.DARK if is_dark else ft.Brightness.LIGHT
        self.session = _FakeSession()
        self.session.set("preferencia_tema", "dark" if is_dark else "light")
        self.services: list[Any] = []
        self.overlay: list[Any] = []
        self.views: list[Any] = []
        self.route = route
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.bgcolor = T.PALETA_DARK["BG"] if is_dark else T.PALETA_LIGHT["BG"]
        self.theme = None
        self.dark_theme = None
        self.on_resize = None
        self.loop = None
        self.navigated: list[str] = []
        self._dialogs: list[Any] = []
        self.update_calls = 0

    def update(self) -> None:
        self.update_calls += 1

    def show_dialog(self, dlg: Any) -> None:
        dlg.open = True
        self._dialogs.append(dlg)
        if dlg not in self.overlay:
            self.overlay.append(dlg)

    def pop_dialog(self) -> None:
        if self._dialogs:
            dlg = self._dialogs.pop()
            dlg.open = False
            if dlg in self.overlay:
                self.overlay.remove(dlg)

    def run_task(self, fn, *args, **kwargs):
        res = fn(*args, **kwargs)
        if asyncio.iscoroutine(res):
            return asyncio.run(res)
        return res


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
    for attr_list in ("controls", "actions", "items"):
        lista = getattr(ctrl, attr_list, None)
        if isinstance(lista, (list, tuple)):
            for c in lista:
                if isinstance(c, ft.Control):
                    yield from _percorrer(c)


def _encontrar_por_data(raiz: Any, data_id: str) -> Any | None:
    for c in _percorrer(raiz):
        if getattr(c, "data", None) == data_id:
            return c
    return None


def _extrair_textos(ctrl: Any) -> list[str]:
    out: list[str] = []
    for c in _percorrer(ctrl):
        if isinstance(c, ft.Text) and c.value is not None:
            out.append(str(c.value))
        elif hasattr(c, "content") and isinstance(c.content, str):
            out.append(c.content)
    return out


def _disparar_click(ctrl: Any, evento: Any = None) -> Any:
    assert ctrl is not None, "Controle alvo é None!"
    handler = getattr(ctrl, "on_click", None)
    assert callable(handler), (
        f"Controle {type(ctrl).__name__}(data={getattr(ctrl, 'data', None)!r}) sem on_click!"
    )
    res = handler(evento)
    if asyncio.iscoroutine(res):
        return asyncio.run(res)
    return res


def _disparar_change(ctrl: Any, novo_valor: Any) -> Any:
    assert ctrl is not None, "Controle alvo é None!"
    ctrl.value = novo_valor
    handler = getattr(ctrl, "on_change", None)
    assert callable(handler), (
        f"Controle {type(ctrl).__name__}(data={getattr(ctrl, 'data', None)!r}) sem on_change!"
    )
    res = handler(SimpleNamespace(control=ctrl))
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
            txts = [c.value for c in _percorrer(ctrl) if isinstance(c, ft.Text) and c.value]
            slots.append(str(txts[0]) if txts else str(data))
    return slots


def _aba_bottom_nav_ativa(tab_ctrl: ft.Control, *, is_dark: bool) -> bool:
    tk = T.obter_tokens_tema("dark" if is_dark else "light")
    icones = [c for c in _percorrer(tab_ctrl) if isinstance(c, ft.Icon)]
    assert len(icones) == 1
    return str(icones[0].color).upper() == str(tk["PRIMARY"]).upper()


def _assert_opaque_hex6(color_str: Any, label: str = "") -> str:
    assert isinstance(color_str, str), f"[{label}] Cor deve ser str, obtido {type(color_str)}"
    s = color_str.strip().upper()
    assert "," not in s, f"[{label}] Proibido canal alfa ',opacidade' no degradê KPI: {color_str}"
    assert not _HEX8_RE.match(s), f"[{label}] Proibido hex de 8 dígitos: {color_str}"
    assert "TRANSPARENT" not in s, f"[{label}] Proibida transparência no degradê KPI: {color_str}"
    assert len(s) == 7 and _HEX6_RE.match(s), (
        f"[{label}] Cor deve ser hex sólido '#RRGGBB' (7 chars), obtido: {color_str!r}"
    )
    return s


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
            raise AssertionError(f"padding inválido ({pad_val!r}) em {caminho}")
        return
    for lado in ("left", "right", "top", "bottom"):
        v = getattr(pad_val, lado, None)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if not math.isfinite(v) or v < 0:
                raise AssertionError(f"padding.{lado} inválido ({v!r}) em {caminho}")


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
      1) ZERO `expand` em filho direto de `Row(wrap=True)` / `Column(wrap=True)`.
      2) ZERO `expand` em filhos diretos de `Row`/`Column` com `scroll` ativo e
         ZERO `expand` vertical em `Column` sob ancestral com scroll vertical.
      3) `height` finito e positivo em `Row` horizontal rolável e em `ListView`/
         `GridView` sob scroll vertical.
      4) `expand` numérico estritamente `int >= 1` (nunca `0`, negativo ou `float`).
      5) Dimensões (`width`, `height`, `spacing`, `run_spacing`, `border_radius`,
         `padding`) sempre finitas e não-negativas (`>= 0`).
      6) `ProgressBar.value` estritamente clampado em `[0.0, 1.0]` (ou `None`).
      7) ZERO `None` dentro de `.controls`, `.actions`, `.items`.
      8) ZERO `Container(alignment=...)` sem `width` explícito (nem `expand`)
         em chips/badges ou dentro de `Row(wrap=True)`/`Row(scroll=...)`.
      9) ZERO literais hex de 8 dígitos (`#RRGGBBAA`) e ZERO `on_vertical_drag_update`.
    """
    if root is None:
        raise AssertionError(f"Controle None encontrado em {caminho}")

    nome_cls = type(root).__name__
    caminho_atual = f"{caminho}/{nome_cls}"

    if getattr(root, "on_vertical_drag_update", None) is not None:
        raise AssertionError(f"on_vertical_drag_update proibido em {caminho_atual}")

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

    _validar_padding(getattr(root, "padding", None), caminho_atual)

    br = getattr(root, "border_radius", None)
    if isinstance(br, (int, float)) and not isinstance(br, bool):
        if not math.isfinite(br) or br < 0:
            raise AssertionError(f"border_radius inválido ({br!r}) em {caminho_atual}")

    for attr_cor in ("bgcolor", "color"):
        c_val = getattr(root, attr_cor, None)
        if isinstance(c_val, str) and _HEX8_RE.match(c_val.strip()):
            raise AssertionError(f"Hex de 8 dígitos proibido em {caminho_atual}.{attr_cor}: {c_val}")

    grad = getattr(root, "gradient", None)
    if isinstance(grad, ft.LinearGradient):
        for g_cor in (grad.colors or []):
            if isinstance(g_cor, str) and _HEX8_RE.match(g_cor.strip()):
                raise AssertionError(f"Hex de 8 dígitos proibido em gradiente de {caminho_atual}: {g_cor}")

    # Regra crítica Flet 1.0.1: Container(alignment=...) sem width explícito em chips/badges
    if verificar_alignment_sem_width and isinstance(root, ft.Container) and not em_stack_posicionado:
        al = getattr(root, "alignment", None)
        w = getattr(root, "width", None)
        if al is not None and w is None:
            if ancestral_wrap_ou_scroll_h or not _expand_esta_ativo(root):
                raise AssertionError(
                    f"Container(alignment={al!r}) sem width explícito (risco de esticamento/unbounded em chips/badges) "
                    f"em {caminho_atual} (data={getattr(root, 'data', None)!r})"
                )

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
                    f"Unbounded {nome_cls} sem height finito/positivo ({dim_h!r}) em {caminho_atual}"
                )

    scroll_mode = getattr(root, "scroll", None)
    eh_scroll_ativo = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_row_scroll = isinstance(root, ft.Row) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_col_scroll = isinstance(root, ft.Column) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
    proximo_scroll_vertical = ancestral_scroll_vertical or eh_col_scroll
    proximo_wrap_ou_scroll_h = ancestral_wrap_ou_scroll_h or eh_wrap or eh_row_scroll

    if eh_row_scroll:
        dim_h = getattr(root, "height", None)
        if not isinstance(dim_h, (int, float)) or isinstance(dim_h, bool) or not math.isfinite(dim_h) or dim_h <= 0:
            raise AssertionError(
                f"Row horizontal rolável sem height finito/positivo ({dim_h!r}) em {caminho_atual}"
            )

    filhos = getattr(root, "controls", None)
    if filhos is not None:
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
                    raise AssertionError(f"None encontrado em .{attr_list}[{idx}] de {caminho_atual}")
                if isinstance(item, ft.Control):
                    _auditar_anti_gray_box(
                        item,
                        f"{caminho_atual}.{attr_list}[{idx}]",
                        ancestral_scroll_vertical=proximo_scroll_vertical,
                        ancestral_wrap_ou_scroll_h=proximo_wrap_ou_scroll_h,
                        verificar_alignment_sem_width=verificar_alignment_sem_width,
                    )


# =============================================================================
# FIXTURES DE BACKEND MOCKADO (ZERO REDE, DADOS DINÂMICOS CONFIGURÁVEIS)
# =============================================================================
def _make_potes_padrao() -> list[P.Pote]:
    return P.potes_de_registros([
        {"id": "p1", "posicao": 1, "nome": "Contas Fixas", "percentual": 35, "cor": "#3B82F6"},
        {"id": "p2", "posicao": 2, "nome": "Dia a Dia",    "percentual": 15, "cor": "#EC4899"},
        {"id": "p3", "posicao": 3, "nome": "Metas",        "percentual": 10, "cor": "#A855F7"},
        {"id": "p4", "posicao": 4, "nome": "Prazeres",     "percentual": 20, "cor": "#F97316"},
        {"id": "p5", "posicao": 5, "nome": "Evolução",     "percentual": 5,  "cor": "#FACC15"},
        {"id": "p6", "posicao": 6, "nome": "Liberdade",    "percentual": 15, "cor": "#10B981"},
    ])


def _make_contexto_padrao(
    *,
    renda: float = 4057.08,
    gastos: dict[int, float] | None = None,
    gastos_mes_anterior: dict[int, float] | None = None,
    media_3m: float = 1100.0,
    pct_investimento: float = 25.0,
    eh_mes_fechado: bool = False,
) -> dict[str, Any]:
    return {
        "renda": renda,
        "gastos": gastos if gastos is not None else {
            1: 1150.0,
            2: 940.59,
            3: 350.0,
            4: 97.91,
            5: 256.31,
            6: 0.0,
        },
        "gastos_mes_anterior": gastos_mes_anterior if gastos_mes_anterior is not None else {2: 1339.12},
        "media_3m_dia_a_dia": media_3m,
        "qtd": {1: 4, 2: 12, 3: 1, 4: 2, 5: 1, 6: 0},
        "config_dinamica": {"pct_investimento": pct_investimento, "personalizado_no_mes": True},
        "eh_mes_fechado": eh_mes_fechado,
    }


@pytest.fixture
def mock_backend(monkeypatch):
    monkeypatch.setattr(storage, "_ler_local_json", lambda page=None: {})
    monkeypatch.setattr(storage, "_salvar_local_json", lambda dados, page=None: None)

    potes_fake = _make_potes_padrao()
    ctx_ref = [_make_contexto_padrao()]
    user_ref = [SimpleNamespace(id=demo_gen.REAL_USER_DENILSON_UID, email="usuario@exemplo.com")]
    chamadas: dict[str, Any] = {
        "carregar_potes": [],
        "carregar_ctx": [],
        "salvar_dinamica": [],
        "salvar_metas": [],
        "invalidate": 0,
        "perfil": [],
        "criar_cat": [],
        "ctx_ref": ctx_ref,
        "user_ref": user_ref,
    }

    def _carregar_potes(mes=None, ano=None):
        chamadas["carregar_potes"].append((mes, ano))
        return potes_fake, False

    def _carregar_ctx(di, df, piso=1150.0):
        chamadas["carregar_ctx"].append((di, df, piso))
        return dict(ctx_ref[0])

    def _salvar_dinamica(mes, ano, **kw):
        chamadas["salvar_dinamica"].append((mes, ano, kw))
        return {}

    def _salvar_config(itens, mes=None, ano=None):
        chamadas["salvar_metas"].append((itens, mes, ano))
        return potes_fake

    monkeypatch.setattr(config_view.svc, "carregar_potes_com_meta_mes", _carregar_potes)
    monkeypatch.setattr(config_view.svc, "carregar_contexto_mes", _carregar_ctx)
    monkeypatch.setattr(config_view.svc, "ler_renda_referencia", lambda: 0)
    monkeypatch.setattr(config_view.svc, "obter_pct_investimento_db", lambda m, a: (25.0, True))
    monkeypatch.setattr(config_view.svc, "salvar_config_dinamica_db", _salvar_dinamica)
    monkeypatch.setattr(config_view.svc, "salvar_configuracao", _salvar_config)

    monkeypatch.setattr(cm.svc, "carregar_potes_com_meta_mes", _carregar_potes)
    monkeypatch.setattr(cm.svc, "carregar_contexto_mes", _carregar_ctx)
    monkeypatch.setattr(cm.svc, "ler_renda_referencia", lambda: 0)
    monkeypatch.setattr(cm.svc, "obter_pct_investimento_db", lambda m, a: (25.0, True))
    monkeypatch.setattr(cm.svc, "salvar_config_dinamica_db", _salvar_dinamica)
    monkeypatch.setattr(cm.svc, "salvar_configuracao", _salvar_config)

    import services.dashboard_service as dash_svc
    monkeypatch.setattr(
        dash_svc,
        "invalidate_dashboard_cache",
        lambda page=None: chamadas.__setitem__("invalidate", chamadas["invalidate"] + 1),
    )

    import services.supabase_client as db
    monkeypatch.setattr(db, "usuario_atual", lambda: user_ref[0])
    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson Alves de Assis"})
    monkeypatch.setattr(db, "atualizar_perfil", lambda d: chamadas["perfil"].append(d))
    monkeypatch.setattr(
        db,
        "listar_categorias",
        lambda: [
            {"id": "c1", "nome": "Alimentação", "cor": "#FB923C", "tipo": "ambos"},
            {"id": "c2", "nome": "Transporte",  "cor": "#F472B6", "tipo": "ambos"},
        ],
    )
    monkeypatch.setattr(
        db,
        "listar_subcategorias",
        lambda: [
            {"id": "s1", "categoria_id": "c1", "nome": "Supermercado"},
            {"id": "s2", "categoria_id": "c2", "nome": "Combustível"},
        ],
    )
    monkeypatch.setattr(db, "criar_categoria", lambda d: chamadas["criar_cat"].append(d))
    monkeypatch.setattr(db, "listar_membros", lambda *_a, **_kw: [])
    if hasattr(db, "contar_notificacoes_nao_lidas"):
        monkeypatch.setattr(db, "contar_notificacoes_nao_lidas", lambda *_a, **_kw: 2)
    if hasattr(db, "contar_inbox_pendentes"):
        monkeypatch.setattr(db, "contar_inbox_pendentes", lambda *_a, **_kw: 0)

    import services.trabalho_service as trab_svc
    monkeypatch.setattr(trab_svc, "listar_perfis_trabalho", lambda apenas_ativos=True: [])
    return chamadas


# =============================================================================
# 1. TOP BAR MOBILE LIMPA, 4 ABAS CONSOLIDADAS (SEM DEMBOXES/DESTINOS) & ZERO HARDCODE
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_topbar_oficial_e_4_abas_consolidadas_sem_demboxes_nem_destinos(mock_backend, is_dark):
    T.aplicar_paleta(is_dark)
    page = _FakePage(width=390.0, is_dark=is_dark, route="/configuracoes")
    view = config_view.criar_view_config(page)

    assert isinstance(view, ft.View)
    assert _encontrar_por_data(view, "config_mobile_root") is not None

    # Top Bar limpa: sem hambúrguer, sem duplicação, logo oficial DemBase (icon-192.png)
    assert _encontrar_por_data(view, "topbar_btn_menu") is None
    topbars = [c for c in _percorrer(view) if getattr(c, "data", None) == "topbar_mobile"]
    assert len(topbars) == 1, "Top Bar Mobile não pode estar duplicada"

    logo = _encontrar_por_data(view, "mobile_topbar_logo")
    assert logo is not None
    logo_img = logo if isinstance(logo, ft.Image) else getattr(logo, "content", None)
    assert isinstance(logo_img, ft.Image)
    assert "icon-192.png" in str(logo_img.src)

    titulo = _encontrar_por_data(view, "mobile_topbar_title")
    assert titulo is not None and titulo.value == "Configurações"
    subtitulo = _encontrar_por_data(view, "mobile_topbar_subtitle")
    assert subtitulo is not None and "6 potes" in subtitulo.value

    for btn_id in ("mobile_btn_privacidade", "mobile_btn_tema", "topbar_btn_sininho"):
        b = _encontrar_por_data(view, btn_id)
        assert b is not None, f"Botão {btn_id} ausente na Top Bar Mobile"
        assert b.width == 32 and b.height == 32

    # Exatamente 4 abas consolidadas na faixa horizontal
    tabs_row = _encontrar_por_data(view, "config_mobile_tabs_row")
    assert isinstance(tabs_row, ft.Row)
    assert len(tabs_row.controls) == 4
    labels_abas = [" ".join(_extrair_textos(c)) for c in tabs_row.controls]
    assert labels_abas == ["Metas (6 Potes)", "Categorias", "Aparência", "Conta"]

    # ZERO abas de DemBoxes ou Destinos
    joined_tabs = " | ".join(labels_abas)
    assert "DemBoxes" not in joined_tabs
    assert "Destinos" not in joined_tabs

    # Cores da aba ativa Dark vs Light
    tab_metas = _encontrar_por_data(tabs_row, "config_nav_metas")
    lbl_metas = next(c for c in _percorrer(tab_metas) if isinstance(c, ft.Text))
    if is_dark:
        assert str(tab_metas.bgcolor).upper() == "#10B981"
        assert str(lbl_metas.color).upper() == "#052E1E"
    else:
        assert str(tab_metas.bgcolor).upper() in ("#047857", "#059669")
        assert str(lbl_metas.color).upper() == "#FFFFFF"


def test_zero_dados_hardcoded_reflete_receita_dinamica_da_sessao(mock_backend):
    # Muda o retorno dinâmico do service para um valor totalmente diferente (R$ 7.891,23)
    mock_backend["ctx_ref"][0] = _make_contexto_padrao(
        renda=7891.23,
        gastos={1: 1400.0, 2: 850.0, 3: 400.0, 4: 120.0, 5: 300.0, 6: 500.0},
        gastos_mes_anterior={2: 990.50},
        pct_investimento=40.0,
    )
    page = _FakePage(width=390.0, is_dark=True, route="/configuracoes")
    view = config_view.criar_view_config(page)

    hero_receita = _encontrar_por_data(view, "config_mobile_hero_receita")
    assert hero_receita is not None
    assert "7.891,23" in hero_receita.value
    assert "4.057,08" not in " | ".join(_extrair_textos(view))


# =============================================================================
# 2. MOTOR DINÂMICO COMPLETO NA ABA `METAS (6 POTES)` (DARK & LIGHT MODE)
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_motor_dinamico_completo_metas_dark_e_light(mock_backend, is_dark):
    T.aplicar_paleta(is_dark)
    page = _FakePage(width=390.0, is_dark=is_dark, route="/configuracoes?aba=metas")
    view = config_view.criar_view_config(page)

    # 2A. Card Hero `Resumo · <Mês/Ano>` com `build_kpi_subtle_gradient` 100% opaco
    hero = _encontrar_por_data(view, "config_mobile_hero_resumo")
    assert isinstance(hero, ft.Container)
    grad = hero.gradient
    assert isinstance(grad, ft.LinearGradient)
    assert grad.begin == ft.Alignment.TOP_CENTER
    assert grad.end == ft.Alignment.BOTTOM_CENTER
    assert grad.stops == [0.0, 0.36, 1.0]
    assert len(grad.colors) == 3
    for idx, c in enumerate(grad.colors):
        _assert_opaque_hex6(c, f"hero_grad[{idx}]")
    accent_esp = "#10B981" if is_dark else "#059669"
    surface_esp = "#141B26" if is_dark else "#FFFFFF"
    ratio_esp = T.KPI_GRADIENT_RATIO_DARK if is_dark else T.KPI_GRADIENT_RATIO_LIGHT
    assert grad.colors[0].upper() == T.blend_hex(surface_esp, accent_esp, ratio_esp).upper()
    assert grad.colors[1].upper() == surface_esp
    assert grad.colors[2].upper() == surface_esp

    hero_txts = " | ".join(_extrair_textos(hero))
    assert "Resumo ·" in hero_txts
    assert "Motor Ativo" in hero_txts
    assert "Receita Base" in hero_txts
    assert "Compromissos" in hero_txts
    assert "Caixa Livre" in hero_txts
    assert "4.057,08" in _encontrar_por_data(view, "config_mobile_hero_receita").value

    # Barra segmentada horizontal (6 potes proporcionais, expand int >= 1)
    barra = _encontrar_por_data(view, "config_mobile_hero_bar")
    assert barra is not None and isinstance(barra.content, ft.Row)
    assert len(barra.content.controls) == 6
    for seg in barra.content.controls:
        assert isinstance(seg.expand, int) and seg.expand >= 1

    # 2B. Seletor de mês `< ... >`
    lbl_mes = _encontrar_por_data(view, "config_metas_mes_label")
    mes_inicial = lbl_mes.value
    calls_antes = len(mock_backend["carregar_ctx"])
    _disparar_click(_encontrar_por_data(view, "config_metas_mes_ant"))
    assert lbl_mes.value != mes_inicial
    assert len(mock_backend["carregar_ctx"]) == calls_antes + 1
    _disparar_click(_encontrar_por_data(view, "config_metas_mes_prox"))
    assert lbl_mes.value == mes_inicial

    # 2C. Switch `Simular receita` revela input e recalcula em tempo real
    sw_sim = _encontrar_por_data(view, "config_sw_simular_receita")
    box_sim = _encontrar_por_data(view, "config_mobile_simular_box")
    tf_sim = _encontrar_por_data(view, "config_input_receita_simulada")
    assert sw_sim.value is False
    assert box_sim.visible is False

    _disparar_change(sw_sim, True)
    assert box_sim.visible is True
    assert "Simulação" in " | ".join(_extrair_textos(_encontrar_por_data(view, "config_mobile_hero_badge")))

    _disparar_change(tf_sim, "6000,00")
    assert "6.000,00" in _encontrar_por_data(view, "config_mobile_hero_receita").value

    _disparar_change(sw_sim, False)
    assert box_sim.visible is False
    assert "4.057,08" in _encontrar_por_data(view, "config_mobile_hero_receita").value

    # 2D. 4 Potes de Compromissos (`Contas Fixas`, `Dia a Dia`, `Metas`, `Evolução`)
    card_4p = _encontrar_por_data(view, "config_mobile_card_4_potes")
    assert card_4p is not None
    txt_4p = " | ".join(_extrair_textos(card_4p))
    for nome_pote in ("Contas Fixas", "Dia a Dia", "Metas", "Evolução"):
        assert nome_pote in txt_4p
    assert "Colchão" in txt_4p
    assert "Vinculado aos DemBoxes ativos" in txt_4p
    assert "Educação, livros e carreira" in txt_4p

    # Desligar Auto em Contas Fixas revela input manual e recalcula
    sw_fix = _encontrar_por_data(view, "config_sw_auto_1")
    tf_fix = _encontrar_por_data(view, "config_input_pote_1")
    assert sw_fix.value is True and tf_fix.visible is False
    _disparar_change(sw_fix, False)
    assert tf_fix.visible is True
    _disparar_change(tf_fix, "1500,00")
    assert "1.500,00" in _encontrar_por_data(view, "config_mobile_pote_val_1").value

    # Dia a Dia: edição manual + botão `Usar mês anterior`
    tf_dia = _encontrar_por_data(view, "config_input_dia_a_dia")
    pct_dia = _encontrar_por_data(view, "config_mobile_pote_pct_2")
    sub_dia = _encontrar_por_data(view, "config_mobile_pote_sub_2")
    pct_antes_dia = pct_dia.value
    sub_antes_dia = sub_dia.value
    _disparar_change(tf_dia, "800,00")
    assert pct_dia.value != pct_antes_dia
    assert "+R$ 0,00 retido" in sub_dia.value  # teto (800,00) <= gasto real (940,59) -> colchão zerado

    btn_mes_ant = _encontrar_por_data(view, "config_btn_usar_mes_anterior")
    assert btn_mes_ant is not None and btn_mes_ant.visible is True
    _disparar_click(btn_mes_ant)
    assert "1.339,12" in tf_dia.value
    assert sub_dia.value == sub_antes_dia
    assert "398,53" in sub_dia.value  # 1339,12 - 940,59 retido em colchão

    # 2E. Divisão da Sobra: 6 presets + mini-cards Liberdade & Prazeres
    txt_sobra_sub = _encontrar_por_data(view, "config_mobile_sobra_caixa_sub")
    assert txt_sobra_sub.no_wrap is True
    assert "Caixa Livre:" in txt_sobra_sub.value

    for pct_int in (0, 20, 30, 50, 70, 100):
        btn_p = _encontrar_por_data(view, f"config_preset_{pct_int}")
        assert btn_p is not None, f"Preset {pct_int}% ausente!"
        _disparar_click(btn_p)
        badge_div = _encontrar_por_data(view, "config_badge_divisao_sobra")
        assert f"{pct_int}% Guardar / {100 - pct_int}% Prazeres" in " | ".join(_extrair_textos(badge_div))

    # Presets em 70% atualizam mini-cards Liberdade e Prazeres
    _disparar_click(_encontrar_por_data(view, "config_preset_70"))
    card_lib = _encontrar_por_data(view, "config_mobile_card_liberdade")
    card_praz = _encontrar_por_data(view, "config_mobile_card_prazeres")
    assert "Liberdade" in " | ".join(_extrair_textos(card_lib))
    assert "Guardado" in " | ".join(_extrair_textos(card_lib))
    assert "Prazeres" in " | ".join(_extrair_textos(card_praz))
    assert "Gasto" in " | ".join(_extrair_textos(card_praz))

    # 2F. Distribuição Resultante + Donut + Modal `Espelho do Dashboard`
    card_dist = _encontrar_por_data(view, "config_mobile_card_distribuicao")
    assert card_dist is not None
    canvases = [c for c in _percorrer(card_dist) if isinstance(c, cv.Canvas)]
    assert len(canvases) == 1
    assert canvases[0].width == 104 and canvases[0].height == 104
    assert len(canvases[0].shapes) >= 2
    assert _encontrar_por_data(view, "config_mobile_donut_pct").value == "100%"

    btn_espelho = _encontrar_por_data(view, "config_mobile_btn_espelho")
    assert btn_espelho is not None
    _disparar_click(btn_espelho)
    assert len(page._dialogs) == 1
    dlg_espelho = page._dialogs[-1]
    assert dlg_espelho.data == "config_mobile_modal_espelho"
    txts_espelho = " | ".join(_extrair_textos(dlg_espelho))
    for esperado in ("Espelho do Dashboard", "Receita do mês", "Compromissos (4 potes)", "Sobra do mês", "Liberdade", "Prazeres"):
        assert esperado in txts_espelho
    _auditar_anti_gray_box(dlg_espelho, f"modal_espelho[dark={is_dark}]")

    btn_fechar_esp = _encontrar_por_data(dlg_espelho, "config_mobile_modal_espelho_fechar")
    _disparar_click(btn_fechar_esp)
    assert len(page._dialogs) == 0

    # 2G. Botões `Restaurar Auto` e `Salvar Metas`
    btn_restaurar = _encontrar_por_data(view, "config_btn_restaurar_auto")
    _disparar_click(btn_restaurar)
    assert sw_fix.value is True and tf_fix.visible is False

    btn_salvar = _encontrar_por_data(view, "config_btn_salvar_metas")
    _disparar_click(btn_salvar)
    assert len(mock_backend["salvar_dinamica"]) == 1
    assert len(mock_backend["salvar_metas"]) == 1
    assert mock_backend["invalidate"] >= 1


# =============================================================================
# 3. TROCA FUNCIONAL ENTRE AS 4 ABAS (`Metas` -> `Categorias` -> `Aparência` -> `Conta`)
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_troca_funcional_entre_4_abas_e_handlers_reais(mock_backend, is_dark):
    T.aplicar_paleta(is_dark)
    page = _FakePage(width=390.0, is_dark=is_dark, route="/configuracoes")
    view = config_view.criar_view_config(page)

    # 1) Começa em Metas (6 Potes)
    assert _encontrar_por_data(view, "config_mobile_hero_resumo") is not None

    # 2) Troca para Categorias
    _disparar_click(_encontrar_por_data(view, "config_nav_categorias"))
    assert _encontrar_por_data(view, "config_mobile_aba_categorias") is not None
    assert _encontrar_por_data(view, "config_mobile_hero_resumo") is None
    badge_cat = _encontrar_por_data(view, "config_badge_contador_categorias")
    assert "2 categorias · 2 subcategorias" in " | ".join(_extrair_textos(badge_cat))

    busca = _encontrar_por_data(view, "config_input_busca_categoria")
    _disparar_change(busca, "Supermercado")
    assert "1 categoria · 1 subcategoria" in " | ".join(_extrair_textos(badge_cat))

    # 3) Troca para Aparência
    _disparar_click(_encontrar_por_data(view, "config_nav_aparencia"))
    assert _encontrar_por_data(view, "config_mobile_aba_aparencia") is not None
    txts_ap = " | ".join(_extrair_textos(view))
    assert "(ThemeMode.system)" not in txts_ap
    assert "Acompanhar Sistema" in txts_ap
    assert "Modo Essencial" in txts_ap
    assert "Perfil Trabalho / Entregas" in txts_ap

    badge_w = _encontrar_por_data(view, "config_badge_widgets_ativos")
    assert "6 de 6 ativos" in " | ".join(_extrair_textos(badge_w))
    sw_w = _encontrar_por_data(view, "config_sw_widget_minhas_caixinhas")
    _disparar_change(sw_w, False)
    assert "5 de 6 ativos" in " | ".join(_extrair_textos(badge_w))

    # 4) Troca para Conta
    _disparar_click(_encontrar_por_data(view, "config_nav_conta"))
    assert _encontrar_por_data(view, "config_mobile_aba_conta") is not None
    tf_email = _encontrar_por_data(view, "config_input_email")
    assert tf_email is not None and tf_email.read_only is True

    _disparar_click(_encontrar_por_data(view, "config_btn_salvar_perfil"))
    assert len(mock_backend["perfil"]) == 1

    # Usuário real bloqueado no Modo Demo
    _disparar_click(_encontrar_por_data(view, "config_btn_demo_gerar"))
    assert len(page._dialogs) == 0

    # Conta oficial de demonstração (allowlist estrita) pode abrir confirmação do Modo Demo
    mock_backend["user_ref"][0] = SimpleNamespace(id="demo-uid-1", email=demo_gen.DEMO_USER_EMAIL)
    _disparar_click(_encontrar_por_data(view, "config_nav_metas"))
    _disparar_click(_encontrar_por_data(view, "config_nav_conta"))
    _disparar_click(_encontrar_por_data(view, "config_btn_demo_gerar"))
    assert len(page._dialogs) == 1
    page.pop_dialog()

    # 5) Volta para Metas (6 Potes) sem erro
    _disparar_click(_encontrar_por_data(view, "config_nav_metas"))
    assert _encontrar_por_data(view, "config_mobile_hero_resumo") is not None


# =============================================================================
# 4. CASOS EXTREMOS: RECEITA == 0, SALDO < 0, SALDO == 0, SALDO > 0 (DARK & LIGHT)
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
@pytest.mark.parametrize(
    "caso,renda,gastos,g_ant,simular_zero",
    [
        ("receita_zero_simulada", 0.0, {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.0}, {2: 0.0}, True),
        ("receita_zero_fallback", 0.0, {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.0}, {2: 0.0}, False),
        ("saldo_negativo", 1000.0, {1: 1150.0, 2: 950.0, 3: 300.0, 4: 250.0, 5: 150.0, 6: 0.0}, {2: 800.0}, False),
        ("saldo_zero", 2000.0, {1: 1150.0, 2: 500.0, 3: 250.0, 4: 0.0, 5: 100.0, 6: 0.0}, {2: 500.0}, False),
        ("saldo_positivo", 5000.0, {1: 1150.0, 2: 900.0, 3: 300.0, 4: 150.0, 5: 200.0, 6: 400.0}, {2: 900.0}, False),
    ],
)
def test_casos_extremos_receita_zero_e_saldos_dark_e_light(
    mock_backend, is_dark, caso, renda, gastos, g_ant, simular_zero
):
    T.aplicar_paleta(is_dark)
    mock_backend["ctx_ref"][0] = _make_contexto_padrao(
        renda=renda,
        gastos=gastos,
        gastos_mes_anterior=g_ant,
        media_3m=g_ant.get(2, 0.0),
    )
    page = _FakePage(width=390.0, is_dark=is_dark, route="/configuracoes?aba=metas")
    view = config_view.criar_view_config(page)

    if simular_zero:
        _disparar_change(_encontrar_por_data(view, "config_sw_simular_receita"), True)
        _disparar_change(_encontrar_por_data(view, "config_input_receita_simulada"), "0,00")

    hero_receita = _encontrar_por_data(view, "config_mobile_hero_receita")
    hero_comp_pct = _encontrar_por_data(view, "config_mobile_hero_comp_pct")
    hero_caixa = _encontrar_por_data(view, "config_mobile_hero_caixa")
    barra = _encontrar_por_data(view, "config_mobile_hero_bar")
    donut_pct = _encontrar_por_data(view, "config_mobile_donut_pct")

    if caso == "receita_zero_simulada":
        assert hero_receita.value == "R$ 0,00"
        assert donut_pct.value == "0%"
        assert barra.content.controls == []
    elif caso == "receita_zero_fallback":
        assert hero_receita.value != ""
        assert donut_pct.value == "100%"
    elif caso == "saldo_negativo":
        # Compromissos superam receita -> caixa livre zerado no motor e compromissos > 100%
        assert hero_caixa.value == "R$ 0,00"
        assert "Gasto R$ 250,00" in _encontrar_por_data(view, "config_mobile_prazeres_sub").value
        assert float(hero_comp_pct.value.replace("%", "").replace(",", ".")) > 100.0
    elif caso == "saldo_zero":
        assert hero_caixa.value == "R$ 0,00"
    elif caso == "saldo_positivo":
        assert not hero_caixa.value.startswith("-")
        assert hero_caixa.value != "R$ 0,00"

    # Espelho do Dashboard também abre com segurança em todos os casos extremos
    _disparar_click(_encontrar_por_data(view, "config_mobile_btn_espelho"))
    assert len(page._dialogs) == 1
    _auditar_anti_gray_box(page._dialogs[-1], f"espelho_{caso}[dark={is_dark}]")
    page.pop_dialog()

    # Auditoria recursiva Anti-Gray-Box na árvore mobile
    mobile_root = _encontrar_por_data(view, "config_mobile_root")
    _auditar_anti_gray_box(mobile_root, f"metas_{caso}[dark={is_dark}]", ancestral_scroll_vertical=True)


@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_caixa_livre_negativo_explicitamente_usa_cor_erro_e_anti_gray_box(monkeypatch, mock_backend, is_dark):
    """Garante renderização segura e cor de erro quando `caixa_livre < 0` em Dark e Light Mode."""
    T.aplicar_paleta(is_dark)
    orig_recalc = E.recalcular_metas_snapshot

    def _recalc_negativo(*args, **kwargs):
        snap = orig_recalc(*args, **kwargs)
        snap["caixa_livre"] = -350.25
        return snap

    monkeypatch.setattr(E, "recalcular_metas_snapshot", _recalc_negativo)
    page = _FakePage(width=390.0, is_dark=is_dark, route="/configuracoes?aba=metas")
    view = config_view.criar_view_config(page)

    pal = cm.obter_paleta_config_mobile(page)
    hero_caixa = _encontrar_por_data(view, "config_mobile_hero_caixa")
    assert "350,25" in hero_caixa.value and "-" in hero_caixa.value
    assert hero_caixa.color == pal["error_fg"]

    _disparar_click(_encontrar_por_data(view, "config_mobile_btn_espelho"))
    assert len(page._dialogs) == 1
    _auditar_anti_gray_box(page._dialogs[-1], f"espelho_neg[dark={is_dark}]")
    page.pop_dialog()

    mobile_root = _encontrar_por_data(view, "config_mobile_root")
    _auditar_anti_gray_box(mobile_root, f"metas_neg[dark={is_dark}]", ancestral_scroll_vertical=True)


# =============================================================================
# 5. SCROLLMODE.HIDDEN (PRINCIPAL + ABAS) E PADDING.BOTTOM >= 104
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_scroll_mode_hidden_e_padding_bottom_acima_bottom_nav(mock_backend, is_dark):
    T.aplicar_paleta(is_dark)
    page = _FakePage(width=390.0, is_dark=is_dark, route="/configuracoes")
    view = config_view.criar_view_config(page)

    # Scroll horizontal da faixa de abas
    tabs_row = _encontrar_por_data(view, "config_mobile_tabs_row")
    assert tabs_row is not None
    assert tabs_row.scroll == ft.ScrollMode.HIDDEN
    assert isinstance(tabs_row.height, (int, float)) and tabs_row.height > 0

    # Scroll vertical principal
    cols_scroll = [
        c for c in _percorrer(view)
        if isinstance(c, ft.Column) and getattr(c, "scroll", None) is not None
    ]
    assert len(cols_scroll) >= 1
    assert any(c.scroll == ft.ScrollMode.HIDDEN for c in cols_scroll)

    # Padding inferior >= 104px acima da Bottom Nav Mobile
    scroll_body = _encontrar_por_data(view, "config_mobile_scroll_body")
    assert scroll_body is not None
    assert scroll_body.padding is not None
    assert float(scroll_body.padding.bottom) >= 104.0


# =============================================================================
# 6. MODO PRIVACIDADE (`R$ •••`) OCULTANDO VALORES SENSÍVEIS
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_modo_privacidade_oculta_valores_sensiveis_e_espelho(mock_backend, is_dark):
    T.aplicar_paleta(is_dark)
    page = _FakePage(width=390.0, is_dark=is_dark, route="/configuracoes")
    view = config_view.criar_view_config(page)

    # Inicialmente visível
    assert "4.057,08" in _encontrar_por_data(view, "config_mobile_hero_receita").value

    # Toggle pelo botão Olhinho na Top Bar Mobile
    btn_priv = _encontrar_por_data(view, "mobile_btn_privacidade")
    _disparar_click(btn_priv)

    assert _encontrar_por_data(view, "config_mobile_hero_receita").value == "R$ •••"
    assert _encontrar_por_data(view, "config_mobile_hero_comp_brl").value == "R$ •••"
    assert _encontrar_por_data(view, "config_mobile_hero_caixa").value == "R$ •••"
    assert _encontrar_por_data(view, "config_mobile_pote_val_1").value == "R$ •••"
    assert _encontrar_por_data(view, "config_mobile_liberdade_val").value == "R$ •••"
    assert _encontrar_por_data(view, "config_mobile_prazeres_val").value == "R$ •••"
    assert "R$ •••" in _encontrar_por_data(view, "config_mobile_sobra_caixa_sub").value

    # Não vaza o valor numérico da receita base nos textos da tela
    txts_priv = " | ".join(_extrair_textos(_encontrar_por_data(view, "config_mobile_root")))
    assert "4.057,08" not in txts_priv
    assert "1.150,00" not in txts_priv

    # Modal Espelho do Dashboard também respeita privacidade
    _disparar_click(_encontrar_por_data(view, "config_mobile_btn_espelho"))
    dlg = page._dialogs[-1]
    txts_dlg = " | ".join(_extrair_textos(dlg))
    assert "R$ •••" in txts_dlg
    assert "4.057,08" not in txts_dlg
    page.pop_dialog()

    # Toggle novamente restaura valores
    _disparar_click(btn_priv)
    assert "4.057,08" in _encontrar_por_data(view, "config_mobile_hero_receita").value


# =============================================================================
# 7. PRESERVAÇÃO DA BOTTOM NAV MOBILE (`Mais` ATIVO) & DESKTOP (`width >= 1024px`)
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_bottom_nav_mobile_preservada_com_mais_ativo(mock_backend, is_dark):
    T.aplicar_paleta(is_dark)
    page = _FakePage(width=390.0, is_dark=is_dark, route=router.ROTA_CONFIG)
    view = config_view.criar_view_config(page)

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

    # ZERO Bottom Nav duplicada dentro do corpo mobile
    mobile_root = _encontrar_por_data(view, "config_mobile_root")
    for c in _percorrer(mobile_root):
        assert not isinstance(c, (ft.BottomAppBar, ft.NavigationBar))


@pytest.mark.parametrize("width_desk", [1024.0, 1280.0])
@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_nao_regressao_configuracoes_desktop_e_sidebar_7_itens(mock_backend, width_desk, is_dark):
    T.aplicar_paleta(is_dark)
    page = _FakePage(width=width_desk, is_dark=is_dark, route="/configuracoes")
    storage.salvar_sidebar_recolhida_sync(page, False)
    view = config_view.criar_view_config(page)

    # Não aciona o layout Mobile
    assert _encontrar_por_data(view, "config_mobile_root") is None
    assert view.bottom_appbar is None

    # Layout Desktop intacto (rail vertical + card Resumo lateral)
    assert _encontrar_por_data(view, "config_rail_nav") is not None
    assert _encontrar_por_data(view, "config_card_resumo") is not None

    # Sidebar Desktop preservada com exatamente 7 itens principais
    assert [i["label"] for i in shell_view._NAV_ITEMS] == [
        "Início",
        "Contas & Cartões",
        "DemBoxes",
        "Investimentos",
        "Plano de Ondas",
        "Análises",
        "Relatórios",
    ]
    assert _encontrar_por_data(view, "desktop_sidebar") is not None
    assert _encontrar_por_data(view, "desktop_nav_configuracoes") is not None


# =============================================================================
# 8. AUDITORIA RECURSIVA ANTI-GRAY-BOX EM TODAS AS 4 ABAS (MOBILE DARK & LIGHT)
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
@pytest.mark.parametrize("aba", ["metas", "categorias", "aparencia", "conta"])
def test_validador_recursivo_anti_gray_box_todas_abas_dark_e_light(mock_backend, is_dark, aba):
    T.aplicar_paleta(is_dark)
    page = _FakePage(width=390.0, is_dark=is_dark, route=f"/configuracoes?aba={aba}")
    view = config_view.criar_view_config(page)

    # Audita Top Bar Mobile + Corpo Mobile estritamente (incluindo Container(alignment) sem width)
    topbar = _encontrar_por_data(view, "topbar_mobile")
    assert topbar is not None
    _auditar_anti_gray_box(
        topbar,
        f"topbar_mobile[{aba}|dark={is_dark}]",
        ancestral_scroll_vertical=False,
        verificar_alignment_sem_width=True,
    )

    mobile_root = _encontrar_por_data(view, "config_mobile_root")
    assert mobile_root is not None
    _auditar_anti_gray_box(
        mobile_root,
        f"mobile_root[{aba}|dark={is_dark}]",
        ancestral_scroll_vertical=True,
        verificar_alignment_sem_width=True,
    )

    # Audita também a View inteira (incluindo shell + Bottom Nav)
    for rc in (view.controls or []):
        _auditar_anti_gray_box(
            rc,
            f"view_ctrl[{aba}|dark={is_dark}]",
            verificar_alignment_sem_width=False,
        )
    if view.bottom_appbar is not None:
        _auditar_anti_gray_box(
            view.bottom_appbar,
            f"bottom_nav[{aba}|dark={is_dark}]",
            verificar_alignment_sem_width=False,
        )
