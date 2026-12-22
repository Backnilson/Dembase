"""
=============================================================================
DemBase v3 — views/widgets/ondas_chart_mobile.py  (Flet 1.0.1)
Card assinatura interativo "Curva das 4 Ondas" para Plano de Ondas Mobile
(`width < 1024px`) em Dark Mode e Light Mode, com geometria vetorial exata
via `compute_wave_chart_geometry` e renderização nativa em `flet.canvas.Canvas`.

Arquitetura:
  1. Reutiliza diretamente `compute_wave_chart_geometry` de
     `views.widgets.ondas_chart_desktop` para que cada nó luminoso seja
     desenhado EXATAMENTE em `(x_i, y_i)` sobre a curva spline.
  2. `ft.Stack` com altura finita `CHART_MOBILE_HEIGHT = 175.0` em 4 camadas:
     - Camada 1: faixa vertical de destaque na coluna da onda selecionada
       (esmeralda suave no azul / coral suave em déficit) + divisores sutis.
     - Camada 2: `flet.canvas.Canvas(ignore_interactions=True)` com linha
       tracejada `R$ 0`, degradês translúcidos até zero, spline cúbica suave
       trocando de cor EXATAMENTE no cruzamento de `y_zero`, e nós luminosos
       cravados em `(x_i, y_i)`.
     - Camada 3: rótulo discreto `R$ 0` alinhado à linha zero.
     - Camada 4: `N` colunas clicáveis transparentes (`expand=1`, `height=175`)
       com pílulas compactas de saldo (respeitando privacidade `R$ •••`) e
       tag `"Atual"` na onda ativa (`semana_atual` / `eh_onda_atual`).
  3. Barra inferior com `N` chips seletoras alinhadas (`O1 · 01–07` .. `O4 · 22–31`).

Blindagem Flet 1.0.1 Anti-Gray-Box:
  - ZERO `expand` dentro de `wrap=True`.
  - ZERO `expand=True` vertical dentro de ancestrais roláveis.
  - ZERO `Container(alignment=...)` sem `width` explícito em pílulas/chips/badges.
  - Dimensões finitas (`height=175`), ZERO `None` em `controls`, ZERO hex 8 dígitos.
=============================================================================
"""
from __future__ import annotations

import math
from typing import Any, Callable, Sequence

import flet as ft
import flet.canvas as cv

from core import theme as T
from core.constants import formatar_moeda, session_get
from core.theme import (
    RADIUS_FULL,
    RADIUS_MD,
    RADIUS_XL,
    borda,
    pad,
)
from views.widgets.ondas_chart_desktop import (
    MASCARA_PRIVACIDADE_ONDAS,
    compute_wave_chart_geometry,
)

# =============================================================================
# CONSTANTES EXPORTADAS
# =============================================================================
CHART_MOBILE_HEIGHT: float = 175.0
CHART_MOBILE_TOP_MARGIN: float = 42.0
CHART_MOBILE_BOTTOM_MARGIN: float = 42.0
CHART_MOBILE_DEFAULT_WIDTH: float = 330.0

_CENT: float = 0.005
_PILL_HEIGHT_EST: float = 22.0
_ATUAL_HEIGHT_EST: float = 16.0

__all__ = [
    "CHART_MOBILE_HEIGHT",
    "CHART_MOBILE_TOP_MARGIN",
    "CHART_MOBILE_BOTTOM_MARGIN",
    "CHART_MOBILE_DEFAULT_WIDTH",
    "MASCARA_PRIVACIDADE_ONDAS",
    "compute_wave_chart_geometry",
    "construir_card_curva_ondas_mobile",
    "construir_shapes_curva_mobile",
    "extrair_onda_id",
    "extrair_ordem_onda",
    "extrair_periodo_chip_onda",
    "formatar_label_chip_onda",
    "formatar_saldo_pilula_mobile",
    "obter_paleta_grafico_mobile",
    "resolver_indice_onda_selecionada",
    "resolver_largura_grafico_mobile",
    "resolver_tema_escuro_mobile",
]


# =============================================================================
# HELPERS NUMÉRICOS E DE EXTRAÇÃO PUROS
# =============================================================================
def _safe_float(valor: Any, default: float = 0.0) -> float:
    """Converte para float finito seguro; retorna `default` se NaN/Inf/inválido."""
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def _safe_positive(valor: Any, default: float) -> float:
    v = _safe_float(valor, default)
    return v if v > 0.0 else default


def _clamp(val: float, low: float, high: float) -> float:
    if high < low:
        return low
    return max(low, min(high, val))


