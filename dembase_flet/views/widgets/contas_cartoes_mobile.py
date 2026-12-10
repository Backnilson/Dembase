"""
=============================================================================
DemBase v3 — views/widgets/contas_cartoes_mobile.py  (Flet 1.0.1)
Corpo Mobile dedicado da tela unificada "Contas & Cartões" (`width < 1024px`,
Dark & Light Mode):
  - Grade compacta 2×2 de 4 Mini-KPIs (Saldo em Contas, Limite Disponível,
    Faturas Abertas, Movimentação) com suporte a privacidade (`R$ ••••`).
  - Seção 1 — Contas Bancárias:
      * Cabeçalho em 1 linha com contador numérico e botão `+ Conta`.
      * Carrossel Horizontal Drag & Peek alinhado à esquerda (`MobileBankCarousel`):
        - 1 conta: 100% da largura útil, sem peek e sem indicador.
        - 2+ contas: card em foco (~88% da largura útil) + peek (~24–32px) do
          próximo card à direita, arraste 1:1 via `ft.GestureDetector` com snap
          suave e indicador centralizado `<  ▬ • •  1/N · deslize para o lado  >`.
      * Card bancário com o mesmo degradê vertical suave do Desktop
        (`get_account_card_style`), menu `•••` e rodapé completo sem corte
        (`X cartões vinculados`, `Transferir`, `Ver extrato ›`).
  - Seção 2 — Cartões de Crédito:
      * Cabeçalho em 1 linha com contador numérico e botão esmeralda `+ Cartão`
        (texto `#FFFFFF` em Dark & Light).
      * Pílulas de filtro `[Todos] | [Faturas Abertas] | [Faturas Fechadas]` +
        chip removível de filtro por conta vinculada (`Banco: <Nome> ×`).
      * Faixa fina de 1 linha `Melhor p/ comprar hoje: <Nome>` + badge `+<N> dias`.
      * Lista vertical empilhada (100% da largura útil, `spacing=12`, altura
        natural) reutilizando gradientes foscos escuros, trava WCAG, chip EMV,
        contactless discreto e bandeira de `physical_card.py`, destaque
        inteligente de vencimento próximo/vencido (`calcular_urgencia_vencimento`)
        e rodapé integrado (`Ver fatura ›` + `+ Lançar despesa`).
  - Blindagem total Anti-Gray-Box Flet 1.0.1, isolamento multi-usuário (zero
    estado global mutável) e zero literais hex de 8 dígitos.
=============================================================================
"""
from __future__ import annotations

import calendar
from datetime import date, datetime
import math
from typing import Any, Callable

import flet as ft

from core import theme as T
from core.card_styles import (
    get_account_card_style,
    get_card_foreground_colors,
    resolve_card_gradient_colors,
    sanitize_ultimos_digitos,
)
from core.constants import formatar_moeda
from core.loading import skeleton_box
from core.theme import (
    GUTTER_MD,
    GUTTER_SM,
    RADIUS_FULL,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    borda,
    pad,
)
from views.cartoes_view import calcular_melhor_cartao
from views.contas_view import LABELS_TIPOS_CONTA
from views.widgets.horizontal_carousel import (
    SNAP_ANIMATION_MS,
    _extract_drag_delta_x,
    _extract_drag_velocity_x,
    compute_drag_offset,
    compute_snap_page,
)
from views.widgets.physical_card import (
    _build_bandeira_widget,
    _build_card_shadow,
    _build_emv_chip,
)

MASCARA_PRIVACIDADE = "R$ ••••"
EMERALD_SOLID_BG = "#059669"
EMERALD_SOLID_FG = "#FFFFFF"

_ABAS_CARTOES_MOBILE: list[tuple[str, str]] = [
    ("todos", "Todos"),
    ("abertas", "Faturas Abertas"),
    ("fechadas", "Faturas Fechadas"),
]

_TIPOS_CONTA_LABELS: dict[str, str] = {
    "corrente": "Conta Corrente",
    "conta_corrente": "Conta Corrente",
    "conta corrente": "Conta Corrente",
    "digital": "Conta Digital",
    "conta_digital": "Conta Digital",
    "conta digital": "Conta Digital",
    "poupanca": "Conta Poupança",
    "poupança": "Conta Poupança",
    "conta_poupanca": "Conta Poupança",
    "conta poupança": "Conta Poupança",
    "dinheiro": "Carteira / Dinheiro",
    "carteira": "Carteira / Dinheiro",
    "investimento": "Investimento",
    "investimentos": "Investimento",
    "outro": "Outros",
    "outros": "Outros",
}


# =============================================================================
# HELPERS PUROS DE SANITIZAÇÃO, DADOS E VENCIMENTO
# =============================================================================
def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _finite_dim(value: float | int | None, fallback: float) -> float:
    try:
        v = float(value)  # type: ignore[arg-type]
        if math.isfinite(v) and v > 0:
            return v
    except (TypeError, ValueError):
        pass
    return float(fallback)


def _finite_non_neg(value: float | int | None, fallback: float = 0.0) -> float:
    try:
        v = float(value)  # type: ignore[arg-type]
        if math.isfinite(v) and v >= 0:
            return v
    except (TypeError, ValueError):
        pass
    return float(fallback)


def _safe_day(value: Any, default: int = 10) -> int:
    try:
        d = int(value)
        return max(1, min(31, d))
    except (TypeError, ValueError):
        return default


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        raw = value.strip()
        if len(raw) >= 10:
            try:
                return date.fromisoformat(raw[:10])
            except ValueError:
                return None
    return None


def _fmt_moeda(val: Any, ocultar: bool = False, com_sinal_pos: bool = False) -> str:
    if ocultar:
        return MASCARA_PRIVACIDADE
    num = _safe_float(val, 0.0)
    if num < -0.005:
        return f"-{formatar_moeda(abs(num))}"
    if com_sinal_pos and num > 0.005:
        return f"+{formatar_moeda(num)}"
    return formatar_moeda(num)


def _resolver_label_tipo_conta(conta: dict) -> str:
    raw = str(conta.get("tipo_conta") or conta.get("tipo") or "corrente").strip().lower()
    if raw in _TIPOS_CONTA_LABELS:
        return _TIPOS_CONTA_LABELS[raw]
    return LABELS_TIPOS_CONTA.get(raw, "Conta Corrente")


def _get_cartao_conta_id(cartao: dict) -> str:
    cid = (
        cartao.get("conta_id")
        or cartao.get("conta_debito_id")
        or cartao.get("conta_pagamento_id")
    )
    return str(cid) if cid else ""


def _contar_cartoes_por_conta(cartoes: list[dict]) -> dict[str, int]:
    contagem: dict[str, int] = {}
    for c in cartoes:
        cid = _get_cartao_conta_id(c)
        if cid:
            contagem[cid] = contagem.get(cid, 0) + 1
    return contagem


def _resolver_fatura_cartao_no_mes(
    cartao: dict,
    faturas: list[dict],
    resumo_cartoes: dict | None,
    mes: int,
    ano: int,
) -> dict[str, Any]:
    """
    Resolve valor total, pago, pendente, status e data_vencimento da fatura
    de um cartão no mês/ano ativo usando dados reais do Supabase.
    """
    cid = str(cartao.get("id") or "")
    f_match = None
    for f in faturas:
        if (
            str(f.get("cartao_id") or "") == cid
            and int(f.get("mes") or 0) == mes
            and int(f.get("ano") or 0) == ano
        ):
            f_match = f
            break

    if f_match is not None:
        v_tot = _safe_float(f_match.get("valor_total"), 0.0)
        v_pg = _safe_float(f_match.get("valor_pago"), 0.0)
        v_pend = max(0.0, v_tot - v_pg)
        status_raw = str(f_match.get("status") or "aberta").strip().lower()
        return {
            "valor_total": v_tot,
            "valor_pago": v_pg,
            "valor_pendente": v_pend,
            "status": status_raw,
            "data_vencimento": f_match.get("data_vencimento"),
            "mes": mes,
            "ano": ano,
            "tem_fatura": True,
        }

    if isinstance(resumo_cartoes, dict):
        for cr in (resumo_cartoes.get("cartoes") or []):
            if isinstance(cr, dict) and str(cr.get("id") or "") == cid:
                v_tot = _safe_float(cr.get("fatura_valor", cr.get("fatura_atual")), 0.0)
                v_pg = _safe_float(cr.get("fatura_pago"), 0.0)
                status_raw = str(
                    cr.get("fatura_status") or ("aberta" if v_tot > 0.01 else "")
                ).strip().lower()
                v_pend = 0.0 if status_raw == "paga" else max(0.0, v_tot - v_pg)
                return {
                    "valor_total": v_tot,
                    "valor_pago": v_tot if status_raw == "paga" else v_pg,
                    "valor_pendente": v_pend,
                    "status": status_raw,
                    "data_vencimento": cr.get("data_vencimento"),
                    "mes": mes,
                    "ano": ano,
                    "tem_fatura": bool(status_raw) or v_tot > 0.01,
                }

    if cartao.get("fatura_atual") is not None:
        v_tot = max(0.0, _safe_float(cartao.get("fatura_atual"), 0.0))
        status_raw = str(
            cartao.get("fatura_status") or ("aberta" if v_tot > 0.01 else "")
        ).strip().lower()
        return {
            "valor_total": v_tot,
            "valor_pago": v_tot if status_raw == "paga" else 0.0,
            "valor_pendente": 0.0 if status_raw == "paga" else v_tot,
            "status": status_raw,
            "data_vencimento": cartao.get("data_vencimento"),
            "mes": mes,
            "ano": ano,
            "tem_fatura": v_tot > 0.01,
        }

    lim_tot = max(0.0, _safe_float(cartao.get("limite_total"), 0.0))
    lim_disp = _safe_float(cartao.get("limite_disponivel", lim_tot), lim_tot)
    usado = max(0.0, lim_tot - lim_disp)
    return {
        "valor_total": usado,
        "valor_pago": 0.0,
        "valor_pendente": usado,
        "status": "aberta" if usado > 0.01 else "",
        "data_vencimento": cartao.get("data_vencimento"),
        "mes": mes,
        "ano": ano,
        "tem_fatura": usado > 0.01,
    }


