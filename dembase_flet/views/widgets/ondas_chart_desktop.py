"""
=============================================================================
DemBase v3 — views/widgets/ondas_chart_desktop.py  (Flet 1.0.1)
Gráfico interativo nativo ("Curva das 4 Ondas") da tela Plano de Ondas Desktop
em Dark Mode e Light Mode, com geometria pura testável e renderização vetorial
via `flet.canvas.Canvas`.

Arquitetura:
  1. `compute_wave_chart_geometry(...)`: motor matemático 100% puro que calcula
     `y_zero` proporcional, coordenadas exatas dos nós `(x_i, y_i)`, spline
     cúbica monótona (Fritsch-Carlson -> Bezier cúbico) passando EXATAMENTE
     por cada nó sem overshoot, cruzamentos analíticos/bissecção com `y_zero`
     e divisão exata de traços/polígonos positivos (esmeralda) e negativos
     (coral) inclusive com múltiplos cruzamentos do zero.
  2. `construir_card_curva_ondas_desktop(...)`: card Desktop completo com
     cabeçalho em 1 linha, `ft.Stack(height=220)` combinando colunas de
     destaque, `cv.Canvas` (linha tracejada `R$ 0`, degradês translúcidos,
     brilho + traço bicolor exato, nós luminosos exatamente sobre a curva),
     pílulas flutuantes de saldo + tag `"▾ Onda Atual"`, e barra seletora
     integrada de N cards-aba sincronizados.

Blindagem Flet 1.0.1 Anti-Gray-Box:
  - ZERO `expand` dentro de `wrap=True`.
  - ZERO `expand=True` vertical dentro de ancestrais roláveis.
  - Dimensões finitas (`height=220`), `expand=1` inteiro positivo apenas em
    `Row(wrap=False)`, ZERO `None` em `controls`, ZERO hex de 8 dígitos.
=============================================================================
"""
from __future__ import annotations

import math
from typing import Any, Callable, Sequence

import flet as ft
import flet.canvas as cv

from core import theme as T
from core.constants import formatar_moeda
from core.theme import (
    RADIUS_FULL,
    RADIUS_MD,
    RADIUS_XL,
    borda,
    pad,
)

# =============================================================================
# CONSTANTES DE GEOMETRIA E PRIVACIDADE
# =============================================================================
MASCARA_PRIVACIDADE_ONDAS: str = "R$ •••"
_EPS_ZERO: float = 1e-6
_CENT: float = 0.005
_SAMPLES_PER_BEZIER: int = 24
_PILL_HEIGHT_EST: float = 24.0


# =============================================================================
# HELPERS NUMÉRICOS E DE FORMATAÇÃO PUROS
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


def _safe_non_negative(valor: Any, default: float) -> float:
    v = _safe_float(valor, default)
    return v if v >= 0.0 else default


def _clamp(val: float, low: float, high: float) -> float:
    if high < low:
        return low
    return max(low, min(high, val))


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _lerp2(p0: tuple[float, float], p1: tuple[float, float], t: float) -> tuple[float, float]:
    return (_lerp(p0[0], p1[0], t), _lerp(p0[1], p1[1], t))


def _eval_cubic_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    """Avalia uma curva de Bezier cúbica em `t ∈ [0, 1]`."""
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


def _split_cubic_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[
    tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]],
    tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]],
]:
    """Subdivide exatamente uma Bezier cúbica em `t` via algoritmo de Casteljau."""
    q0 = _lerp2(p0, p1, t)
    q1 = _lerp2(p1, p2, t)
    q2 = _lerp2(p2, p3, t)
    r0 = _lerp2(q0, q1, t)
    r1 = _lerp2(q1, q2, t)
    s0 = _lerp2(r0, r1, t)
    return (p0, q0, r0, s0), (s0, r1, q2, p3)


def _find_bezier_y_roots(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    y_target: float,
    samples: int = 32,
) -> list[float]:
    """
    Encontra todas as raízes internas `t ∈ (0, 1)` onde `B_y(t) == y_target`
    usando varredura fina + bissecção de alta precisão (50 iterações).
    """
    roots: list[float] = []
    prev_t = 0.0
    prev_f = p0[1] - y_target

    for step in range(1, samples + 1):
        curr_t = step / samples
        curr_f = _eval_cubic_bezier(p0, p1, p2, p3, curr_t)[1] - y_target

        if abs(curr_f) <= 1e-9 and 0.0 < curr_t < 1.0:
            if not roots or abs(curr_t - roots[-1]) > 1e-6:
                roots.append(curr_t)
        elif (prev_f < 0.0 < curr_f) or (prev_f > 0.0 > curr_f):
            lo, hi = prev_t, curr_t
            f_lo = prev_f
            for _ in range(50):
                mid = 0.5 * (lo + hi)
                f_mid = _eval_cubic_bezier(p0, p1, p2, p3, mid)[1] - y_target
                if abs(f_mid) <= 1e-12:
                    lo = hi = mid
                    break
                if (f_lo < 0.0 and f_mid < 0.0) or (f_lo > 0.0 and f_mid > 0.0):
                    lo = mid
                    f_lo = f_mid
                else:
                    hi = mid
            root_t = 0.5 * (lo + hi)
            if 1e-6 < root_t < 1.0 - 1e-6:
                if not roots or abs(root_t - roots[-1]) > 1e-5:
                    roots.append(root_t)

        prev_t = curr_t
        prev_f = curr_f

    return roots


