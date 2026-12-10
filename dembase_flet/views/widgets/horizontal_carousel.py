"""
=============================================================================
DemBase v3 — views/widgets/horizontal_carousel.py  (Flet 1.0.1)
Carrossel Paginado com "Drag & Peek" suave (`SmoothHorizontalCarousel`):
  - ZERO `on_scroll` (zero conflito de scroll duplo com a roda do mouse).
  - Quando `total_pages <= 1`: renderização limpa sem `GestureDetector`,
    sem setas/bolinhas e com altura natural quando `row_height=None`.
  - Quando `total_pages > 1`:
      * Todas as páginas montadas lado a lado numa trilha horizontal contínua
        dentro de um viewport com `clip_behavior=ft.ClipBehavior.HARD_EDGE`.
      * `ft.GestureDetector(mouse_cursor=ft.MouseCursor.GRAB, drag_interval=16,
        on_horizontal_drag_start=..., on_horizontal_drag_update=...,
        on_horizontal_drag_end=...)` — SEM `on_tap` (preserva clique nos cards)
        e SEM `on_scroll`.
      * Durante o drag: resposta 1:1 com o ponteiro (`animate_position=None`)
        + resistência elástica suave nas bordas (`compute_drag_offset`).
      * Ao soltar / clicar `< >` ou `• •`: snap animado com
        `ft.Animation(260, ft.AnimationCurve.EASE_OUT_CUBIC)`.
      * `set_viewport_width(new_width)` recalcula alinhamento no resize/sidebar.
  - Blindagem total Anti-Gray-Box e ZERO literais hex de 8 dígitos.
=============================================================================
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import time
from typing import Callable

import flet as ft

from core import theme as T

SNAP_ANIMATION_MS = 260
DEFAULT_VIEWPORT_WIDTH = 960.0
DEFAULT_MIN_VIEWPORT_HEIGHT = 228.0
DEFAULT_DRAG_RESISTANCE = 0.28
DEFAULT_MAX_OVERSCROLL_PX = 120.0
DEFAULT_DISTANCE_THRESHOLD_RATIO = 0.15
DEFAULT_VELOCITY_THRESHOLD = 350.0
DEFAULT_MIN_UPDATE_INTERVAL_MS = 50.0
DEFAULT_MIN_DELTA_PX = 3.0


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


def _snap_animation() -> ft.Animation:
    return ft.Animation(SNAP_ANIMATION_MS, ft.AnimationCurve.EASE_OUT_CUBIC)


# =============================================================================
# HELPERS PUROS TESTÁVEIS (DRAG, RESISTÊNCIA ELÁSTICA E SNAP)
# =============================================================================
def compute_drag_offset(
    base_offset_px: float,
    drag_delta_px: float,
    min_offset_px: float,
    max_offset_px: float,
    resistance: float = DEFAULT_DRAG_RESISTANCE,
) -> float:
    """
    Calcula o deslocamento horizontal da trilha durante o arraste, aplicando
    resistência elástica suave (com teto de overscroll) além de
    `[min_offset_px, max_offset_px]`.
    """
    base = float(base_offset_px) if math.isfinite(float(base_offset_px or 0.0)) else 0.0
    delta = float(drag_delta_px) if math.isfinite(float(drag_delta_px or 0.0)) else 0.0
    lo = float(min(min_offset_px, max_offset_px))
    hi = float(max(min_offset_px, max_offset_px))
    r = max(0.0, min(1.0, float(resistance)))

    raw = base + delta
    if raw > hi:
        overshoot = raw - hi
        return hi + min(overshoot * r, DEFAULT_MAX_OVERSCROLL_PX)
    if raw < lo:
        overshoot = lo - raw
        return lo - min(overshoot * r, DEFAULT_MAX_OVERSCROLL_PX)
    return raw


def compute_snap_page(
    current_page: int,
    total_pages: int,
    drag_delta_px: float,
    viewport_width: float,
    primary_velocity: float = 0.0,
    distance_threshold_ratio: float = DEFAULT_DISTANCE_THRESHOLD_RATIO,
    velocity_threshold: float = DEFAULT_VELOCITY_THRESHOLD,
) -> int:
    """
    Decide a página destino ao soltar o arraste horizontal ("Drag & Peek"):
      - Drag curto (< 15% da largura e velocidade baixa) -> retorna `current_page`.
      - Drag >= 15% ou velocidade lateral rápida -> avança/volta 1 página,
        clamped em `[0, total_pages - 1]`.
    """
    total = max(1, int(total_pages or 1))
    if total <= 1:
        return 0

    cur = max(0, min(total - 1, int(current_page or 0)))
    vw = _finite_dim(viewport_width, DEFAULT_VIEWPORT_WIDTH)
    delta = float(drag_delta_px) if math.isfinite(float(drag_delta_px or 0.0)) else 0.0
    vel = float(primary_velocity) if math.isfinite(float(primary_velocity or 0.0)) else 0.0

    ratio = max(0.0, min(1.0, float(distance_threshold_ratio)))
    dist_thresh = vw * ratio
    vel_thresh = max(0.0, float(velocity_threshold))

    if vel <= -vel_thresh:
        target = cur + 1
    elif vel >= vel_thresh:
        target = cur - 1
    elif delta <= -dist_thresh:
        target = cur + 1
    elif delta >= dist_thresh:
        target = cur - 1
    else:
        target = cur

    return max(0, min(total - 1, target))


def _extract_drag_delta_x(e: object) -> float:
    """Extrai o delta horizontal de ft.DragUpdateEvent (Flet 1.0.1 + mocks)."""
    primary = getattr(e, "primary_delta", None)
    if isinstance(primary, (int, float)) and math.isfinite(primary):
        return float(primary)
    local_delta = getattr(e, "local_delta", None)
    if local_delta is not None:
        lx = getattr(local_delta, "x", None)
        if isinstance(lx, (int, float)) and math.isfinite(lx):
            return float(lx)
    dx = getattr(e, "delta_x", None)
    if isinstance(dx, (int, float)) and math.isfinite(dx):
        return float(dx)
    return 0.0


def _extract_drag_velocity_x(e: object) -> float:
    """Extrai a velocidade horizontal de ft.DragEndEvent (Flet 1.0.1 + mocks)."""
    pv = getattr(e, "primary_velocity", None)
    if isinstance(pv, (int, float)) and math.isfinite(pv):
        return float(pv)
    vel = getattr(e, "velocity", None)
    if vel is not None:
        vx = getattr(vel, "x", None)
        if isinstance(vx, (int, float)) and math.isfinite(vx):
            return float(vx)
    return 0.0


# =============================================================================
# SMOOTH HORIZONTAL CAROUSEL (DRAG & PEEK + SNAP ANIMADO)
# =============================================================================
class SmoothHorizontalCarousel:
    """
    Controlador de carrossel horizontal paginado com "Drag & Peek" 1:1,
    resistência elástica nas bordas, snap animado (260ms, EASE_OUT_CUBIC)
    e suporte a `set_viewport_width(new_width)`.
    """

    def __init__(
        self,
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
        viewport_width: float = DEFAULT_VIEWPORT_WIDTH,
        min_viewport_height: float = DEFAULT_MIN_VIEWPORT_HEIGHT,
        resistance: float = DEFAULT_DRAG_RESISTANCE,
        distance_threshold_ratio: float = DEFAULT_DISTANCE_THRESHOLD_RATIO,
        velocity_threshold: float = DEFAULT_VELOCITY_THRESHOLD,
        min_update_interval_ms: float = DEFAULT_MIN_UPDATE_INTERVAL_MS,
        min_delta_px: float = DEFAULT_MIN_DELTA_PX,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.clean_items: list[ft.Control] = [c for c in (items or []) if c is not None]
        self.items_per_page: int = max(1, int(items_per_page or 3))
        self.columns_per_row: int = max(1, int(columns_per_row or 3))
        self.row_height: float | None = _finite_dim(row_height, 172.0) if row_height is not None else None
        self.row_spacing: float = _finite_non_neg(row_spacing, 14.0)
        self.col_spacing: float = _finite_non_neg(col_spacing, 14.0)
        self.tokens: dict = T.get_desktop_tokens(T.IS_DARK if is_dark is None else is_dark)
        self.on_page_change = on_page_change
        self.viewport_width: float = _finite_dim(viewport_width, DEFAULT_VIEWPORT_WIDTH)
        self.min_viewport_height: float = _finite_dim(min_viewport_height, DEFAULT_MIN_VIEWPORT_HEIGHT)
        self.resistance: float = max(0.0, min(1.0, float(resistance)))
        self.distance_threshold_ratio: float = float(distance_threshold_ratio)
        self.velocity_threshold: float = float(velocity_threshold)
        self.min_update_interval_ms: float = max(
            45.0, _finite_non_neg(min_update_interval_ms, DEFAULT_MIN_UPDATE_INTERVAL_MS)
        )
        self.min_delta_px: float = max(
            3.0, _finite_non_neg(min_delta_px, DEFAULT_MIN_DELTA_PX)
        )
        self._clock: Callable[[], float] = clock if callable(clock) else time.monotonic

        self.total_pages: int = (
            max(1, math.ceil(len(self.clean_items) / self.items_per_page))
            if self.clean_items
            else 1
        )
        self.has_overflow: bool = self.total_pages > 1
        init_p = max(0, min(self.total_pages - 1, int(initial_page or 0)))

        init_offset = -float(init_p) * self.viewport_width
        self._state: dict = {
            "page": init_p,
            "dragging": False,
            "drag_delta_px": 0.0,
            "offset_px": init_offset,
            "last_rendered_offset_px": init_offset,
            "last_update_ts": 0.0,
        }

        self._page_containers: list[ft.Container] = []
        self._page_rows_counts: list[int] = []
        self._sliding_track: ft.Container | None = None
        self._stack_viewport: ft.Stack | None = None
        self._gesture_detector: ft.GestureDetector | None = None
        self._dots_row = ft.Row(
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[],
        )
        self._btn_prev: ft.Container | None = None
        self._btn_next: ft.Container | None = None

        self.track: ft.Control
        self.nav_controls: ft.Row
        self._build()

    @property
    def current_page(self) -> int:
        return int(self._state["page"])

    @property
    def offset_px(self) -> float:
        return float(self._state["offset_px"])

    @property
    def is_dragging(self) -> bool:
        return bool(self._state.get("dragging", False))

    def get_page_items(self, page_idx: int | None = None) -> list[ft.Control]:
        idx = (
            self.current_page
            if page_idx is None
            else max(0, min(self.total_pages - 1, int(page_idx)))
        )
        start = idx * self.items_per_page
        return self.clean_items[start : start + self.items_per_page]

    def _build_page_grid(self, page_idx: int) -> tuple[ft.Control, float | None, int]:
        page_items = self.get_page_items(page_idx)
        if not page_items:
            return ft.Container(height=self.row_height), self.row_height, 0

        rows_controls: list[ft.Control] = []
        for start in range(0, len(page_items), self.columns_per_row):
            chunk = page_items[start : start + self.columns_per_row]
            row_slots: list[ft.Control] = [
                ft.Container(expand=1, height=self.row_height, content=item)
                for item in chunk
            ]
            while len(row_slots) < self.columns_per_row:
                row_slots.append(ft.Container(expand=1, height=self.row_height))

            rows_controls.append(
                ft.Row(
                    wrap=False,
                    spacing=self.col_spacing,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                    controls=row_slots,
                )
            )

        num_rows = len(rows_controls)
        total_h = (
            (num_rows * self.row_height) + (max(0, num_rows - 1) * self.row_spacing)
            if self.row_height is not None
            else None
        )
        content = (
            rows_controls[0]
            if num_rows == 1
            else ft.Column(spacing=self.row_spacing, tight=True, controls=rows_controls)
        )
        return content, total_h, num_rows

    def _compute_viewport_height(self) -> float | None:
        if not self.has_overflow:
            if self.row_height is None:
                return None
            rows = self._page_rows_counts[0] if self._page_rows_counts else 1
            return (rows * self.row_height) + (max(0, rows - 1) * self.row_spacing)

        # Quando há overflow, Stack com Positioned exige altura finita segura
        max_rows = max(self._page_rows_counts) if self._page_rows_counts else 1
        if self.row_height is not None:
            return (max_rows * self.row_height) + (max(0, max_rows - 1) * self.row_spacing)
        return (max_rows * self.min_viewport_height) + (max(0, max_rows - 1) * self.row_spacing)

    def _build_arrow_button(self, icon_name, tooltip: str, handler) -> ft.Container:
        return ft.Container(
            width=30,
            height=30,
            border_radius=8,
            bgcolor=self.tokens["surface_container"],
            border=T.borda(1, self.tokens["outline"]),
            alignment=T.centro(),
            tooltip=tooltip,
            ink=True,
            on_click=handler,
            content=ft.Icon(
                icon_name,
                size=18,
                color=self.tokens["on_surface_variant"],
            ),
        )

    def _refresh_nav_visuals(self, call_update: bool = False) -> None:
        if not self.has_overflow:
            return
        cur = self.current_page
        at_start = cur <= 0
        at_end = cur >= (self.total_pages - 1)

        if self._btn_prev is not None:
            self._btn_prev.opacity = 0.42 if at_start else 1.0
            self._btn_prev.disabled = at_start
        if self._btn_next is not None:
            self._btn_next.opacity = 0.42 if at_end else 1.0
            self._btn_next.disabled = at_end

        self._dots_row.controls = [
            ft.Container(
                width=16 if i == cur else 6,
                height=6,
                border_radius=999,
                bgcolor=self.tokens["primary"] if i == cur else self.tokens["outline_variant"],
                tooltip=f"Página {i + 1} de {self.total_pages}",
                ink=True,
                on_click=lambda _, target=i: self.go_to_page(target),
                animate=ft.Animation(180, ft.AnimationCurve.EASE_OUT),
            )
            for i in range(self.total_pages)
        ]

        if call_update:
            for ctrl in (self._dots_row, self._btn_prev, self._btn_next):
                if ctrl is not None:
                    try:
                        ctrl.update()
                    except Exception:
                        pass

    def _sync_track_data(self) -> None:
        cur = self.current_page
        rows_on_page = (
            self._page_rows_counts[cur]
            if 0 <= cur < len(self._page_rows_counts)
            else 0
        )
        self.track.data = {
            "has_overflow": self.has_overflow,
            "total_pages": self.total_pages,
            "current_page": cur,
            "rows_on_page": rows_on_page,
            "item_count": len(self.clean_items),
            "items_per_page": self.items_per_page,
            "viewport_width": self.viewport_width,
            "offset_px": self._state["offset_px"],
            "height": self.track.height,
        }

    def _build(self) -> None:
        if not self.has_overflow:
            content, total_h, num_rows = self._build_page_grid(0)
            self._page_rows_counts = [num_rows]
            self.nav_controls = ft.Row(
                spacing=6,
                tight=True,
                visible=False,
                controls=[],
            )
            self.track = ft.Container(
                height=total_h,
                content=content,
            )
            self._sync_track_data()
            return

        # Monta TODAS as páginas lado a lado numa trilha horizontal contínua
        page_grids: list[ft.Control] = []
        self._page_rows_counts = []
        for idx in range(self.total_pages):
            grid_ctrl, _h, n_rows = self._build_page_grid(idx)
            page_grids.append(grid_ctrl)
            self._page_rows_counts.append(n_rows)

        viewport_h = self._compute_viewport_height()
        assert viewport_h is not None

        self._page_containers = [
            ft.Container(
                width=self.viewport_width,
                height=viewport_h,
                alignment=ft.Alignment(-1.0, -1.0),
                content=grid_ctrl,
            )
            for grid_ctrl in page_grids
        ]

        continuous_row = ft.Row(
            wrap=False,
            spacing=0,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=self._page_containers,
        )

        init_offset = -float(self.current_page) * self.viewport_width
        self._state["offset_px"] = init_offset

        self._sliding_track = ft.Container(
            left=init_offset,
            top=0.0,
            width=self.viewport_width * self.total_pages,
            height=viewport_h,
            animate_position=_snap_animation(),
            content=continuous_row,
        )

        self._stack_viewport = ft.Stack(
            height=viewport_h,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
            controls=[self._sliding_track],
        )

        # GestureDetector com Drag & Peek protegido (throttle >= 45ms + cancel anti-freeze) — SEM on_tap e SEM on_scroll!
        self._gesture_detector = ft.GestureDetector(
            mouse_cursor=ft.MouseCursor.GRAB,
            drag_interval=int(round(self.min_update_interval_ms)),
            on_horizontal_drag_start=self.on_drag_start,
            on_horizontal_drag_update=self.on_drag_update,
            on_horizontal_drag_end=self.on_drag_end,
            on_horizontal_drag_cancel=self.on_drag_cancel,
            content=self._stack_viewport,
        )

        self._btn_prev = self._build_arrow_button(
            ft.Icons.CHEVRON_LEFT_ROUNDED,
            "Página anterior",
            self.prev_page,
        )
        self._btn_next = self._build_arrow_button(
            ft.Icons.CHEVRON_RIGHT_ROUNDED,
            "Próxima página",
            self.next_page,
        )
        self._refresh_nav_visuals(call_update=False)

        self.nav_controls = ft.Row(
            spacing=8,
            tight=True,
            visible=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[self._dots_row, self._btn_prev, self._btn_next],
        )

        self.track = ft.Container(
            height=viewport_h,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
            content=self._gesture_detector,
        )
        self._sync_track_data()

    # ── Handlers de Drag & Peek (Anti-Flood >= 45ms / >= 3px + Anti-Freeze Cancel) ──
    def on_drag_start(self, _e=None) -> None:
        if not self.has_overflow or self._sliding_track is None:
            return
        self._state["dragging"] = True
        self._state["drag_delta_px"] = 0.0
        self._state["last_rendered_offset_px"] = float(self._state["offset_px"])
        self._state["last_update_ts"] = 0.0
        # Desativa animação durante o arraste para resposta 1:1 com o ponteiro
        self._sliding_track.animate_position = None
        if self._gesture_detector is not None:
            self._gesture_detector.mouse_cursor = ft.MouseCursor.GRABBING
        try:
            self._sliding_track.update()
        except Exception:
            pass

    def on_drag_update(self, e=None) -> float:
        if not self.has_overflow or self._sliding_track is None:
            return self.offset_px
        dx = _extract_drag_delta_x(e)
        if not math.isfinite(dx) or dx == 0.0:
            return self.offset_px

        self._state["drag_delta_px"] = float(self._state["drag_delta_px"]) + dx
        base_offset = -float(self.current_page) * self.viewport_width
        min_offset = -float(self.total_pages - 1) * self.viewport_width
        max_offset = 0.0

        new_offset = compute_drag_offset(
            base_offset_px=base_offset,
            drag_delta_px=self._state["drag_delta_px"],
            min_offset_px=min_offset,
            max_offset_px=max_offset,
            resistance=self.resistance,
        )
        self._state["offset_px"] = new_offset

        # Proteção Anti-Flood: ignora micro-variações (< 3px) e respeita throttle mínimo (>= 45ms)
        last_rendered = float(self._state.get("last_rendered_offset_px", base_offset))
        if abs(new_offset - last_rendered) < self.min_delta_px:
            return new_offset

        now = float(self._clock())
        last_ts = float(self._state.get("last_update_ts", 0.0))
        if last_ts > 0.0 and (now - last_ts) < (self.min_update_interval_ms / 1000.0):
            return new_offset

        self._state["last_update_ts"] = now
        self._state["last_rendered_offset_px"] = new_offset
        self._sliding_track.left = new_offset
        self._sync_track_data()
        try:
            self._sliding_track.update()
        except Exception:
            pass
        return new_offset

    def on_drag_end(self, e=None) -> int:
        if not self.has_overflow or self._sliding_track is None:
            return self.current_page

        vel_x = _extract_drag_velocity_x(e)
        delta_px = float(self._state.get("drag_delta_px", 0.0))
        target_page = compute_snap_page(
            current_page=self.current_page,
            total_pages=self.total_pages,
            drag_delta_px=delta_px,
            viewport_width=self.viewport_width,
            primary_velocity=vel_x,
            distance_threshold_ratio=self.distance_threshold_ratio,
            velocity_threshold=self.velocity_threshold,
        )

        self._state["dragging"] = False
        self._state["drag_delta_px"] = 0.0
        self._state["last_update_ts"] = 0.0
        if self._gesture_detector is not None:
            self._gesture_detector.mouse_cursor = ft.MouseCursor.GRAB

        return self.go_to_page(target_page, force_animate=True)

    def on_drag_cancel(self, _e=None) -> int:
        """
        Proteção Anti-Freeze: restaura estado de arraste e realinha suavemente a
        página atual caso o mouse saia da janela ou o foco seja perdido.
        """
        self._state["dragging"] = False
        self._state["drag_delta_px"] = 0.0
        self._state["last_update_ts"] = 0.0
        if self._gesture_detector is not None:
            self._gesture_detector.mouse_cursor = ft.MouseCursor.GRAB

        if not self.has_overflow or self._sliding_track is None:
            return self.current_page

        target_offset = -float(self.current_page) * self.viewport_width
        self._state["offset_px"] = target_offset
        self._state["last_rendered_offset_px"] = target_offset
        self._sliding_track.animate_position = _snap_animation()
        self._sliding_track.left = target_offset
        self._sync_track_data()
        try:
            self._sliding_track.update()
        except Exception:
            pass
        return self.current_page

    # ── Navegação animada e redimensionamento ────────────────────────────────
    def go_to_page(self, page_idx: int, *, force_animate: bool = False) -> int:
        clamped = max(0, min(self.total_pages - 1, int(page_idx)))
        changed = clamped != self.current_page
        self._state["page"] = clamped
        self._state["dragging"] = False
        self._state["drag_delta_px"] = 0.0
        self._state["last_update_ts"] = 0.0

        if self.has_overflow and self._sliding_track is not None:
            target_offset = -float(clamped) * self.viewport_width
            self._state["offset_px"] = target_offset
            self._state["last_rendered_offset_px"] = target_offset
            self._sliding_track.animate_position = _snap_animation()
            self._sliding_track.left = target_offset
            self._refresh_nav_visuals(call_update=True)
            self._sync_track_data()
            if changed or force_animate:
                try:
                    self._sliding_track.update()
                except Exception:
                    pass

        if changed and self.on_page_change is not None:
            try:
                self.on_page_change(clamped)
            except Exception:
                pass
        return clamped

    def prev_page(self, _=None) -> int:
        return self.go_to_page(self.current_page - 1)

    def next_page(self, _=None) -> int:
        return self.go_to_page(self.current_page + 1)

    def set_viewport_width(self, new_width: float) -> float:
        """Recalcula a largura de todas as páginas e realinha o offset ativo."""
        w = _finite_dim(new_width, self.viewport_width)
        self.viewport_width = w

        if self.has_overflow and self._sliding_track is not None:
            for page_box in self._page_containers:
                page_box.width = w
            self._sliding_track.width = w * self.total_pages
            aligned_offset = -float(self.current_page) * w
            self._state["offset_px"] = aligned_offset
            self._state["last_rendered_offset_px"] = aligned_offset
            self._sliding_track.animate_position = None
            self._sliding_track.left = aligned_offset
            self._sync_track_data()
            try:
                self._sliding_track.update()
            except Exception:
                pass
            self._sliding_track.animate_position = _snap_animation()
        else:
            self._sync_track_data()
        return w


@dataclass
class PaginatedCarouselBundle:
    """
    Pacote retornado por `create_paginated_carousel` com compatibilidade total
    e acesso direto ao `SmoothHorizontalCarousel` ("Drag & Peek").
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
    carousel: SmoothHorizontalCarousel
    set_viewport_width: Callable[[float], float]
    on_drag_start: Callable
    on_drag_update: Callable
    on_drag_end: Callable
    on_drag_cancel: Callable

    @property
    def current_page(self) -> int:
        return self.carousel.current_page

    @property
    def viewport_width(self) -> float:
        return self.carousel.viewport_width

    @property
    def min_update_interval_ms(self) -> float:
        return self.carousel.min_update_interval_ms

    @property
    def min_delta_px(self) -> float:
        return self.carousel.min_delta_px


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
    viewport_width: float = DEFAULT_VIEWPORT_WIDTH,
    min_viewport_height: float = DEFAULT_MIN_VIEWPORT_HEIGHT,
) -> PaginatedCarouselBundle:
    """
    Cria um carrossel paginado proporcional (Flet 1.0.1) com "Drag & Peek"
    suave quando `total_pages > 1`, e renderização limpa sem overflow quando
    `total_pages <= 1`. ZERO `on_scroll`.
    """
    carousel = SmoothHorizontalCarousel(
        items,
        items_per_page=items_per_page,
        columns_per_row=columns_per_row,
        row_height=row_height,
        row_spacing=row_spacing,
        col_spacing=col_spacing,
        is_dark=is_dark,
        initial_page=initial_page,
        on_page_change=on_page_change,
        viewport_width=viewport_width,
        min_viewport_height=min_viewport_height,
    )

    return PaginatedCarouselBundle(
        track=carousel.track,
        nav_controls=carousel.nav_controls,
        has_overflow=carousel.has_overflow,
        total_pages=carousel.total_pages,
        page_count=carousel.total_pages,
        item_count=len(carousel.clean_items),
        items_per_page=carousel.items_per_page,
        _state=carousel._state,
        go_to_page=carousel.go_to_page,
        prev_page=carousel.prev_page,
        next_page=carousel.next_page,
        get_page_items=carousel.get_page_items,
        carousel=carousel,
        set_viewport_width=carousel.set_viewport_width,
        on_drag_start=carousel.on_drag_start,
        on_drag_update=carousel.on_drag_update,
        on_drag_end=carousel.on_drag_end,
        on_drag_cancel=carousel.on_drag_cancel,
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
    height: float | None = 172.0,
    item_width: float = 320.0,
    spacing: float = 14.0,
    visible_capacity: int = 3,
    is_dark: bool | None = None,
    viewport_width: float = DEFAULT_VIEWPORT_WIDTH,
    **_kwargs,
) -> PaginatedCarouselBundle:
    """
    Alias retrocompatível delegando ao `SmoothHorizontalCarousel` (ZERO `on_scroll`).
    """
    return create_paginated_carousel(
        items,
        items_per_page=max(1, int(visible_capacity or 3)),
        columns_per_row=max(1, int(visible_capacity or 3)),
        row_height=height,
        col_spacing=spacing,
        is_dark=is_dark,
        viewport_width=viewport_width,
    )
