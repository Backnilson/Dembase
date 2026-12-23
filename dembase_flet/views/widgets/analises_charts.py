"""
=============================================================================
DemBase v3 — views/widgets/analises_charts.py  (Flet 1.0.1)
Componentes gráficos interativos da tela `Análises` (Fase 2):
  1. `obter_paleta_analises`: paleta unificada Dark & Light (paridade Stitch,
     zero `#RRGGBBAA`, sempre `T.cor_com_opacidade` ou `T.blend_hex`).
  2. `construir_grafico_curva_comparativa`: `Curva vs [MêsComp]` via
     `flet_charts.LineChart` (com fallback vetorial `cv.Canvas`), altura
     finita obrigatória (330 Desktop / 220 Mobile), tooltips em PT-BR e
     modo privacidade.
  3. `construir_donut_categorias_analises`: Donut interativo em `cv.Canvas`
     com destaque da fatia selecionada e resumo central de 3 linhas.
  4. `construir_barra_avista_parcelado`: barra segmentada À vista (cyan) vs
     Parcelado (amber), 100% blindada contra `expand=0` e Gray Box.
=============================================================================
"""
from __future__ import annotations

import math
from typing import Any

import flet as ft
import flet.canvas as cv

_FCH_UNSET = object()
fch: Any = _FCH_UNSET


def _obter_fch() -> Any:
    """Lazy import de `flet_charts` apenas quando o gráfico de curva for renderizado."""
    global fch
    if fch is _FCH_UNSET:
        try:
            import flet_charts as _fch
            fch = _fch
        except Exception:  # pragma: no cover - fallback defensivo
            fch = None
    return fch

from core import theme as T
from core.theme import pad, borda
from core.constants import formatar_moeda


PALETA_CATEGORIAS_ANALISES: tuple[str, ...] = (
    "#3B82F6",  # Azul
    "#EC4899",  # Rosa / Magenta
    "#F59E0B",  # Âmbar / Laranja
    "#6366F1",  # Índigo
    "#10B981",  # Verde Esmeralda
    "#A855F7",  # Roxo
    "#06B6D4",  # Ciano
    "#94A3B8",  # Neutro
)

MASCARA_PRIVACIDADE = "R$ ••••"


def _num(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val if val is not None else default)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _fmt_moeda_chart(valor: float, privacy_hidden: bool = False) -> str:
    if privacy_hidden:
        return MASCARA_PRIVACIDADE
    v = _num(valor)
    if v < -0.005:
        return f"-{formatar_moeda(abs(v))}"
    return formatar_moeda(v)


def _fmt_eixo_curto(valor: float, privacy_hidden: bool = False) -> str:
    if privacy_hidden:
        return "•••"
    v = _num(valor)
    sinal = "-" if v < -0.005 else ""
    av = abs(v)
    if av >= 1000.0:
        if av >= 10000.0:
            return f"{sinal}R$ {av / 1000.0:.0f}k"
        txt = f"{av / 1000.0:.1f}k".replace(".0k", "k").replace(".", ",")
        return f"{sinal}R$ {txt}"
    return f"{sinal}R$ {int(round(av))}"


