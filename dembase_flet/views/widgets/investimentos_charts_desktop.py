"""
=============================================================================
DemBase v3 — views/widgets/investimentos_charts_desktop.py  (Flet 1.0.1)
Gráficos Desktop lado a lado da tela de Investimentos (Dark & Light Mode):
  1. Efeito Bola de Neve (Evolução Patrimonial — barras empilhadas 6 meses)
  2. Histórico Mensal: Aportes vs. Juros (barras agrupadas 6 meses)

Arquitetura:
  - Camada 100% pura de geometria matemática:
      * `compute_evolucao_chart_geometry(evolucao_patrimonial)`
      * `compute_historico_mensal_geometry(historico_mensal)`
    Blindadas contra `None`, listas vazias, valores zerados, negativos,
    `NaN`/`Inf` e `ZeroDivisionError`.
  - Camada pura de UI Flet 1.0.1 (zero chamadas ao Supabase/banco):
      * `construir_card_bola_de_neve(...)`
      * `construir_card_historico_mensal(...)`
      * `construir_secao_graficos_desktop(...)`

Blindagem Flet 1.0.1 Anti-Gray-Box:
  - ZERO `expand` dentro de `wrap=True` (todos os `Row`/`Column` com `wrap=False`).
  - ZERO `expand` vertical sob ancestrais roláveis (apenas `expand=1` horizontal).
  - Dimensões finitas e não-negativas (`PLOT_HEIGHT = 190`).
  - ZERO `None` em `controls`, ZERO hex de 8 dígitos (`#RRGGBBAA`).
=============================================================================
"""
from __future__ import annotations

import math
from typing import Any

import flet as ft

from core import theme as T
from core.constants import formatar_moeda
from core.theme import RADIUS_FULL, borda, pad

# =============================================================================
# CONSTANTES DE LAYOUT, GEOMETRIA E PRIVACIDADE
# =============================================================================
PLOT_HEIGHT: int = 190
LABEL_BAND_HEIGHT: int = 24
BAR_PLOT_HEIGHT: int = 134
X_AXIS_HEIGHT: int = 32  # 24 + 134 + 32 == 190px exatos
MAX_BAR_HEIGHT: float = 122.0
MIN_POSITIVE_BAR_HEIGHT: float = 6.0
MIN_STACK_SEGMENT_HEIGHT: float = 3.0
ZERO_STUB_HEIGHT: float = 4.0
MAX_MONTHS: int = 6

MASCARA_VALOR_BARRA: str = "•••"
MASCARA_MOEDA_TOOLTIP: str = "R$ •••"
_EPS_ZERO: float = 1e-6


# =============================================================================
# HELPERS NUMÉRICOS E DE FORMATAÇÃO PUROS
# =============================================================================
def _safe_float(valor: Any, default: float = 0.0) -> float:
    """Converte qualquer entrada para float finito seguro; retorna `default` se NaN/Inf/inválido."""
    if valor is None or isinstance(valor, bool):
        return default
    try:
        num = float(valor)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def _safe_positive(valor: Any, default: float) -> float:
    """Garante dimensão estritamente positiva e finita."""
    num = _safe_float(valor, default)
    return num if num > 0.0 else default


def _clamp(valor: float, minimo: float, maximo: float) -> float:
    """Restringe `valor` ao intervalo fechado `[minimo, maximo]`."""
    if maximo < minimo:
        return minimo
    return max(minimo, min(maximo, valor))


def _sanitizar_label_mes(item: dict[str, Any], indice: int) -> str:
    """Extrai rótulo curto do mês (ex.: 'Jul/26') com fallback seguro."""
    bruto = str(item.get("label") or "").strip()
    if bruto:
        return bruto
    mes_chave = str(item.get("mes_chave") or "").strip()
    if mes_chave:
        return mes_chave
    return f"Mês {indice + 1}"