def _eval_cubic_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    mt = 1.0 - t
    mt2 = mt * mt
    t2 = t * t
    w0 = mt2 * mt
    w1 = 3.0 * mt2 * t
    w2 = 3.0 * mt * t2
    w3 = t2 * t
    return (
        w0 * p0[0] + w1 * p1[0] + w2 * p2[0] + w3 * p3[0],
        w0 * p0[1] + w1 * p1[1] + w2 * p2[1] + w3 * p3[1],
    )


def _sample_bezier_y(
    seg: tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]],
    samples: int = 12,
) -> list[float]:
    p0, p1, p2, p3 = seg
    n_steps = max(4, int(samples))
    ys = [p0[1]]
    for i in range(1, n_steps):
        ys.append(_eval_cubic_bezier(p0, p1, p2, p3, i / n_steps)[1])
    ys.append(p3[1])
    return ys


def _extrair_saldo_final(onda: dict[str, Any]) -> float:
    raw = onda.get("saldo_final")
    if raw is None:
        raw = onda.get("saldo_fim")
    if raw is None:
        raw = onda.get("sobra_projetada", 0.0)
    return _safe_float(raw, 0.0)


def _extrair_falta_cobrir(onda: dict[str, Any]) -> float:
    raw = onda.get("falta_cobrir")
    if raw is None:
        raw = onda.get("deficit_liquido")
    if raw is None:
        sf = _extrair_saldo_final(onda)
        return max(0.0, -sf)
    return max(0.0, _safe_float(raw, 0.0))


def _extrair_eh_atual(onda: dict[str, Any]) -> bool:
    return bool(onda.get("semana_atual") or onda.get("eh_onda_atual"))


def extrair_ordem_onda(onda: dict[str, Any], idx: int) -> int:
    """Retorna o número ordinal 1-based da onda (`1..N`)."""
    raw = onda.get("ordem") if onda.get("ordem") is not None else onda.get("semana")
    try:
        n = int(raw)
        if n >= 1:
            return n
    except (TypeError, ValueError):
        pass
    return int(idx) + 1


def extrair_onda_id(onda: dict[str, Any], idx: int) -> str:
    """Extrai o identificador estável da onda (ex.: `semana_1`)."""
    for chave in ("onda_id", "semana_id", "id"):
        val = str(onda.get(chave) or "").strip()
        if val:
            return val
    return f"semana_{extrair_ordem_onda(onda, idx)}"


def extrair_periodo_chip_onda(onda: dict[str, Any], ordem: int) -> str:
    """Extrai o período curto real da onda para a chip seletora (ex.: `01–07`)."""
    for campo in ("label_data", "periodo", "label"):
        val = str(onda.get(campo) or "").strip()
        if val:
            return val
    d_ini = onda.get("dia_inicio")
    d_fim = onda.get("dia_fim")
    if d_ini is not None and d_fim is not None:
        try:
            return f"{int(d_ini):02d}–{int(d_fim):02d}"
        except (TypeError, ValueError):
            pass
    return f"S{int(ordem)}"


def formatar_label_chip_onda(onda: dict[str, Any], idx: int) -> str:
    """Formata o rótulo compacto da chip inferior (ex.: `O1 · 01–07`)."""
    ordem = extrair_ordem_onda(onda, idx)
    periodo = extrair_periodo_chip_onda(onda, ordem)
    return f"O{ordem} · {periodo}"


def formatar_saldo_pilula_mobile(valor: float, oculto: bool = False) -> str:
    """
    Formata o valor compacto da pílula sobre o nó no gráfico mobile:
    `-R$ 129`, `-R$ 196`, `+R$ 496`, `+R$ 962`, `R$ 0` (ou `R$ •••` se `oculto=True`).
    """
    if oculto:
        return MASCARA_PRIVACIDADE_ONDAS
    v = round(_safe_float(valor, 0.0), 2)
    if abs(v) <= _CENT:
        return "R$ 0"
    sinal = "+" if v > 0.0 else "-"
    abs_v = abs(v)
    if abs_v < 0.50:
        return f"{sinal}{formatar_moeda(abs_v)}"
    inteiro = int(round(abs_v))
    fmt_int = f"{inteiro:,}".replace(",", ".")
    return f"{sinal}R$ {fmt_int}"


def resolver_indice_onda_selecionada(
    ondas: Sequence[dict[str, Any]],
    onda_selecionada_id: str | None,
) -> int:
    """
    Resolve o índice ativo `[0..N-1]` a partir de `onda_selecionada_id`.
    Fallback determinístico: onda marcada como atual (`semana_atual` / `eh_onda_atual`),
    ou índice `0` (Onda 1) caso nenhuma onda seja a atual.
    """
    lista = list(ondas or [])
    if not lista:
        return 0
    alvo = str(onda_selecionada_id or "").strip()
    if alvo:
        for i, onda in enumerate(lista):
            if extrair_onda_id(onda, i) == alvo:
                return i
    for i, onda in enumerate(lista):
        if _extrair_eh_atual(onda):
            return i
    return 0