def obter_paleta_analises(page_ou_dark: ft.Page | bool | str | None = None) -> dict[str, Any]:
    """
    Paleta centralizada da tela `Análises` com paridade estrita Dark & Light
    seguindo o Blueprint Stitch (zero hex de 8 dígitos).
    """
    tk = T.get_desktop_tokens(page_ou_dark)
    is_dark = bool(tk["is_dark"])

    if is_dark:
        return {
            "is_dark": True,
            "bg": "#0B0F17",
            "surface": "#141B26",
            "surface_subtle": "#0E131B",
            "surface_cell": "#0B0F17",
            "surface_alt": "#1C2534",
            "outline": "#222D3D",
            "outline_variant": "#2E3B4E",
            "text_primary": "#F3F4F6",
            "text_muted": "#9CA3AF",
            "primary": "#10B981",
            "on_primary": "#052E1E",
            "primary_container": "#0E2923",
            "on_primary_container": "#34D399",
            "primary_active_bg": "#0E2923",
            "primary_active_border": T.cor_com_opacidade("#10B981", 0.40),
            "primary_active_txt": "#34D399",
            "error": "#EF4444",
            "error_soft": "#F87171",
            "error_container": "#2B1418",
            "on_error_container": "#F87171",
            "secondary": "#F59E0B",
            "secondary_soft": "#FBBF24",
            "secondary_container": "#2A1F0D",
            "on_secondary_container": "#FBBF24",
            "teal": "#14B8A6",
            "cyan": "#22D3EE",
            "cyan_solid": "#06B6D4",
            "cyan_pill_bg": T.cor_com_opacidade("#06B6D4", 0.12),
            "cyan_pill_border": T.cor_com_opacidade("#22D3EE", 0.42),
            "cyan_pill_fg": "#22D3EE",
            "sky": "#38BDF8",
            "invest_fg": "#60A5FA",
            "invest_bg": T.cor_com_opacidade("#3B82F6", 0.18),
            "invest_border": T.cor_com_opacidade("#3B82F6", 0.42),
            "cofrinho_fg": "#F472B6",
            "cofrinho_bg": T.cor_com_opacidade("#EC4899", 0.18),
            "cofrinho_border": T.cor_com_opacidade("#EC4899", 0.42),
            "blindagem_bg": "#141B26",
            "blindagem_border": T.cor_com_opacidade("#F59E0B", 0.35),
            "hoje_marker": "#FFFFFF",
            "card_shadow": None,
        }

    return {
        "is_dark": False,
        "bg": "#F4F6F9",
        "surface": "#FFFFFF",
        "surface_subtle": "#F8FAFC",
        "surface_cell": "#F8FAFC",
        "surface_alt": "#F1F5F9",
        "outline": "#E2E8F0",
        "outline_variant": "#CBD5E1",
        "text_primary": "#0F172A",
        "text_muted": "#475569",
        "primary": "#047857",
        "on_primary": "#FFFFFF",
        "primary_container": "#ECFDF5",
        "on_primary_container": "#047857",
        "primary_active_bg": "#047857",
        "primary_active_border": "#047857",
        "primary_active_txt": "#FFFFFF",
        "error": "#B91C1C",
        "error_soft": "#DC2626",
        "error_container": "#FEF2F2",
        "on_error_container": "#B91C1C",
        "secondary": "#B45309",
        "secondary_soft": "#D97706",
        "secondary_container": "#FEF3C7",
        "on_secondary_container": "#B45309",
        "teal": "#0D9488",
        "cyan": "#0E7490",
        "cyan_solid": "#0891B2",
        "cyan_pill_bg": "#ECFEFF",
        "cyan_pill_border": "#A5F3FC",
        "cyan_pill_fg": "#0E7490",
        "sky": "#0369A1",
        "invest_fg": "#1D4ED8",
        "invest_bg": "#EFF6FF",
        "invest_border": "#BFDBFE",
        "cofrinho_fg": "#BE185D",
        "cofrinho_bg": "#FDF2F8",
        "cofrinho_border": "#FBCFE8",
        "blindagem_bg": "#FFFBEB",
        "blindagem_border": "#FDE68A",
        "hoje_marker": "#0F172A",
        "card_shadow": T.card_shadow(False),
    }