def _formatar_valor_barra_compacto(valor: float, *, ocultar_valores: bool) -> str:
    """
    Formata o rótulo discreto acima da barra empilhada para leitura rápida
    em 6 colunas Desktop sem quebra de linha ou estouro horizontal.
    """
    if ocultar_valores:
        return MASCARA_VALOR_BARRA

    v = _safe_float(valor, 0.0)
    if abs(v) < 0.005:
        return "R$ 0"

    sinal = "-" if v < 0 else ""
    av = abs(v)

    if av >= 1_000_000.0:
        num_m = av / 1_000_000.0
        txt = f"{num_m:.1f}".rstrip("0").rstrip(".").replace(".", ",")
        return f"{sinal}R$ {txt}M"

    if av >= 10_000.0:
        num_k = av / 1_000.0
        txt = f"{num_k:.1f}".rstrip("0").rstrip(".").replace(".", ",")
        return f"{sinal}R$ {txt}k"

    if av >= 1_000.0:
        if abs(av - round(av)) < 0.01:
            inteiro = f"{int(round(av)):,}".replace(",", ".")
            return f"{sinal}R$ {inteiro}"
        num_k = av / 1_000.0
        txt = f"{num_k:.1f}".rstrip("0").rstrip(".").replace(".", ",")
        return f"{sinal}R$ {txt}k"

    if abs(av - round(av)) < 0.01:
        return f"{sinal}R$ {int(round(av))}"
    return f"{sinal}{formatar_moeda(av)}"


def _formatar_moeda_tooltip(valor: float, *, ocultar_valores: bool) -> str:
    """Formata valor monetário completo para o tooltip, respeitando modo privacidade."""
    if ocultar_valores:
        return MASCARA_MOEDA_TOOLTIP
    v = _safe_float(valor, 0.0)
    if abs(v) < 0.005:
        return formatar_moeda(0.0)
    if v < 0:
        return f"-{formatar_moeda(abs(v))}"
    return formatar_moeda(v)


def _resolver_paleta_graficos(is_dark: bool) -> dict[str, str]:
    """Resolve os tokens exatos do Stitch (Dark & Light Mode) sem hex de 8 dígitos."""
    if is_dark:
        return {
            "card_bg": "#141B26",
            "card_border": "#222D3D",
            "text_primary": "#F3F4F6",
            "text_muted": "#9CA3AF",
            "legend_text": "#9CA3AF",
            "indigo": "#6366F1",
            "emerald": "#10B981",
            "value_positive": "#34D399",
            "value_zero": "#9CA3AF",
            "value_negative": "#F87171",
            "stub_bg": "#1C2534",
            "gridline": T.cor_com_opacidade("#222D3D", 0.35),
            "axis_line": T.cor_com_opacidade("#222D3D", 0.70),
            "x_latest": "#F3F4F6",
            "x_muted": "#9CA3AF",
            "col_hover": T.cor_com_opacidade("#1C2534", 0.45),
        }
    return {
        "card_bg": "#FFFFFF",
        "card_border": "#E5E7EB",
        "text_primary": "#0F172A",
        "text_muted": "#64748B",
        "legend_text": "#475569",
        "indigo": "#4F46E5",
        "emerald": "#059669",
        "value_positive": "#047857",
        "value_zero": "#64748B",
        "value_negative": "#DC2626",
        "stub_bg": "#E2E8F0",
        "gridline": "#F1F5F9",
        "axis_line": "#E5E7EB",
        "x_latest": "#0F172A",
        "x_muted": "#64748B",
        "col_hover": T.cor_com_opacidade("#F1F5F9", 0.85),
    }