def resolver_tema_escuro_mobile(
    page: ft.Page | None,
    is_dark: bool | None = None,
) -> bool:
    """Resolve Dark/Light Mode de forma segura para a sessão (e mocks com `theme_mode`)."""
    if is_dark is not None:
        return bool(is_dark)
    if page is not None:
        pref_sess = session_get(page, "preferencia_tema", None)
        if pref_sess == "light":
            return False
        if pref_sess == "dark":
            return True
        tm = getattr(page, "theme_mode", None)
        if tm == ft.ThemeMode.LIGHT or str(tm).strip().lower() == "light":
            return False
        if tm == ft.ThemeMode.DARK or str(tm).strip().lower() == "dark":
            return True
    return bool(T.obter_tokens_tema(page).get("IS_DARK", True))


def resolver_largura_grafico_mobile(
    page: ft.Page | None,
    chart_width: float | None = None,
) -> float:
    """Calcula a largura útil inicial finita do canvas mobile."""
    if chart_width is not None:
        return _safe_positive(chart_width, CHART_MOBILE_DEFAULT_WIDTH)
    if page is not None:
        pw = _safe_float(getattr(page, "width", None), 0.0)
        if pw > 0.0:
            # Desconta margens da tela (32px) + padding interno do card (28px)
            return _clamp(pw - 60.0, 220.0, 960.0)
    return CHART_MOBILE_DEFAULT_WIDTH


# =============================================================================
# PALETA DE CORES STITCH MOBILE (DARK & LIGHT MODE)
# =============================================================================
def obter_paleta_grafico_mobile(is_dark: bool) -> dict[str, str]:
    """Retorna tokens 100% hex `#RRGGBB` para os containers e traços do gráfico mobile."""
    if is_dark:
        card_bg = "#141B26"
        plot_bg = T.blend_hex(card_bg, "#0B0F17", 0.60)
        return {
            "card_bg": card_bg,
            "card_border": "#222D3D",
            "plot_bg": plot_bg,
            "plot_border": "#222D3D",
            "divider": T.blend_hex(plot_bg, "#222D3D", 0.55),
            "zero_line": "#2E3B4E",
            "zero_badge_bg": card_bg,
            "text_primary": "#F3F4F6",
            "text_muted": "#9CA3AF",
            "pos_color": "#10B981",
            "pos_text_active": "#10B981",
            "pos_container": "#0E2923",
            "pos_on_container": "#34D399",
            "pos_pill_border": T.blend_hex(card_bg, "#10B981", 0.40),
            "pos_col_highlight": T.blend_hex(plot_bg, "#10B981", 0.12),
            "pos_chip_active_bg": T.blend_hex(card_bg, "#10B981", 0.14),
            "neg_color": "#EF4444",
            "neg_text_active": "#EF4444",
            "neg_container": "#2B1418",
            "neg_on_container": "#F87171",
            "neg_pill_border": T.blend_hex(card_bg, "#EF4444", 0.40),
            "neg_col_highlight": T.blend_hex(plot_bg, "#EF4444", 0.12),
            "neg_chip_active_bg": T.blend_hex(card_bg, "#EF4444", 0.14),
            "chip_inactive_bg": "#0B0F17",
            "chip_inactive_border": "#222D3D",
            "chip_inactive_text": "#9CA3AF",
        }

    return {
        "card_bg": "#FFFFFF",
        "card_border": "#E5E7EB",
        "plot_bg": "#FFFFFF",
        "plot_border": "#E5E7EB",
        "divider": "#E5E7EB",
        "zero_line": "#CBD5E1",
        "zero_badge_bg": "#FFFFFF",
        "text_primary": "#0F172A",
        "text_muted": "#475569",
        "pos_color": "#059669",
        "pos_text_active": "#047857",
        "pos_container": "#ECFDF5",
        "pos_on_container": "#047857",
        "pos_pill_border": "#A7F3D0",
        "pos_col_highlight": "#ECFDF5",
        "pos_chip_active_bg": "#ECFDF5",
        "neg_color": "#DC2626",
        "neg_text_active": "#B91C1C",
        "neg_container": "#FEF2F2",
        "neg_on_container": "#B91C1C",
        "neg_pill_border": "#FECACA",
        "neg_col_highlight": "#FEF2F2",
        "neg_chip_active_bg": "#FEF2F2",
        "chip_inactive_bg": "#F8FAFC",
        "chip_inactive_border": "#E5E7EB",
        "chip_inactive_text": "#0F172A",
    }