def _construir_fallback_canvas_curva(
    pontos_atual: list[tuple[int, float]],
    pontos_comp: list[tuple[int, float]],
    pal: dict[str, Any],
    altura: int,
) -> ft.Control:
    """Fallback vetorial seguro em cv.Canvas caso flet_charts não esteja disponível."""
    largura = 640.0
    pad_l, pad_r, pad_t, pad_b = 14.0, 14.0, 16.0, 18.0
    todos_y = [y for _, y in pontos_atual] + [y for _, y in pontos_comp]
    min_y = min(todos_y) if todos_y else 0.0
    max_y = max(todos_y) if todos_y else 100.0
    if abs(max_y - min_y) < 1e-6:
        max_y = min_y + 100.0
    max_x = max(
        [x for x, _ in pontos_atual] + [x for x, _ in pontos_comp] + [30]
    )
    max_x = max(2, int(max_x))

    def _map(x: int, y: float) -> tuple[float, float]:
        px = pad_l + ((x - 1) / max(1, max_x - 1)) * (largura - pad_l - pad_r)
        py = altura - pad_b - ((y - min_y) / (max_y - min_y)) * (altura - pad_t - pad_b)
        return px, py

    shapes: list = []
    # Grade horizontal leve
    for step in range(4):
        gy = pad_t + (step / 3.0) * (altura - pad_t - pad_b)
        shapes.append(
            cv.Line(
                pad_l,
                gy,
                largura - pad_r,
                gy,
                paint=ft.Paint(
                    color=T.cor_com_opacidade(pal["outline"], 0.7),
                    stroke_width=1,
                ),
            )
        )

    def _desenhar_serie(pts: list[tuple[int, float]], cor: str, largura_traco: float):
        if len(pts) < 2:
            return
        for idx in range(len(pts) - 1):
            x1, y1 = _map(pts[idx][0], pts[idx][1])
            x2, y2 = _map(pts[idx + 1][0], pts[idx + 1][1])
            shapes.append(
                cv.Line(
                    x1,
                    y1,
                    x2,
                    y2,
                    paint=ft.Paint(
                        color=cor,
                        stroke_width=largura_traco,
                        stroke_cap=ft.StrokeCap.ROUND,
                    ),
                )
            )

    cor_comp = T.cor_com_opacidade("#22D3EE" if pal["is_dark"] else "#0891B2", 0.85)
    cor_atual = "#10B981" if pal["is_dark"] else "#059669"
    _desenhar_serie(pontos_comp, cor_comp, 2.0)
    _desenhar_serie(pontos_atual, cor_atual, 2.5)

    return ft.Container(
        height=altura,
        bgcolor=pal["surface_subtle"],
        border_radius=12,
        border=borda(1, pal["outline"]),
        padding=pad(h=8, v=6),
        content=cv.Canvas(shapes=shapes, height=max(80, altura - 12)),
    )