# =============================================================================
# 1. FUNÇÃO PURA DE GEOMETRIA — EVOLUÇÃO PATRIMONIAL (BOLA DE NEVE)
# =============================================================================
def compute_evolucao_chart_geometry(
    evolucao_patrimonial: list[dict[str, Any]] | None,
    *,
    max_bar_height: float = MAX_BAR_HEIGHT,
    stub_height: float = ZERO_STUB_HEIGHT,
    max_items: int = MAX_MONTHS,
) -> dict[str, Any]:
    """
    Calcula a geometria pura e determinística do gráfico empilhado de
    Evolução Patrimonial (até 6 meses: aporte acumulado + rendimento acumulado).

    Blindado contra `None`, lista vazia, itens inválidos, todos zerados,
    valores negativos, `NaN`/`Inf` e `ZeroDivisionError`.
    """
    max_h = _safe_positive(max_bar_height, MAX_BAR_HEIGHT)
    stub_h = _clamp(_safe_positive(stub_height, ZERO_STUB_HEIGHT), 1.0, max_h)
    min_pos_h = _clamp(max(stub_h + 2.0, MIN_POSITIVE_BAR_HEIGHT), stub_h, max_h)
    limite = max(1, int(_safe_positive(max_items, float(MAX_MONTHS))))

    bruto = [it for it in (evolucao_patrimonial or []) if isinstance(it, dict)]
    if len(bruto) > limite:
        bruto = bruto[-limite:]

    if not bruto:
        return {
            "bars": [],
            "count": 0,
            "max_value": 0.0,
            "has_data": False,
            "all_zero": True,
            "max_bar_height": max_h,
            "stub_height": stub_h,
            "gridline_ratios": [0.25, 0.50, 0.75],
            "latest_index": -1,
        }

    # Extração e sanitização numérica segura
    normalizados: list[dict[str, Any]] = []
    for idx, item in enumerate(bruto):
        ap_val = _safe_float(item.get("aporte_acumulado"), 0.0)
        jr_val = _safe_float(item.get("rendimento_acumulado"), 0.0)
        if item.get("patrimonio_total") is None:
            pat_val = ap_val + jr_val
        else:
            pat_val = _safe_float(item.get("patrimonio_total"), 0.0)

        ap_pos = max(0.0, ap_val)
        jr_pos = max(0.0, jr_val)
        pat_pos = max(0.0, pat_val)

        normalizados.append(
            {
                "index": idx,
                "label": _sanitizar_label_mes(item, idx),
                "mes_chave": str(item.get("mes_chave") or "").strip(),
                "aporte_acumulado": ap_val,
                "rendimento_acumulado": jr_val,
                "patrimonio_total": pat_val,
                "aporte_pos": ap_pos,
                "rendimento_pos": jr_pos,
                "patrimonio_pos": pat_pos,
            }
        )

    max_val = max((it["patrimonio_pos"] for it in normalizados), default=0.0)
    all_zero = max_val <= _EPS_ZERO
    n = len(normalizados)
    latest_idx = n - 1

    bars: list[dict[str, Any]] = []
    for it in normalizados:
        pat_pos = it["patrimonio_pos"]
        ap_pos = it["aporte_pos"]
        jr_pos = it["rendimento_pos"]

        if all_zero or pat_pos <= _EPS_ZERO:
            total_h = stub_h
            ap_h = 0.0
            jr_h = 0.0
            ratio = 0.0
            is_zero = True
        else:
            ratio = _clamp(pat_pos / max_val, 0.0, 1.0)
            total_h = _clamp(round(ratio * max_h, 2), min_pos_h, max_h)
            is_zero = False

            soma_partes = ap_pos + jr_pos
            if ap_pos > _EPS_ZERO and jr_pos > _EPS_ZERO and soma_partes > _EPS_ZERO:
                frac_jr = _clamp(jr_pos / soma_partes, 0.0, 1.0)
                seg_min = min(MIN_STACK_SEGMENT_HEIGHT, total_h * 0.5)
                jr_h = _clamp(round(total_h * frac_jr, 2), seg_min, max(seg_min, total_h - seg_min))
                ap_h = round(max(0.0, total_h - jr_h), 2)
            elif jr_pos > _EPS_ZERO and ap_pos <= _EPS_ZERO:
                jr_h = round(total_h, 2)
                ap_h = 0.0
            else:
                ap_h = round(total_h, 2)
                jr_h = 0.0

        bars.append(
            {
                "index": it["index"],
                "label": it["label"],
                "mes_chave": it["mes_chave"],
                "aporte_acumulado": it["aporte_acumulado"],
                "rendimento_acumulado": it["rendimento_acumulado"],
                "patrimonio_total": it["patrimonio_total"],
                "is_zero": is_zero,
                "is_latest": it["index"] == latest_idx,
                "ratio": ratio,
                "total_height": total_h,
                "aporte_height": ap_h,
                "rendimento_height": jr_h,
            }
        )

    return {
        "bars": bars,
        "count": n,
        "max_value": max_val,
        "has_data": True,
        "all_zero": all_zero,
        "max_bar_height": max_h,
        "stub_height": stub_h,
        "gridline_ratios": [0.25, 0.50, 0.75],
        "latest_index": latest_idx,
    }