def _filtrar_cartoes_mobile(
    cartoes: list[dict],
    faturas: list[dict],
    aba: str,
    *,
    mes: int,
    ano: int,
    resumo_cartoes: dict | None = None,
    conta_id_filtro: str | None = None,
) -> list[dict]:
    aba_norm = str(aba or "todos").strip().lower()
    if aba_norm not in ("todos", "abertas", "fechadas"):
        aba_norm = "todos"

    base: list[dict] = []
    for c in cartoes:
        if conta_id_filtro:
            if _get_cartao_conta_id(c) != str(conta_id_filtro):
                continue
        base.append(c)

    if aba_norm == "todos":
        return base

    filtrados: list[dict] = []
    for c in base:
        info = _resolver_fatura_cartao_no_mes(c, faturas, resumo_cartoes, mes, ano)
        st = info["status"]
        v_pend = info["valor_pendente"]
        if aba_norm == "abertas":
            if st not in ("paga", "fechada") and v_pend > 0.01:
                filtrados.append(c)
        elif aba_norm == "fechadas":
            if st in ("fechada", "paga"):
                filtrados.append(c)
    return filtrados


def calcular_urgencia_vencimento(
    cartao: dict,
    fatura_info: dict | None = None,
    *,
    mes: int | None = None,
    ano: int | None = None,
    hoje: date | None = None,
) -> dict[str, Any]:
    """
    Calcula de forma pura e determinística a urgência de vencimento da fatura
    de um cartão de crédito:
      - Resolve `data_vencimento` a partir de `fatura_info["data_vencimento"]`,
        `cartao["data_vencimento"]`, ou `date(ano, mes, min(dia_vencimento, ultimo_dia))`.
      - Só sinaliza urgência quando a fatura NÃO está paga (`status != "paga"`)
        e existe saldo pendente (`valor_pendente > 0.01`):
          * `dias_restantes < 0`       -> `status_urgencia = "vencida"` (coral)
          * `0 <= dias_restantes <= 5` -> `status_urgencia = "proximo"` (âmbar)
          * caso contrário             -> `status_urgencia = "normal"`
    """
    card_data = cartao if isinstance(cartao, dict) else {}
    fat = fatura_info if isinstance(fatura_info, dict) else {}

    ref_hoje = _parse_date(hoje) or date.today()

    dt_venc = _parse_date(fat.get("data_vencimento")) or _parse_date(card_data.get("data_vencimento"))
    if dt_venc is None:
        dia_venc = _safe_day(card_data.get("dia_vencimento"), 10)
        try:
            m = int(mes or fat.get("mes") or ref_hoje.month)
        except (TypeError, ValueError):
            m = ref_hoje.month
        try:
            a = int(ano or fat.get("ano") or ref_hoje.year)
        except (TypeError, ValueError):
            a = ref_hoje.year
        m = max(1, min(12, m))
        a = max(1900, min(2200, a))
        ultimo_dia = calendar.monthrange(a, m)[1]
        dt_venc = date(a, m, min(dia_venc, ultimo_dia))

    dias_restantes = (dt_venc - ref_hoje).days
    status_raw = str(fat.get("status") or card_data.get("fatura_status") or "").strip().lower()

    if "valor_pendente" in fat and fat.get("valor_pendente") is not None:
        valor_pendente = max(0.0, _safe_float(fat.get("valor_pendente"), 0.0))
    elif "valor_total" in fat and fat.get("valor_total") is not None:
        valor_pendente = max(
            0.0,
            _safe_float(fat.get("valor_total"), 0.0) - _safe_float(fat.get("valor_pago"), 0.0),
        )
    elif card_data.get("fatura_atual") is not None:
        valor_pendente = max(0.0, _safe_float(card_data.get("fatura_atual"), 0.0))
    else:
        lim_t = max(0.0, _safe_float(card_data.get("limite_total"), 0.0))
        lim_d = _safe_float(card_data.get("limite_disponivel", lim_t), lim_t)
        valor_pendente = max(0.0, lim_t - lim_d)

    if status_raw == "paga" or valor_pendente <= 0.01:
        return {
            "status_urgencia": "normal",
            "dias_restantes": dias_restantes,
            "data_vencimento": dt_venc,
            "is_urgente": False,
        }

    if dias_restantes < 0:
        return {
            "status_urgencia": "vencida",
            "dias_restantes": dias_restantes,
            "data_vencimento": dt_venc,
            "is_urgente": True,
        }
    if 0 <= dias_restantes <= 5:
        return {
            "status_urgencia": "proximo",
            "dias_restantes": dias_restantes,
            "data_vencimento": dt_venc,
            "is_urgente": True,
        }

    return {
        "status_urgencia": "normal",
        "dias_restantes": dias_restantes,
        "data_vencimento": dt_venc,
        "is_urgente": False,
    }


def _snap_animation() -> ft.Animation:
    return ft.Animation(SNAP_ANIMATION_MS, ft.AnimationCurve.EASE_OUT_CUBIC)


