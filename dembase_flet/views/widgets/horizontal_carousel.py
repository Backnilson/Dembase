"""
=============================================================================
DemBase v3 — views/widgets/horizontal_carousel.py  (Flet 1.0.1)
Carrossel Paginado Limpo (ZERO `on_scroll` / ZERO conflito de scroll duplo):
  - Contas (`items_per_page=3, columns_per_row=3`): 1 linha `Row(wrap=False)`
    com 3 colunas proporcionais `expand=1` (100% da largura, zero cortes!).
  - Cartões (`items_per_page=6, columns_per_row=3`): grade 3x2 proporcional;
    páginas com <= 3 cartões renderizam apenas 1 linha limpa (zero buraco!).
  - Quando `total_pages <= 1`: `has_overflow=False`, sem setas nem bolinhas.
  - Quando `total_pages > 1` (4+ contas ou 7+ cartões): exibe indicadores `• •`
    clicáveis + setas `< >` no `nav_controls` e arraste horizontal
    (`ft.GestureDetector(on_horizontal_drag_end=...)`) — ZERO `on_scroll`!
  - Blindagem total Anti-Gray-Box e ZERO literais hex de 8 dígitos.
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


@dataclass
class PaginatedCarouselBundle:
    """
    Pacote retornado por `create_paginated_carousel`:
      - `track`: viewport da página ativa (altura finita, `GestureDetector(on_horizontal_drag_end=...)`
        quando `total_pages > 1`, ZERO `on_scroll`).
      - `nav_controls`: bolinhas `• •` + setas `< >` (oculto quando `total_pages <= 1`).
      - `has_overflow`: True quando `total_pages > 1`.
      - `total_pages` / `page_count`: número total de páginas.
      - `current_page`: índice dinâmico (0-based) da página ativa.
      - `go_to_page(idx)`, `prev_page()`, `next_page()`: navegação funcional.
    """
    track: ft.Control
    nav_controls: ft.Row
    has_overflow: bool
    total_pages: int
    page_count: int
    item_count: int
    items_per_page: int
    _state: dict
    go_to_page: Callable[[int], int]
    prev_page: Callable[..., int]
    next_page: Callable[..., int]
    get_page_items: Callable[[int | None], list[ft.Control]]

    @property
    def current_page(self) -> int:
        return int(self._state.get("page", 0))


# Alias de compatibilidade
HorizontalCarouselBundle = PaginatedCarouselBundle


def create_paginated_carousel(
    items: list[ft.Control],
    *,
    items_per_page: int = 3,
    columns_per_row: int = 3,
    row_height: float | None = None,
    row_spacing: float = 14.0,
    col_spacing: float = 14.0,
    is_dark: bool | None = None,
    initial_page: int = 0,
    on_page_change: Callable[[int], None] | None = None,
) -> PaginatedCarouselBundle:
    """
    Cria um carrossel paginado proporcional (Flet 1.0.1) sem conflito de scroll:
      - Cada linha usa `ft.Row(wrap=False, spacing=col_spacing)` com slots
        `ft.Container(expand=1, height=row_height)`.
      - Slots faltantes na última linha são preenchidos com `ft.Container(expand=1)`
        vazio para manter proporção exata de `1 / columns_per_row`.
      - Páginas com `<= columns_per_row` itens renderizam SOMENTE 1 linha
        (sem buraco vazio embaixo).
      - Navegação por setas `< >`, indicadores clicáveis `• •` e arraste horizontal
        (`on_horizontal_drag_end`) quando `total_pages > 1`. ZERO `on_scroll`.
    """
    clean_items = [ctrl for ctrl in (items or []) if ctrl is not None]
    per_page = max(1, int(items_per_page or 3))
    cols = max(1, int(columns_per_row or 3))
    r_height = _finite_dim(row_height, 172.0) if row_height is not None else None
    r_gap = _finite_non_neg(row_spacing, 14.0)
    c_gap = _finite_non_neg(col_spacing, 14.0)

    tokens = T.get_desktop_tokens(T.IS_DARK if is_dark is None else is_dark)

    total_pages = max(1, math.ceil(len(clean_items) / per_page)) if clean_items else 1
    has_overflow = total_pages > 1
    init_page = max(0, min(total_pages - 1, int(initial_page or 0)))

    state = {"page": init_page}

    def _slice_page(page_idx: int | None = None) -> list[ft.Control]:
        idx = state["page"] if page_idx is None else max(0, min(total_pages - 1, int(page_idx)))
        start = idx * per_page
        return clean_items[start : start + per_page]

    def _build_page_view(page_idx: int) -> tuple[ft.Control, float | None, int]:
        page_items = _slice_page(page_idx)
        if not page_items:
            return ft.Container(height=r_height), r_height, 0

        rows_controls: list[ft.Control] = []
        for start in range(0, len(page_items), cols):
            chunk = page_items[start : start + cols]
            row_slots: list[ft.Control] = [
                ft.Container(expand=1, height=r_height, content=item)
                for item in chunk
            ]
            # Completa slots faltantes para manter proporção exata de 1/cols
            while len(row_slots) < cols:
                row_slots.append(ft.Container(expand=1, height=r_height))

            rows_controls.append(
                ft.Row(
                    wrap=False,
                    spacing=c_gap,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                    controls=row_slots,
                )
            )

        num_rows = len(rows_controls)
        total_h = (
            (num_rows * r_height) + (max(0, num_rows - 1) * r_gap)
            if r_height is not None
            else None
        )
        content = (
            rows_controls[0]
            if num_rows == 1
            else ft.Column(spacing=r_gap, tight=True, controls=rows_controls)
        )
        return content, total_h, num_rows

    init_content, init_h, init_rows = _build_page_view(init_page)
    viewport = ft.Container(
        height=init_h,
        content=init_content,
        animate=ft.Animation(180, ft.AnimationCurve.EASE_OUT),
    )

    dots_row = ft.Row(
        spacing=5,
        tight=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[],
    )

    btn_prev_ref: list[ft.Container] = []
    btn_next_ref: list[ft.Container] = []

    def _refresh_nav_visuals(call_update: bool = False) -> None:
        if not has_overflow:
            return
        cur = state["page"]
        at_start = cur <= 0
        at_end = cur >= (total_pages - 1)

        if btn_prev_ref:
            btn_prev_ref[0].opacity = 0.42 if at_start else 1.0
            btn_prev_ref[0].disabled = at_start
        if btn_next_ref:
            btn_next_ref[0].opacity = 0.42 if at_end else 1.0
            btn_next_ref[0].disabled = at_end

        dots_row.controls = [
            ft.Container(
                width=16 if i == cur else 6,
                height=6,
                border_radius=999,
                bgcolor=tokens["primary"] if i == cur else tokens["outline_variant"],
                tooltip=f"Página {i + 1} de {total_pages}",
                ink=True,
                on_click=lambda _, target=i: go_to_page(target),
                animate=ft.Animation(150, ft.AnimationCurve.EASE_OUT),
            )
            for i in range(total_pages)
        ]

        if call_update:
            for ctrl in (dots_row, *(btn_prev_ref[:1]), *(btn_next_ref[:1])):
                try:
                    ctrl.update()
                except Exception:
                    pass

    def go_to_page(page_idx: int) -> int:
        clamped = max(0, min(total_pages - 1, int(page_idx)))
        if clamped == state["page"] and viewport.content is not None:
            return clamped
        state["page"] = clamped
        new_content, new_h, new_rows = _build_page_view(clamped)
        viewport.content = new_content
        viewport.height = new_h
        track_container.height = new_h
        track_container.data = {
            "has_overflow": has_overflow,
            "total_pages": total_pages,
            "current_page": clamped,
            "rows_on_page": new_rows,
            "item_count": len(clean_items),
            "items_per_page": per_page,
            "height": new_h,
        }
        _refresh_nav_visuals(call_update=True)
        for ctrl in (viewport, track_container):
            try:
                ctrl.update()
            except Exception:
                pass
        if on_page_change is not None:
            try:
                on_page_change(clamped)
            except Exception:
                pass
        return clamped

    def prev_page(_=None) -> int:
        return go_to_page(state["page"] - 1)

    def next_page(_=None) -> int:
        return go_to_page(state["page"] + 1)

    def _on_horizontal_drag_end(e: ft.DragEndEvent) -> None:
        if not has_overflow:
            return
        pv = getattr(e, "primary_velocity", None)
        if pv is None:
            vel = getattr(e, "velocity", None)
            pv = getattr(vel, "x", 0.0) if vel is not None else 0.0
        try:
            vx = float(pv or 0.0)
        except (TypeError, ValueError):
            vx = 0.0
        if not math.isfinite(vx):
            return
        if vx < -120.0:
            next_page()
        elif vx > 120.0:
            prev_page()

    def _build_arrow_button(icon_name, tooltip: str, handler) -> ft.Container:
        return ft.Container(
            width=30,
            height=30,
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

    if has_overflow:
        btn_prev = _build_arrow_button(
            ft.Icons.CHEVRON_LEFT_ROUNDED,
            "Página anterior",
            prev_page,
        )
        btn_next = _build_arrow_button(
            ft.Icons.CHEVRON_RIGHT_ROUNDED,
            "Próxima página",
            next_page,
        )
        btn_prev_ref.append(btn_prev)
        btn_next_ref.append(btn_next)
        _refresh_nav_visuals(call_update=False)

        nav_controls = ft.Row(
            spacing=8,
            tight=True,
            visible=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[dots_row, btn_prev, btn_next],
        )

        # Arraste horizontal entre páginas — ZERO `on_scroll`!
        inner_track: ft.Control = ft.GestureDetector(
            on_horizontal_drag_end=_on_horizontal_drag_end,
            content=viewport,
        )
    else:
        nav_controls = ft.Row(
            spacing=6,
            tight=True,
            visible=False,
            controls=[],
        )
        inner_track = viewport

    track_container = ft.Container(
        height=init_h,
        content=inner_track,
        data={
            "has_overflow": has_overflow,
            "total_pages": total_pages,
            "current_page": init_page,
            "rows_on_page": init_rows,
            "item_count": len(clean_items),
            "items_per_page": per_page,
            "height": init_h,
        },
    )

    return PaginatedCarouselBundle(
        track=track_container,
        nav_controls=nav_controls,
        has_overflow=has_overflow,
        total_pages=total_pages,
        page_count=total_pages,
        item_count=len(clean_items),
        items_per_page=per_page,
        _state=state,
        go_to_page=go_to_page,
        prev_page=prev_page,
        next_page=next_page,
        get_page_items=_slice_page,
    )


def group_items_into_columns(
    items: list[ft.Control],
    item_width: float = 320.0,
    item_height: float = 172.0,
    rows_per_column: int = 2,
    row_spacing: float = 14.0,
    single_row_threshold: int = 3,
) -> tuple[list[ft.Control], float]:
    """
    Helper de compatibilidade para agrupamento em colunas de 2 linhas.
    Mantido para retrocompatibilidade com imports existentes.
    """
    clean_items = [ctrl for ctrl in (items or []) if ctrl is not None]
    h = _finite_dim(item_height, 172.0)
    gap = _finite_non_neg(row_spacing, 14.0)
    rows = max(1, int(rows_per_column or 2))
    threshold = max(1, int(single_row_threshold or 3))

    if not clean_items:
        return [], h

    if len(clean_items) <= threshold or rows == 1:
        return clean_items, h

    total_height = (h * rows) + (gap * (rows - 1))
    return clean_items, total_height


def create_horizontal_carousel(
    items: list[ft.Control],
    *,
    height: float = 172.0,
    item_width: float = 320.0,
    spacing: float = 14.0,
    visible_capacity: int = 3,
    is_dark: bool | None = None,
    **_kwargs,
) -> PaginatedCarouselBundle:
    """
    Alias retrocompatível delegando ao carrossel paginado limpo (ZERO `on_scroll`).
    """
    return create_paginated_carousel(
        items,
        items_per_page=max(1, int(visible_capacity or 3)),
        columns_per_row=max(1, int(visible_capacity or 3)),
        row_height=height,
        col_spacing=spacing,
        is_dark=is_dark,
    )