# =============================================================================
# 2. FUNÇÃO PURA DE GEOMETRIA — HISTÓRICO MENSAL (APORTES VS. JUROS)
# =============================================================================
def compute_historico_mensal_geometry(
    historico_mensal: list[dict[str, Any]] | None,
    *,
    max_bar_height: float = MAX_BAR_HEIGHT,
    stub_height: float = ZERO_STUB_HEIGHT,
    max_items: int = MAX_MONTHS,
) -> dict[str, Any]:
    """
    Calcula a geometria pura e determinística do gráfico de barras agrupadas
    mensais (Aportes vs. Juros) para até 6 meses.

    Blindado contra `None`, lista vazia, itens inválidos, todos zerados,
    valores negativos, `NaN`/`Inf` e `ZeroDivisionError`.
    """
    max_h = _safe_positive(max_bar_height, MAX_BAR_HEIGHT)
    stub_h = _clamp(_safe_positive(stub_height, ZERO_STUB_HEIGHT), 1.0, max_h)
    min_pos_h = _clamp(max(stub_h + 2.0, MIN_POSITIVE_BAR_HEIGHT), stub_h, max_h)
    limite = max(1, int(_safe_positive(max_items, float(MAX_MONTHS))))

    bruto = [it for it in (historico_mensal or []) if isinstance(it, dict)]
    if len(bruto) > limite:
        bruto = bruto[-limite:]

    if not bruto:
        return {
            "bars": [],
            "count": 0,
            "max_value": 0.0,
            "has_data": False,
            "all_zero": True,
            "max_bar_height": max_h,
            "stub_height": stub_h,
            "gridline_ratios": [0.25, 0.50, 0.75],
            "latest_index": -1,
        }

    normalizados: list[dict[str, Any]] = []
    for idx, item in enumerate(bruto):
        ap_val = _safe_float(item.get("aportes"), 0.0)
        jr_val = _safe_float(item.get("rendimentos"), 0.0)
        resg_val = _safe_float(item.get("resgates"), 0.0)

        normalizados.append(
            {
                "index": idx,
                "label": _sanitizar_label_mes(item, idx),
                "mes_chave": str(item.get("mes_chave") or "").strip(),
                "aportes": ap_val,
                "rendimentos": jr_val,
                "resgates": resg_val,
                "aportes_pos": max(0.0, ap_val),
                "rendimentos_pos": max(0.0, jr_val),
            }
        )

    max_val = max(
        (max(it["aportes_pos"], it["rendimentos_pos"]) for it in normalizados),
        default=0.0,
    )
    all_zero = max_val <= _EPS_ZERO
    n = len(normalizados)
    latest_idx = n - 1

    bars: list[dict[str, Any]] = []
    for it in normalizados:
        ap_pos = it["aportes_pos"]
        jr_pos = it["rendimentos_pos"]

        if all_zero or ap_pos <= _EPS_ZERO:
            ap_h = stub_h
            ap_ratio = 0.0
            ap_zero = True
        else:
            ap_ratio = _clamp(ap_pos / max_val, 0.0, 1.0)
            ap_h = _clamp(round(ap_ratio * max_h, 2), min_pos_h, max_h)
            ap_zero = False

        if all_zero or jr_pos <= _EPS_ZERO:
            jr_h = stub_h
            jr_ratio = 0.0
            jr_zero = True
        else:
            jr_ratio = _clamp(jr_pos / max_val, 0.0, 1.0)
            jr_h = _clamp(round(jr_ratio * max_h, 2), min_pos_h, max_h)
            jr_zero = False

        bars.append(
            {
                "index": it["index"],
                "label": it["label"],
                "mes_chave": it["mes_chave"],
                "aportes": it["aportes"],
                "rendimentos": it["rendimentos"],
                "resgates": it["resgates"],
                "aporte_is_zero": ap_zero,
                "rendimento_is_zero": jr_zero,
                "is_latest": it["index"] == latest_idx,
                "aporte_ratio": ap_ratio,
                "rendimento_ratio": jr_ratio,
                "aporte_height": ap_h,
                "rendimento_height": jr_h,
            }
        )

    return {
        "bars": bars,
        "count": n,
        "max_value": max_val,
        "has_data": True,
        "all_zero": all_zero,
        "max_bar_height": max_h,
        "stub_height": stub_h,
        "gridline_ratios": [0.25, 0.50, 0.75],
        "latest_index": latest_idx,
    }