def _split_bezier_at_y_zero(
    seg: tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]],
    y_zero: float,
) -> list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]]:
    """
    Subdivide um segmento Bezier cúbico em todos os pontos onde cruza `y_zero`,
    garantindo que cada sub-segmento retornado fique inteiramente acima ou abaixo de `y_zero`.
    """
    p0, p1, p2, p3 = seg
    roots = _find_bezier_y_roots(p0, p1, p2, p3, y_zero)
    if not roots:
        return [seg]

    pieces: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]] = []
    cur = seg
    t_prev = 0.0
    for t_root in roots:
        denom = 1.0 - t_prev
        if denom <= 1e-9:
            break
        t_local = _clamp((t_root - t_prev) / denom, 0.0, 1.0)
        if t_local <= 1e-6 or t_local >= 1.0 - 1e-6:
            continue
        left_seg, right_seg = _split_cubic_bezier(*cur, t_local)
        # Fixa exatamente y == y_zero no ponto de encontro para zero deriva numérica
        cross_pt = (left_seg[3][0], y_zero)
        left_seg = (left_seg[0], left_seg[1], left_seg[2], cross_pt)
        right_seg = (cross_pt, right_seg[1], right_seg[2], right_seg[3])
        pieces.append(left_seg)
        cur = right_seg
        t_prev = t_root

    pieces.append(cur)
    return pieces


def _sample_bezier(
    seg: tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]],
    samples: int = _SAMPLES_PER_BEZIER,
) -> list[tuple[float, float]]:
    """Amostra uma Bezier cúbica incluindo exatamente `p0` (t=0) e `p3` (t=1)."""
    p0, p1, p2, p3 = seg
    n_steps = max(4, int(samples))
    pts: list[tuple[float, float]] = [p0]
    for i in range(1, n_steps):
        pts.append(_eval_cubic_bezier(p0, p1, p2, p3, i / n_steps))
    pts.append(p3)
    return pts


def _monotone_tangents(xs: list[float], ys: list[float]) -> list[float]:
    """
    Calcula tangentes suaves Fritsch-Carlson (monótonas por trecho) para spline
    cúbica de Hermite. Garante:
      - Passagem EXATA em cada nó `(xs[i], ys[i])`
      - Zero overshoot em máximos/mínimos locais (tangente horizontal nos extremos)
      - Continuidade C¹ suave sem cruzamentos espúrios da linha `y_zero`
    """
    n = len(xs)
    if n <= 1:
        return [0.0] * n

    slopes: list[float] = []
    for i in range(n - 1):
        dx = xs[i + 1] - xs[i]
        slopes.append((ys[i + 1] - ys[i]) / dx if abs(dx) > 1e-9 else 0.0)

    tangents = [0.0] * n
    # Extremos com tangente horizontal para caimento orgânico nas pontas
    tangents[0] = 0.0
    tangents[-1] = 0.0

    for i in range(1, n - 1):
        d_prev = slopes[i - 1]
        d_next = slopes[i]
        if d_prev * d_next <= 0.0:
            # Extremo local ou platô -> tangente horizontal (zero overshoot)
            tangents[i] = 0.0
        else:
            # Média harmônica ponderada (Fritsch-Carlson) suavemente amortecida
            dx_prev = xs[i] - xs[i - 1]
            dx_next = xs[i + 1] - xs[i]
            w1 = 2.0 * dx_next + dx_prev
            w2 = dx_next + 2.0 * dx_prev
            m_i = (w1 + w2) / (w1 / d_prev + w2 / d_next)
            # Clamping de monotonicidade estrita (<= 2.5 * min(|d_prev|, |d_next|))
            lim = 2.5 * min(abs(d_prev), abs(d_next))
            tangents[i] = _clamp(m_i, -lim, lim)

    return tangents


def _classify_sub_bezier(
    seg: tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]],
    y_zero: float,
) -> str:
    """Retorna `'neg'` se o sub-segmento fica abaixo de `y_zero` (`y > y_zero`), senão `'pos'`."""
    mid_y = _eval_cubic_bezier(*seg, 0.5)[1]
    if mid_y > y_zero + _EPS_ZERO:
        return "neg"
    if mid_y < y_zero - _EPS_ZERO:
        return "pos"
    # Checagem extra em 0.25 e 0.75 caso seja quase horizontal
    y_q1 = _eval_cubic_bezier(*seg, 0.25)[1]
    y_q3 = _eval_cubic_bezier(*seg, 0.75)[1]
    if max(y_q1, y_q3) > y_zero + _EPS_ZERO:
        return "neg"
    return "pos"