def construir_grafico_curva_comparativa(
    serie_atual: list[dict[str, Any]],
    serie_comp: list[dict[str, Any]] | None = None,
    *,
    rotulo_atual: str = "Mês Atual",
    rotulo_comp: str | None = None,
    campo_y: str = "saldo_acum",
    dia_destaque: int | None = None,
    page_ou_dark: ft.Page | bool | str | None = None,
    mobile: bool = False,
    privacy_hidden: bool = False,
    altura: int | None = None,
) -> ft.Container:
    """
    Constrói o gráfico interativo `Curva vs [MêsComp]` usando `flet_charts.LineChart`
    com altura estritamente finita (330 Desktop / 220 Mobile — anti-Gray-Box).
    """
    pal = obter_paleta_analises(page_ou_dark)
    is_dark = pal["is_dark"]
    h_chart = int(altura if altura is not None else (220 if mobile else 330))
    h_chart = max(160, h_chart)

    def _extrair_pontos(serie: list[dict[str, Any]] | None) -> list[tuple[int, float]]:
        out: list[tuple[int, float]] = []
        if not serie:
            return out
        for idx, item in enumerate(serie, start=1):
            if not isinstance(item, dict):
                continue
            dia_i = int(_num(item.get("dia"), idx))
            if dia_i < 1:
                dia_i = idx
            val_y = _num(
                item.get(campo_y)
                if campo_y in item
                else item.get("valor", item.get("acumulado", item.get("despesas_acum", 0.0)))
            )
            out.append((dia_i, round(val_y, 2)))
        out.sort(key=lambda t: t[0])
        return out

    pts_atual = _extrair_pontos(serie_atual)
    pts_comp = _extrair_pontos(serie_comp)

    cor_atual = "#10B981" if is_dark else "#059669"
    cor_comp = T.cor_com_opacidade("#22D3EE" if is_dark else "#0891B2", 0.85)

    # Legenda superior
    itens_legenda: list[ft.Control] = [
        ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(width=10, height=10, border_radius=999, bgcolor=cor_atual),
                ft.Text(
                    f"{rotulo_atual} (Atual)",
                    size=11.5,
                    weight=ft.FontWeight.W_600,
                    color=pal["text_primary"],
                    max_lines=1,
                ),
            ],
        )
    ]
    if pts_comp and rotulo_comp:
        itens_legenda.append(
            ft.Row(
                spacing=6,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Row(
                        spacing=2,
                        tight=True,
                        controls=[
                            ft.Container(width=6, height=2.5, border_radius=2, bgcolor=cor_comp),
                            ft.Container(width=6, height=2.5, border_radius=2, bgcolor=cor_comp),
                        ],
                    ),
                    ft.Text(
                        f"{rotulo_comp} (Comp.)",
                        size=11.5,
                        weight=ft.FontWeight.W_500,
                        color=pal["cyan_pill_fg"],
                        max_lines=1,
                    ),
                ],
            )
        )
    if dia_destaque is not None and int(dia_destaque) >= 1:
        itens_legenda.append(
            ft.Container(
                padding=pad(h=8, v=2),
                border_radius=999,
                bgcolor=pal["primary_container"],
                border=borda(1, T.cor_com_opacidade(pal["primary"], 0.35)),
                content=ft.Text(
                    f"Dia {int(dia_destaque)}",
                    size=10.5,
                    weight=ft.FontWeight.W_600,
                    color=pal["on_primary_container"],
                    max_lines=1,
                ),
            )
        )

    legenda_topo = ft.Row(
        spacing=14,
        run_spacing=6,
        wrap=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=itens_legenda,
    )

    if not pts_atual and not pts_comp:
        return ft.Container(
            data="analises_curva_chart_empty",
            padding=pad(all_=16),
            bgcolor=pal["surface_subtle"],
            border_radius=12,
            border=borda(1, pal["outline"]),
            height=h_chart,
            alignment=ft.Alignment(0, 0),
            content=ft.Column(
                spacing=6,
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.SHOW_CHART_ROUNDED, size=28, color=pal["text_muted"]),
                    ft.Text(
                        "Sem movimentações suficientes para traçar a curva.",
                        size=12.5,
                        color=pal["text_muted"],
                    ),
                ],
            ),
        )

    _fch = _obter_fch()
    if _fch is None:
        grafico_ctrl: ft.Control = _construir_fallback_canvas_curva(
            pts_atual, pts_comp, pal, h_chart
        )
    else:
        fch = _fch
        todos_y = [y for _, y in pts_atual] + [y for _, y in pts_comp]
        raw_min_y = min(todos_y) if todos_y else 0.0
        raw_max_y = max(todos_y) if todos_y else 100.0
        span_y = raw_max_y - raw_min_y
        if span_y < 1.0:
            margem_y = max(50.0, abs(raw_max_y) * 0.15, 10.0)
            min_y = min(0.0, raw_min_y - margem_y)
            max_y = raw_max_y + margem_y
        else:
            pad_y = span_y * 0.12
            min_y = raw_min_y - pad_y if raw_min_y < 0 else min(0.0, raw_min_y)
            max_y = raw_max_y + pad_y
        if max_y <= min_y:
            max_y = min_y + 100.0

        max_x = max([x for x, _ in pts_atual] + [x for x, _ in pts_comp] + [28])
        max_x = max(2, min(31, int(max_x)))

        # Eixo Y: 4 marcas limpas
        passos_y = 4
        step_y = (max_y - min_y) / passos_y
        labels_y = [
            fch.ChartAxisLabel(
                value=round(min_y + i * step_y, 2),
                label=ft.Text(
                    _fmt_eixo_curto(min_y + i * step_y, privacy_hidden),
                    size=10,
                    color=pal["text_muted"],
                    max_lines=1,
                ),
            )
            for i in range(passos_y + 1)
        ]

        # Eixo X: dias 1, 5, 10, 15, 20, 25, fim
        marcas_x = sorted({d for d in (1, 5, 10, 15, 20, 25, max_x) if 1 <= d <= max_x})
        labels_x = [
            fch.ChartAxisLabel(
                value=d,
                label=ft.Text(
                    str(d),
                    size=10,
                    color=pal["text_muted"],
                    weight=ft.FontWeight.W_600 if (dia_destaque == d) else ft.FontWeight.W_400,
                ),
            )
            for d in marcas_x
        ]

        data_series: list = []

        if pts_comp:
            data_series.append(
                fch.LineChartData(
                    points=[
                        fch.LineChartDataPoint(
                            x=float(d),
                            y=float(y),
                            tooltip=f"{rotulo_comp or 'Comp.'} · Dia {d:02d}: {_fmt_moeda_chart(y, privacy_hidden)}",
                        )
                        for d, y in pts_comp
                    ],
                    curved=True,
                    prevent_curve_over_shooting=True,
                    stroke_width=2.0,
                    color=cor_comp,
                    dash_pattern=[6, 4],
                    rounded_stroke_cap=True,
                )
            )

        if pts_atual:
            data_series.append(
                fch.LineChartData(
                    points=[
                        fch.LineChartDataPoint(
                            x=float(d),
                            y=float(y),
                            selected=(dia_destaque is not None and d == int(dia_destaque)),
                            tooltip=f"{rotulo_atual} · Dia {d:02d}: {_fmt_moeda_chart(y, privacy_hidden)}",
                        )
                        for d, y in pts_atual
                    ],
                    curved=True,
                    prevent_curve_over_shooting=True,
                    stroke_width=2.5,
                    color=cor_atual,
                    rounded_stroke_cap=True,
                    below_line_gradient=ft.LinearGradient(
                        begin=ft.Alignment(0, -1),
                        end=ft.Alignment(0, 1),
                        colors=[
                            T.cor_com_opacidade("#10B981", 0.18 if is_dark else 0.14),
                            T.cor_com_opacidade("#10B981", 0.0),
                        ],
                    ),
                )
            )

        grafico_ctrl = ft.Container(
            height=h_chart,
            padding=pad(top=8, right=12, left=4, bottom=4),
            bgcolor=pal["surface_subtle"],
            border_radius=12,
            border=borda(1, pal["outline"]),
            content=fch.LineChart(
                data="analises_curva_linechart",
                data_series=data_series,
                height=max(120, h_chart - 16),
                interactive=True,
                min_x=1,
                max_x=float(max_x),
                min_y=round(min_y, 2),
                max_y=round(max_y, 2),
                bgcolor=ft.Colors.TRANSPARENT,
                border=ft.Border(
                    bottom=ft.BorderSide(1, pal["outline"]),
                    left=ft.BorderSide(1, pal["outline"]),
                ),
                horizontal_grid_lines=fch.ChartGridLines(
                    interval=max(1.0, round(step_y, 2)),
                    color=T.cor_com_opacidade(pal["outline"], 0.70),
                    width=1,
                ),
                left_axis=fch.ChartAxis(
                    labels=labels_y,
                    label_size=54 if not mobile else 44,
                    show_min=False,
                    show_max=False,
                ),
                bottom_axis=fch.ChartAxis(
                    labels=labels_x,
                    label_size=24,
                    show_min=False,
                    show_max=False,
                ),
            ),
        )

    return ft.Container(
        data="analises_curva_container",
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=[
                legenda_topo,
                grafico_ctrl,
            ],
        ),
    )