# =============================================================================
# CARROSSEL HORIZONTAL MOBILE DRAG & PEEK (CONTAS BANCÁRIAS)
# =============================================================================
class MobileBankCarousel:
    """
    Carrossel horizontal Mobile "Drag & Peek" com trava absoluta à esquerda:
      - 1 card: 100% da largura útil (`has_peek=False`), sem `GestureDetector`
        e sem barra indicadora.
      - 2+ cards: card focado em `card_width_ratio` (~88% da largura útil) +
        peek (~24–32px) do próximo card à direita, `height` finito calibrado,
        `ClipBehavior.HARD_EDGE`, arraste 1:1 via `ft.GestureDetector` (SEM
        `on_tap` e SEM `on_scroll`) e indicador `<  ▬ • •  1/N · deslize para o lado  >`.
    """

    def __init__(
        self,
        cards: list[ft.Control],
        *,
        viewport_width: float = 358.0,
        card_height: float = 218.0,
        card_width_ratio: float = 0.88,
        gap: float = 12.0,
        is_dark: bool = True,
        initial_index: int = 0,
        on_index_change: Callable[[int], None] | None = None,
    ) -> None:
        self.clean_cards: list[ft.Control] = [c for c in (cards or []) if c is not None]
        self.total_cards: int = len(self.clean_cards)
        self.viewport_width: float = _finite_dim(viewport_width, 358.0)
        self.card_height: float = _finite_dim(card_height, 218.0)
        self.card_width_ratio: float = max(0.70, min(0.95, _finite_dim(card_width_ratio, 0.88)))
        self.gap: float = _finite_non_neg(gap, 12.0)
        self.is_dark: bool = bool(is_dark)
        self.tokens: dict[str, Any] = T.get_desktop_tokens(self.is_dark)
        self.on_index_change = on_index_change

        self.has_peek: bool = self.total_cards > 1
        self.card_width: float = (
            round(self.viewport_width * self.card_width_ratio, 1)
            if self.has_peek
            else self.viewport_width
        )

        init_idx = max(0, min(max(0, self.total_cards - 1), int(initial_index or 0)))
        self._state: dict[str, Any] = {
            "index": init_idx,
            "dragging": False,
            "drag_delta_px": 0.0,
            "offset_px": 0.0,
        }

        self._card_slots: list[ft.Container] = []
        self._sliding_track: ft.Container | None = None
        self._stack_viewport: ft.Stack | None = None
        self._gesture_detector: ft.GestureDetector | None = None
        self._dots_row = ft.Row(
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[],
        )
        self._counter_text = ft.Text(
            "",
            data="mobile_bank_carousel_counter",
            size=11.5,
            color=self.tokens["on_surface_variant"],
            max_lines=1,
        )
        self._btn_prev: ft.Container | None = None
        self._btn_next: ft.Container | None = None

        self.track: ft.Container
        self.indicator: ft.Control
        self.control: ft.Control
        self._build()

    @property
    def current_index(self) -> int:
        return int(self._state["index"])

    @property
    def offset_px(self) -> float:
        return float(self._state["offset_px"])

    @property
    def _step_px(self) -> float:
        return self.card_width + self.gap

    @property
    def _track_total_width(self) -> float:
        if self.total_cards <= 0:
            return self.viewport_width
        return (self.total_cards * self.card_width) + (max(0, self.total_cards - 1) * self.gap)

    def _bounds(self) -> tuple[float, float]:
        max_scroll = max(0.0, self._track_total_width - self.viewport_width)
        return -max_scroll, 0.0

    def _offset_for_index(self, idx: int) -> float:
        if not self.has_peek:
            return 0.0
        min_off, max_off = self._bounds()
        raw = -float(idx) * self._step_px
        return max(min_off, min(max_off, raw))

    def _build_arrow_btn(self, icon_name: Any, data_id: str, tooltip: str, handler: Callable) -> ft.Container:
        return ft.Container(
            data=data_id,
            width=26,
            height=26,
            border_radius=RADIUS_FULL,
            bgcolor=ft.Colors.TRANSPARENT,
            alignment=ft.Alignment(0, 0),
            tooltip=tooltip,
            ink=True,
            on_click=handler,
            content=ft.Icon(
                icon_name,
                size=16,
                color=self.tokens["on_surface_variant"],
            ),
        )

    def _refresh_indicator(self, call_update: bool = False) -> None:
        if not self.has_peek:
            return
        cur = self.current_index
        at_start = cur <= 0
        at_end = cur >= (self.total_cards - 1)

        if self._btn_prev is not None:
            self._btn_prev.opacity = 0.35 if at_start else 1.0
            self._btn_prev.disabled = at_start
        if self._btn_next is not None:
            self._btn_next.opacity = 0.35 if at_end else 1.0
            self._btn_next.disabled = at_end

        self._dots_row.controls = [
            ft.Container(
                width=16 if i == cur else 6,
                height=6,
                border_radius=RADIUS_FULL,
                bgcolor=self.tokens["primary"] if i == cur else self.tokens["outline_variant"],
                tooltip=f"Conta {i + 1} de {self.total_cards}",
                ink=True,
                on_click=lambda _, target=i: self.go_to(target),
                animate=ft.Animation(180, ft.AnimationCurve.EASE_OUT),
            )
            for i in range(self.total_cards)
        ]
        self._counter_text.value = f"{cur + 1}/{self.total_cards} · deslize para o lado"

        if call_update:
            for ctrl in (self._dots_row, self._counter_text, self._btn_prev, self._btn_next):
                if ctrl is not None:
                    try:
                        ctrl.update()
                    except Exception:
                        pass

    def _build(self) -> None:
        if self.total_cards == 0:
            self.track = ft.Container(data="mobile_bank_carousel", height=0)
            self.indicator = ft.Row(
                data="mobile_bank_carousel_indicator",
                spacing=0,
                tight=True,
                visible=False,
                controls=[],
            )
            self.control = self.track
            return

        if not self.has_peek:
            # 1 única conta: 100% da largura útil, sem peek, sem GestureDetector e sem indicador
            self.track = ft.Container(
                data="mobile_bank_carousel",
                height=self.card_height,
                clip_behavior=ft.ClipBehavior.HARD_EDGE,
                content=self.clean_cards[0],
            )
            self.indicator = ft.Row(
                data="mobile_bank_carousel_indicator",
                spacing=0,
                tight=True,
                visible=False,
                controls=[],
            )
            self.control = self.track
            return

        # 2+ contas: trilha horizontal contínua com Drag & Peek + trava à esquerda
        self._card_slots = [
            ft.Container(
                width=self.card_width,
                height=self.card_height,
                content=card_ctrl,
            )
            for card_ctrl in self.clean_cards
        ]

        continuous_row = ft.Row(
            wrap=False,
            spacing=self.gap,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=self._card_slots,
        )

        init_offset = self._offset_for_index(self.current_index)
        self._state["offset_px"] = init_offset

        self._sliding_track = ft.Container(
            left=init_offset,
            top=0.0,
            width=self._track_total_width,
            height=self.card_height,
            animate_position=_snap_animation(),
            content=continuous_row,
        )

        self._stack_viewport = ft.Stack(
            height=self.card_height,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
            controls=[self._sliding_track],
        )

        # GestureDetector horizontal — SEM on_tap e SEM on_scroll (não conflita com scroll vertical)
        self._gesture_detector = ft.GestureDetector(
            mouse_cursor=ft.MouseCursor.GRAB,
            drag_interval=16,
            on_horizontal_drag_start=self.on_drag_start,
            on_horizontal_drag_update=self.on_drag_update,
            on_horizontal_drag_end=self.on_drag_end,
            content=self._stack_viewport,
        )

        self.track = ft.Container(
            data="mobile_bank_carousel",
            height=self.card_height,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
            content=self._gesture_detector,
        )

        self._btn_prev = self._build_arrow_btn(
            ft.Icons.CHEVRON_LEFT_ROUNDED,
            "mobile_bank_prev",
            "Conta anterior",
            self.prev,
        )
        self._btn_next = self._build_arrow_btn(
            ft.Icons.CHEVRON_RIGHT_ROUNDED,
            "mobile_bank_next",
            "Próxima conta",
            self.next,
        )
        self._refresh_indicator(call_update=False)

        self.indicator = ft.Container(
            data="mobile_bank_carousel_indicator",
            alignment=ft.Alignment(0, 0),
            content=ft.Row(
                spacing=10,
                tight=True,
                alignment=ft.MainAxisAlignment.CENTER,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    self._btn_prev,
                    self._dots_row,
                    self._counter_text,
                    self._btn_next,
                ],
            ),
        )

        self.control = ft.Column(
            spacing=8,
            tight=True,
            controls=[self.track, self.indicator],
        )

    # ── Handlers de Drag & Peek ──────────────────────────────────────────────
    def on_drag_start(self, _e: Any = None) -> None:
        if not self.has_peek or self._sliding_track is None:
            return
        self._state["dragging"] = True
        self._state["drag_delta_px"] = 0.0
        self._sliding_track.animate_position = None
        if self._gesture_detector is not None:
            self._gesture_detector.mouse_cursor = ft.MouseCursor.GRABBING
        try:
            self._sliding_track.update()
        except Exception:
            pass

    def on_drag_update(self, e: Any = None) -> float:
        if not self.has_peek or self._sliding_track is None:
            return self.offset_px
        dx = _extract_drag_delta_x(e)
        if not math.isfinite(dx) or dx == 0.0:
            return self.offset_px

        self._state["drag_delta_px"] = float(self._state["drag_delta_px"]) + dx
        base_offset = self._offset_for_index(self.current_index)
        min_offset, max_offset = self._bounds()

        new_offset = compute_drag_offset(
            base_offset_px=base_offset,
            drag_delta_px=self._state["drag_delta_px"],
            min_offset_px=min_offset,
            max_offset_px=max_offset,
        )
        self._state["offset_px"] = new_offset
        self._sliding_track.left = new_offset
        try:
            self._sliding_track.update()
        except Exception:
            pass
        return new_offset

    def on_drag_end(self, e: Any = None) -> int:
        if not self.has_peek or self._sliding_track is None:
            return self.current_index

        vel_x = _extract_drag_velocity_x(e)
        delta_px = float(self._state.get("drag_delta_px", 0.0))
        target_idx = compute_snap_page(
            current_page=self.current_index,
            total_pages=self.total_cards,
            drag_delta_px=delta_px,
            viewport_width=self._step_px,
            primary_velocity=vel_x,
        )

        self._state["dragging"] = False
        self._state["drag_delta_px"] = 0.0
        if self._gesture_detector is not None:
            self._gesture_detector.mouse_cursor = ft.MouseCursor.GRAB

        return self.go_to(target_idx, force_animate=True)

    # ── Navegação e redimensionamento ────────────────────────────────────────
    def go_to(self, idx: int, *, force_animate: bool = False) -> int:
        if self.total_cards <= 0:
            return 0
        clamped = max(0, min(self.total_cards - 1, int(idx)))
        changed = clamped != self.current_index
        self._state["index"] = clamped

        if self.has_peek and self._sliding_track is not None:
            target_offset = self._offset_for_index(clamped)
            self._state["offset_px"] = target_offset
            self._sliding_track.animate_position = _snap_animation()
            self._sliding_track.left = target_offset
            self._refresh_indicator(call_update=True)
            if changed or force_animate:
                try:
                    self._sliding_track.update()
                except Exception:
                    pass
                try:
                    self.track.update()
                except Exception:
                    pass

        if changed and callable(self.on_index_change):
            try:
                self.on_index_change(clamped)
            except Exception:
                pass
        return clamped

    def prev(self, _e: Any = None) -> int:
        return self.go_to(self.current_index - 1)

    def next(self, _e: Any = None) -> int:
        return self.go_to(self.current_index + 1)

    def set_viewport_width(self, new_width: float) -> float:
        w = _finite_dim(new_width, self.viewport_width)
        self.viewport_width = w
        self.card_width = round(w * self.card_width_ratio, 1) if self.has_peek else w

        if self.has_peek and self._sliding_track is not None:
            for slot in self._card_slots:
                slot.width = self.card_width
            self._sliding_track.width = self._track_total_width
            aligned = self._offset_for_index(self.current_index)
            self._state["offset_px"] = aligned
            self._sliding_track.animate_position = None
            self._sliding_track.left = aligned
            try:
                self._sliding_track.update()
            except Exception:
                pass
            self._sliding_track.animate_position = _snap_animation()
        return w


