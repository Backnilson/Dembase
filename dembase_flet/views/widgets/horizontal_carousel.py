"""
=============================================================================
DemBase v3 — views/widgets/horizontal_carousel.py  (Flet 1.0.1)
Componente reutilizável de trilha horizontal com:
  - Conversão de Roda do Mouse (Vertical -> Horizontal) via GestureDetector
  - Setas discretas < > para avançar/voltar 1 card/coluna por clique
  - Suporte nativo a drag/touch via ListView(horizontal=True)
  - Helper de grade em colunas de 2 (3x2 até 6 cartões; 4ª+ coluna para 7+;
    1 linha limpa sem buraco embaixo quando <= 3 cartões)
  - Blindagem total Anti-Gray-Box (height/width explícitos e finitos,
    zero expand=True dentro de scroll vertical, zero None em controls)
=============================================================================
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable

import flet as ft

from core import theme as T


def _finite_dim(value: float | int | None, fallback: float) -> float:
    """Garante dimensão numérica finita e estritamente positiva."""
    try:
        v = float(value)
        if math.isfinite(v) and v > 0:
            return v
    except (TypeError, ValueError):
        pass
    return float(fallback)


def _finite_non_neg(value: float | int | None, fallback: float = 0.0) -> float:
    """Garante espaçamento/margem finito e não-negativo."""
    try:
        v = float(value)
        if math.isfinite(v) and v >= 0:
            return v
    except (TypeError, ValueError):
        pass
    return float(fallback)


def group_items_into_columns(
    items: list[ft.Control],
    item_width: float,
    item_height: float,
    rows_per_column: int = 2,
    row_spacing: float = 16.0,
    single_row_threshold: int = 3,
) -> tuple[list[ft.Control], float]:
    """
    Agrupa cards em colunas para a trilha horizontal de cartões:
      - <= single_row_threshold (padrão 3): renderiza 1 única linha limpa
        (sem espaço vazio embaixo), altura = item_height.
      - 4 a 6 itens: distribui em 3 colunas x 2 linhas (ordem leitura horizontal:
        itens 0,1,2 na linha superior e 3,4,5 na linha inferior).
      - 7+ itens: mantém as 3 primeiras colunas 3x2 e cria 4ª+ colunas à direita
        agrupadas de 2 em 2 (ativando overflow horizontal).

    Retorna `(colunas, altura_total_finita)`.
    """
    clean_items = [ctrl for ctrl in (items or []) if ctrl is not None]
    w = _finite_dim(item_width, 356.0)
    h = _finite_dim(item_height, 198.0)
    gap = _finite_non_neg(row_spacing, 16.0)
    rows = max(1, int(rows_per_column or 2))
    threshold = max(1, int(single_row_threshold or 3))

    if not clean_items:
        return [], h

    # 1 linha limpa quando <= threshold (ex.: 1, 2 ou 3 cartões)
    if len(clean_items) <= threshold or rows == 1:
        wrapped = [
            ft.Container(width=w, height=h, content=item)
            for item in clean_items
        ]
        return wrapped, h

    # 4+ itens: preenche a viewport inicial (threshold x rows) por linha
    # e agrupa excedentes (7+) em novas colunas à direita.
    total_height = (h * rows) + (gap * (rows - 1))
    initial_cap = threshold * rows
    buckets: list[list[ft.Control]] = [[] for _ in range(threshold)]

    first_batch = clean_items[:initial_cap]
    for idx, item in enumerate(first_batch):
        col_idx = idx % threshold
        buckets[col_idx].append(item)

    extra_batch = clean_items[initial_cap:]
    for start in range(0, len(extra_batch), rows):
        buckets.append(extra_batch[start : start + rows])

    columns: list[ft.Control] = []
    for col_items in buckets:
        if not col_items:
            continue
        col_controls = [
            ft.Container(width=w, height=h, content=item)
            for item in col_items
        ]
        columns.append(
            ft.Container(
                width=w,
                height=total_height,
                content=ft.Column(
                    spacing=gap,
                    tight=True,
                    controls=col_controls,
                ),
            )
        )

    return columns, total_height


@dataclass
class HorizontalCarouselBundle:
    """
    Pacote retornado por `create_horizontal_carousel` permitindo posicionar
    as setas `< >` (`nav_controls`) diretamente no cabeçalho da seção e a
    trilha (`track`) abaixo (inclusive com banner intermediário).
    """
    track: ft.Control
    nav_controls: ft.Row
    scroller: ft.Control
    has_overflow: bool
    item_count: int
    visible_capacity: int
    scroll_prev: Callable
    scroll_next: Callable


def create_horizontal_carousel(
    items: list[ft.Control],
    *,
    height: float,
    item_width: float = 360.0,
    spacing: float = 16.0,
    visible_capacity: int = 3,
    is_dark: bool | None = None,
    scroll_step: float | None = None,
    wheel_multiplier: float = 1.0,
    wrap_items_with_width: bool = False,
) -> HorizontalCarouselBundle:
    """
    Cria uma trilha horizontal blindada (Flet 1.0.1) com:
      - `height` explícito e finito (Anti-Gray-Box).
      - Conversão de roda do mouse vertical -> horizontal via `ft.GestureDetector(on_scroll=...)`
        + `await scroller.scroll_to(delta=..., duration=150, curve=ft.AnimationCurve.EASE_OUT)`
        SOMENTE quando `has_overflow` for True (`len(items) > visible_capacity`).
      - Quando `has_overflow` for False: não intercepta scroll vertical da página
        e oculta as setas `< >`.
    """
    clean_items = [ctrl for ctrl in (items or []) if ctrl is not None]
    track_h = _finite_dim(height, 200.0)
    card_w = _finite_dim(item_width, 360.0)
    gap = _finite_non_neg(spacing, 16.0)
    cap = max(1, int(visible_capacity or 3))
    step_px = _finite_dim(scroll_step, card_w + gap)
    wheel_mult = _finite_dim(wheel_multiplier, 1.0)

    tokens = T.get_desktop_tokens(T.IS_DARK if is_dark is None else is_dark)

    if wrap_items_with_width:
        rendered_items: list[ft.Control] = [
            ft.Container(width=card_w, height=track_h, content=item)
            for item in clean_items
        ]
    else:
        rendered_items = clean_items

    has_overflow = len(rendered_items) > cap

    # Estado local de rolagem para limites e estado visual das setas
    scroll_state = {
        "pixels": 0.0,
        "max_extent": max(0.0, (len(rendered_items) - cap) * (card_w + gap)),
    }

    btn_prev_ref: list[ft.Container] = []
    btn_next_ref: list[ft.Container] = []

    def _refresh_arrow_styles() -> None:
        if not has_overflow or not btn_prev_ref or not btn_next_ref:
            return
        at_start = scroll_state["pixels"] <= 1.0
        at_end = (
            scroll_state["max_extent"] > 0
            and scroll_state["pixels"] >= (scroll_state["max_extent"] - 1.0)
        )
        btn_prev_ref[0].opacity = 0.42 if at_start else 1.0
        btn_next_ref[0].opacity = 0.42 if at_end else 1.0
        for btn in (btn_prev_ref[0], btn_next_ref[0]):
            try:
                btn.update()
            except Exception:
                pass

    def _on_track_scroll(e: ft.OnScrollEvent) -> None:
        pixels = getattr(e, "pixels", None)
        max_ext = getattr(e, "max_scroll_extent", None)
        if isinstance(pixels, (int, float)) and math.isfinite(pixels):
            scroll_state["pixels"] = max(0.0, float(pixels))
        if isinstance(max_ext, (int, float)) and math.isfinite(max_ext) and max_ext >= 0:
            scroll_state["max_extent"] = float(max_ext)
        _refresh_arrow_styles()

    scroller = ft.ListView(
        horizontal=True,
        height=track_h,
        spacing=gap,
        controls=rendered_items,
        on_scroll=_on_track_scroll if has_overflow else None,
    )

    async def _scroll_by(delta: float, duration_ms: int = 150) -> None:
        if not has_overflow or not math.isfinite(delta) or abs(delta) < 0.5:
            return
        cur = scroll_state["pixels"]
        max_ext = scroll_state["max_extent"]
        if max_ext > 0:
            target = max(0.0, min(max_ext, cur + delta))
            eff_delta = target - cur
            if abs(eff_delta) < 0.5:
                return
            scroll_state["pixels"] = target
        else:
            eff_delta = delta
            scroll_state["pixels"] = max(0.0, cur + eff_delta)

        try:
            await scroller.scroll_to(
                delta=eff_delta,
                duration=duration_ms,
                curve=ft.AnimationCurve.EASE_OUT,
            )
        except Exception:
            pass
        _refresh_arrow_styles()

    async def _on_wheel_scroll(e: ft.ScrollEvent) -> None:
        if not has_overflow:
            return
        scroll_delta = getattr(e, "scroll_delta", None)
        if scroll_delta is not None:
            dy = float(getattr(scroll_delta, "y", 0.0) or 0.0)
            dx = float(getattr(scroll_delta, "x", 0.0) or 0.0)
        else:
            dy = float(getattr(e, "scroll_delta_y", 0.0) or 0.0)
            dx = float(getattr(e, "scroll_delta_x", 0.0) or 0.0)

        raw_delta = dy if abs(dy) >= abs(dx) else dx
        if not math.isfinite(raw_delta) or abs(raw_delta) < 0.5:
            return
        await _scroll_by(raw_delta * wheel_mult, duration_ms=150)

    async def _scroll_prev(_=None) -> None:
        await _scroll_by(-step_px, duration_ms=180)

    async def _scroll_next(_=None) -> None:
        await _scroll_by(step_px, duration_ms=180)

    def _build_arrow_button(icon_name, tooltip: str, handler) -> ft.Container:
        return ft.Container(
            width=32,
            height=32,
            border_radius=8,
            bgcolor=tokens["surface_container"],
            border=T.borda(1, tokens["outline"]),
            alignment=T.centro(),
            tooltip=tooltip,
            ink=True,
            on_click=handler,
            content=ft.Icon(
                icon_name,
                size=18,
                color=tokens["on_surface_variant"],
            ),
        )

    btn_prev = _build_arrow_button(
        ft.Icons.CHEVRON_LEFT_ROUNDED,
        "Rolar para a esquerda",
        _scroll_prev,
    )
    btn_next = _build_arrow_button(
        ft.Icons.CHEVRON_RIGHT_ROUNDED,
        "Rolar para a direita",
        _scroll_next,
    )
    btn_prev.opacity = 0.42  # inicia no começo da trilha
    btn_prev_ref.append(btn_prev)
    btn_next_ref.append(btn_next)

    nav_controls = ft.Row(
        spacing=6,
        tight=True,
        visible=has_overflow,
        controls=[btn_prev, btn_next],
    )

    if has_overflow:
        inner_track: ft.Control = ft.GestureDetector(
            on_scroll=_on_wheel_scroll,
            content=scroller,
        )
    else:
        inner_track = scroller

    track = ft.Container(
        height=track_h,
        content=inner_track,
        data={
            "has_overflow": has_overflow,
            "item_count": len(rendered_items),
            "visible_capacity": cap,
            "height": track_h,
        },
    )

    return HorizontalCarouselBundle(
        track=track,
        nav_controls=nav_controls,
        scroller=scroller,
        has_overflow=has_overflow,
        item_count=len(rendered_items),
        visible_capacity=cap,
        scroll_prev=_scroll_prev,
        scroll_next=_scroll_next,
    )