def construir_donut_categorias_analises(
    fatias: list[dict[str, Any]],
    total: float,
    *,
    selected_id: str | None = None,
    page_ou_dark: ft.Page | bool | str | None = None,
    privacy_hidden: bool = False,
    tamanho: int = 148,
    espessura: int = 15,
    subtitulo_padrao: str = "no período",
) -> ft.Control:
    """
    Donut Chart interativo em `flet.canvas.Canvas` para `Raio-X de Categorias`:
    - Fatia selecionada ganha destaque visual (`espessura + 4`), demais atenuam para 0.70.
    - Centro 3 linhas: rótulo (categoria selecionada ou 'Total'), valor e percentual.
    """
    pal = obter_paleta_analises(page_ou_dark)
    tam = max(110, int(tamanho))
    esp_base = max(8, int(espessura))
    esp_sel = esp_base + 4
    margem = esp_sel // 2 + 6
    diametro = max(40, tam - (margem * 2))

    total_seguro = max(0.0, _num(total))
    shapes: list = [
        cv.Arc(
            x=margem,
            y=margem,
            width=diametro,
            height=diametro,
            start_angle=0,
            sweep_angle=2 * math.pi,
            use_center=False,
            paint=ft.Paint(
                color=T.cor_com_opacidade(pal["outline_variant"], 0.45),
                style=ft.PaintingStyle.STROKE,
                stroke_width=esp_base,
            ),
        )
    ]

    item_destaque: dict[str, Any] | None = None
    cor_destaque = pal["text_muted"]

    if total_seguro > 0.005 and fatias:
        ang = -math.pi / 2
        gap = 0.032 if len(fatias) > 1 else 0.0
        for idx, item in enumerate(fatias):
            if not isinstance(item, dict):
                continue
            val = max(0.0, _num(item.get("total", item.get("valor", 0.0))))
            if val <= 0.005:
                continue
            prop = max(0.0, min(1.0, val / total_seguro))
            sweep = max(0.025, (prop * 2 * math.pi) - gap)
            cor_raw = str(item.get("cor") or PALETA_CATEGORIAS_ANALISES[idx % len(PALETA_CATEGORIAS_ANALISES)])
            item_key = str(
                item.get("categoria_id")
                or item.get("id")
                or item.get("chave")
                or item.get("categoria")
                or item.get("nome")
                or idx
            )
            eh_sel = selected_id is not None and str(selected_id) == item_key
            if eh_sel:
                item_destaque = item
                cor_destaque = cor_raw

            cor_paint = (
                cor_raw
                if (selected_id is None or eh_sel)
                else T.cor_com_opacidade(cor_raw, 0.55)
            )
            shapes.append(
                cv.Arc(
                    x=margem,
                    y=margem,
                    width=diametro,
                    height=diametro,
                    start_angle=ang,
                    sweep_angle=sweep,
                    use_center=False,
                    paint=ft.Paint(
                        color=cor_paint,
                        style=ft.PaintingStyle.STROKE,
                        stroke_width=esp_sel if eh_sel else esp_base,
                        stroke_cap=ft.StrokeCap.BUTT,
                    ),
                )
            )
            ang += prop * 2 * math.pi

    if item_destaque is not None:
        lbl_top = str(item_destaque.get("categoria") or item_destaque.get("nome") or "Categoria")
        val_centro = _num(item_destaque.get("total", item_destaque.get("valor", 0.0)))
        pct_centro = _num(
            item_destaque.get("percentual")
            if item_destaque.get("percentual") is not None
            else item_destaque.get("pct"),
            (val_centro / total_seguro * 100.0) if total_seguro > 0 else 0.0,
        )
        lbl_bot = f"{pct_centro:.1f}%".replace(".", ",")
        cor_top = cor_destaque
    else:
        lbl_top = "Total"
        val_centro = total_seguro
        lbl_bot = subtitulo_padrao
        cor_top = pal["text_muted"]

    centro = ft.Container(
        width=tam,
        height=tam,
        alignment=ft.Alignment(0, 0),
        padding=pad(h=16),
        content=ft.Column(
            spacing=1,
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    lbl_top,
                    size=10.5,
                    weight=ft.FontWeight.W_600,
                    color=cor_top,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Text(
                    _fmt_moeda_chart(val_centro, privacy_hidden),
                    size=14 if tam <= 150 else 15.5,
                    weight=ft.FontWeight.W_700,
                    color=pal["text_primary"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Text(
                    lbl_bot,
                    size=11,
                    weight=ft.FontWeight.W_500,
                    color=pal["text_muted"],
                    max_lines=1,
                    text_align=ft.TextAlign.CENTER,
                ),
            ],
        ),
    )

    return ft.Stack(
        data="analises_donut_categorias",
        width=tam,
        height=tam,
        controls=[
            cv.Canvas(shapes=shapes, width=tam, height=tam),
            centro,
        ],
    )


def construir_barra_avista_parcelado(
    total_a_vista: float,
    total_parcelado: float,
    *,
    pct_a_vista: float | None = None,
    pct_parcelado: float | None = None,
    page_ou_dark: ft.Page | bool | str | None = None,
    privacy_hidden: bool = False,
) -> ft.Container:
    """
    Sub-card com barra segmentada 2 cores (`À vista` cyan vs `Parcelado` amber).
    Nunca utiliza `expand=0` (segmentos zerados são omitidos com segurança).
    """
    pal = obter_paleta_analises(page_ou_dark)
    av = max(0.0, _num(total_a_vista))
    pc = max(0.0, _num(total_parcelado))
    tot = av + pc

    if tot <= 0.005:
        p_av = 0.0
        p_pc = 0.0
    else:
        p_av = max(0.0, min(100.0, _num(pct_a_vista, av / tot * 100.0)))
        p_pc = max(0.0, min(100.0, _num(pct_parcelado, pc / tot * 100.0)))

    cor_av_txt = pal["cyan_pill_fg"]
    cor_pc_txt = pal["on_secondary_container"]
    cor_av_bar = "#06B6D4"
    cor_pc_bar = "#F59E0B"

    segmentos: list[ft.Control] = []
    if tot <= 0.005:
        segmentos.append(
            ft.Container(
                expand=1,
                height=8,
                border_radius=999,
                bgcolor=pal["surface_alt"],
            )
        )
    else:
        peso_av = int(round(p_av))
        peso_pc = int(round(p_pc))
        if av > 0.005:
            segmentos.append(
                ft.Container(
                    data="barra_credito_a_vista",
                    expand=max(1, peso_av),
                    height=8,
                    border_radius=999,
                    bgcolor=cor_av_bar,
                )
            )
        if pc > 0.005:
            segmentos.append(
                ft.Container(
                    data="barra_credito_parcelado",
                    expand=max(1, peso_pc),
                    height=8,
                    border_radius=999,
                    bgcolor=cor_pc_bar,
                )
            )

    return ft.Container(
        data="analises_barra_avista_parcelado",
        padding=pad(h=12, v=10),
        bgcolor=pal["surface_subtle"],
        border_radius=12,
        border=borda(1, pal["outline"]),
        content=ft.Column(
            spacing=8,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=6,
                    run_spacing=4,
                    controls=[
                        ft.Row(
                            spacing=5,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Container(width=7, height=7, border_radius=999, bgcolor=cor_av_bar),
                                ft.Text(
                                    f"À vista {p_av:.0f}% ({_fmt_moeda_chart(av, privacy_hidden)})",
                                    size=11,
                                    weight=ft.FontWeight.W_600,
                                    color=cor_av_txt,
                                    max_lines=1,
                                ),
                            ],
                        ),
                        ft.Row(
                            spacing=5,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Text(
                                    f"Parcelado {p_pc:.0f}% ({_fmt_moeda_chart(pc, privacy_hidden)})",
                                    size=11,
                                    weight=ft.FontWeight.W_600,
                                    color=cor_pc_txt,
                                    max_lines=1,
                                ),
                                ft.Container(width=7, height=7, border_radius=999, bgcolor=cor_pc_bar),
                            ],
                        ),
                    ],
                ),
                ft.Container(
                    height=8,
                    border_radius=999,
                    bgcolor=pal["surface_alt"],
                    clip_behavior=ft.ClipBehavior.HARD_EDGE,
                    content=ft.Row(spacing=2, controls=segmentos),
                ),
            ],
        ),
    )