# =============================================================================
# CONSTRUTOR DO CORPO MOBILE DE "CONTAS & CARTÕES"
# =============================================================================
def _format_mobile_card_pill(
    *,
    is_best_card: bool,
    conta_nome: str | None,
    dia_vencimento: int,
) -> str:
    if is_best_card:
        return f"★ Melhor hoje · Vence {dia_vencimento:02d}"
    conta_limpa = (conta_nome or "").strip()
    if conta_limpa:
        if len(conta_limpa) > 12:
            conta_limpa = conta_limpa[:11].rstrip() + "…"
        return f"Conta {conta_limpa} · Vence {dia_vencimento:02d}"
    return f"Vence dia {dia_vencimento:02d}"


def build_contas_cartoes_mobile_content(
    *,
    contas: list[dict],
    cartoes: list[dict],
    faturas: list[dict] | None = None,
    resumo_contas: dict | None = None,
    resumo_cartoes: dict | None = None,
    aba_cartoes: str = "todos",
    conta_filtro_id: str | None = None,
    mes: int | None = None,
    ano: int | None = None,
    hoje: date | None = None,
    is_dark: bool = True,
    ocultar_valores: bool = False,
    is_loading: bool = False,
    viewport_width: float | None = None,
    bottom_padding: float = 96.0,
    on_nova_conta: Callable | None = None,
    on_novo_cartao: Callable | None = None,
    on_click_conta_extrato: Callable[[dict], None] | None = None,
    on_transferir_conta: Callable[[dict], None] | None = None,
    on_editar_conta: Callable[[dict], None] | None = None,
    on_ajustar_saldo_conta: Callable[[dict], None] | None = None,
    on_excluir_conta: Callable[[dict], None] | None = None,
    on_filtrar_por_conta: Callable[[str | None], None] | None = None,
    on_mudar_aba_cartoes: Callable[[str], None] | None = None,
    on_click_cartao: Callable[[dict], None] | None = None,
    on_lancar_despesa_cartao: Callable[[dict], None] | None = None,
    on_editar_cartao: Callable[[dict], None] | None = None,
    on_excluir_cartao: Callable[[dict], None] | None = None,
    on_click_kpi_contas: Callable | None = None,
    on_click_kpi_faturas: Callable | None = None,
    on_click_kpi_mov: Callable | None = None,
) -> ft.Column:
    """
    Constrói exclusivamente o corpo rolável Mobile (`width < 1024px`) da tela
    unificada Contas & Cartões (Dark & Light Mode).
    Top Bar e Bottom Nav pertencem ao `shell_view.py` (sem duplicação).
    """
    dark_mode = bool(is_dark)
    tk = T.get_desktop_tokens(dark_mode)
    sombra = tk.get("card_shadow")
    vw_mobile = _finite_dim(viewport_width, 358.0)
    safe_bottom_pad = _finite_non_neg(bottom_padding, 96.0)

    ref_hoje = _parse_date(hoje) or date.today()
    m_ativo = int(mes or ref_hoje.month)
    a_ativo = int(ano or ref_hoje.year)

    contas_validas = [c for c in (contas or []) if isinstance(c, dict)]
    cartoes_validos = [c for c in (cartoes or []) if isinstance(c, dict)]
    faturas_validas = [f for f in (faturas or []) if isinstance(f, dict)]

    contas_por_id: dict[str, dict] = {
        str(c.get("id")): c for c in contas_validas if c.get("id") is not None
    }
    contagem_vinculados = _contar_cartoes_por_conta(cartoes_validos)

    # ── Cálculos consolidados dos 4 Mini-KPIs (100% dados reais) ─────────────
    res_c = resumo_contas if isinstance(resumo_contas, dict) else {}
    saldo_total_contas = (
        _safe_float(res_c.get("saldo_total_atual"), 0.0)
        if res_c.get("saldo_total_atual") is not None
        else sum(
            _safe_float(c.get("saldo_atual", c.get("saldo_inicial", 0.0)))
            for c in contas_validas
        )
    )
    entradas_total = (
        _safe_float(res_c.get("entradas_periodo_total"), 0.0)
        if res_c.get("entradas_periodo_total") is not None
        else sum(_safe_float(c.get("entradas_periodo", 0.0)) for c in contas_validas)
    )
    saidas_total = (
        _safe_float(res_c.get("saidas_periodo_total"), 0.0)
        if res_c.get("saidas_periodo_total") is not None
        else sum(_safe_float(c.get("saidas_periodo", 0.0)) for c in contas_validas)
    )
    movimentacao_mes = entradas_total - saidas_total

    limite_disponivel = sum(
        _safe_float(c.get("limite_disponivel", c.get("limite_total", 0.0)), 0.0)
        for c in cartoes_validos
    )

    faturas_abertas_total = sum(
        max(0.0, _safe_float(f.get("valor_total"), 0.0) - _safe_float(f.get("valor_pago"), 0.0))
        for f in faturas_validas
        if int(f.get("mes") or 0) == m_ativo
        and int(f.get("ano") or 0) == a_ativo
        and str(f.get("status") or "").strip().lower() != "paga"
        and _safe_float(f.get("valor_total"), 0.0) > 0.01
    )
    if faturas_abertas_total <= 0.005 and isinstance(resumo_cartoes, dict):
        tot_res = _safe_float(
            resumo_cartoes.get("total_faturas_abertas", resumo_cartoes.get("total_faturas")),
            0.0,
        )
        if tot_res > 0.005:
            faturas_abertas_total = tot_res

    # ── 1. GRADE COMPACTA 2×2 (4 MINI-KPIs) ──────────────────────────────────
    def _build_mini_kpi(
        *,
        data_id: str,
        titulo: str,
        valor_str: str,
        icone: Any,
        cor_valor: str,
        cor_icone: str,
        cor_icone_bg: str,
        on_click: Callable | None = None,
    ) -> ft.Container:
        valor_ctrl: ft.Control = (
            skeleton_box(tk, width=96, height=20, border_radius=RADIUS_SM, is_dark=dark_mode)
            if is_loading
            else ft.Text(
                valor_str,
                size=18,
                weight=ft.FontWeight.BOLD,
                color=cor_valor,
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )
        return ft.Container(
            data=data_id,
            expand=1,
            height=80,
            bgcolor=tk["surface_container"],
            border_radius=14,
            border=borda(1, tk["outline"]),
            shadow=sombra,
            padding=ft.Padding.symmetric(horizontal=12, vertical=10),
            ink=(not is_loading) and callable(on_click),
            on_click=(lambda _: on_click()) if ((not is_loading) and callable(on_click)) else None,
            content=ft.Column(
                spacing=6,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=6,
                        controls=[
                            ft.Text(
                                titulo,
                                size=11.5,
                                weight=ft.FontWeight.W_500,
                                color=tk["on_surface_variant"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            ft.Container(
                                width=24,
                                height=24,
                                border_radius=RADIUS_SM,
                                bgcolor=cor_icone_bg,
                                alignment=ft.Alignment(0, 0),
                                content=ft.Icon(icone, size=14, color=cor_icone),
                            ),
                        ],
                    ),
                    valor_ctrl,
                ],
            ),
        )

    cor_saldo_kpi = (
        tk["error"]
        if (not ocultar_valores and saldo_total_contas < -0.005)
        else (tk["primary"] if (not ocultar_valores and saldo_total_contas > 0.005) else tk["on_surface"])
    )
    cor_mov_kpi = (
        tk["error"]
        if (not ocultar_valores and movimentacao_mes < -0.005)
        else (tk["primary"] if (not ocultar_valores and movimentacao_mes > 0.005) else tk["on_surface"])
    )

    kpis_grid = ft.Column(
        data="mobile_kpis_grid",
        spacing=GUTTER_SM,
        controls=[
            ft.Row(
                wrap=False,
                spacing=GUTTER_SM,
                controls=[
                    _build_mini_kpi(
                        data_id="kpi_saldo_contas",
                        titulo="Saldo em Contas",
                        valor_str=_fmt_moeda(saldo_total_contas, ocultar_valores),
                        icone=ft.Icons.ACCOUNT_BALANCE_OUTLINED,
                        cor_valor=cor_saldo_kpi,
                        cor_icone=tk["primary"],
                        cor_icone_bg=tk["primary_container"],
                        on_click=on_click_kpi_contas,
                    ),
                    _build_mini_kpi(
                        data_id="kpi_limite_disponivel",
                        titulo="Limite Disponível",
                        valor_str=_fmt_moeda(limite_disponivel, ocultar_valores),
                        icone=ft.Icons.VERIFIED_USER_OUTLINED,
                        cor_valor=tk["on_surface"],
                        cor_icone=tk["primary"],
                        cor_icone_bg=tk["primary_container"],
                    ),
                ],
            ),
            ft.Row(
                wrap=False,
                spacing=GUTTER_SM,
                controls=[
                    _build_mini_kpi(
                        data_id="kpi_faturas_abertas",
                        titulo="Faturas Abertas",
                        valor_str=_fmt_moeda(faturas_abertas_total, ocultar_valores),
                        icone=ft.Icons.CREDIT_CARD_OUTLINED,
                        cor_valor=tk["secondary"],
                        cor_icone=tk["secondary"],
                        cor_icone_bg=tk["secondary_container"],
                        on_click=on_click_kpi_faturas,
                    ),
                    _build_mini_kpi(
                        data_id="kpi_movimentacao_mes",
                        titulo="Movimentação",
                        valor_str=_fmt_moeda(movimentacao_mes, ocultar_valores, com_sinal_pos=True),
                        icone=ft.Icons.SWAP_VERT_ROUNDED,
                        cor_valor=cor_mov_kpi,
                        cor_icone=tk["pot_blue"],
                        cor_icone_bg=T.cor_com_opacidade(tk["pot_blue"], 0.16),
                        on_click=on_click_kpi_mov,
                    ),
                ],
            ),
        ],
    )

    # ── 2. SEÇÃO 1 — CONTAS BANCÁRIAS (DRAG & PEEK HORIZONTAL) ───────────────
    def _build_mobile_conta_card(conta: dict) -> ft.Container:
        cid = str(conta.get("id") or "")
        nome = str(conta.get("nome") or "Conta").strip() or "Conta"
        tipo_lbl = _resolver_label_tipo_conta(conta)

        saldo_atual = _safe_float(conta.get("saldo_atual", conta.get("saldo_inicial", 0.0)), 0.0)
        entradas_p = _safe_float(conta.get("entradas_periodo", 0.0), 0.0)
        saidas_p = _safe_float(conta.get("saidas_periodo", 0.0), 0.0)
        qtd_vinc = contagem_vinculados.get(cid, 0)

        card_style = get_account_card_style(conta, is_dark=dark_mode)
        cor_ic = str(card_style.get("icon_color") or tk["primary"])
        cor_ic_bg = str(card_style.get("icon_bg") or tk["primary_container"])
        card_gradient = (
            ft.LinearGradient(
                begin=ft.Alignment(0, -1),
                end=ft.Alignment(0, 1),
                colors=list(card_style["gradient_colors"]),
                stops=list(card_style["gradient_stops"]),
            )
            if (not card_style.get("is_neutral") and card_style.get("gradient_colors"))
            else None
        )

        cor_saldo = (
            tk["error"]
            if (not ocultar_valores and saldo_atual < -0.005)
            else (tk["primary"] if (not ocultar_valores and saldo_atual > 0.005) else tk["on_surface"])
        )

        filtro_ativo_nesta = bool(conta_filtro_id and str(conta_filtro_id) == cid)
        if qtd_vinc == 0:
            lbl_vinc = "Sem cartões"
        elif qtd_vinc == 1:
            lbl_vinc = "1 cartão vinculado"
        else:
            lbl_vinc = f"{qtd_vinc} cartões vinculados"

        pode_filtrar = (qtd_vinc > 0 or filtro_ativo_nesta) and callable(on_filtrar_por_conta)

        def _toggle_filtro_conta(_e: Any = None, conta_id_alvo: str = cid) -> None:
            if callable(on_filtrar_por_conta):
                on_filtrar_por_conta(None if filtro_ativo_nesta else conta_id_alvo)

        pilula_vinculados = ft.Container(
            data=f"conta_vinculados_{cid}",
            padding=pad(h=8, v=3),
            border_radius=RADIUS_FULL,
            bgcolor=tk["primary_container"] if filtro_ativo_nesta else tk["surface_container_high"],
            border=borda(1, tk["primary"] if filtro_ativo_nesta else tk["outline"]),
            ink=pode_filtrar,
            on_click=_toggle_filtro_conta if pode_filtrar else None,
            tooltip=(
                "Clique para remover o filtro de cartões"
                if filtro_ativo_nesta
                else ("Filtrar cartões vinculados a esta conta" if qtd_vinc > 0 else "Nenhum cartão vinculado")
            ),
            content=ft.Row(
                spacing=4,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        ft.Icons.CREDIT_CARD_OUTLINED,
                        size=12,
                        color=tk["on_primary_container"] if filtro_ativo_nesta else tk["on_surface_variant"],
                    ),
                    ft.Text(
                        lbl_vinc,
                        size=10.5,
                        weight=ft.FontWeight.W_600,
                        color=tk["on_primary_container"] if filtro_ativo_nesta else tk["on_surface_variant"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

        link_transferir = ft.Container(
            data=f"conta_transferir_{cid}",
            padding=pad(h=3, v=2),
            border_radius=RADIUS_SM,
            ink=callable(on_transferir_conta),
            on_click=(lambda _, c=conta: on_transferir_conta(c)) if callable(on_transferir_conta) else None,
            content=ft.Text(
                "Transferir",
                size=11.5,
                weight=ft.FontWeight.W_600,
                color=tk["on_surface_variant"],
                max_lines=1,
            ),
        )

        link_extrato = ft.Container(
            data=f"conta_extrato_{cid}",
            padding=pad(h=3, v=2),
            border_radius=RADIUS_SM,
            ink=callable(on_click_conta_extrato),
            on_click=(lambda _, c=conta: on_click_conta_extrato(c)) if callable(on_click_conta_extrato) else None,
            content=ft.Text(
                "Ver extrato ›",
                size=11.5,
                weight=ft.FontWeight.W_600,
                color=tk["primary"] if dark_mode else tk["on_primary_container"],
                max_lines=1,
            ),
        )

        menu_items: list[ft.PopupMenuItem] = [
            ft.PopupMenuItem(
                content=ft.Row(
                    spacing=8,
                    controls=[
                        ft.Icon(ft.Icons.EDIT_OUTLINED, size=16, color=tk["on_surface_variant"]),
                        ft.Text("Editar conta", size=13, color=tk["on_surface"]),
                    ],
                ),
                on_click=(lambda _, c=conta: on_editar_conta(c)) if callable(on_editar_conta) else None,
            ),
            ft.PopupMenuItem(
                content=ft.Row(
                    spacing=8,
                    controls=[
                        ft.Icon(ft.Icons.TUNE_ROUNDED, size=16, color=tk["on_surface_variant"]),
                        ft.Text("Ajustar saldo", size=13, color=tk["on_surface"]),
                    ],
                ),
                on_click=(lambda _, c=conta: on_ajustar_saldo_conta(c)) if callable(on_ajustar_saldo_conta) else None,
            ),
            ft.PopupMenuItem(
                content=ft.Row(
                    spacing=8,
                    controls=[
                        ft.Icon(ft.Icons.DELETE_OUTLINE_ROUNDED, size=16, color=tk["error"]),
                        ft.Text("Excluir / Inativar", size=13, color=tk["error"]),
                    ],
                ),
                on_click=(lambda _, c=conta: on_excluir_conta(c)) if callable(on_excluir_conta) else None,
            ),
        ]

        menu_conta = ft.PopupMenuButton(
            icon=ft.Icons.MORE_HORIZ_ROUNDED,
            icon_color=tk["on_surface_variant"],
            icon_size=18,
            tooltip=f"Opções da conta {nome}",
            padding=pad(all_=2),
            items=menu_items,
        )

        linha_fluxo = (
            f"↑ {MASCARA_PRIVACIDADE} · ↓ {MASCARA_PRIVACIDADE}"
            if ocultar_valores
            else f"↑ {formatar_moeda(entradas_p)} · ↓ {formatar_moeda(saidas_p)}"
        )

        return ft.Container(
            data=f"conta_card_{cid}",
            bgcolor=str(card_style.get("surface") or tk["surface_container"]),
            gradient=card_gradient,
            border_radius=RADIUS_LG,
            border=borda(
                1.4 if filtro_ativo_nesta else 1,
                tk["primary"] if filtro_ativo_nesta else str(card_style.get("border_color") or tk["outline"]),
            ),
            shadow=sombra,
            padding=ft.Padding.symmetric(horizontal=15, vertical=13),
            content=ft.Column(
                spacing=10,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    # Topo: ícone colorido 36x36 + nome/subtipo + menu •••
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=GUTTER_SM,
                        controls=[
                            ft.Row(
                                spacing=10,
                                expand=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(
                                        data=f"conta_badge_{cid}",
                                        width=36,
                                        height=36,
                                        border_radius=10,
                                        bgcolor=cor_ic_bg,
                                        alignment=ft.Alignment(0, 0),
                                        content=ft.Icon(
                                            ft.Icons.ACCOUNT_BALANCE_OUTLINED,
                                            size=18,
                                            color=cor_ic,
                                        ),
                                    ),
                                    ft.Column(
                                        spacing=1,
                                        tight=True,
                                        expand=True,
                                        controls=[
                                            ft.Text(
                                                nome,
                                                size=15,
                                                weight=ft.FontWeight.BOLD,
                                                color=tk["on_surface"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            ft.Text(
                                                tipo_lbl,
                                                size=11.5,
                                                color=tk["on_surface_variant"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            menu_conta,
                        ],
                    ),
                    # Meio: Saldo Atual + valor grande + linha de fluxo
                    ft.Column(
                        spacing=2,
                        tight=True,
                        controls=[
                            ft.Text(
                                "Saldo Atual",
                                size=11.5,
                                weight=ft.FontWeight.W_500,
                                color=tk["on_surface_variant"],
                                max_lines=1,
                            ),
                            ft.Text(
                                _fmt_moeda(saldo_atual, ocultar_valores),
                                size=25,
                                weight=ft.FontWeight.BOLD,
                                color=cor_saldo,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                linha_fluxo,
                                size=11.5,
                                color=tk["on_surface_variant"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                    ),
                    # Rodapé completo (sem corte): pílula vinculados + Transferir + Ver extrato ›
                    ft.Container(
                        data=f"conta_footer_{cid}",
                        border=ft.Border(top=ft.BorderSide(1, tk["outline"])),
                        padding=pad(top=9),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=6,
                            controls=[
                                pilula_vinculados,
                                ft.Row(
                                    spacing=8,
                                    tight=True,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[link_transferir, link_extrato],
                                ),
                            ],
                        ),
                    ),
                ],
            ),
        )

    bank_carousel_ref: MobileBankCarousel | None = None
    if is_loading:
        corpo_contas: ft.Control = ft.Container(
            height=218.0,
            bgcolor=tk["surface_container"],
            border_radius=RADIUS_LG,
            border=borda(1, tk["outline"]),
            padding=pad(all_=16),
            content=ft.Column(
                spacing=14,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    skeleton_box(tk, width=140, height=20, border_radius=RADIUS_SM, is_dark=dark_mode),
                    skeleton_box(tk, width=130, height=28, border_radius=RADIUS_SM, is_dark=dark_mode),
                    skeleton_box(tk, width=200, height=16, border_radius=RADIUS_SM, is_dark=dark_mode),
                ],
            ),
        )
    elif not contas_validas:
        corpo_contas = ft.Container(
            data="empty_contas",
            bgcolor=tk["surface_container"],
            border_radius=RADIUS_LG,
            border=borda(1, tk["outline"]),
            shadow=sombra,
            padding=pad(all_=24),
            alignment=ft.Alignment(0, 0),
            content=ft.Column(
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=10,
                tight=True,
                controls=[
                    ft.Icon(ft.Icons.ACCOUNT_BALANCE_OUTLINED, size=36, color=tk["on_surface_variant"]),
                    ft.Text(
                        "Nenhuma conta bancária cadastrada",
                        size=14.5,
                        weight=ft.FontWeight.W_600,
                        color=tk["on_surface"],
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ft.Text(
                        "Adicione suas contas correntes, poupança ou carteira para consolidar seu saldo.",
                        size=12,
                        color=tk["on_surface_variant"],
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ft.Container(
                        height=36,
                        padding=pad(h=16, v=0),
                        bgcolor=EMERALD_SOLID_BG,
                        border_radius=RADIUS_MD,
                        alignment=ft.Alignment(0, 0),
                        ink=callable(on_nova_conta),
                        on_click=(lambda _: on_nova_conta()) if callable(on_nova_conta) else None,
                        content=ft.Row(
                            spacing=6,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(ft.Icons.ADD_ROUNDED, size=16, color=EMERALD_SOLID_FG),
                                ft.Text(
                                    "Criar primeira conta",
                                    size=12.5,
                                    weight=ft.FontWeight.W_600,
                                    color=EMERALD_SOLID_FG,
                                ),
                            ],
                        ),
                    ),
                ],
            ),
        )
    else:
        cards_contas = [_build_mobile_conta_card(c) for c in contas_validas]
        bank_carousel_ref = MobileBankCarousel(
            cards_contas,
            viewport_width=vw_mobile,
            card_height=218.0,
            card_width_ratio=0.88,
            gap=12.0,
            is_dark=dark_mode,
        )
        corpo_contas = bank_carousel_ref.control

    qtd_contas = len(contas_validas)
    header_contas = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=GUTTER_SM,
        controls=[
            ft.Row(
                spacing=GUTTER_SM,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.ACCOUNT_BALANCE_OUTLINED, size=18, color=tk["on_surface_variant"]),
                    ft.Text(
                        "Contas Bancárias",
                        size=15.5,
                        weight=ft.FontWeight.W_600,
                        color=tk["on_surface"],
                    ),
                    ft.Container(
                        padding=pad(h=7, v=2),
                        border_radius=RADIUS_FULL,
                        bgcolor=tk["surface_container"],
                        border=borda(1, tk["outline"]),
                        content=ft.Text(
                            str(qtd_contas),
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=tk["on_surface_variant"],
                        ),
                    ),
                ],
            ),
            ft.Container(
                data="btn_nova_conta",
                height=32,
                padding=pad(h=10, v=0),
                bgcolor=tk["surface_container"],
                border=borda(1, tk["outline"]),
                border_radius=10,
                alignment=ft.Alignment(0, 0),
                ink=callable(on_nova_conta),
                on_click=(lambda _: on_nova_conta()) if callable(on_nova_conta) else None,
                content=ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.ADD_ROUNDED, size=15, color=tk["on_surface_variant"]),
                        ft.Text(
                            "Conta",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=tk["on_surface"],
                        ),
                    ],
                ),
            ),
        ],
    )

    secao_contas = ft.Column(
        data="secao_contas_bancarias",
        spacing=GUTTER_MD,
        controls=[header_contas, corpo_contas],
    )

    # ── 3. SEÇÃO 2 — CARTÕES DE CRÉDITO (LISTA VERTICAL EMPILHADA) ───────────
    aba_norm = str(aba_cartoes or "todos").strip().lower()
    if aba_norm not in ("todos", "abertas", "fechadas"):
        aba_norm = "todos"

    cartoes_filtrados = _filtrar_cartoes_mobile(
        cartoes_validos,
        faturas_validas,
        aba_norm,
        mes=m_ativo,
        ano=a_ativo,
        resumo_cartoes=resumo_cartoes,
        conta_id_filtro=conta_filtro_id,
    )

    melhor_cartao, melhor_info = (
        calcular_melhor_cartao(cartoes_validos, ref_hoje) if cartoes_validos else (None, None)
    )
    melhor_cartao_id = (
        str(melhor_cartao.get("id") or "") if isinstance(melhor_cartao, dict) else ""
    )

    if melhor_cartao_id:
        cartoes_ordenados = sorted(
            cartoes_filtrados,
            key=lambda c: (0 if str(c.get("id") or "") == melhor_cartao_id else 1),
        )
    else:
        cartoes_ordenados = list(cartoes_filtrados)

    def _build_mobile_credit_card(cartao: dict) -> ft.Container:
        cid = str(cartao.get("id") or "")
        nome = str(cartao.get("nome") or "Novo Cartão").strip() or "Novo Cartão"
        ultimos = sanitize_ultimos_digitos(cartao.get("ultimos_digitos"))
        bandeira = cartao.get("bandeira")
        dia_venc = _safe_day(cartao.get("dia_vencimento"), 10)

        fat_info = _resolver_fatura_cartao_no_mes(
            cartao, faturas_validas, resumo_cartoes, m_ativo, a_ativo
        )
        valor_fatura = _safe_float(fat_info.get("valor_total"), 0.0)

        limite_total = max(0.0, _safe_float(cartao.get("limite_total"), 0.0))
        if "limite_disponivel" in cartao and cartao.get("limite_disponivel") is not None:
            limite_disponivel_c = _safe_float(cartao.get("limite_disponivel"), limite_total)
        else:
            limite_disponivel_c = limite_total

        if limite_total > 0.0:
            usado = max(0.0, limite_total - limite_disponivel_c)
            uso_ratio = max(0.0, min(1.0, usado / limite_total))
        else:
            uso_ratio = 0.0

        gradient_colors = resolve_card_gradient_colors(cartao)
        fg = get_card_foreground_colors(gradient_colors)

        if uso_ratio >= 0.85:
            bar_color = "#DC2626" if fg["is_light"] else "#FCA5A5"
        elif uso_ratio >= 0.60:
            bar_color = "#D97706" if fg["is_light"] else "#FCD34D"
        else:
            bar_color = fg["progress"]

        c_conta_id = _get_cartao_conta_id(cartao)
        conta_obj = contas_por_id.get(c_conta_id)
        conta_nome = (
            str(conta_obj.get("nome"))
            if isinstance(conta_obj, dict) and conta_obj.get("nome")
            else cartao.get("conta_nome")
        )
        is_best = bool(cid and cid == melhor_cartao_id)

        urg = calcular_urgencia_vencimento(
            cartao,
            fat_info,
            mes=m_ativo,
            ano=a_ativo,
            hoje=ref_hoje,
        )
        status_urg = urg["status_urgencia"]
        dias_rest = urg["dias_restantes"]

        pill_text = _format_mobile_card_pill(
            is_best_card=is_best,
            conta_nome=conta_nome,
            dia_vencimento=dia_venc,
        )
        if status_urg == "vencida":
            pill_bg = "#EF4444,0.22" if fg["is_light"] else "#EF4444,0.30"
            pill_border = "#DC2626,0.68" if fg["is_light"] else "#F87171,0.75"
            pill_fg = "#7F1D1D" if fg["is_light"] else "#FEE2E2"
            pill_tooltip = (
                f"Fatura vencida há {abs(dias_rest)} dia(s)"
                if isinstance(dias_rest, int)
                else "Fatura vencida"
            )
        elif status_urg == "proximo":
            pill_bg = "#F59E0B,0.22" if fg["is_light"] else "#F59E0B,0.26"
            pill_border = "#D97706,0.68" if fg["is_light"] else "#FBBF24,0.72"
            pill_fg = "#78350F" if fg["is_light"] else "#FEF3C7"
            pill_tooltip = (
                "Fatura vence hoje"
                if dias_rest == 0
                else f"Fatura vence em {dias_rest} dia(s)"
            )
        else:
            pill_bg = fg["pill_bg"]
            pill_border = fg["pill_border"]
            pill_fg = fg["primary"]
            pill_tooltip = None

        # Topo: Chip EMV + Contactless discreto + Nome/4 dígitos | Bandeira + menu •••
        name_controls: list[ft.Control] = [
            ft.Text(
                nome,
                size=14.5,
                weight=ft.FontWeight.W_600,
                color=fg["primary"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        ]
        if ultimos:
            name_controls.append(
                ft.Text(
                    f"•••• {ultimos}",
                    size=10.5,
                    weight=ft.FontWeight.W_600,
                    color=fg["secondary"],
                    max_lines=1,
                )
            )

        contactless_icon = getattr(ft.Icons, "CONTACTLESS_OUTLINED", ft.Icons.WIFI)
        contactless_color = "#0F172A,0.45" if fg["is_light"] else "#FFFFFF,0.50"

        top_right_controls: list[ft.Control] = []
        bandeira_w = _build_bandeira_widget(bandeira, fg)
        if bandeira_w is not None:
            top_right_controls.append(bandeira_w)

        menu_cartao_items: list[ft.PopupMenuItem] = []
        if callable(on_click_cartao):
            menu_cartao_items.append(
                ft.PopupMenuItem(
                    content=ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.RECEIPT_LONG_ROUNDED, size=16),
                            ft.Text("Abrir Fatura", size=13),
                        ],
                    ),
                    on_click=lambda _, c=cartao: on_click_cartao(c),
                )
            )
        if callable(on_lancar_despesa_cartao):
            menu_cartao_items.append(
                ft.PopupMenuItem(
                    content=ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.ADD_CARD_ROUNDED, size=16),
                            ft.Text("Lançar Despesa", size=13),
                        ],
                    ),
                    on_click=lambda _, c=cartao: on_lancar_despesa_cartao(c),
                )
            )
        if callable(on_editar_cartao):
            menu_cartao_items.append(
                ft.PopupMenuItem(
                    content=ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.EDIT_ROUNDED, size=16),
                            ft.Text("Editar Cartão", size=13),
                        ],
                    ),
                    on_click=lambda _, c=cartao: on_editar_cartao(c),
                )
            )
        if callable(on_excluir_cartao):
            menu_cartao_items.append(
                ft.PopupMenuItem(
                    content=ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.DELETE_OUTLINE_ROUNDED, size=16, color=tk["error"]),
                            ft.Text("Excluir Cartão", size=13, color=tk["error"]),
                        ],
                    ),
                    on_click=lambda _, c=cartao: on_excluir_cartao(c),
                )
            )
        if menu_cartao_items:
            top_right_controls.append(
                ft.PopupMenuButton(
                    icon=ft.Icons.MORE_HORIZ_ROUNDED,
                    icon_size=18,
                    icon_color=T.cor_com_opacidade(fg["icon"], 0.80),
                    tooltip=f"Opções do cartão {nome}",
                    padding=pad(all_=2),
                    items=menu_cartao_items,
                )
            )

        top_row = ft.Row(
            spacing=6,
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Row(
                    spacing=8,
                    expand=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        _build_emv_chip(fg),
                        ft.Icon(contactless_icon, size=15, color=contactless_color),
                        ft.Column(
                            spacing=1,
                            tight=True,
                            expand=True,
                            controls=name_controls,
                        ),
                    ],
                ),
                ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=top_right_controls,
                ),
            ],
        )

        # Meio: FATURA ATUAL + valor à esquerda | Pílula translúcida (com destaque de urgência) à direita
        middle_row = ft.Row(
            spacing=8,
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.END,
            controls=[
                ft.Column(
                    spacing=1,
                    tight=True,
                    expand=True,
                    controls=[
                        ft.Text(
                            "FATURA ATUAL",
                            size=10,
                            weight=ft.FontWeight.W_600,
                            color=fg["muted"],
                            max_lines=1,
                        ),
                        ft.Text(
                            _fmt_moeda(valor_fatura, ocultar_valores),
                            size=20,
                            weight=ft.FontWeight.W_700,
                            color=fg["primary"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ],
                ),
                ft.Container(
                    data=f"cartao_pill_{cid}",
                    padding=pad(h=9, v=3),
                    border_radius=RADIUS_FULL,
                    bgcolor=pill_bg,
                    border=borda(1, pill_border),
                    tooltip=pill_tooltip,
                    content=ft.Text(
                        pill_text,
                        size=10.5,
                        weight=ft.FontWeight.W_600,
                        color=pill_fg,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ),
            ],
        )

        # Barra de limite clamped em [0.0, 1.0] + Disp / Limite
        limit_section = ft.Column(
            spacing=5,
            tight=True,
            controls=[
                ft.ProgressBar(
                    value=uso_ratio,
                    bar_height=5,
                    color=bar_color,
                    bgcolor=fg["track_bg"],
                    border_radius=RADIUS_FULL,
                ),
                ft.Row(
                    spacing=6,
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            f"Disp. {_fmt_moeda(limite_disponivel_c, ocultar_valores)}",
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=fg["secondary"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        ft.Text(
                            f"Limite {_fmt_moeda(limite_total, ocultar_valores)}",
                            size=11,
                            weight=ft.FontWeight.W_500,
                            color=fg["muted"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ],
                ),
            ],
        )

        # Rodapé integrado dentro do cartão (divisor translúcido 12%): Ver fatura › | + Lançar despesa
        divider_color = "#0F172A,0.12" if fg["is_light"] else "#FFFFFF,0.14"
        action_btn_bg = "#0F172A,0.12" if fg["is_light"] else "#FFFFFF,0.15"
        action_btn_border = "#0F172A,0.20" if fg["is_light"] else "#FFFFFF,0.22"

        footer_row = ft.Container(
            border=ft.Border(top=ft.BorderSide(1, divider_color)),
            padding=pad(top=10),
            content=ft.Row(
                spacing=8,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        data=f"cartao_fatura_{cid}",
                        padding=pad(h=2, v=2),
                        border_radius=RADIUS_SM,
                        ink=callable(on_click_cartao),
                        on_click=(lambda _, c=cartao: on_click_cartao(c)) if callable(on_click_cartao) else None,
                        content=ft.Text(
                            "Ver fatura ›",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=fg["primary"],
                            max_lines=1,
                        ),
                    ),
                    ft.Container(
                        data=f"cartao_lancar_despesa_{cid}",
                        padding=pad(h=10, v=5),
                        border_radius=RADIUS_SM,
                        bgcolor=action_btn_bg,
                        border=borda(1, action_btn_border),
                        ink=callable(on_lancar_despesa_cartao),
                        on_click=(
                            (lambda _, c=cartao: on_lancar_despesa_cartao(c))
                            if callable(on_lancar_despesa_cartao)
                            else None
                        ),
                        content=ft.Row(
                            spacing=4,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(ft.Icons.ADD_ROUNDED, size=14, color=fg["primary"]),
                                ft.Text(
                                    "Lançar despesa",
                                    size=11.5,
                                    weight=ft.FontWeight.W_600,
                                    color=fg["primary"],
                                    max_lines=1,
                                ),
                            ],
                        ),
                    ),
                ],
            ),
        )

        card_border_color = fg["card_border"] if fg["is_light"] else "#FFFFFF,0.15"
        click_handler = (
            (lambda _, c=cartao: on_click_cartao(c))
            if callable(on_click_cartao)
            else None
        )

        return ft.Container(
            width=None,
            height=None,
            border_radius=18,
            padding=ft.Padding.symmetric(horizontal=16, vertical=14),
            gradient=ft.LinearGradient(
                begin=ft.Alignment(-1.0, -1.0),
                end=ft.Alignment(1.0, 1.0),
                colors=gradient_colors,
            ),
            border=borda(1, card_border_color),
            shadow=_build_card_shadow(dark_mode),
            ink=click_handler is not None,
            on_click=click_handler,
            animate=ft.Animation(150, ft.AnimationCurve.EASE_OUT),
            data={
                "cartao_id": cid,
                "gradient_colors": gradient_colors,
                "is_light_fg": fg["is_light"],
                "uso_ratio": uso_ratio,
                "urgencia": status_urg,
                "is_urgente": bool(urg["is_urgente"]),
                "dias_restantes": dias_rest,
            },
            content=ft.Column(
                spacing=12,
                tight=True,
                controls=[top_row, middle_row, limit_section, footer_row],
            ),
        )

    # Cabeçalho da seção Cartões de Crédito (1 linha)
    qtd_cartoes_total = len(cartoes_validos)
    header_cartoes = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=GUTTER_SM,
        controls=[
            ft.Row(
                spacing=GUTTER_SM,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.CREDIT_CARD_OUTLINED, size=18, color=tk["on_surface_variant"]),
                    ft.Text(
                        "Cartões de Crédito",
                        size=15.5,
                        weight=ft.FontWeight.W_600,
                        color=tk["on_surface"],
                    ),
                    ft.Container(
                        padding=pad(h=7, v=2),
                        border_radius=RADIUS_FULL,
                        bgcolor=tk["surface_container"],
                        border=borda(1, tk["outline"]),
                        content=ft.Text(
                            str(qtd_cartoes_total),
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=tk["on_surface_variant"],
                        ),
                    ),
                ],
            ),
            ft.Container(
                data="btn_novo_cartao",
                height=32,
                padding=pad(h=10, v=0),
                bgcolor=EMERALD_SOLID_BG,
                border_radius=10,
                alignment=ft.Alignment(0, 0),
                ink=callable(on_novo_cartao),
                on_click=(lambda _: on_novo_cartao()) if callable(on_novo_cartao) else None,
                content=ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.ADD_ROUNDED, size=15, color=EMERALD_SOLID_FG),
                        ft.Text(
                            "Cartão",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=EMERALD_SOLID_FG,
                        ),
                    ],
                ),
            ),
        ],
    )

    # Pílulas de filtro em 1 linha + chip removível de conta vinculada
    filter_pills: list[ft.Control] = []
    for tab_key, tab_label in _ABAS_CARTOES_MOBILE:
        ativa = tab_key == aba_norm
        filter_pills.append(
            ft.Container(
                data=f"tab_cartoes_{tab_key}",
                padding=pad(h=12, v=5),
                border_radius=RADIUS_FULL,
                bgcolor=EMERALD_SOLID_BG if ativa else tk["surface_container"],
                border=None if ativa else borda(1, tk["outline"]),
                ink=callable(on_mudar_aba_cartoes),
                on_click=(lambda _, k=tab_key: on_mudar_aba_cartoes(k)) if callable(on_mudar_aba_cartoes) else None,
                content=ft.Text(
                    tab_label,
                    size=11.5,
                    weight=ft.FontWeight.W_600 if ativa else ft.FontWeight.W_500,
                    color=EMERALD_SOLID_FG if ativa else tk["on_surface_variant"],
                    max_lines=1,
                ),
            )
        )

    if conta_filtro_id:
        conta_filt_obj = contas_por_id.get(str(conta_filtro_id))
        nome_c_filt = (
            str(conta_filt_obj.get("nome") or "Conta")
            if isinstance(conta_filt_obj, dict)
            else "Conta"
        )
        filter_pills.append(
            ft.Container(
                data="chip_filtro_conta_ativo",
                padding=pad(h=10, v=5),
                border_radius=RADIUS_FULL,
                bgcolor=tk["primary_container"],
                border=borda(1, tk["primary"]),
                ink=callable(on_filtrar_por_conta),
                on_click=(lambda _: on_filtrar_por_conta(None)) if callable(on_filtrar_por_conta) else None,
                tooltip="Clique para limpar o filtro de banco",
                content=ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            f"Banco: {nome_c_filt} ×",
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=tk["on_primary_container"],
                            max_lines=1,
                        ),
                    ],
                ),
            )
        )

    # Row horizontal com scroll suave e ZERO filhos com expand (Regra 2 Anti-Gray-Box)
    filtros_row = ft.Row(
        wrap=False,
        scroll=ft.ScrollMode.AUTO,
        spacing=6,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=filter_pills,
    )

    controles_secao_cartoes: list[ft.Control] = [header_cartoes, filtros_row]

    # Faixa fina de 1 linha "Melhor p/ comprar hoje"
    if not is_loading and isinstance(melhor_cartao, dict) and isinstance(melhor_info, dict):
        nome_melhor = str(melhor_cartao.get("nome") or "Cartão").strip() or "Cartão"
        dias_prazo = int(melhor_info.get("dias_venc", 0) or 0)

        faixa_melhor = ft.Container(
            data="faixa_melhor_cartao",
            bgcolor=(
                T.cor_com_opacidade(tk["primary_container"], 0.65)
                if dark_mode
                else tk["primary_container"]
            ),
            border=borda(1, T.cor_com_opacidade(tk["primary"], 0.30)),
            border_radius=RADIUS_MD,
            padding=ft.Padding.symmetric(horizontal=12, vertical=8),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=GUTTER_SM,
                controls=[
                    ft.Row(
                        spacing=6,
                        expand=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.AUTO_AWESOME_ROUNDED, size=15, color=tk["primary"]),
                            ft.Text(
                                f"Melhor p/ comprar hoje: {nome_melhor}",
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=tk["on_surface"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                        ],
                    ),
                    ft.Container(
                        data="badge_melhor_cartao_prazo",
                        padding=pad(h=8, v=3),
                        border_radius=RADIUS_FULL,
                        bgcolor=EMERALD_SOLID_BG,
                        content=ft.Text(
                            f"+{dias_prazo} dias",
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=EMERALD_SOLID_FG,
                            max_lines=1,
                        ),
                    ),
                ],
            ),
        )
        controles_secao_cartoes.append(faixa_melhor)

    # Corpo da lista vertical empilhada de cartões
    if is_loading:
        corpo_cartoes: ft.Control = ft.Column(
            spacing=12,
            controls=[
                ft.Container(
                    height=196.0,
                    bgcolor=tk["surface_container"],
                    border_radius=18,
                    border=borda(1, tk["outline"]),
                    padding=pad(h=16, v=14),
                    content=ft.Column(
                        spacing=12,
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            skeleton_box(tk, width=140, height=18, border_radius=RADIUS_SM, is_dark=dark_mode),
                            skeleton_box(tk, width=110, height=22, border_radius=RADIUS_SM, is_dark=dark_mode),
                            skeleton_box(tk, width=210, height=10, border_radius=RADIUS_SM, is_dark=dark_mode),
                            skeleton_box(tk, width=180, height=16, border_radius=RADIUS_SM, is_dark=dark_mode),
                        ],
                    ),
                )
                for _ in range(2)
            ],
        )
    elif not cartoes_ordenados:
        if not cartoes_validos:
            titulo_vazio = "Nenhum cartão de crédito cadastrado"
            sub_vazio = "Cadastre seus cartões para acompanhar faturas, limites e o melhor dia de compra."
        elif conta_filtro_id and str(conta_filtro_id) in contas_por_id:
            nome_cf = str(contas_por_id[str(conta_filtro_id)].get("nome") or "esta conta")
            titulo_vazio = f"Nenhum cartão encontrado para {nome_cf}"
            sub_vazio = "Limpe o filtro de conta ou troque a aba para ver todos os seus cartões."
        else:
            titulo_vazio = "Nenhum cartão nesta aba"
            sub_vazio = "Altere o filtro para 'Todos' ou navegue para outro mês no topo."

        acoes_vazio: list[ft.Control] = []
        if not cartoes_validos:
            acoes_vazio.append(
                ft.Container(
                    height=36,
                    padding=pad(h=16, v=0),
                    bgcolor=EMERALD_SOLID_BG,
                    border_radius=RADIUS_MD,
                    alignment=ft.Alignment(0, 0),
                    ink=callable(on_novo_cartao),
                    on_click=(lambda _: on_novo_cartao()) if callable(on_novo_cartao) else None,
                    content=ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.ADD_ROUNDED, size=16, color=EMERALD_SOLID_FG),
                            ft.Text(
                                "Cadastrar primeiro cartão",
                                size=12.5,
                                weight=ft.FontWeight.W_600,
                                color=EMERALD_SOLID_FG,
                            ),
                        ],
                    ),
                )
            )
        elif conta_filtro_id and callable(on_filtrar_por_conta):
            acoes_vazio.append(
                ft.Container(
                    height=34,
                    padding=pad(h=14, v=0),
                    bgcolor=tk["surface_container_high"],
                    border=borda(1, tk["outline"]),
                    border_radius=RADIUS_MD,
                    alignment=ft.Alignment(0, 0),
                    ink=True,
                    on_click=lambda _: on_filtrar_por_conta(None),
                    content=ft.Text(
                        "Limpar filtro de banco",
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=tk["on_surface"],
                    ),
                )
            )

        corpo_cartoes = ft.Container(
            data="empty_cartoes",
            bgcolor=tk["surface_container"],
            border_radius=RADIUS_LG,
            border=borda(1, tk["outline"]),
            shadow=sombra,
            padding=pad(all_=24),
            alignment=ft.Alignment(0, 0),
            content=ft.Column(
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=10,
                tight=True,
                controls=[
                    ft.Icon(ft.Icons.CREDIT_CARD_OFF_OUTLINED, size=36, color=tk["on_surface_variant"]),
                    ft.Text(
                        titulo_vazio,
                        size=14.5,
                        weight=ft.FontWeight.W_600,
                        color=tk["on_surface"],
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ft.Text(
                        sub_vazio,
                        size=12,
                        color=tk["on_surface_variant"],
                        text_align=ft.TextAlign.CENTER,
                    ),
                    *acoes_vazio,
                ],
            ),
        )
    else:
        corpo_cartoes = ft.Column(
            data="mobile_cartoes_lista",
            spacing=12,
            controls=[_build_mobile_credit_card(c) for c in cartoes_ordenados],
        )

    controles_secao_cartoes.append(corpo_cartoes)

    secao_cartoes = ft.Column(
        data="secao_cartoes_credito",
        spacing=GUTTER_MD,
        controls=controles_secao_cartoes,
    )

    root_col = ft.Column(
        data="contas_cartoes_mobile_root",
        spacing=16,
        controls=[
            kpis_grid,
            secao_contas,
            secao_cartoes,
            ft.Container(data="mobile_bottom_spacer", height=safe_bottom_pad),
        ],
    )
    root_col._bundle_contas = bank_carousel_ref
    root_col._bundle_cartoes = None
    return root_col