# =============================================================================
# HELPERS COMPARTILHADOS DE CONSTRUÇÃO VISUAL (FLET 1.0.1)
# =============================================================================
def _criar_item_legenda(cor_ponto: str, rotulo: str, cor_texto: str) -> ft.Row:
    """Cria um item compacto de legenda (`● Rótulo`, ponto 8×8px + texto 11px w600)."""
    return ft.Row(
        spacing=6,
        tight=True,
        wrap=False,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Container(
                width=8,
                height=8,
                border_radius=RADIUS_FULL,
                bgcolor=cor_ponto,
            ),
            ft.Text(
                rotulo,
                size=11,
                weight=ft.FontWeight.W_600,
                color=cor_texto,
                max_lines=1,
            ),
        ],
    )


def _criar_cabecalho_grafico(
    titulo: str,
    subtitulo: str,
    legenda_esquerda: tuple[str, str],
    legenda_direita: tuple[str, str],
    pal: dict[str, str],
) -> ft.Row:
    """Monta o cabeçalho padrão dos cards de gráfico Desktop (título/subtítulo + legenda)."""
    return ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.START,
        spacing=12,
        wrap=False,
        controls=[
            ft.Container(
                expand=1,
                content=ft.Column(
                    spacing=2,
                    controls=[
                        ft.Text(
                            titulo,
                            size=14,
                            weight=ft.FontWeight.W_600,
                            color=pal["text_primary"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        ft.Text(
                            subtitulo,
                            size=12,
                            weight=ft.FontWeight.W_400,
                            color=pal["text_muted"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ],
                ),
            ),
            ft.Row(
                spacing=12,
                tight=True,
                wrap=False,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    _criar_item_legenda(legenda_esquerda[0], legenda_esquerda[1], pal["legend_text"]),
                    _criar_item_legenda(legenda_direita[0], legenda_direita[1], pal["legend_text"]),
                ],
            ),
        ],
    )


def _criar_camadas_grade_e_eixo(pal: dict[str, str]) -> list[ft.Control]:
    """
    Gera as 3 linhas horizontais sutis de grade + linha do eixo X na base da
    faixa de barras (`y = LABEL_BAND_HEIGHT + BAR_PLOT_HEIGHT == 158px`).
    """
    controles: list[ft.Control] = []
    for ratio in (0.25, 0.50, 0.75):
        y_linha = LABEL_BAND_HEIGHT + round(BAR_PLOT_HEIGHT * ratio)
        controles.append(
            ft.Container(
                left=0,
                right=0,
                top=y_linha,
                height=1,
                bgcolor=pal["gridline"],
                ignore_interactions=True,
            )
        )

    # Linha base do eixo X exatamente sob as barras
    controles.append(
        ft.Container(
            left=0,
            right=0,
            top=LABEL_BAND_HEIGHT + BAR_PLOT_HEIGHT,
            height=1,
            bgcolor=pal["axis_line"],
            ignore_interactions=True,
        )
    )
    return controles


def _criar_plot_vazio(mensagem: str, pal: dict[str, str]) -> ft.Container:
    """Renderiza estado vazio simétrico com altura finita de 190px e grade sutil."""
    camadas: list[ft.Control] = _criar_camadas_grade_e_eixo(pal)
    camadas.append(
        ft.Container(
            left=0,
            right=0,
            top=0,
            bottom=0,
            alignment=ft.Alignment(0, 0),
            padding=pad(h=16),
            content=ft.Text(
                mensagem,
                size=12,
                color=pal["text_muted"],
                text_align=ft.TextAlign.CENTER,
            ),
        )
    )
    return ft.Container(
        height=PLOT_HEIGHT,
        content=ft.Stack(
            height=PLOT_HEIGHT,
            controls=camadas,
        ),
    )


def _anexar_hover_coluna(container: ft.Container, cor_hover: str) -> None:
    """Aplica destaque sutil de hover na coluna do mês sem afetar o layout."""
    def _on_hover(e: Any) -> None:
        ativo = str(getattr(e, "data", "")).lower() == "true"
        container.bgcolor = cor_hover if ativo else None
        try:
            container.update()
        except Exception:
            pass

    container.on_hover = _on_hover


# =============================================================================
# 3. CARD ESQUERDO — EFEITO BOLA DE NEVE (EVOLUÇÃO PATRIMONIAL)
# =============================================================================
def construir_card_bola_de_neve(
    evolucao_patrimonial: list[dict[str, Any]] | None,
    *,
    is_dark: bool,
    ocultar_valores: bool = False,
) -> ft.Container:
    """
    Constrói o card Desktop "Efeito Bola de Neve (Evolução Patrimonial)"
    com barras empilhadas verticais (Seu Suor índigo + Juros esmeralda) em
    área de plotagem finita (`height=190`), respeitando Dark/Light e privacidade.
    """
    oculto = bool(ocultar_valores)
    pal = _resolver_paleta_graficos(bool(is_dark))
    geom = compute_evolucao_chart_geometry(evolucao_patrimonial)

    cabecalho = _criar_cabecalho_grafico(
        titulo="Efeito Bola de Neve (Evolução Patrimonial)",
        subtitulo="Evolução do patrimônio mês a mês",
        legenda_esquerda=(pal["indigo"], "Seu Suor"),
        legenda_direita=(pal["emerald"], "Juros"),
        pal=pal,
    )

    if not geom["has_data"]:
        plot_area = _criar_plot_vazio(
            "Sem histórico patrimonial suficiente para exibir a evolução.",
            pal,
        )
    else:
        colunas: list[ft.Control] = []
        for bar in geom["bars"]:
            pat_val = float(bar["patrimonio_total"])
            ap_val = float(bar["aporte_acumulado"])
            jr_val = float(bar["rendimento_acumulado"])
            is_zero = bool(bar["is_zero"])
            is_latest = bool(bar["is_latest"])

            txt_topo = _formatar_valor_barra_compacto(pat_val, ocultar_valores=oculto)
            if oculto or is_zero:
                cor_valor_topo = pal["value_zero"]
            elif pat_val < -_EPS_ZERO:
                cor_valor_topo = pal["value_negative"]
            else:
                cor_valor_topo = pal["value_positive"]

            # Barra empilhada (topo juros esmeralda + base aportes índigo) ou stub 4px
            if is_zero:
                barra_ctrl: ft.Control = ft.Container(
                    width=28,
                    height=ZERO_STUB_HEIGHT,
                    bgcolor=pal["stub_bg"],
                    border_radius=ft.BorderRadius(
                        top_left=4,
                        top_right=4,
                        bottom_left=0,
                        bottom_right=0,
                    ),
                )
            else:
                segmentos: list[ft.Control] = []
                h_jr = float(bar["rendimento_height"])
                h_ap = float(bar["aporte_height"])

                if h_jr > 0.0:
                    segmentos.append(
                        ft.Container(
                            width=28,
                            height=h_jr,
                            bgcolor=pal["emerald"],
                            border_radius=ft.BorderRadius(
                                top_left=8,
                                top_right=8,
                                bottom_left=0,
                                bottom_right=0,
                            ),
                        )
                    )
                if h_ap > 0.0:
                    raio_topo_ap = 0 if h_jr > 0.0 else 8
                    segmentos.append(
                        ft.Container(
                            width=28,
                            height=h_ap,
                            bgcolor=pal["indigo"],
                            border_radius=ft.BorderRadius(
                                top_left=raio_topo_ap,
                                top_right=raio_topo_ap,
                                bottom_left=0,
                                bottom_right=0,
                            ),
                        )
                    )
                if not segmentos:
                    segmentos.append(
                        ft.Container(
                            width=28,
                            height=ZERO_STUB_HEIGHT,
                            bgcolor=pal["stub_bg"],
                            border_radius=ft.BorderRadius(
                                top_left=4,
                                top_right=4,
                                bottom_left=0,
                                bottom_right=0,
                            ),
                        )
                    )

                barra_ctrl = ft.Column(
                    spacing=0,
                    alignment=ft.MainAxisAlignment.END,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=segmentos,
                )

            dica = (
                f"{bar['label']}\n"
                f"Patrimônio: {_formatar_moeda_tooltip(pat_val, ocultar_valores=oculto)}\n"
                f"• Seu Suor (Aportes): {_formatar_moeda_tooltip(ap_val, ocultar_valores=oculto)}\n"
                f"• Juros Acumulados: {_formatar_moeda_tooltip(jr_val, ocultar_valores=oculto)}"
            )

            col_card = ft.Container(
                expand=1,
                height=PLOT_HEIGHT,
                border_radius=8,
                tooltip=dica,
                content=ft.Column(
                    spacing=0,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        # Faixa superior de valor discreto (24px)
                        ft.Container(
                            height=LABEL_BAND_HEIGHT,
                            alignment=ft.Alignment(0, 1),
                            padding=pad(bottom=4),
                            content=ft.Text(
                                txt_topo,
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=cor_valor_topo,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ),
                        # Faixa da barra empilhada apoiada sobre o eixo X (134px)
                        ft.Container(
                            height=BAR_PLOT_HEIGHT,
                            alignment=ft.Alignment(0, 1),
                            content=barra_ctrl,
                        ),
                        # Faixa do rótulo do mês no eixo X (32px)
                        ft.Container(
                            height=X_AXIS_HEIGHT,
                            alignment=ft.Alignment(0, 0),
                            padding=pad(top=6),
                            content=ft.Text(
                                bar["label"],
                                size=12,
                                weight=ft.FontWeight.W_600 if is_latest else ft.FontWeight.W_500,
                                color=pal["x_latest"] if is_latest else pal["x_muted"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ),
                    ],
                ),
            )
            _anexar_hover_coluna(col_card, pal["col_hover"])
            colunas.append(col_card)

        camadas_plot: list[ft.Control] = _criar_camadas_grade_e_eixo(pal)
        camadas_plot.append(
            ft.Row(
                left=0,
                right=0,
                top=0,
                bottom=0,
                spacing=6,
                wrap=False,
                vertical_alignment=ft.CrossAxisAlignment.END,
                controls=colunas,
            )
        )
        plot_area = ft.Container(
            height=PLOT_HEIGHT,
            content=ft.Stack(
                height=PLOT_HEIGHT,
                controls=camadas_plot,
            ),
        )

    return ft.Container(
        data="inv_chart_bola_de_neve",
        expand=1,
        bgcolor=pal["card_bg"],
        border_radius=18,
        border=borda(1, pal["card_border"]),
        shadow=T.card_shadow(bool(is_dark)),
        padding=pad(all_=16),
        content=ft.Column(
            spacing=12,
            controls=[
                cabecalho,
                plot_area,
            ],
        ),
    )


# =============================================================================
# 4. CARD DIREITO — HISTÓRICO MENSAL: APORTES VS. JUROS
# =============================================================================
def construir_card_historico_mensal(
    historico_mensal: list[dict[str, Any]] | None,
    *,
    is_dark: bool,
    ocultar_valores: bool = False,
) -> ft.Container:
    """
    Constrói o card Desktop "Histórico Mensal: Aportes vs. Juros" com pares de
    barras verticais agrupadas (Aportes índigo + Juros esmeralda) em área de
    plotagem finita (`height=190`), respeitando Dark/Light e privacidade.
    """
    oculto = bool(ocultar_valores)
    pal = _resolver_paleta_graficos(bool(is_dark))
    geom = compute_historico_mensal_geometry(historico_mensal)

    cabecalho = _criar_cabecalho_grafico(
        titulo="Histórico Mensal: Aportes vs. Juros",
        subtitulo="Quanto saiu do bolso vs. quanto rendeu",
        legenda_esquerda=(pal["indigo"], "Aportes"),
        legenda_direita=(pal["emerald"], "Juros"),
        pal=pal,
    )

    if not geom["has_data"]:
        plot_area = _criar_plot_vazio(
            "Sem movimentações mensais registradas neste período.",
            pal,
        )
    else:
        colunas: list[ft.Control] = []
        for bar in geom["bars"]:
            ap_val = float(bar["aportes"])
            jr_val = float(bar["rendimentos"])
            resg_val = float(bar["resgates"])
            ap_zero = bool(bar["aporte_is_zero"])
            jr_zero = bool(bar["rendimento_is_zero"])
            is_latest = bool(bar["is_latest"])

            barra_aporte = ft.Container(
                width=14,
                height=float(bar["aporte_height"]),
                bgcolor=pal["stub_bg"] if ap_zero else pal["indigo"],
                border_radius=ft.BorderRadius(
                    top_left=4 if ap_zero else 8,
                    top_right=4 if ap_zero else 8,
                    bottom_left=0,
                    bottom_right=0,
                ),
            )
            barra_juros = ft.Container(
                width=14,
                height=float(bar["rendimento_height"]),
                bgcolor=pal["stub_bg"] if jr_zero else pal["emerald"],
                border_radius=ft.BorderRadius(
                    top_left=4 if jr_zero else 8,
                    top_right=4 if jr_zero else 8,
                    bottom_left=0,
                    bottom_right=0,
                ),
            )

            linhas_dica = [
                bar["label"],
                f"• Aportes: {_formatar_moeda_tooltip(ap_val, ocultar_valores=oculto)}",
                f"• Juros: {_formatar_moeda_tooltip(jr_val, ocultar_valores=oculto)}",
            ]
            if resg_val > 0.005:
                linhas_dica.append(
                    f"• Resgates: {_formatar_moeda_tooltip(resg_val, ocultar_valores=oculto)}"
                )
            dica = "\n".join(linhas_dica)

            col_card = ft.Container(
                expand=1,
                height=PLOT_HEIGHT,
                border_radius=8,
                tooltip=dica,
                content=ft.Column(
                    spacing=0,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        # Faixa superior espelhada (24px) para alinhamento milimétrico dos eixos
                        ft.Container(height=LABEL_BAND_HEIGHT),
                        # Faixa das barras agrupadas apoiadas sobre o eixo X (134px)
                        ft.Container(
                            height=BAR_PLOT_HEIGHT,
                            alignment=ft.Alignment(0, 1),
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.CENTER,
                                vertical_alignment=ft.CrossAxisAlignment.END,
                                spacing=4,
                                tight=True,
                                wrap=False,
                                controls=[barra_aporte, barra_juros],
                            ),
                        ),
                        # Faixa do rótulo do mês no eixo X (32px)
                        ft.Container(
                            height=X_AXIS_HEIGHT,
                            alignment=ft.Alignment(0, 0),
                            padding=pad(top=6),
                            content=ft.Text(
                                bar["label"],
                                size=12,
                                weight=ft.FontWeight.W_600 if is_latest else ft.FontWeight.W_500,
                                color=pal["x_latest"] if is_latest else pal["x_muted"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ),
                    ],
                ),
            )
            _anexar_hover_coluna(col_card, pal["col_hover"])
            colunas.append(col_card)

        camadas_plot: list[ft.Control] = _criar_camadas_grade_e_eixo(pal)
        camadas_plot.append(
            ft.Row(
                left=0,
                right=0,
                top=0,
                bottom=0,
                spacing=6,
                wrap=False,
                vertical_alignment=ft.CrossAxisAlignment.END,
                controls=colunas,
            )
        )
        plot_area = ft.Container(
            height=PLOT_HEIGHT,
            content=ft.Stack(
                height=PLOT_HEIGHT,
                controls=camadas_plot,
            ),
        )

    return ft.Container(
        data="inv_chart_historico_mensal",
        expand=1,
        bgcolor=pal["card_bg"],
        border_radius=18,
        border=borda(1, pal["card_border"]),
        shadow=T.card_shadow(bool(is_dark)),
        padding=pad(all_=16),
        content=ft.Column(
            spacing=12,
            controls=[
                cabecalho,
                plot_area,
            ],
        ),
    )


# =============================================================================
# 5. SEÇÃO LADO A LADO — AMBOS OS GRÁFICOS DESKTOP (50% / 50%)
# =============================================================================
def construir_secao_graficos_desktop(
    evolucao_patrimonial: list[dict[str, Any]] | None,
    historico_mensal: list[dict[str, Any]] | None,
    *,
    is_dark: bool,
    ocultar_valores: bool = False,
) -> ft.Row:
    """
    Retorna a linha Desktop lado a lado (`50% / 50%`, `spacing=16`) com os
    cards "Efeito Bola de Neve" e "Histórico Mensal: Aportes vs. Juros".
    """
    card_esq = construir_card_bola_de_neve(
        evolucao_patrimonial,
        is_dark=is_dark,
        ocultar_valores=ocultar_valores,
    )
    card_dir = construir_card_historico_mensal(
        historico_mensal,
        is_dark=is_dark,
        ocultar_valores=ocultar_valores,
    )
    return ft.Row(
        data="inv_charts_row",
        spacing=16,
        wrap=False,
        vertical_alignment=ft.CrossAxisAlignment.START,
        controls=[card_esq, card_dir],
    )