# =============================================================================
# 1. FUNÇÃO PURA DE GEOMETRIA DO GRÁFICO
# =============================================================================
def compute_wave_chart_geometry(
    values: Sequence[float] | None,
    width: float = 1000.0,
    height: float = 220.0,
    top_margin: float = 42.0,
    bottom_margin: float = 42.0,
) -> dict[str, Any]:
    """
    Calcula toda a geometria vetorial da Curva das Ondas de forma 100% pura,
    determinística e à prova de `ZeroDivisionError`, NaN/Inf e casos extremos.

    Garantias matemáticas:
      - Cada nó `(x_i, y_i)` coincide EXATAMENTE com a coordenada da curva em `x_i`.
      - Todas as ondas `0.0` -> `y_zero` centralizado e nós exatamente sobre `y_zero`.
      - Todas positivas (`> 0`) -> `y_zero` próximo à margem inferior e curva acima.
      - Todas negativas (`< 0`) -> `y_zero` próximo à margem superior e curva abaixo.
      - Múltiplos cruzamentos do zero -> troca exata de cor em cada cruzamento.
      - 1, 2, 3, 4 ou 5+ ondas suportados (`x_i = (i + 0.5) / N * width`).
    """
    w = _safe_positive(width, 1000.0)
    h = _safe_positive(height, 220.0)
    tm = _safe_non_negative(top_margin, 42.0)
    bm = _safe_non_negative(bottom_margin, 42.0)

    # Garante faixa vertical útil não-degenerada mesmo com alturas pequenas
    min_band = min(20.0, h * 0.35)
    max_margins = max(0.0, h - min_band)
    if (tm + bm) > max_margins and (tm + bm) > 0.0:
        fator = max_margins / (tm + bm)
        tm *= fator
        bm *= fator

    y_top = tm
    y_bottom = h - bm
    plot_h = max(1.0, y_bottom - y_top)

    raw_vals = list(values or [])
    clean_vals = [_safe_float(v, 0.0) for v in raw_vals]
    n = len(clean_vals)

    if n == 0:
        return {
            "width": w,
            "height": h,
            "y_zero": y_top + plot_h * 0.5,
            "nodes": [],
            "curve_points": [],
            "zero_crossings": [],
            "pos_segments": [],
            "neg_segments": [],
            "pos_area_polygons": [],
            "neg_area_polygons": [],
            "bezier_segments": [],
            "pos_bezier_chains": [],
            "neg_bezier_chains": [],
        }

    # ── 1. Cálculo proporcional de y_zero e coordenadas dos nós ─────────────
    max_v = max(clean_vals)
    min_v = min(clean_vals)

    if abs(max_v) <= _EPS_ZERO and abs(min_v) <= _EPS_ZERO:
        # Caso extremo 1: todas as ondas com saldo 0.0
        y_zero = y_top + plot_h * 0.5
        ys = [y_zero for _ in clean_vals]
    elif min_v >= -_EPS_ZERO and max_v > _EPS_ZERO:
        # Caso extremo 2: todas positivas (>= 0, com pelo menos uma > 0)
        y_zero = y_bottom
        avail_pos = max(1.0, y_zero - y_top)
        ys = [
            y_zero if abs(v) <= _EPS_ZERO else (y_zero - (v / max_v) * avail_pos)
            for v in clean_vals
        ]
    elif max_v <= _EPS_ZERO and min_v < -_EPS_ZERO:
        # Caso extremo 3: todas negativas (<= 0, com pelo menos uma < 0)
        y_zero = y_top
        avail_neg = max(1.0, y_bottom - y_zero)
        abs_min = abs(min_v)
        ys = [
            y_zero if abs(v) <= _EPS_ZERO else (y_zero + (abs(v) / abs_min) * avail_neg)
            for v in clean_vals
        ]
    else:
        # Caso geral: mistura de positivos e negativos
        span = max_v - min_v
        raw_ratio = max_v / span if span > _EPS_ZERO else 0.5
        # Mantém y_zero proporcional e sempre visível dentro da banda útil
        ratio = _clamp(raw_ratio, 0.14, 0.86)
        y_zero = y_top + ratio * plot_h
        avail_pos = max(1.0, y_zero - y_top)
        avail_neg = max(1.0, y_bottom - y_zero)
        abs_min = abs(min_v)
        ys = []
        for v in clean_vals:
            if abs(v) <= _EPS_ZERO:
                ys.append(y_zero)
            elif v > 0.0:
                ys.append(y_zero - (v / max_v) * avail_pos)
            else:
                ys.append(y_zero + (abs(v) / abs_min) * avail_neg)

    xs = [((i + 0.5) / n) * w for i in range(n)]

    # ── 2. Metadados dos nós e posicionamento clamped das pílulas ───────────
    pill_min_y = 6.0
    pill_max_y = max(pill_min_y, h - _PILL_HEIGHT_EST - 6.0)
    nodes: list[dict[str, Any]] = []
    for i, (val, nx, ny) in enumerate(zip(clean_vals, xs, ys)):
        is_pos = val >= -_CENT
        pill_above = is_pos
        raw_pill_y = (ny - 34.0) if pill_above else (ny + 12.0)
        pill_y = _clamp(raw_pill_y, pill_min_y, pill_max_y)
        nodes.append(
            {
                "index": i,
                "value": val,
                "x": nx,
                "y": ny,
                "is_positive": is_pos,
                "pill_y": pill_y,
                "pill_above": pill_above,
            }
        )

    # ── 3. Construção dos segmentos Bezier cúbicos passando EXATAMENTE nos nós ─
    tangents = _monotone_tangents(xs, ys)
    raw_beziers: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]] = []

    def _same_side_edge_y(y_anchor: float, y_neighbor: float, factor: float) -> float:
        """Calcula borda esquerda/direita suave sem cruzar `y_zero` nem sair da banda."""
        if abs(y_anchor - y_zero) <= _EPS_ZERO:
            return y_zero
        candidate = y_anchor + factor * (y_anchor - y_neighbor)
        if y_anchor < y_zero:
            # Lado positivo: manter estritamente acima ou em y_zero e dentro do topo seguro
            top_lim = max(8.0, y_top * 0.65)
            return _clamp(candidate, top_lim, max(top_lim, y_zero - 2.0))
        # Lado negativo: manter estritamente abaixo de y_zero e dentro da base segura
        bot_lim = min(h - 8.0, h - bm * 0.65)
        return _clamp(candidate, min(bot_lim, y_zero + 2.0), bot_lim)

    # Extensão esquerda: x=0 -> x_0
    y_left = ys[0] if n == 1 else _same_side_edge_y(ys[0], ys[1], 0.18)
    dx_left = xs[0]
    p_left = (0.0, y_left)
    p_first = (xs[0], ys[0])
    raw_beziers.append(
        (
            p_left,
            (dx_left / 3.0, y_left),
            (xs[0] - dx_left / 3.0, ys[0] - (dx_left / 3.0) * tangents[0]),
            p_first,
        )
    )

    # Segmentos internos entre nós consecutivos: P_i -> P_{i+1}
    for i in range(n - 1):
        x0, y0 = xs[i], ys[i]
        x1, y1 = xs[i + 1], ys[i + 1]
        dx = x1 - x0
        cp1 = (x0 + dx / 3.0, y0 + (dx / 3.0) * tangents[i])
        cp2 = (x1 - dx / 3.0, y1 - (dx / 3.0) * tangents[i + 1])
        raw_beziers.append(((x0, y0), cp1, cp2, (x1, y1)))

    # Extensão direita: x_{n-1} -> x=w
    y_right = ys[-1] if n == 1 else _same_side_edge_y(ys[-1], ys[-2], 0.14)
    dx_right = w - xs[-1]
    p_last = (xs[-1], ys[-1])
    p_right = (w, y_right)
    raw_beziers.append(
        (
            p_last,
            (xs[-1] + dx_right / 3.0, ys[-1] + (dx_right / 3.0) * tangents[-1]),
            (w - dx_right / 3.0, y_right),
            p_right,
        )
    )

    bezier_segments: list[dict[str, tuple[float, float]]] = [
        {"p0": seg[0], "cp1": seg[1], "cp2": seg[2], "p3": seg[3]}
        for seg in raw_beziers
    ]

    # ── 4. Subdivisão exata nos cruzamentos com y_zero ──────────────────────
    split_beziers: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]] = []
    for seg in raw_beziers:
        split_beziers.extend(_split_bezier_at_y_zero(seg, y_zero))

    # ── 5. Agrupamento em cadeias contínuas positivas/negativas & amostras ──
    curve_points: list[tuple[float, float]] = []
    zero_crossings: list[tuple[float, float]] = []
    pos_bezier_chains: list[list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]]] = []
    neg_bezier_chains: list[list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]]] = []

    current_side: str | None = None
    current_chain: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]] = []

    for sub in split_beziers:
        side = _classify_sub_bezier(sub, y_zero)
        sampled = _sample_bezier(sub, _SAMPLES_PER_BEZIER)
        if not curve_points:
            curve_points.extend(sampled)
        else:
            curve_points.extend(sampled[1:])

        if current_side is None:
            current_side = side
            current_chain = [sub]
        elif side == current_side:
            current_chain.append(sub)
        else:
            # Cruzamento exato detectado na fronteira entre cadeias!
            cross_pt = (sub[0][0], y_zero)
            if not zero_crossings or abs(cross_pt[0] - zero_crossings[-1][0]) > 1e-5:
                zero_crossings.append(cross_pt)
            if current_side == "pos":
                pos_bezier_chains.append(current_chain)
            else:
                neg_bezier_chains.append(current_chain)
            current_side = side
            current_chain = [sub]

    if current_chain:
        if current_side == "pos":
            pos_bezier_chains.append(current_chain)
        else:
            neg_bezier_chains.append(current_chain)

    def _chain_to_polyline(
        chain: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]],
    ) -> list[tuple[float, float]]:
        pts: list[tuple[float, float]] = []
        for seg in chain:
            s_pts = _sample_bezier(seg, _SAMPLES_PER_BEZIER)
            if not pts:
                pts.extend(s_pts)
            else:
                pts.extend(s_pts[1:])
        return pts

    def _polyline_to_area_polygon(pts: list[tuple[float, float]]) -> list[tuple[float, float]] | None:
        if len(pts) < 2:
            return None
        # Ignora polígonos degenerados (ex.: curva 100% sobre y_zero)
        if not any(abs(py - y_zero) > _EPS_ZERO for _, py in pts):
            return None
        x_start = pts[0][0]
        x_end = pts[-1][0]
        poly: list[tuple[float, float]] = [(x_start, y_zero)]
        poly.extend(pts)
        poly.append((x_end, y_zero))
        return poly

    pos_segments: list[list[tuple[float, float]]] = []
    pos_area_polygons: list[list[tuple[float, float]]] = []
    for chain in pos_bezier_chains:
        poly_line = _chain_to_polyline(chain)
        if poly_line:
            pos_segments.append(poly_line)
            area_poly = _polyline_to_area_polygon(poly_line)
            if area_poly:
                pos_area_polygons.append(area_poly)

    neg_segments: list[list[tuple[float, float]]] = []
    neg_area_polygons: list[list[tuple[float, float]]] = []
    for chain in neg_bezier_chains:
        poly_line = _chain_to_polyline(chain)
        if poly_line:
            neg_segments.append(poly_line)
            area_poly = _polyline_to_area_polygon(poly_line)
            if area_poly:
                neg_area_polygons.append(area_poly)

    return {
        "width": w,
        "height": h,
        "y_zero": y_zero,
        "nodes": nodes,
        "curve_points": curve_points,
        "zero_crossings": zero_crossings,
        "pos_segments": pos_segments,
        "neg_segments": neg_segments,
        "pos_area_polygons": pos_area_polygons,
        "neg_area_polygons": neg_area_polygons,
        "bezier_segments": bezier_segments,
        "pos_bezier_chains": pos_bezier_chains,
        "neg_bezier_chains": neg_bezier_chains,
    }