# =============================================================================
# CONSTRUÇÃO DOS SHAPES VETORIAIS (flet.canvas.Canvas — Flet 1.0.1)
# =============================================================================
def construir_shapes_curva_mobile(
    geom: dict[str, Any],
    selected_index: int,
    *,
    is_dark: bool,
    paleta: dict[str, str],
) -> list[cv.Shape]:
    """
    Gera as formas vetoriais Flet 1.0.1 da Curva das Ondas Mobile:
      1. Linha tracejada horizontal `R$ 0`
      2. Degradês translúcidos (coral abaixo, esmeralda acima)
      3. Brilho suave + traço principal bicolor trocando EXATAMENTE em `y_zero`
      4. Nós luminosos (halo + recorte + núcleo) cravados EXATAMENTE em `(x_i, y_i)`
    """
    shapes: list[cv.Shape] = []
    w = _safe_positive(geom.get("width"), CHART_MOBILE_DEFAULT_WIDTH)
    y_zero = _safe_float(geom.get("y_zero"), CHART_MOBILE_HEIGHT * 0.5)
    pos_color = paleta["pos_color"]
    neg_color = paleta["neg_color"]
    zero_line_color = paleta["zero_line"]
    cutout_bg = paleta["plot_bg"]

    # 1. Linha horizontal tracejada R$ 0
    shapes.append(
        cv.Line(
            x1=0.0,
            y1=y_zero,
            x2=w,
            y2=y_zero,
            paint=ft.Paint(
                color=zero_line_color,
                stroke_width=1.2,
                stroke_dash_pattern=[6, 4],
                style=ft.PaintingStyle.STROKE,
            ),
        )
    )

    def _chain_stroke_elements(
        chain: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]],
    ) -> list[cv.Path.PathElement]:
        elems: list[cv.Path.PathElement] = [cv.Path.MoveTo(chain[0][0][0], chain[0][0][1])]
        for _, cp1, cp2, p3 in chain:
            elems.append(cv.Path.CubicTo(cp1[0], cp1[1], cp2[0], cp2[1], p3[0], p3[1]))
        return elems

    def _chain_fill_elements(
        chain: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]],
    ) -> list[cv.Path.PathElement]:
        x_start, y_start = chain[0][0]
        x_end = chain[-1][3][0]
        elems: list[cv.Path.PathElement] = [
            cv.Path.MoveTo(x_start, y_zero),
            cv.Path.LineTo(x_start, y_start),
        ]
        for _, cp1, cp2, p3 in chain:
            elems.append(cv.Path.CubicTo(cp1[0], cp1[1], cp2[0], cp2[1], p3[0], p3[1]))
        elems.append(cv.Path.LineTo(x_end, y_zero))
        elems.append(cv.Path.Close())
        return elems

    def _chain_y_extrema(
        chain: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]],
    ) -> tuple[float, float]:
        ys_vals = [y_zero]
        for seg in chain:
            ys_vals.extend(_sample_bezier_y(seg, 12))
        return min(ys_vals), max(ys_vals)

    # 2. Preenchimentos degradê translúcidos até y_zero
    for chain in geom.get("neg_bezier_chains") or []:
        if not chain:
            continue
        _, max_y = _chain_y_extrema(chain)
        if max_y - y_zero <= 0.5:
            continue
        shapes.append(
            cv.Path(
                elements=_chain_fill_elements(chain),
                paint=ft.Paint(
                    style=ft.PaintingStyle.FILL,
                    anti_alias=True,
                    gradient=ft.PaintLinearGradient(
                        begin=ft.Offset(0.0, y_zero),
                        end=ft.Offset(0.0, max_y),
                        colors=[
                            T.cor_com_opacidade(neg_color, 0.06 if is_dark else 0.04),
                            T.cor_com_opacidade(neg_color, 0.30 if is_dark else 0.18),
                        ],
                        color_stops=[0.0, 1.0],
                    ),
                ),
            )
        )

    for chain in geom.get("pos_bezier_chains") or []:
        if not chain:
            continue
        min_y, _ = _chain_y_extrema(chain)
        if y_zero - min_y <= 0.5:
            continue
        shapes.append(
            cv.Path(
                elements=_chain_fill_elements(chain),
                paint=ft.Paint(
                    style=ft.PaintingStyle.FILL,
                    anti_alias=True,
                    gradient=ft.PaintLinearGradient(
                        begin=ft.Offset(0.0, min_y),
                        end=ft.Offset(0.0, y_zero),
                        colors=[
                            T.cor_com_opacidade(pos_color, 0.32 if is_dark else 0.20),
                            T.cor_com_opacidade(pos_color, 0.04 if is_dark else 0.03),
                        ],
                        color_stops=[0.0, 1.0],
                    ),
                ),
            )
        )

    # 3. Brilho suave + traço principal bicolor exato no cruzamento de y_zero
    glow_opacity = 0.22 if is_dark else 0.14
    for chain in geom.get("neg_bezier_chains") or []:
        if not chain:
            continue
        elems = _chain_stroke_elements(chain)
        shapes.append(
            cv.Path(
                elements=elems,
                paint=ft.Paint(
                    color=T.cor_com_opacidade(neg_color, glow_opacity),
                    style=ft.PaintingStyle.STROKE,
                    stroke_width=6.0,
                    stroke_cap=ft.StrokeCap.ROUND,
                    stroke_join=ft.StrokeJoin.ROUND,
                    anti_alias=True,
                ),
            )
        )
        shapes.append(
            cv.Path(
                elements=elems,
                paint=ft.Paint(
                    color=neg_color,
                    style=ft.PaintingStyle.STROKE,
                    stroke_width=3.0,
                    stroke_cap=ft.StrokeCap.ROUND,
                    stroke_join=ft.StrokeJoin.ROUND,
                    anti_alias=True,
                ),
            )
        )

    for chain in geom.get("pos_bezier_chains") or []:
        if not chain:
            continue
        elems = _chain_stroke_elements(chain)
        shapes.append(
            cv.Path(
                elements=elems,
                paint=ft.Paint(
                    color=T.cor_com_opacidade(pos_color, glow_opacity),
                    style=ft.PaintingStyle.STROKE,
                    stroke_width=6.0,
                    stroke_cap=ft.StrokeCap.ROUND,
                    stroke_join=ft.StrokeJoin.ROUND,
                    anti_alias=True,
                ),
            )
        )
        shapes.append(
            cv.Path(
                elements=elems,
                paint=ft.Paint(
                    color=pos_color,
                    style=ft.PaintingStyle.STROKE,
                    stroke_width=3.0,
                    stroke_cap=ft.StrokeCap.ROUND,
                    stroke_join=ft.StrokeJoin.ROUND,
                    anti_alias=True,
                ),
            )
        )

    # 4. Nós luminosos desenhados EXATAMENTE em (x_i, y_i) sobre a curva
    for node in geom.get("nodes") or []:
        idx = int(node["index"])
        nx = float(node["x"])
        ny = float(node["y"])
        is_sel = idx == selected_index
        node_color = pos_color if node["is_positive"] else neg_color

        # Halo luminoso externo
        shapes.append(
            cv.Circle(
                x=nx,
                y=ny,
                radius=11.0 if is_sel else 8.5,
                paint=ft.Paint(
                    color=T.cor_com_opacidade(node_color, 0.28 if is_sel else 0.20),
                    style=ft.PaintingStyle.FILL,
                    anti_alias=True,
                ),
            )
        )
        # Anel de recorte para nitidez sobre a curva
        shapes.append(
            cv.Circle(
                x=nx,
                y=ny,
                radius=6.8 if is_sel else 5.6,
                paint=ft.Paint(
                    color=cutout_bg,
                    style=ft.PaintingStyle.FILL,
                    anti_alias=True,
                ),
            )
        )
        # Núcleo sólido exatamente em (nx, ny)
        shapes.append(
            cv.Circle(
                x=nx,
                y=ny,
                radius=5.4 if is_sel else 4.4,
                paint=ft.Paint(
                    color=node_color,
                    style=ft.PaintingStyle.FILL,
                    anti_alias=True,
                ),
            )
        )

    return shapes