# =============================================================================
# HELPERS DE EXTRAÇÃO DOS DADOS REAIS DAS ONDAS
# =============================================================================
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


def _extrair_periodo_curto(onda: dict[str, Any], ordem: int) -> str:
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
    return f"Sem. {ordem}"


def _extrair_status_entrada(onda: dict[str, Any], eh_atual: bool) -> str:
    if eh_atual:
        return "Atual"
    st = str(onda.get("status_entrada") or onda.get("status_label") or "").strip()
    if st:
        return st
    st_raw = str(onda.get("status") or "").strip()
    if st_raw and st_raw.lower() not in ("coberta", "deficit", "atencao", "atenção"):
        return st_raw
    return "Prevista"


def _extrair_pendente(onda: dict[str, Any]) -> float:
    raw = onda.get("pendente")
    if raw is None:
        raw = onda.get("total_pendente")
    if raw is None:
        raw = onda.get("pendentes_descobertos", 0.0)
    return max(0.0, _safe_float(raw, 0.0))


def _extrair_qtd_itens(onda: dict[str, Any]) -> int:
    if onda.get("qtd_itens") is not None:
        try:
            return max(0, int(onda["qtd_itens"]))
        except (TypeError, ValueError):
            pass
    itens = onda.get("itens")
    receitas = onda.get("receitas")
    lista_itens = list(itens) if isinstance(itens, (list, tuple)) else []
    lista_recs = list(receitas) if isinstance(receitas, (list, tuple)) else []
    # Evita dupla contagem caso `itens` já contenha entradas explicitamente marcadas como receita
    tem_rec_em_itens = any(
        isinstance(it, dict) and str(it.get("tipo_item") or it.get("tipo") or "").strip().lower() == "receita"
        for it in lista_itens
    )
    return len(lista_itens) + (0 if tem_rec_em_itens else len(lista_recs))


def _formatar_saldo_pilula(valor: float, oculto: bool) -> str:
    if oculto:
        return MASCARA_PRIVACIDADE_ONDAS
    v = round(_safe_float(valor, 0.0), 2)
    if v > _CENT:
        return f"+{formatar_moeda(v)}"
    if v < -_CENT:
        return f"-{formatar_moeda(abs(v))}"
    return formatar_moeda(0.0)


def _formatar_moeda_compacta(valor: float, oculto: bool) -> str:
    if oculto:
        return MASCARA_PRIVACIDADE_ONDAS
    v = round(max(0.0, _safe_float(valor, 0.0)), 2)
    return formatar_moeda(v)


# =============================================================================
# CONSTRUÇÃO DOS SHAPES VETORIAIS (flet.canvas.Canvas — Flet 1.0.1)
# =============================================================================
def _build_canvas_shapes(
    geom: dict[str, Any],
    selected_index: int,
    *,
    is_dark: bool,
    paleta: dict[str, str],
) -> list[cv.Shape]:
    """Gera todas as formas vetoriais Flet 1.0.1 para a curva de ondas."""
    shapes: list[cv.Shape] = []
    w = geom["width"]
    y_zero = geom["y_zero"]
    pos_color = paleta["pos_color"]
    neg_color = paleta["neg_color"]
    zero_line_color = paleta["zero_line"]
    card_bg = paleta["card_bg"]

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

    # Helper para transformar uma cadeia de segmentos Bezier em cv.Path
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
            for pt in _sample_bezier(seg, 12):
                ys_vals.append(pt[1])
        return min(ys_vals), max(ys_vals)

    # 2. Preenchimentos degradê translúcidos (coral abaixo, esmeralda acima)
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
                            T.cor_com_opacidade(neg_color, 0.04 if is_dark else 0.02),
                            T.cor_com_opacidade(neg_color, 0.28 if is_dark else 0.14),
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
                            T.cor_com_opacidade(pos_color, 0.30 if is_dark else 0.16),
                            T.cor_com_opacidade(pos_color, 0.03 if is_dark else 0.02),
                        ],
                        color_stops=[0.0, 1.0],
                    ),
                ),
            )
        )

    # 3. Brilho suave + traço principal da spline (troca de cor EXATA em y_zero)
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
                    stroke_width=6.5,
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
                    stroke_width=6.5,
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

    # 4. Círculos luminosos + halo desenhados EXATAMENTE em (x_i, y_i) sobre a curva
    for node in geom.get("nodes") or []:
        idx = int(node["index"])
        nx = float(node["x"])
        ny = float(node["y"])
        is_sel = idx == selected_index
        node_color = pos_color if node["is_positive"] else neg_color

        # Halo externo luminoso
        shapes.append(
            cv.Circle(
                x=nx,
                y=ny,
                radius=13.0 if is_sel else 10.0,
                paint=ft.Paint(
                    color=T.cor_com_opacidade(node_color, 0.28 if is_sel else 0.18),
                    style=ft.PaintingStyle.FILL,
                    anti_alias=True,
                ),
            )
        )
        # Anel de recorte para contraste sobre o traço
        shapes.append(
            cv.Circle(
                x=nx,
                y=ny,
                radius=7.6 if is_sel else 6.2,
                paint=ft.Paint(
                    color=card_bg,
                    style=ft.PaintingStyle.FILL,
                    anti_alias=True,
                ),
            )
        )
        # Núcleo sólido do nó exatamente em (nx, ny)
        shapes.append(
            cv.Circle(
                x=nx,
                y=ny,
                radius=6.0 if is_sel else 4.8,
                paint=ft.Paint(
                    color=node_color,
                    style=ft.PaintingStyle.FILL,
                    anti_alias=True,
                ),
            )
        )

    return shapes