# =============================================================================
# WIDGET PRINCIPAL — CARD "CURVA DAS 4 ONDAS" MOBILE
# =============================================================================
def construir_card_curva_ondas_mobile(
    page: ft.Page | None,
    plano: dict[str, Any],
    onda_selecionada_id: str | None,
    on_select_onda: Callable[[str], Any] | None = None,
    *,
    oculto: bool = False,
    is_dark: bool | None = None,
    chart_width: float | None = None,
) -> ft.Container:
    """
    Constrói o card assinatura interativo "Curva das 4 Ondas" Mobile (Dark & Light).

    Args:
        page: Instância `ft.Page` (ou `None` em testes unitários).
        plano: Dicionário retornado por `calcular_plano_ondas(...)` contendo `ondas`.
        onda_selecionada_id: ID da onda selecionada (ex.: `"semana_3"`). Se `None`
            ou ausente, destaca automaticamente a onda atual (`semana_atual` /
            `eh_onda_atual`) ou a primeira onda.
        on_select_onda: Callback chamado com `onda_id: str` ao tocar numa coluna
            do gráfico ou numa chip seletora inferior.
        oculto: Quando `True`, mascara os saldos das pílulas com `R$ •••`.
        is_dark: Override explícito de tema (`True` Dark / `False` Light).
        chart_width: Largura inicial explícita do canvas (útil para testes).
    """
    escuro = resolver_tema_escuro_mobile(page, is_dark)
    pal = obter_paleta_grafico_mobile(escuro)
    privado = bool(oculto)
    h_plot = CHART_MOBILE_HEIGHT
    w_init = resolver_largura_grafico_mobile(page, chart_width)

    ondas_raw = plano.get("ondas") if isinstance(plano, dict) else []
    lista_ondas = [o for o in (ondas_raw or []) if isinstance(o, dict)]
    n = len(lista_ondas)
    sel_idx = resolver_indice_onda_selecionada(lista_ondas, onda_selecionada_id)

    def _emit_select(oid: str) -> None:
        if callable(on_select_onda) and oid:
            on_select_onda(oid)

    # ── Cabeçalho em 1 linha: Título à esquerda · Legenda compacta à direita ─
    titulo_card = "Curva das 4 Ondas" if n in (0, 4) else f"Curva das {n} Ondas"

    legenda_pos = ft.Row(
        spacing=4,
        tight=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        wrap=False,
        controls=[
            ft.Container(
                width=8,
                height=8,
                border_radius=RADIUS_FULL,
                bgcolor=pal["pos_color"],
            ),
            ft.Text(
                "No azul",
                size=11,
                weight=ft.FontWeight.W_600,
                color=pal["text_muted"],
                max_lines=1,
            ),
        ],
    )

    legenda_neg = ft.Row(
        spacing=4,
        tight=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        wrap=False,
        controls=[
            ft.Container(
                width=8,
                height=8,
                border_radius=RADIUS_FULL,
                bgcolor=pal["neg_color"],
            ),
            ft.Text(
                "Atenção",
                size=11,
                weight=ft.FontWeight.W_600,
                color=pal["text_muted"],
                max_lines=1,
            ),
        ],
    )

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        wrap=False,
        controls=[
            ft.Text(
                titulo_card,
                size=16,
                weight=ft.FontWeight.W_600,
                color=pal["text_primary"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
            ft.Row(
                spacing=10,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                wrap=False,
                controls=[legenda_pos, legenda_neg],
            ),
        ],
    )

    # ── Estado vazio seguro (N == 0) ────────────────────────────────────────
    if n == 0:
        return ft.Container(
            bgcolor=pal["card_bg"],
            border_radius=RADIUS_XL,
            border=borda(1, pal["card_border"]),
            shadow=T.card_shadow(escuro),
            padding=pad(all_=14),
            data="ondas_chart_mobile_card",
            content=ft.Column(
                spacing=12,
                controls=[
                    cabecalho,
                    ft.Container(
                        height=h_plot,
                        border_radius=RADIUS_MD,
                        bgcolor=pal["plot_bg"],
                        border=borda(1, pal["plot_border"]),
                        padding=pad(h=16, v=12),
                        data="ondas_chart_mobile_area",
                        content=ft.Column(
                            height=h_plot - 24.0,
                            alignment=ft.MainAxisAlignment.CENTER,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Text(
                                    "Cadastre receitas previstas para visualizar a curva das ondas.",
                                    size=12.5,
                                    color=pal["text_muted"],
                                    text_align=ft.TextAlign.CENTER,
                                ),
                            ],
                        ),
                    ),
                ],
            ),
        )

    # ── Geometria vetorial pura compartilhada com o motor Desktop ───────────
    saldos = [_extrair_saldo_final(o) for o in lista_ondas]
    geom = compute_wave_chart_geometry(
        saldos,
        width=w_init,
        height=h_plot,
        top_margin=CHART_MOBILE_TOP_MARGIN,
        bottom_margin=CHART_MOBILE_BOTTOM_MARGIN,
    )
    y_zero = float(geom["y_zero"])
    nodes = list(geom["nodes"])

    # ── Camada 1: Faixa vertical de destaque na onda selecionada ────────────
    bg_cols: list[ft.Control] = []
    for idx, (onda, node) in enumerate(zip(lista_ondas, nodes)):
        onda_id = extrair_onda_id(onda, idx)
        is_sel = idx == sel_idx
        is_pos = bool(node["is_positive"])
        falta = _extrair_falta_cobrir(onda)
        tem_deficit = falta > _CENT or (not is_pos)

        if is_sel:
            col_bg = pal["neg_col_highlight"] if tem_deficit else pal["pos_col_highlight"]
        else:
            col_bg = None

        col_border = (
            ft.Border(right=ft.BorderSide(1.0, pal["divider"]))
            if idx < n - 1
            else None
        )

        bg_cols.append(
            ft.Container(
                expand=1,
                height=h_plot,
                bgcolor=col_bg,
                border=col_border,
                data=f"onda_chart_bg_{onda_id}",
            )
        )

    camada_colunas_bg = ft.Row(
        left=0,
        right=0,
        top=0,
        bottom=0,
        spacing=0,
        wrap=False,
        controls=bg_cols,
    )

    # ── Camada 2: Canvas vetorial nativo envolto em Container(ignore_interactions=True) ─
    canvas_dims = [w_init, h_plot]
    canvas_shapes = construir_shapes_curva_mobile(
        geom,
        sel_idx,
        is_dark=escuro,
        paleta=pal,
    )

    canvas_curva = cv.Canvas(
        height=h_plot,
        shapes=canvas_shapes,
        data="ondas_chart_mobile_canvas",
    )

    camada_canvas = ft.Container(
        left=0,
        right=0,
        top=0,
        bottom=0,
        height=h_plot,
        ignore_interactions=True,
        data="ondas_chart_mobile_canvas_wrap",
        content=canvas_curva,
    )

    def _on_canvas_resize(e: Any) -> None:
        new_w = _safe_float(getattr(e, "width", 0.0), 0.0)
        new_h = _safe_float(getattr(e, "height", h_plot), h_plot)
        if new_w < 80.0:
            return
        if new_h <= 0.0:
            new_h = h_plot
        if abs(new_w - canvas_dims[0]) < 2.0 and abs(new_h - canvas_dims[1]) < 2.0:
            return
        canvas_dims[0] = new_w
        canvas_dims[1] = new_h
        nova_geom = compute_wave_chart_geometry(
            saldos,
            width=new_w,
            height=new_h,
            top_margin=CHART_MOBILE_TOP_MARGIN,
            bottom_margin=CHART_MOBILE_BOTTOM_MARGIN,
        )
        canvas_curva.shapes = construir_shapes_curva_mobile(
            nova_geom,
            sel_idx,
            is_dark=escuro,
            paleta=pal,
        )
        try:
            canvas_curva.update()
        except Exception:
            pass

    canvas_curva.on_resize = _on_canvas_resize

    # ── Camada 3: Rótulo discreto "R$ 0" na esquerda da linha zero ──────────
    zero_badge_top = _clamp(y_zero - 20.0, 4.0, max(4.0, h_plot - 22.0))
    camada_rotulo_zero = ft.Container(
        left=6,
        top=zero_badge_top,
        padding=pad(h=5, v=1),
        border_radius=6,
        bgcolor=pal["zero_badge_bg"],
        border=borda(1, pal["card_border"]) if not escuro else None,
        ignore_interactions=True,
        content=ft.Text(
            "R$ 0",
            size=10,
            weight=ft.FontWeight.W_600,
            color=pal["text_muted"],
            max_lines=1,
        ),
    )

    # ── Camada 4: N colunas tocáveis + pílulas de saldo + tag "Atual" ───────
    colunas_interativas: list[ft.Control] = []
    for idx, (onda, node) in enumerate(zip(lista_ondas, nodes)):
        onda_id = extrair_onda_id(onda, idx)
        is_sel = idx == sel_idx
        is_pos = bool(node["is_positive"])
        eh_atual = _extrair_eh_atual(onda)
        saldo_val = float(node["value"])
        ny = float(node["y"])
        pill_above = bool(node["pill_above"])

        raw_pill_top = (ny - 31.0) if pill_above else (ny + 11.0)
        pill_top = _clamp(raw_pill_top, 4.0, max(4.0, h_plot - _PILL_HEIGHT_EST - 4.0))

        txt_saldo = formatar_saldo_pilula_mobile(saldo_val, privado)
        if is_sel:
            if is_pos:
                pill_bg = pal["pos_container"]
                pill_fg = pal["pos_text_active"]
                pill_border = borda(1, pal["pos_color"])
            else:
                pill_bg = pal["neg_container"]
                pill_fg = pal["neg_color"]
                pill_border = borda(1, pal["neg_color"])
        else:
            pill_bg = pal["card_bg"]
            pill_fg = pal["pos_text_active"] if is_pos else pal["neg_color"]
            pill_border = borda(
                1,
                pal["pos_pill_border"] if is_pos else pal["neg_pill_border"],
            )

        pilula_row = ft.Row(
            left=0,
            right=0,
            top=pill_top,
            alignment=ft.MainAxisAlignment.CENTER,
            wrap=False,
            controls=[
                ft.Container(
                    padding=pad(h=6, v=2),
                    border_radius=RADIUS_FULL,
                    bgcolor=pill_bg,
                    border=pill_border,
                    data=f"onda_chart_pill_{onda_id}",
                    content=ft.Text(
                        txt_saldo,
                        size=10.5,
                        weight=ft.FontWeight.W_600,
                        color=pill_fg,
                        max_lines=1,
                    ),
                ),
            ],
        )

        col_stack_controls: list[ft.Control] = [pilula_row]

        if eh_atual:
            raw_atual_top = (ny + 11.0) if pill_above else (ny - 24.0)
            atual_top = _clamp(raw_atual_top, 4.0, max(4.0, h_plot - _ATUAL_HEIGHT_EST - 4.0))
            atual_color = pal["pos_on_container"] if is_pos else pal["neg_on_container"]
            col_stack_controls.append(
                ft.Row(
                    left=0,
                    right=0,
                    top=atual_top,
                    alignment=ft.MainAxisAlignment.CENTER,
                    wrap=False,
                    controls=[
                        ft.Text(
                            "Atual",
                            size=10.5,
                            weight=ft.FontWeight.W_600,
                            color=atual_color,
                            max_lines=1,
                        ),
                    ],
                )
            )

        colunas_interativas.append(
            ft.Container(
                expand=1,
                height=h_plot,
                ink=True,
                data=f"onda_chart_col_{onda_id}",
                on_click=lambda _e, oid=onda_id: _emit_select(oid),
                content=ft.Stack(
                    height=h_plot,
                    controls=col_stack_controls,
                ),
            )
        )

    camada_interativa = ft.Row(
        left=0,
        right=0,
        top=0,
        bottom=0,
        spacing=0,
        wrap=False,
        controls=colunas_interativas,
    )

    area_grafico = ft.Container(
        height=h_plot,
        border_radius=RADIUS_MD,
        bgcolor=pal["plot_bg"],
        border=borda(1, pal["plot_border"]),
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        data="ondas_chart_mobile_area",
        content=ft.Stack(
            height=h_plot,
            controls=[
                camada_colunas_bg,
                camada_canvas,
                camada_rotulo_zero,
                camada_interativa,
            ],
        ),
    )

    # ── Barra inferior de N chips seletoras alinhadas ───────────────────────
    chips: list[ft.Control] = []
    for idx, (onda, node) in enumerate(zip(lista_ondas, nodes)):
        onda_id = extrair_onda_id(onda, idx)
        is_sel = idx == sel_idx
        falta = _extrair_falta_cobrir(onda)
        tem_deficit = falta > _CENT or (not bool(node["is_positive"]))
        dot_color = pal["neg_color"] if tem_deficit else pal["pos_color"]
        label_chip = formatar_label_chip_onda(onda, idx)

        if is_sel:
            if tem_deficit:
                chip_bg = pal["neg_chip_active_bg"]
                chip_border = borda(1, pal["neg_color"])
                chip_fg = pal["neg_text_active"]
            else:
                chip_bg = pal["pos_chip_active_bg"]
                chip_border = borda(1, pal["pos_color"])
                chip_fg = pal["pos_text_active"]
        else:
            chip_bg = pal["chip_inactive_bg"]
            chip_border = borda(1, pal["chip_inactive_border"])
            chip_fg = pal["chip_inactive_text"]

        chips.append(
            ft.Container(
                expand=1,
                border_radius=RADIUS_MD,
                bgcolor=chip_bg,
                border=chip_border,
                padding=pad(h=4, v=8),
                ink=True,
                data=f"onda_chip_{onda_id}",
                on_click=lambda _e, oid=onda_id: _emit_select(oid),
                content=ft.Row(
                    spacing=4,
                    alignment=ft.MainAxisAlignment.CENTER,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=False,
                    controls=[
                        ft.Container(
                            width=6,
                            height=6,
                            border_radius=RADIUS_FULL,
                            bgcolor=dot_color,
                        ),
                        ft.Text(
                            label_chip,
                            size=10.5,
                            weight=ft.FontWeight.W_600,
                            color=chip_fg,
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ],
                ),
            )
        )

    barra_chips = ft.Row(
        spacing=6,
        wrap=False,
        data="ondas_chart_mobile_chips",
        controls=chips,
    )

    return ft.Container(
        bgcolor=pal["card_bg"],
        border_radius=RADIUS_XL,
        border=borda(1, pal["card_border"]),
        shadow=T.card_shadow(escuro),
        padding=pad(all_=14),
        data="ondas_chart_mobile_card",
        content=ft.Column(
            spacing=12,
            controls=[
                cabecalho,
                area_grafico,
                barra_chips,
            ],
        ),
    )