def _resolver_paleta_grafico(is_dark: bool, tokens: dict[str, Any] | None = None) -> dict[str, str]:
    tk = dict(tokens) if isinstance(tokens, dict) else T.obter_tokens_tema("dark" if is_dark else "light")
    if is_dark:
        return {
            "card_bg": tk.get("SURFACE", "#141B26"),
            "card_border": tk.get("BORDER", "#222D3D"),
            "plot_bg": T.cor_com_opacidade(tk.get("BG", "#0B0F17"), 0.65),
            "plot_border": T.cor_com_opacidade(tk.get("BORDER", "#222D3D"), 0.80),
            "tab_bg": tk.get("BG", "#0B0F17"),
            "zero_line": tk.get("OUTLINE_VARIANT", "#2E3B4E"),
            "zero_badge_bg": T.cor_com_opacidade(tk.get("SURFACE", "#141B26"), 0.92),
            "text_primary": tk.get("TEXT_PRIMARY", "#F3F4F6"),
            "text_muted": tk.get("TEXT_MUTED", "#9CA3AF"),
            "pos_color": "#10B981",
            "pos_on_solid": "#052E1E",
            "pos_container": tk.get("PRIMARY_CONTAINER", "#0E2923"),
            "pos_on_container": tk.get("ON_PRIMARY_CONTAINER", "#34D399"),
            "neg_color": "#EF4444",
            "neg_on_solid": "#FFFFFF",
            "neg_container": tk.get("ERROR_CONTAINER", "#2B1418"),
            "neg_on_container": tk.get("ON_ERROR_CONTAINER", "#F87171"),
            "divider": T.cor_com_opacidade("#222D3D", 0.50),
        }
    return {
        "card_bg": tk.get("SURFACE", "#FFFFFF"),
        "card_border": tk.get("BORDER", "#E5E7EB"),
        "plot_bg": T.cor_com_opacidade(tk.get("BG", "#F4F6F9"), 0.65),
        "plot_border": tk.get("BORDER", "#E5E7EB"),
        "tab_bg": tk.get("BG", "#F4F6F9"),
        "zero_line": tk.get("OUTLINE_VARIANT", "#CBD5E1"),
        "zero_badge_bg": tk.get("SURFACE", "#FFFFFF"),
        "text_primary": tk.get("TEXT_PRIMARY", "#0F172A"),
        "text_muted": tk.get("TEXT_MUTED", "#637289"),
        "pos_color": "#059669",
        "pos_solid_bg": "#047857",
        "pos_on_solid": "#FFFFFF",
        "pos_container": tk.get("PRIMARY_CONTAINER", "#ECFDF5"),
        "pos_on_container": tk.get("ON_PRIMARY_CONTAINER", "#065F46"),
        "neg_color": "#DC2626",
        "neg_on_solid": "#FFFFFF",
        "neg_container": tk.get("ERROR_CONTAINER", "#FEE2E2"),
        "neg_on_container": tk.get("ON_ERROR_CONTAINER", "#991B1B"),
        "divider": tk.get("BORDER", "#E5E7EB"),
    }


# =============================================================================
# 2. WIDGET PRINCIPAL — CARD "CURVA DAS 4 ONDAS" DESKTOP
# =============================================================================
def construir_card_curva_ondas_desktop(
    ondas: list[dict[str, Any]],
    selected_index: int = 0,
    on_select_wave: Callable[[int], Any] | None = None,
    *,
    is_dark: bool = True,
    ocultar_valores: bool = False,
    chart_width: float = 1000.0,
    chart_height: float = 220.0,
    tokens: dict[str, Any] | None = None,
) -> ft.Container:
    """
    Constrói o card assinatura "Curva das 4 Ondas" da tela Plano de Ondas Desktop
    (Dark & Light Mode), com:
      - Cabeçalho em 1 linha (título + subtítulo à esquerda; legenda limpa à direita)
      - Gráfico vetorial nativo (`ft.Stack(height=220)` + `cv.Canvas` responsivo)
      - Pílulas flutuantes de saldo + tag `"▾ Onda Atual"` alinhadas por coluna
      - Barra seletora integrada na base com N cards-aba sincronizados
    """
    lista_ondas = [o for o in (ondas or []) if isinstance(o, dict)]
    n = len(lista_ondas)
    sel_idx = max(0, min(n - 1, int(selected_index))) if n > 0 else 0
    oculto = bool(ocultar_valores)
    h_plot = _safe_positive(chart_height, 220.0)
    w_init = _safe_positive(chart_width, 1000.0)
    pal = _resolver_paleta_grafico(is_dark, tokens)

    def _emit_select(idx: int) -> None:
        if callable(on_select_wave) and 0 <= idx < n:
            on_select_wave(idx)

    # ── Cabeçalho em 1 linha ────────────────────────────────────────────────
    titulo_card = "Curva das 4 Ondas" if n in (0, 4) else f"Curva das {n} Ondas"

    legenda_pos = ft.Row(
        spacing=6,
        tight=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Container(
                width=8,
                height=8,
                border_radius=RADIUS_FULL,
                bgcolor=pal["pos_color"],
            ),
            ft.Text(
                "Acima de R$ 0 (No azul)",
                size=11.5,
                weight=ft.FontWeight.W_500,
                color=pal["text_muted"],
            ),
        ],
    )

    legenda_neg = ft.Row(
        spacing=6,
        tight=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Container(
                width=8,
                height=8,
                border_radius=RADIUS_FULL,
                bgcolor=pal["neg_color"],
            ),
            ft.Text(
                "Abaixo de R$ 0 (Atenção)",
                size=11.5,
                weight=ft.FontWeight.W_500,
                color=pal["text_muted"],
            ),
        ],
    )

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        wrap=False,
        controls=[
            ft.Row(
                spacing=10,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text(
                        titulo_card,
                        size=16,
                        weight=ft.FontWeight.W_700,
                        color=pal["text_primary"],
                    ),
                    ft.Text(
                        "Clique em uma onda para detalhar ou mover contas",
                        size=12,
                        color=pal["text_muted"],
                    ),
                ],
            ),
            ft.Row(
                spacing=16,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[legenda_pos, legenda_neg],
            ),
        ],
    )

    # Estado vazio seguro (0 ondas)
    if n == 0:
        return ft.Container(
            bgcolor=pal["card_bg"],
            border_radius=RADIUS_XL,
            border=borda(1, pal["card_border"]),
            shadow=T.card_shadow(is_dark),
            padding=pad(all_=18),
            content=ft.Column(
                spacing=12,
                controls=[
                    cabecalho,
                    ft.Container(
                        height=h_plot,
                        border_radius=RADIUS_MD,
                        bgcolor=pal["plot_bg"],
                        border=borda(1, pal["plot_border"]),
                        alignment=ft.Alignment(0, 0),
                        content=ft.Text(
                            "Cadastre receitas previstas para visualizar a curva das ondas.",
                            size=13,
                            color=pal["text_muted"],
                        ),
                    ),
                ],
            ),
        )

    # ── Geometria da curva ──────────────────────────────────────────────────
    saldos = [_extrair_saldo_final(o) for o in lista_ondas]
    geom = compute_wave_chart_geometry(
        saldos,
        width=w_init,
        height=h_plot,
        top_margin=42.0,
        bottom_margin=42.0,
    )
    y_zero = float(geom["y_zero"])
    nodes = list(geom["nodes"])

    # ── Camada 1: Fundo e destaque vertical das colunas ─────────────────────
    bg_cols: list[ft.Control] = []
    for idx, (onda, node) in enumerate(zip(lista_ondas, nodes)):
        is_sel = idx == sel_idx
        is_pos = bool(node["is_positive"])
        if is_sel:
            if is_pos:
                col_bg = (
                    T.cor_com_opacidade("#10B981", 0.08)
                    if is_dark
                    else T.cor_com_opacidade("#ECFDF5", 0.65)
                )
                col_side = (
                    T.cor_com_opacidade("#10B981", 0.35)
                    if is_dark
                    else T.cor_com_opacidade("#059669", 0.50)
                )
            else:
                col_bg = (
                    T.cor_com_opacidade("#EF4444", 0.09)
                    if is_dark
                    else T.cor_com_opacidade("#FEE2E2", 0.55)
                )
                col_side = (
                    T.cor_com_opacidade("#EF4444", 0.35)
                    if is_dark
                    else T.cor_com_opacidade("#DC2626", 0.50)
                )
            col_border = ft.Border(
                left=ft.BorderSide(1.0, col_side),
                right=ft.BorderSide(1.0, col_side),
            )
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

    # ── Camada 2: Canvas vetorial 60fps com on_resize responsivo ────────────
    canvas_dims = [w_init, h_plot]
    canvas_shapes = _build_canvas_shapes(
        geom,
        sel_idx,
        is_dark=is_dark,
        paleta=pal,
    )

    canvas_curva = cv.Canvas(
        left=0,
        right=0,
        top=0,
        bottom=0,
        height=h_plot,
        shapes=canvas_shapes,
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
            top_margin=42.0,
            bottom_margin=42.0,
        )
        canvas_curva.shapes = _build_canvas_shapes(
            nova_geom,
            sel_idx,
            is_dark=is_dark,
            paleta=pal,
        )
        try:
            canvas_curva.update()
        except Exception:
            pass

    canvas_curva.on_resize = _on_canvas_resize

    # ── Camada 3: Rótulo discreto "R$ 0" na esquerda da linha zero ──────────
    zero_badge_top = _clamp(y_zero - 22.0, 4.0, max(4.0, h_plot - 24.0))
    camada_rotulo_zero = ft.Container(
        left=10,
        top=zero_badge_top,
        padding=pad(h=6, v=2),
        border_radius=6,
        bgcolor=pal["zero_badge_bg"],
        border=borda(1, pal["card_border"]) if not is_dark else None,
        ignore_interactions=True,
        content=ft.Text(
            "R$ 0",
            size=10.5,
            weight=ft.FontWeight.W_600,
            color=pal["text_muted"],
        ),
    )

    # ── Camada 4: Pílulas flutuantes + tag "▾ Onda Atual" + colunas clicáveis ─
    colunas_interativas: list[ft.Control] = []
    for idx, (onda, node) in enumerate(zip(lista_ondas, nodes)):
        is_sel = idx == sel_idx
        is_pos = bool(node["is_positive"])
        eh_atual = _extrair_eh_atual(onda)
        saldo_val = float(node["value"])
        ny = float(node["y"])
        pill_above = bool(node["pill_above"])
        pill_top = float(node["pill_y"])

        # Evita colisão visual entre tag "▾ Onda Atual" (top=6..28) e pílula de saldo
        if eh_atual and pill_above and pill_top < 32.0:
            pill_top = _clamp(ny + 12.0, 32.0, max(32.0, h_plot - _PILL_HEIGHT_EST - 6.0))
        else:
            pill_top = _clamp(pill_top, 6.0, max(6.0, h_plot - _PILL_HEIGHT_EST - 6.0))

        txt_saldo = _formatar_saldo_pilula(saldo_val, oculto)
        if is_sel:
            if is_pos:
                pill_bg = pal["pos_color"] if is_dark else pal.get("pos_solid_bg", "#047857")
                pill_fg = pal["pos_on_solid"]
                pill_border = borda(1, pal["pos_color"])
            else:
                pill_bg = pal["neg_color"]
                pill_fg = pal["neg_on_solid"]
                pill_border = borda(1, pal["neg_color"])
        else:
            pill_bg = pal["card_bg"]
            pill_fg = (
                pal["pos_color"] if is_dark else pal["pos_on_container"]
            ) if is_pos else pal["neg_color"]
            pill_border = borda(
                1,
                T.cor_com_opacidade(pal["pos_color"] if is_pos else pal["neg_color"], 0.45),
            )

        pilula_saldo = ft.Container(
            left=0,
            right=0,
            top=pill_top,
            alignment=ft.Alignment(0, 0),
            content=ft.Container(
                padding=pad(h=10 if is_sel else 8, v=3),
                border_radius=RADIUS_FULL,
                bgcolor=pill_bg,
                border=pill_border,
                content=ft.Text(
                    txt_saldo,
                    size=11.5 if is_sel else 11,
                    weight=ft.FontWeight.W_700 if is_sel else ft.FontWeight.W_600,
                    color=pill_fg,
                    max_lines=1,
                ),
            ),
        )

        col_stack_controls: list[ft.Control] = []
        if eh_atual:
            col_stack_controls.append(
                ft.Container(
                    left=0,
                    right=0,
                    top=6,
                    alignment=ft.Alignment(0, 0),
                    content=ft.Container(
                        padding=pad(h=9, v=2),
                        border_radius=RADIUS_FULL,
                        bgcolor=pal["pos_container"],
                        border=borda(1, T.cor_com_opacidade(pal["pos_color"], 0.40)),
                        content=ft.Text(
                            "▾ Onda Atual",
                            size=10.5,
                            weight=ft.FontWeight.W_700,
                            color=pal["pos_on_container"],
                            max_lines=1,
                        ),
                    ),
                )
            )
        col_stack_controls.append(pilula_saldo)

        colunas_interativas.append(
            ft.Container(
                expand=1,
                height=h_plot,
                ink=True,
                on_click=lambda _e, i=idx: _emit_select(i),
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
        content=ft.Stack(
            height=h_plot,
            controls=[
                camada_colunas_bg,
                canvas_curva,
                camada_rotulo_zero,
                camada_interativa,
            ],
        ),
    )

    # ── Barra Seletora Integrada na Base (N Cards-Aba) ──────────────────────
    cards_aba: list[ft.Control] = []
    for idx, (onda, node) in enumerate(zip(lista_ondas, nodes)):
        is_sel = idx == sel_idx
        raw_ordem = onda.get("ordem") if onda.get("ordem") is not None else onda.get("semana")
        ordem_num = int(_safe_float(raw_ordem, float(idx + 1)))
        ordem = ordem_num if ordem_num >= 1 else (idx + 1)
        periodo_curto = _extrair_periodo_curto(onda, ordem)
        eh_atual = _extrair_eh_atual(onda)
        status_ent_txt = _extrair_status_entrada(onda, eh_atual)
        falta = _extrair_falta_cobrir(onda)
        pendente = _extrair_pendente(onda)
        qtd_itens = _extrair_qtd_itens(onda)
        tem_deficit = falta > _CENT or (not bool(node["is_positive"]))

        if is_sel:
            if tem_deficit:
                tab_bg = (
                    T.cor_com_opacidade("#EF4444", 0.12)
                    if is_dark
                    else "#FEE2E2"
                )
                tab_border = borda(1.5, pal["neg_color"])
            else:
                tab_bg = (
                    T.cor_com_opacidade("#10B981", 0.12)
                    if is_dark
                    else "#ECFDF5"
                )
                tab_border = borda(1.5, pal["pos_color"])
        else:
            tab_bg = pal["tab_bg"]
            tab_border = borda(1, pal["card_border"])

        # Pílula de status na linha 2
        if falta > _CENT:
            pill_status = ft.Container(
                padding=pad(h=8, v=2),
                border_radius=RADIUS_FULL,
                bgcolor=pal["neg_container"],
                border=borda(1, T.cor_com_opacidade(pal["neg_color"], 0.30)),
                content=ft.Text(
                    f"Falta {_formatar_moeda_compacta(falta, oculto)}",
                    size=10.5,
                    weight=ft.FontWeight.W_600,
                    color=pal["neg_on_container"],
                    max_lines=1,
                ),
            )
        elif eh_atual and pendente <= _CENT:
            pill_status = ft.Text(
                "Semana atual · No azul",
                size=11,
                weight=ft.FontWeight.W_600,
                color=pal["pos_color"] if is_dark else pal["pos_on_container"],
                max_lines=1,
            )
        elif pendente > _CENT:
            pill_status = ft.Container(
                padding=pad(h=8, v=2),
                border_radius=RADIUS_FULL,
                bgcolor=pal["pos_container"],
                border=borda(1, T.cor_com_opacidade(pal["pos_color"], 0.30)),
                content=ft.Text(
                    f"No azul · Pend. {_formatar_moeda_compacta(pendente, oculto)}",
                    size=10.5,
                    weight=ft.FontWeight.W_600,
                    color=pal["pos_on_container"],
                    max_lines=1,
                ),
            )
        else:
            pill_status = ft.Container(
                padding=pad(h=8, v=2),
                border_radius=RADIUS_FULL,
                bgcolor=pal["pos_container"],
                border=borda(1, T.cor_com_opacidade(pal["pos_color"], 0.30)),
                content=ft.Text(
                    "No azul",
                    size=10.5,
                    weight=ft.FontWeight.W_600,
                    color=pal["pos_on_container"],
                    max_lines=1,
                ),
            )

        rotulo_itens = "1 item" if qtd_itens == 1 else f"{qtd_itens} itens"
        cor_status_dir = (
            (pal["pos_color"] if is_dark else pal["pos_on_container"])
            if eh_atual
            else pal["text_muted"]
        )

        cards_aba.append(
            ft.Container(
                expand=1,
                border_radius=RADIUS_MD,
                bgcolor=tab_bg,
                border=tab_border,
                padding=pad(h=12, v=10),
                ink=True,
                on_click=lambda _e, i=idx: _emit_select(i),
                content=ft.Column(
                    spacing=6,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            wrap=False,
                            controls=[
                                ft.Text(
                                    f"Onda {ordem} · {periodo_curto}",
                                    size=12.5,
                                    weight=ft.FontWeight.W_600,
                                    color=pal["text_primary"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    status_ent_txt,
                                    size=11,
                                    weight=ft.FontWeight.W_600 if eh_atual else ft.FontWeight.W_500,
                                    color=cor_status_dir,
                                    max_lines=1,
                                ),
                            ],
                        ),
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            wrap=False,
                            controls=[
                                pill_status,
                                ft.Text(
                                    rotulo_itens,
                                    size=11.5,
                                    color=pal["text_muted"],
                                    max_lines=1,
                                ),
                            ],
                        ),
                    ],
                ),
            )
        )

    barra_seletora = ft.Row(
        spacing=12,
        wrap=False,
        controls=cards_aba,
    )

    return ft.Container(
        bgcolor=pal["card_bg"],
        border_radius=RADIUS_XL,
        border=borda(1, pal["card_border"]),
        shadow=T.card_shadow(is_dark),
        padding=pad(all_=18),
        content=ft.Column(
            spacing=12,
            controls=[
                cabecalho,
                area_grafico,
                barra_seletora,
            ],
        ),
    )
