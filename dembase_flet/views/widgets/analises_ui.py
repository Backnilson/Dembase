"""
=============================================================================
DemBase v3 — views/widgets/analises_ui.py  (Flet 1.0.1)
Componentes visuais modulares da tela `Análises` (Fase 2), seguindo o
Blueprint Stitch Dark & Light Mode e as 5 Regras Anti-Gray-Box:
  - Barra de Controle (Modo de Cálculo + (i) | Comparar com:)
  - 4 KPI Cards com gradiente radial opaco + drill-down para Relatórios
  - Banner Blindagem de Fluxo de Caixa (recolhido por padrão, preserva 100%
    dos 4 mini-cards + carrossel de Janelas de Sobrevivência)
  - Calendário Financeiro (4 modos, 4 layer chips, Checkpoint Strip, grade
    7×5/6, rodapé comparativo de 1 linha)
  - Raio-X de Categorias (Donut + Despesas|Receitas + Categorias|Subcategorias
    + Accordion inline de Subcategorias + `Ver tudo ›`)
  - Raio-X do Crédito (Barra À vista vs Parcelado + cartões ativos > R$ 0)
  - Ritmo & Saúde dos 6 Potes (grid 3×2 com marcador vertical "Hoje"
    `#FFFFFF` Dark / `#0F172A` Light, oculto em meses passados/futuros)
  - Modal (Desktop) / BottomSheet (Mobile) de Detalhes do Dia (Editar,
    Excluir, Marcar como Pago, Ver no Extrato, + Lançar na data)
  - Hero Card Mobile + Segmented Control 2 abas (`Calendário | Gráficos`)
=============================================================================
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
import math
from typing import Any, Callable

import flet as ft

from core import theme as T
from core.theme import pad, borda, abrir_dialogo, fechar_dialogo
from core.constants import formatar_moeda, formatar_data_br
from core.calendario_mobile_logic import (
    HEATMAP_PALETTE_DARK,
    HEATMAP_PALETTE_LIGHT,
)
from core.potes import eh_lancamento_investimento
from views.widgets.calendario_raio_x import (
    resumir_gastos_dembox_visual,
    construir_pilula_dembox_calendario,
)
from views.widgets.analises_charts import (
    MASCARA_PRIVACIDADE,
    PALETA_CATEGORIAS_ANALISES,
    obter_paleta_analises,
    construir_grafico_curva_comparativa,
    construir_donut_categorias_analises,
    construir_barra_avista_parcelado,
)


MESES_NOMES_PT: tuple[str, ...] = (
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
)

MESES_CURTOS_PT: tuple[str, ...] = (
    "Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
    "Jul", "Ago", "Set", "Out", "Nov", "Dez",
)

DIAS_SEMANA_CABECALHO_PT: tuple[str, ...] = (
    "DOM", "SEG", "TER", "QUA", "QUI", "SEX", "SÁB",
)

DIAS_SEMANA_CURTOS_PT: tuple[str, ...] = ("D", "S", "T", "Q", "Q", "S", "S")

DIAS_SEMANA_COMPLETO_PT: tuple[str, ...] = (
    "Segunda-feira",
    "Terça-feira",
    "Quarta-feira",
    "Quinta-feira",
    "Sexta-feira",
    "Sábado",
    "Domingo",
)


def _num(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val if val is not None else default)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _clamp01(val: Any) -> float:
    return max(0.0, min(1.0, _num(val)))


def _fmt_moeda(valor: Any, privacy_hidden: bool = False, *, com_sinal: bool = False) -> str:
    if privacy_hidden:
        return MASCARA_PRIVACIDADE
    v = _num(valor)
    if v < -0.005:
        return f"-{formatar_moeda(abs(v))}"
    if com_sinal and v > 0.005:
        return f"+{formatar_moeda(v)}"
    return formatar_moeda(v)


def _fmt_curto_cel(valor: float, *, privacy_hidden: bool = False, mobile: bool = False) -> str:
    if privacy_hidden:
        return "•••"
    v = abs(_num(valor))
    if v < 0.01:
        return "–"
    if v >= 10000.0:
        s = f"{v / 1000.0:.1f}k".replace(".0k", "k").replace(".", ",")
        return s if mobile else f"R$ {s}"
    if v >= 1000.0:
        s = f"{v / 1000.0:.1f}k".replace(".0k", "k").replace(".", ",")
        return s if mobile else f"R$ {s}"
    return f"{int(round(v))}" if mobile else f"R$ {int(round(v))}"


def _formatar_data_extenso_pt(dt_iso: str) -> tuple[str, str]:
    """Retorna ('DD de Mês, AAAA', 'Dia da semana') estritamente em PT-BR."""
    try:
        d = date.fromisoformat(str(dt_iso)[:10])
    except Exception:
        d = date.today()
    mes_nome = MESES_NOMES_PT[d.month - 1]
    dia_sem = DIAS_SEMANA_COMPLETO_PT[d.weekday()]
    return f"{d.day:02d} de {mes_nome}, {d.year}", dia_sem


def _formatar_dd_mm(dt_iso: str | None) -> str:
    if not dt_iso:
        return "—"
    s = str(dt_iso)[:10]
    try:
        d = date.fromisoformat(s)
        return f"{d.day:02d}/{d.month:02d}"
    except Exception:
        return formatar_data_br(s)[:5]


def construir_badge_delta(
    delta: float | dict[str, Any] | None,
    *,
    rotulo_comp: str | None = None,
    inverso: bool = False,
    usar_amber_na_queda: bool = False,
    is_pp: bool = False,
    pal: dict[str, Any] | None = None,
    compacto: bool = False,
) -> ft.Container | None:
    """
    Constrói pílula semântica de delta (`▲ +X% vs Nov`, `▼ -Y% vs Nov`, `= 0%`,
    `Novo`, `+2,1pp vs Nov`). Aceita float ou dict retornado por `core.analises_engine`.
    Retorna None quando `delta is None` (sem comparação ativa).
    """
    if delta is None:
        return None
    p = pal or obter_paleta_analises()
    sufixo = f" vs {rotulo_comp}" if rotulo_comp else ""

    if isinstance(delta, dict):
        sent = str(delta.get("sentimento") or "neutro").lower()
        lbl_raw = str(delta.get("label") or "").strip()
        ic = str(delta.get("icone") or "").strip()
        if not lbl_raw:
            return None
        if is_pp or "pp" in delta:
            txt = f"{lbl_raw}{sufixo}"
            return ft.Container(
                padding=pad(h=6 if compacto else 7, v=2),
                border_radius=999,
                bgcolor=p["surface_alt"],
                content=ft.Text(
                    txt,
                    size=10 if compacto else 10.5,
                    weight=ft.FontWeight.W_600,
                    color=p["text_muted"],
                    max_lines=1,
                ),
            )
        if delta.get("eh_novo"):
            txt = f"{ic} {lbl_raw}".strip()
        elif lbl_raw.startswith("="):
            txt = f"{lbl_raw}{sufixo}"
        else:
            txt = f"{ic} {lbl_raw}{sufixo}".strip()

        if sent == "positivo":
            bg, fg = p["primary_container"], p["on_primary_container"]
        elif sent == "negativo":
            if usar_amber_na_queda:
                bg, fg = p["secondary_container"], p["on_secondary_container"]
            else:
                bg, fg = p["error_container"], p["on_error_container"]
        else:
            bg, fg = p["surface_alt"], p["text_muted"]

        return ft.Container(
            padding=pad(h=6 if compacto else 7, v=2),
            border_radius=999,
            bgcolor=bg,
            content=ft.Text(
                txt,
                size=10 if compacto else 10.5,
                weight=ft.FontWeight.W_600,
                color=fg,
                max_lines=1,
            ),
        )

    if not math.isfinite(_num(delta, float("nan"))):
        return None
    val = _num(delta)

    if is_pp:
        sinal = "+" if val > 0.05 else ""
        txt = f"{sinal}{val:.1f}pp{sufixo}".replace(".", ",")
        return ft.Container(
            padding=pad(h=6 if compacto else 7, v=2),
            border_radius=999,
            bgcolor=p["surface_alt"],
            content=ft.Text(
                txt,
                size=10 if compacto else 10.5,
                weight=ft.FontWeight.W_600,
                color=p["text_muted"],
                max_lines=1,
            ),
        )

    if abs(val) < 0.05:
        txt = f"= 0%{sufixo}"
        bg = p["surface_alt"]
        fg = p["text_muted"]
    elif val > 0:
        txt = f"▲ +{abs(val):.1f}%{sufixo}".replace(".0%", "%").replace(".", ",")
        if inverso:
            bg, fg = p["error_container"], p["on_error_container"]
        else:
            bg, fg = p["primary_container"], p["on_primary_container"]
    else:
        txt = f"▼ -{abs(val):.1f}%{sufixo}".replace(".0%", "%").replace(".", ",")
        if inverso:
            bg, fg = p["primary_container"], p["on_primary_container"]
        elif usar_amber_na_queda:
            bg, fg = p["secondary_container"], p["on_secondary_container"]
        else:
            bg, fg = p["error_container"], p["on_error_container"]

    return ft.Container(
        padding=pad(h=6 if compacto else 7, v=2),
        border_radius=999,
        bgcolor=bg,
        content=ft.Text(
            txt,
            size=10 if compacto else 10.5,
            weight=ft.FontWeight.W_600,
            color=fg,
            max_lines=1,
        ),
    )


# =============================================================================
# A. BARRA DE CONTROLE (1 LINHA LIMPA)
# =============================================================================

def construir_barra_controle_analises(
    *,
    modo_saldo: str,
    saldo_contas: float,
    mes_comparacao: str | None,
    opcoes_comparacao: list[tuple[str, str]],
    on_modo_saldo_change: Callable[[str], None],
    on_comparacao_change: Callable[[str | None], None],
    page_ou_dark: ft.Page | bool | str | None = None,
    privacy_hidden: bool = False,
) -> ft.Container:
    """
    Control Bar em 1 linha limpa:
    - Esquerda: `Modo de Cálculo:` + `[Movimento Puro | Com Saldo (R$ ...)]` + `(i)` tooltip.
    - Direita: `Comparar com:` + pill dropdown cyan (`⇄ Novembro 2026 ▾`).
      ZERO texto auxiliar extra ao lado do dropdown!
    """
    pal = obter_paleta_analises(page_ou_dark)
    eh_isolado = str(modo_saldo or "isolado") != "com_saldo"

    def _btn_modo(chave: str, rotulo: str, ativo: bool) -> ft.Container:
        return ft.Container(
            data=f"analises_btn_modo_{chave}",
            padding=pad(h=12, v=6),
            border_radius=9,
            bgcolor=pal["primary_active_bg"] if ativo else ft.Colors.TRANSPARENT,
            border=(
                borda(1, pal["primary_active_border"])
                if ativo
                else None
            ),
            ink=True,
            on_click=lambda _, m=chave: on_modo_saldo_change(m),
            content=ft.Text(
                rotulo,
                size=12,
                weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_500,
                color=pal["primary_active_txt"] if ativo else pal["text_muted"],
                max_lines=1,
            ),
        )

    tooltip_modo = (
        "Movimento Puro: parte de R$ 0,00 no 1º dia para medir se o período foi "
        "superavitário ou deficitário.\n"
        "Com Saldo: parte do saldo consolidado das contas bancárias para projetar "
        "o caixa físico dia a dia."
    )

    bloco_esquerda = ft.Row(
        spacing=10,
        wrap=True,
        run_spacing=6,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Text(
                "Modo de Cálculo:",
                size=12,
                weight=ft.FontWeight.W_500,
                color=pal["text_muted"],
            ),
            ft.Container(
                padding=pad(all_=3),
                border_radius=12,
                bgcolor=pal["surface_subtle"],
                border=borda(1, pal["outline"]),
                content=ft.Row(
                    spacing=3,
                    tight=True,
                    controls=[
                        _btn_modo("isolado", "Movimento Puro", eh_isolado),
                        _btn_modo(
                            "com_saldo",
                            f"Com Saldo ({_fmt_moeda(saldo_contas, privacy_hidden)})",
                            not eh_isolado,
                        ),
                    ],
                ),
            ),
            ft.Container(
                data="analises_info_modo_calculo",
                tooltip=tooltip_modo,
                padding=pad(all_=4),
                border_radius=999,
                content=ft.Icon(
                    ft.Icons.INFO_OUTLINE_ROUNDED,
                    size=16,
                    color=pal["text_muted"],
                ),
            ),
        ],
    )

    chave_atual = mes_comparacao if mes_comparacao else "nenhum"
    opcoes_dd: list[ft.dropdown.Option] = [
        ft.dropdown.Option(key=str(k), text=str(lbl))
        for k, lbl in opcoes_comparacao
    ]
    if not any(o.key in ("nenhum", "none") for o in opcoes_dd):
        opcoes_dd.append(ft.dropdown.Option(key="nenhum", text="Sem comparação"))

    def _on_select_comp(e: ft.ControlEvent):
        val = getattr(e, "data", None)
        if val is None and getattr(e, "control", None) is not None:
            val = getattr(e.control, "value", None)
        val_s = str(val or "").strip()
        if not val_s or val_s in ("none", "nenhum"):
            on_comparacao_change(None)
        else:
            on_comparacao_change(val_s)

    dd_comp = ft.Dropdown(
        data="analises_dropdown_comparacao",
        value=chave_atual,
        options=opcoes_dd,
        width=182,
        dense=True,
        border=ft.NoInputBorder(),
        filled=False,
        content_padding=pad(h=4, v=2),
        text_style=ft.TextStyle(
            size=12,
            weight=ft.FontWeight.W_600,
            color=pal["cyan_pill_fg"],
        ),
        color=pal["cyan_pill_fg"],
        bgcolor=pal["surface"],
        on_select=_on_select_comp,
    )

    pill_comp = ft.Container(
        data="analises_pill_comparacao",
        padding=pad(left=10, right=6, top=2, bottom=2),
        border_radius=999,
        bgcolor=pal["cyan_pill_bg"],
        border=borda(1, pal["cyan_pill_border"]),
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(
                    ft.Icons.COMPARE_ARROWS_ROUNDED,
                    size=16,
                    color=pal["cyan_pill_fg"],
                ),
                dd_comp,
            ],
        ),
    )

    bloco_direita = ft.Row(
        spacing=8,
        tight=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Text(
                "Comparar com:",
                size=12,
                weight=ft.FontWeight.W_500,
                color=pal["text_muted"],
            ),
            pill_comp,
        ],
    )

    return ft.Container(
        data="analises_control_bar",
        padding=pad(h=16, v=10),
        bgcolor=pal["surface"],
        border_radius=16,
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            wrap=True,
            spacing=12,
            run_spacing=8,
            controls=[bloco_esquerda, bloco_direita],
        ),
    )


# =============================================================================
# B. 4 TOP KPI CARDS (GRADIENTE RADIAL SUTIL + DRILL-DOWNS)
# =============================================================================

def construir_kpis_analises(
    *,
    receitas: float,
    despesas: float,
    resultado_liquido: float,
    comprometimento_pct: float,
    dias_entrada: int = 0,
    dias_saida: int = 0,
    modo_saldo: str = "isolado",
    saldo_contas: float = 0.0,
    delta_receitas_pct: float | None = None,
    delta_despesas_pct: float | None = None,
    delta_resultado_pct: float | None = None,
    delta_comprometimento_pp: float | None = None,
    rotulo_comp_curto: str | None = None,
    on_click_receitas: Callable[[], None] | None = None,
    on_click_despesas: Callable[[], None] | None = None,
    on_click_resultado: Callable[[], None] | None = None,
    page_ou_dark: ft.Page | bool | str | None = None,
    privacy_hidden: bool = False,
) -> ft.ResponsiveRow:
    """
    4 KPI Cards superiores (4-up em Desktop) com gradiente radial opaco seguro
    via `T.blend_hex`, paridade Dark & Light e drill-downs para Relatórios.
    """
    pal = obter_paleta_analises(page_ou_dark)
    is_dark = pal["is_dark"]
    base_hex = "#141B26" if is_dark else "#FFFFFF"
    ratio_grad = 0.09 if is_dark else 0.07

    def _grad(accent_hex: str) -> ft.RadialGradient:
        return ft.RadialGradient(
            center=ft.Alignment(0.7, -1.0),
            radius=1.25,
            colors=[T.blend_hex(base_hex, accent_hex, ratio_grad), base_hex],
            stops=[0.0, 0.72],
        )

    def _borda_kpi(accent_hex: str) -> ft.Border:
        return (
            borda(1, T.cor_com_opacidade(accent_hex, 0.25))
            if is_dark
            else borda(1, "#E2E8F0")
        )

    def _card_kpi(
        data_id: str,
        titulo: str,
        valor_ctrl: ft.Control,
        rodape_esq: ft.Control,
        rodape_dir: ft.Control | None,
        accent: str,
        icone: Any,
        tile_bg: str,
        tile_fg: str,
        on_click: Callable[[], None] | None = None,
        tooltip: str | None = None,
    ) -> ft.Container:
        rodape_items: list[ft.Control] = [rodape_esq]
        if rodape_dir is not None:
            rodape_items.append(rodape_dir)
        return ft.Container(
            data=data_id,
            col={"xs": 12, "sm": 6, "lg": 3},
            padding=pad(all_=16),
            border_radius=16,
            gradient=_grad(accent),
            border=_borda_kpi(accent),
            shadow=pal["card_shadow"],
            ink=callable(on_click),
            tooltip=tooltip,
            on_click=(lambda _: on_click()) if callable(on_click) else None,
            content=ft.Column(
                spacing=10,
                tight=True,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                titulo,
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=pal["text_muted"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Container(
                                width=28,
                                height=28,
                                border_radius=8,
                                bgcolor=tile_bg,
                                alignment=ft.Alignment(0, 0),
                                content=ft.Icon(icone, size=15, color=tile_fg),
                            ),
                        ],
                    ),
                    valor_ctrl,
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        wrap=True,
                        spacing=6,
                        run_spacing=4,
                        controls=rodape_items,
                    ),
                ],
            ),
        )

    # 1. Receitas
    cor_rec = "#10B981" if is_dark else "#047857"
    kpi_receitas = _card_kpi(
        data_id="analises_kpi_receitas",
        titulo="Receitas no Período",
        valor_ctrl=ft.Text(
            _fmt_moeda(receitas, privacy_hidden),
            size=22,
            weight=ft.FontWeight.W_700,
            color=cor_rec,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
        rodape_esq=ft.Text(
            f"{int(dias_entrada)} dia(s) c/ entrada",
            size=11,
            color=pal["text_muted"],
        ),
        rodape_dir=construir_badge_delta(
            delta_receitas_pct,
            rotulo_comp=rotulo_comp_curto,
            inverso=False,
            pal=pal,
            compacto=True,
        ),
        accent="#10B981",
        icone=ft.Icons.ARROW_UPWARD_ROUNDED,
        tile_bg=pal["primary_container"],
        tile_fg=pal["on_primary_container"],
        on_click=on_click_receitas,
        tooltip="Abrir em Relatórios (Só Receitas)",
    )

    # 2. Despesas
    cor_desp = "#EF4444" if is_dark else "#B91C1C"
    kpi_despesas = _card_kpi(
        data_id="analises_kpi_despesas",
        titulo="Despesas no Período",
        valor_ctrl=ft.Text(
            _fmt_moeda(despesas, privacy_hidden),
            size=22,
            weight=ft.FontWeight.W_700,
            color=cor_desp,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
        rodape_esq=ft.Text(
            f"{int(dias_saida)} dia(s) c/ saída",
            size=11,
            color=pal["text_muted"],
        ),
        rodape_dir=construir_badge_delta(
            delta_despesas_pct,
            rotulo_comp=rotulo_comp_curto,
            inverso=True,
            pal=pal,
            compacto=True,
        ),
        accent="#EF4444" if is_dark else "#DC2626",
        icone=ft.Icons.ARROW_DOWNWARD_ROUNDED,
        tile_bg=pal["error_container"],
        tile_fg=pal["on_error_container"],
        on_click=on_click_despesas,
        tooltip="Abrir em Relatórios (Só Despesas)",
    )

    # 3. Resultado Líquido
    eh_com_saldo = str(modo_saldo) == "com_saldo"
    val_res = _num(resultado_liquido)
    eh_pos_res = val_res >= -0.005
    accent_res = "#14B8A6" if eh_pos_res else "#EF4444"
    cor_res_txt = (pal["text_primary"] if eh_pos_res else cor_desp)
    sub_res_txt = (
        f"c/ saldo inicial ({_fmt_moeda(saldo_contas, privacy_hidden)})"
        if eh_com_saldo
        else "Base R$ 0,00"
    )
    kpi_resultado = _card_kpi(
        data_id="analises_kpi_resultado",
        titulo="Resultado Líquido" if not eh_com_saldo else "Caixa Projetado",
        valor_ctrl=ft.Text(
            _fmt_moeda(val_res, privacy_hidden, com_sinal=True),
            size=22,
            weight=ft.FontWeight.W_700,
            color=cor_res_txt,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
        rodape_esq=ft.Text(
            sub_res_txt,
            size=11,
            color=pal["text_muted"],
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
        rodape_dir=construir_badge_delta(
            delta_resultado_pct,
            rotulo_comp=rotulo_comp_curto,
            inverso=False,
            usar_amber_na_queda=True,
            pal=pal,
            compacto=True,
        ),
        accent=accent_res,
        icone=ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED,
        tile_bg=pal["primary_container"] if eh_pos_res else pal["error_container"],
        tile_fg=pal["on_primary_container"] if eh_pos_res else pal["on_error_container"],
        on_click=on_click_resultado,
        tooltip="Abrir Extrato Geral em Relatórios",
    )

    # 4. Comprometimento
    pct_c = max(0.0, _num(comprometimento_pct))
    if pct_c <= 70.0:
        status_lbl = "Saudável"
        accent_c = "#10B981"
        badge_c_bg, badge_c_fg = pal["primary_container"], pal["on_primary_container"]
    elif pct_c <= 90.0:
        status_lbl = "Atenção"
        accent_c = "#F59E0B"
        badge_c_bg, badge_c_fg = pal["secondary_container"], pal["on_secondary_container"]
    else:
        status_lbl = "Crítico"
        accent_c = "#EF4444"
        badge_c_bg, badge_c_fg = pal["error_container"], pal["on_error_container"]

    delta_pp_badge = construir_badge_delta(
        delta_comprometimento_pp,
        rotulo_comp=rotulo_comp_curto,
        is_pp=True,
        pal=pal,
        compacto=True,
    )

    kpi_comprometimento = ft.Container(
        data="analises_kpi_comprometimento",
        col={"xs": 12, "sm": 6, "lg": 3},
        padding=pad(all_=16),
        border_radius=16,
        gradient=_grad(accent_c),
        border=_borda_kpi(accent_c),
        shadow=pal["card_shadow"],
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            "Comprometimento",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=pal["text_muted"],
                        ),
                        ft.Container(
                            padding=pad(h=8, v=3),
                            border_radius=999,
                            bgcolor=badge_c_bg,
                            content=ft.Text(
                                status_lbl,
                                size=10.5,
                                weight=ft.FontWeight.W_600,
                                color=badge_c_fg,
                            ),
                        ),
                    ],
                ),
                ft.Text(
                    "•••%" if privacy_hidden else f"{pct_c:.1f}%".replace(".", ","),
                    size=22,
                    weight=ft.FontWeight.W_700,
                    color=pal["text_primary"],
                    max_lines=1,
                ),
                ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            expand=True,
                            content=ft.ProgressBar(
                                value=_clamp01(pct_c / 100.0),
                                color=accent_c,
                                bgcolor=pal["surface_alt"],
                                height=6,
                                border_radius=999,
                            ),
                        ),
                        *([delta_pp_badge] if delta_pp_badge is not None else []),
                    ],
                ),
            ],
        ),
    )

    return ft.ResponsiveRow(
        data="analises_kpis_row",
        columns=12,
        spacing=16,
        run_spacing=12,
        controls=[kpi_receitas, kpi_despesas, kpi_resultado, kpi_comprometimento],
    )


# =============================================================================
# C. BANNER BLINDAGEM DE FLUXO DE CAIXA (RECOLHIDO POR PADRÃO)
# =============================================================================

def construir_banner_blindagem_analises(
    protecao_fluxo: dict[str, Any] | None,
    *,
    expanded: bool = False,
    on_toggle: Callable[[], None] | None = None,
    page_ou_dark: ft.Page | bool | str | None = None,
    privacy_hidden: bool = False,
    mobile: bool = False,
) -> ft.Container:
    """
    Wrapper recolhível da `Blindagem de Fluxo de Caixa`:
    - Inicia RECOLHIDO (`expanded=False`) em faixa slim com alerta de gargalo,
      Teto Seguro, Sobra Falsa e botão `Ver janelas ▾`.
    - Quando expandido, exibe integralmente os 4 mini-cards + carrossel
      horizontal de `janelas_sobrevivencia` consumindo as chaves originais de
      `protecao_fluxo` sem alterar nenhuma fórmula.
    """
    pal = obter_paleta_analises(page_ou_dark)
    is_dark = pal["is_dark"]
    pf = protecao_fluxo if isinstance(protecao_fluxo, dict) else {}

    sobra_proj = _num(pf.get("sobra_projetada"))
    teto_seg = _num(pf.get("teto_seguro_gasto", max(0.0, sobra_proj)))
    sobra_falsa = _num(pf.get("sobra_falsa_travada", max(0.0, sobra_proj - teto_seg)))
    menor_saldo = _num(pf.get("menor_saldo_futuro", sobra_proj))
    dt_garg = pf.get("data_gargalo")
    prox_dt = pf.get("proxima_entrada_data")
    prox_val = _num(pf.get("proxima_entrada_valor"))
    tem_arm = bool(pf.get("tem_armadilha_fluxo", False))
    fica_neg = bool(pf.get("fica_negativo_no_meio", False))
    pct_inv = _num(pf.get("pct_investimento", 50.0))
    janelas = pf.get("janelas_sobrevivencia") or []

    cor_alerta = (
        pal["error"]
        if fica_neg
        else (pal["secondary"] if tem_arm else pal["primary"])
    )
    pill_bg = (
        pal["error_container"]
        if fica_neg
        else (pal["secondary_container"] if tem_arm else pal["primary_container"])
    )
    pill_fg = (
        pal["on_error_container"]
        if fica_neg
        else (pal["on_secondary_container"] if tem_arm else pal["on_primary_container"])
    )

    if fica_neg and dt_garg:
        txt_pill_garg = f"Gargalo em {_formatar_dd_mm(dt_garg)}"
    elif tem_arm and dt_garg:
        txt_pill_garg = f"Gargalo em {_formatar_dd_mm(dt_garg)}"
    else:
        txt_pill_garg = "Fluxo Blindado"

    btn_toggle = ft.Container(
        data="analises_blindagem_toggle",
        padding=pad(h=10, v=6),
        border_radius=10,
        bgcolor=pal["surface_alt"] if is_dark else "#FFFFFF",
        border=borda(1, pal["outline"]),
        ink=True,
        on_click=(lambda _: on_toggle()) if callable(on_toggle) else None,
        content=ft.Row(
            spacing=4,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    "Recolher" if expanded else "Ver janelas",
                    size=11.5,
                    weight=ft.FontWeight.W_600,
                    color=pal["text_primary"],
                    max_lines=1,
                ),
                ft.Icon(
                    ft.Icons.KEYBOARD_ARROW_UP_ROUNDED
                    if expanded
                    else ft.Icons.KEYBOARD_ARROW_DOWN_ROUNDED,
                    size=16,
                    color=pal["text_muted"],
                ),
            ],
        ),
    )

    header_row = ft.Row(
        data="analises_blindagem_header",
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        wrap=True,
        spacing=10,
        run_spacing=8,
        controls=[
            ft.Row(
                spacing=10,
                wrap=True,
                run_spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        width=32,
                        height=32,
                        border_radius=9,
                        bgcolor=pal["secondary_container"],
                        alignment=ft.Alignment(0, 0),
                        content=ft.Icon(
                            ft.Icons.SHIELD_ROUNDED,
                            size=17,
                            color=pal["secondary"],
                        ),
                    ),
                    ft.Text(
                        "Blindagem de Fluxo de Caixa",
                        size=13,
                        weight=ft.FontWeight.W_700,
                        color=pal["text_primary"],
                    ),
                    ft.Container(
                        padding=pad(h=8, v=3),
                        border_radius=999,
                        bgcolor=pill_bg,
                        content=ft.Text(
                            txt_pill_garg,
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=pill_fg,
                            max_lines=1,
                        ),
                    ),
                    ft.Text(
                        f"Teto Seguro p/ Gastar: {_fmt_moeda(teto_seg, privacy_hidden)}",
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=pal["sky"],
                    ),
                    ft.Text(
                        f"Sobra Falsa: {_fmt_moeda(sobra_falsa, privacy_hidden)}",
                        size=12,
                        weight=ft.FontWeight.W_500,
                        color=pal["text_muted"],
                    ),
                ],
            ),
            btn_toggle,
        ],
    )

    # Corpo expandido (4 mini-cards + Janelas de Sobrevivência)
    sub_inv = f"Já descontado {pct_inv:g}% p/ investir"
    sub_teto = (
        f"Gargalo em {formatar_data_br(dt_garg)} · {sub_inv}"
        if (dt_garg and menor_saldo < teto_seg)
        else sub_inv
    )

    def _mini_card_blind(
        titulo_m: str,
        valor_m: str,
        sub_m: str,
        cor_val: str,
        cor_borda: str,
    ) -> ft.Container:
        return ft.Container(
            col={"xs": 6, "sm": 6, "lg": 3},
            padding=pad(h=12, v=9),
            bgcolor=pal["surface_subtle"],
            border_radius=12,
            border=borda(1, cor_borda),
            content=ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Text(
                        titulo_m,
                        size=9.5,
                        weight=ft.FontWeight.W_700,
                        color=pal["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        valor_m,
                        size=15,
                        weight=ft.FontWeight.W_700,
                        color=cor_val,
                        max_lines=1,
                    ),
                    ft.Text(
                        sub_m,
                        size=10,
                        color=pal["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

    grid_4_mini = ft.ResponsiveRow(
        columns=12,
        spacing=10,
        run_spacing=8,
        controls=[
            _mini_card_blind(
                "SOBRA PROJETADA",
                _fmt_moeda(sobra_proj, privacy_hidden),
                "Soma das receitas − despesas",
                pal["primary"],
                pal["outline"],
            ),
            _mini_card_blind(
                "TETO SEGURO P/ GASTAR",
                _fmt_moeda(teto_seg, privacy_hidden),
                sub_teto,
                pal["sky"],
                T.cor_com_opacidade("#06B6D4", 0.35),
            ),
            _mini_card_blind(
                "SOBRA FALSA / RETIDA",
                _fmt_moeda(sobra_falsa, privacy_hidden),
                "Só entra após o gargalo do período",
                pal["secondary"],
                T.cor_com_opacidade("#F59E0B", 0.38) if sobra_falsa > 0.005 else pal["outline"],
            ),
            _mini_card_blind(
                "PRÓXIMA ENTRADA",
                _fmt_moeda(prox_val, privacy_hidden) if prox_dt else "—",
                f"Prevista p/ {formatar_data_br(prox_dt)}" if prox_dt else "Sem novas entradas no filtro",
                pal["primary"] if prox_dt else pal["text_muted"],
                pal["outline"],
            ),
        ],
    )

    chips_janelas: list[ft.Control] = []
    for j_it in janelas[:6]:
        if not isinstance(j_it, dict):
            continue
        st_j = str(j_it.get("status") or "seguro")
        cor_j = (
            pal["error"]
            if st_j == "critico"
            else (pal["secondary"] if st_j == "atencao" else pal["cyan_solid"])
        )
        di_j = _formatar_dd_mm(j_it.get("data_inicio"))
        df_j = _formatar_dd_mm(j_it.get("data_fim"))
        teto_j = _num(j_it.get("teto_livre_janela"))
        menor_j = _num(j_it.get("menor_saldo_janela"))
        desp_j = _num(j_it.get("despesas_janela"))
        rec_i_j = _num(j_it.get("receita_inicio"))
        eh_garg_m = bool(j_it.get("eh_gargalo_do_mes"))

        bg_jan = (
            T.cor_com_opacidade("#2A1F0D" if is_dark else "#FEF3C7", 0.45)
            if eh_garg_m
            else pal["surface_subtle"]
        )
        bd_jan = (
            borda(1.2, "#F59E0B")
            if eh_garg_m
            else borda(1, pal["outline"])
        )
        topo_j: list[ft.Control] = [
            ft.Icon(
                ft.Icons.WARNING_AMBER_ROUNDED if eh_garg_m else ft.Icons.TIMELINE_ROUNDED,
                size=13,
                color=cor_j,
            ),
            ft.Text(
                f"Janela {di_j} → {df_j}",
                size=11.5,
                weight=ft.FontWeight.W_700,
                color=pal["text_primary"],
            ),
        ]
        if eh_garg_m:
            topo_j.append(
                ft.Container(
                    padding=pad(h=6, v=1.5),
                    border_radius=999,
                    bgcolor="#F59E0B",
                    content=ft.Text(
                        "Pior Trecho",
                        size=9.5,
                        weight=ft.FontWeight.W_700,
                        color="#1F1402",
                    ),
                )
            )

        chips_janelas.append(
            ft.Container(
                padding=pad(h=11, v=8),
                bgcolor=bg_jan,
                border_radius=12,
                border=bd_jan,
                content=ft.Column(
                    spacing=3,
                    tight=True,
                    controls=[
                        ft.Row(spacing=5, tight=True, controls=topo_j),
                        ft.Text(
                            f"Piso: {_fmt_moeda(menor_j, privacy_hidden)} · Livre: {_fmt_moeda(teto_j, privacy_hidden)}",
                            size=10.5,
                            weight=ft.FontWeight.W_600,
                            color=cor_j,
                        ),
                        ft.Text(
                            f"Entrada: {_fmt_moeda(rec_i_j, privacy_hidden)} | Contas: {_fmt_moeda(desp_j, privacy_hidden)}",
                            size=10,
                            color=pal["text_muted"],
                        ),
                    ],
                ),
            )
        )

    corpo_controls: list[ft.Control] = [
        ft.Divider(height=1, thickness=1, color=pal["outline"]),
        grid_4_mini,
    ]
    if chips_janelas:
        corpo_controls.append(
            ft.Row(
                spacing=8,
                scroll=ft.ScrollMode.ADAPTIVE,
                controls=chips_janelas,
            )
        )

    corpo_expandido = ft.Container(
        data="analises_blindagem_body",
        visible=bool(expanded),
        padding=pad(top=8),
        content=ft.Column(spacing=10, tight=True, controls=corpo_controls),
    )

    return ft.Container(
        data="analises_blindagem_banner",
        padding=pad(h=16, v=10),
        bgcolor=pal["blindagem_bg"],
        border_radius=16,
        border=borda(1, pal["blindagem_border"]),
        shadow=pal["card_shadow"],
        content=ft.Column(
            spacing=4,
            tight=True,
            controls=[header_row, corpo_expandido],
        ),
    )


# =============================================================================
# D. CALENDÁRIO FINANCEIRO (ESQUERDA ~65% DESKTOP / ABA 1 MOBILE)
# =============================================================================

_LAYER_CHIPS_SPEC: tuple[tuple[str, str, str], ...] = (
    ("entradas", "Entradas", "#10B981"),
    ("saidas", "Saídas", "#EF4444"),
    ("investimentos", "Invest.", "#3B82F6"),
    ("cofrinhos", "Cofrinhos", "#EC4899"),
)


def _cor_calor_saida(valor: float, maior: float, is_dark: bool) -> str:
    pal_hm = HEATMAP_PALETTE_DARK if is_dark else HEATMAP_PALETTE_LIGHT
    if valor <= 0.005 or maior <= 0.005:
        return pal_hm[0]
    r = max(0.0, min(1.0, valor / maior))
    if r >= 0.72:
        return pal_hm[3]
    if r >= 0.35:
        return pal_hm[2]
    return pal_hm[1]


def _cor_calor_entrada(valor: float, maior: float, is_dark: bool) -> str:
    if valor <= 0.005 or maior <= 0.005:
        return "#0B0F17" if is_dark else "#F8FAFC"
    r = max(0.0, min(1.0, valor / maior))
    if is_dark:
        if r >= 0.68:
            return T.cor_com_opacidade("#10B981", 0.34)
        if r >= 0.30:
            return T.cor_com_opacidade("#10B981", 0.20)
        return T.cor_com_opacidade("#10B981", 0.10)
    if r >= 0.68:
        return "#059669"
    if r >= 0.30:
        return "#A7F3D0"
    return "#ECFDF5"


def construir_card_calendario_analises(
    *,
    mes: int,
    ano: int,
    dias_lista: list[dict[str, Any]],
    faturas_lista: list[dict[str, Any]],
    dia_selecionado: str,
    modo_calendario: str,
    camadas_ativas: dict[str, bool],
    checkpoint_info: dict[str, Any] | None = None,
    rodape_comparativo: dict[str, Any] | None = None,
    serie_curva_atual: list[dict[str, Any]] | None = None,
    serie_curva_comp: list[dict[str, Any]] | None = None,
    rotulo_atual_curto: str = "",
    rotulo_comp_curto: str | None = None,
    on_modo_change: Callable[[str], None] | None = None,
    on_layer_toggle: Callable[[str], None] | None = None,
    on_hoje_click: Callable[[], None] | None = None,
    on_day_click: Callable[[str, dict[str, Any], list[dict[str, Any]]], None] | None = None,
    on_ver_detalhes: Callable[[], None] | None = None,
    on_lancar_dia: Callable[[str], None] | None = None,
    hoje_ref: date | None = None,
    page_ou_dark: ft.Page | bool | str | None = None,
    privacy_hidden: bool = False,
    mobile: bool = False,
) -> ft.Container:
    """
    Card principal do `Calendário Financeiro` (Desktop 8/12 e Mobile Aba 1).
    Inclui: 4 modos (`fluxo`, `calor`, `entradas`, `curva`), 4 layer chips,
    Checkpoint Strip comparativo com `Ver detalhes` e `+ Lançar`, grade 7×5/6
    (ou `Curva vs [MêsComp]` quando ativo), e rodapé comparativo de 1 linha.
    """
    pal = obter_paleta_analises(page_ou_dark)
    is_dark = pal["is_dark"]
    hoje_d = hoje_ref or date.today()
    m = max(1, min(12, int(mes or hoje_d.month)))
    a = int(ano or hoje_d.year)
    tem_comp = bool(rotulo_comp_curto)
    modo_eff = modo_calendario
    if modo_eff == "curva" and not tem_comp:
        modo_eff = "fluxo"

    # ── Header do Card ──
    modos_spec: list[tuple[str, str]] = (
        [("fluxo", "Fluxo"), ("calor", "Calor")]
        if mobile
        else [
            ("fluxo", "Entradas & Saídas"),
            ("calor", "Mapa de Calor"),
            ("entradas", "Entradas por Dia"),
        ]
    )
    if tem_comp:
        modos_spec.append(
            ("curva", "Curva" if mobile else f"Curva vs {rotulo_comp_curto}")
        )

    def _pill_modo(mid: str, rot: str) -> ft.Container:
        ativo = modo_eff == mid
        eh_curva = mid == "curva"
        if ativo:
            bg = pal["cyan_pill_bg"] if eh_curva else pal["primary_active_bg"]
            bd = borda(1, pal["cyan_pill_border"] if eh_curva else pal["primary_active_border"])
            fg = pal["cyan_pill_fg"] if eh_curva else pal["primary_active_txt"]
        else:
            bg = (
                (T.cor_com_opacidade("#06B6D4", 0.08) if is_dark else "#ECFEFF")
                if eh_curva
                else ft.Colors.TRANSPARENT
            )
            bd = None
            fg = pal["cyan_pill_fg"] if eh_curva else pal["text_muted"]
        return ft.Container(
            data=f"analises_cal_modo_{mid}",
            padding=pad(h=9 if not mobile else 10, v=5),
            border_radius=9,
            bgcolor=bg,
            border=bd,
            ink=True,
            on_click=(lambda _, _m=mid: on_modo_change(_m)) if callable(on_modo_change) else None,
            content=ft.Text(
                rot,
                size=11 if not mobile else 11.5,
                weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_500,
                color=fg,
                max_lines=1,
            ),
        )

    seg_modos = ft.Container(
        padding=pad(all_=3),
        border_radius=12,
        bgcolor=pal["surface_subtle"],
        border=borda(1, pal["outline"]),
        content=ft.Row(
            spacing=2,
            tight=True,
            wrap=mobile,
            controls=[_pill_modo(mid, rot) for mid, rot in modos_spec],
        ),
    )

    btn_hoje = ft.Container(
        data="analises_btn_hoje",
        padding=pad(h=10, v=6),
        border_radius=10,
        bgcolor=pal["primary_container"],
        border=borda(1, T.cor_com_opacidade(pal["primary"], 0.40)),
        ink=True,
        tooltip="Ir para a data de hoje",
        on_click=(lambda _: on_hoje_click()) if callable(on_hoje_click) else None,
        content=ft.Text(
            "Hoje",
            size=11.5,
            weight=ft.FontWeight.W_600,
            color=pal["on_primary_container"],
        ),
    )

    titulo_row_itens: list[ft.Control] = [
        ft.Text(
            "Calendário Financeiro",
            size=15 if not mobile else 14.5,
            weight=ft.FontWeight.W_700,
            color=pal["text_primary"],
        ),
    ]
    if tem_comp:
        titulo_row_itens.append(
            ft.Container(
                data="analises_cal_badge_comp",
                padding=pad(h=7, v=2),
                border_radius=999,
                bgcolor=pal["cyan_pill_bg"],
                border=borda(1, pal["cyan_pill_border"]),
                content=ft.Text(
                    f"⇄ vs {rotulo_comp_curto}",
                    size=10.5,
                    weight=ft.FontWeight.W_600,
                    color=pal["cyan_pill_fg"],
                ),
            )
        )

    header_cal = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        wrap=True,
        spacing=10,
        run_spacing=8,
        controls=[
            ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Row(spacing=8, tight=True, controls=titulo_row_itens),
                    ft.Text(
                        f"{MESES_NOMES_PT[m - 1]} {a} · Consolidação diária e vencimentos de faturas",
                        size=11.5,
                        color=pal["text_muted"],
                    ),
                ],
            ),
            ft.Row(
                spacing=6,
                tight=True,
                wrap=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[seg_modos, *([btn_hoje] if not mobile else [])],
            ),
        ],
    )

    # ── 4 Layer Filter Chips ──
    layer_chips: list[ft.Control] = []
    for k_l, lbl_l, cor_l in _LAYER_CHIPS_SPEC:
        ativo_l = bool(camadas_ativas.get(k_l, True))
        layer_chips.append(
            ft.Container(
                data=f"analises_layer_{k_l}",
                padding=pad(h=9, v=4),
                border_radius=999,
                bgcolor=T.cor_com_opacidade(cor_l, 0.14 if is_dark else 0.10) if ativo_l else pal["surface_alt"],
                border=borda(1, T.cor_com_opacidade(cor_l, 0.42) if ativo_l else pal["outline"]),
                opacity=1.0 if ativo_l else 0.45,
                ink=True,
                on_click=(lambda _, _k=k_l: on_layer_toggle(_k)) if callable(on_layer_toggle) else None,
                content=ft.Row(
                    spacing=5,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(width=7, height=7, border_radius=999, bgcolor=cor_l),
                        ft.Text(
                            lbl_l,
                            size=11,
                            weight=ft.FontWeight.W_600 if ativo_l else ft.FontWeight.W_500,
                            color=pal["text_primary"] if ativo_l else pal["text_muted"],
                        ),
                    ],
                ),
            )
        )

    row_layers = ft.Row(
        data="analises_layer_chips",
        spacing=6,
        run_spacing=6,
        wrap=True,
        controls=layer_chips,
    )

    # ── Checkpoint Strip acima da grade ──
    cp = checkpoint_info if isinstance(checkpoint_info, dict) else {}
    dt_cp_atual = str(cp.get("data_atual") or dia_selecionado or f"{a:04d}-{m:02d}-01")[:10]
    val_cp_atual = _num(cp.get("saldo_acum_atual", cp.get("valor_atual", 0.0)))
    dt_cp_comp = cp.get("data_comp")
    val_cp_comp = cp.get("saldo_acum_comp", cp.get("valor_comp"))
    delta_cp_val = cp.get("delta_valor", cp.get("diferenca"))

    cp_esq_items: list[ft.Control] = [
        ft.Text(
            f"Até dia {_formatar_dd_mm(dt_cp_atual)}:",
            size=12,
            weight=ft.FontWeight.W_500,
            color=pal["text_muted"],
        ),
        ft.Text(
            _fmt_moeda(val_cp_atual, privacy_hidden),
            size=12.5,
            weight=ft.FontWeight.W_700,
            color=pal["primary"] if val_cp_atual >= -0.005 else pal["error"],
        ),
    ]
    if tem_comp and dt_cp_comp is not None and val_cp_comp is not None:
        cp_esq_items.append(ft.Text("|", size=12, color=pal["outline_variant"]))
        cp_esq_items.append(
            ft.Text(
                f"Em {_formatar_dd_mm(dt_cp_comp)}: {_fmt_moeda(val_cp_comp, privacy_hidden)}",
                size=12,
                weight=ft.FontWeight.W_500,
                color=pal["text_muted"],
            )
        )
        if delta_cp_val is not None and not privacy_hidden:
            dv = _num(delta_cp_val)
            eh_pos_d = dv >= -0.005
            sinal_d = "▲ +" if dv > 0.005 else ("▼ -" if dv < -0.005 else "= ")
            cp_esq_items.append(
                ft.Container(
                    padding=pad(h=7, v=2),
                    border_radius=999,
                    bgcolor=pal["primary_container"] if eh_pos_d else pal["error_container"],
                    content=ft.Text(
                        f"{sinal_d}{formatar_moeda(abs(dv))}",
                        size=10.5,
                        weight=ft.FontWeight.W_600,
                        color=pal["on_primary_container"] if eh_pos_d else pal["on_error_container"],
                    ),
                )
            )

    btn_detalhes = ft.Container(
        data="analises_btn_ver_detalhes",
        padding=pad(h=10, v=5),
        border_radius=8,
        bgcolor=pal["surface"],
        border=borda(1, pal["outline"]),
        ink=True,
        on_click=(lambda _: on_ver_detalhes()) if callable(on_ver_detalhes) else None,
        content=ft.Text(
            "Ver detalhes",
            size=11.5,
            weight=ft.FontWeight.W_600,
            color=pal["text_primary"],
        ),
    )

    btn_lancar = ft.Container(
        data="analises_btn_lancar_dia",
        padding=pad(h=10, v=5),
        border_radius=8,
        bgcolor=pal["primary_container"],
        border=borda(1, pal["primary"]),
        ink=True,
        on_click=(lambda _: on_lancar_dia(dt_cp_atual)) if callable(on_lancar_dia) else None,
        content=ft.Text(
            "+ Lançar",
            size=11.5,
            weight=ft.FontWeight.W_700,
            color=pal["on_primary_container"],
        ),
    )

    checkpoint_strip = ft.Container(
        data="analises_checkpoint_strip",
        padding=pad(h=14, v=9),
        bgcolor=pal["surface_subtle"],
        border_radius=12,
        border=borda(
            1,
            T.cor_com_opacidade("#10B981", 0.35) if is_dark else "#E2E8F0",
        ),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            wrap=True,
            spacing=8,
            run_spacing=6,
            controls=[
                ft.Row(
                    spacing=6,
                    wrap=True,
                    run_spacing=4,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=cp_esq_items,
                ),
                ft.Row(
                    spacing=6,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[btn_detalhes, btn_lancar],
                ),
            ],
        ),
    )

    # ── Corpo: Curva vs [MêsComp] OU Grade 7×5/6 ──
    if modo_eff == "curva" and tem_comp:
        try:
            dia_dest_num = date.fromisoformat(dt_cp_atual).day
        except Exception:
            dia_dest_num = hoje_d.day
        corpo_calendario: ft.Control = construir_grafico_curva_comparativa(
            serie_curva_atual or [],
            serie_curva_comp or [],
            rotulo_atual=rotulo_atual_curto or f"{MESES_CURTOS_PT[m - 1]}/{str(a)[-2:]}",
            rotulo_comp=rotulo_comp_curto,
            dia_destaque=dia_dest_num,
            page_ou_dark=page_ou_dark,
            mobile=mobile,
            privacy_hidden=privacy_hidden,
        )
    else:
        mapa_dias: dict[str, dict[str, Any]] = {}
        maior_saida = 0.0
        maior_entrada = 0.0
        for d_it in dias_lista:
            if not isinstance(d_it, dict):
                continue
            dk = str(d_it.get("data") or "")[:10]
            if not dk:
                continue
            mapa_dias[dk] = d_it
            if d_it.get("no_mes_atual", True):
                rec_v = _num(d_it.get("total_receitas"))
                desp_v = _num(d_it.get("total_despesas"))
                inv_v = _num(d_it.get("total_investimentos"))
                desp_cons = _num(d_it.get("total_despesas_consumo", max(0.0, desp_v - inv_v)))
                maior_saida = max(maior_saida, desp_cons)
                maior_entrada = max(maior_entrada, rec_v)

        mapa_vencs: dict[str, list[dict[str, Any]]] = {}
        for fat in faturas_lista:
            if not isinstance(fat, dict):
                continue
            st_f = str(fat.get("status") or "").lower()
            dt_pg = str(fat.get("data_pagamento") or "")[:10]
            dv = dt_pg if (st_f == "paga" and dt_pg) else str(fat.get("data_vencimento") or "")[:10]
            if dv:
                mapa_vencs.setdefault(dv, []).append(fat)

        prim_dia = date(a, m, 1)
        ult_dia_n = calendar.monthrange(a, m)[1]
        ult_dia = date(a, m, ult_dia_n)
        offset_dom = (prim_dia.weekday() + 1) % 7
        grid_ini = prim_dia - timedelta(days=offset_dom)
        dias_vis = (ult_dia - grid_ini).days + 1
        num_sem = 5 if dias_vis <= 35 else 6

        hdr_dias = DIAS_SEMANA_CURTOS_PT if mobile else DIAS_SEMANA_CABECALHO_PT
        cabecalho_sem = ft.Row(
            spacing=4 if mobile else 6,
            controls=[
                ft.Container(
                    expand=1,
                    alignment=ft.Alignment(0, 0),
                    padding=pad(v=3),
                    content=ft.Text(
                        ds,
                        size=10 if mobile else 11,
                        weight=ft.FontWeight.W_600,
                        color=pal["text_muted"],
                    ),
                )
                for ds in hdr_dias
            ],
        )

        linhas_grade: list[ft.Control] = [cabecalho_sem]
        for sem in range(num_sem):
            celulas_row: list[ft.Control] = []
            for d_idx in range(7):
                dt_c = grid_ini + timedelta(days=sem * 7 + d_idx)
                dt_iso = dt_c.isoformat()
                no_mes = dt_c.month == m and dt_c.year == a
                eh_hoje = dt_c == hoje_d
                eh_sel = dt_iso == str(dia_selecionado)[:10]

                info_d = mapa_dias.get(dt_iso) or {
                    "data": dt_iso,
                    "dia": dt_c.day,
                    "mes": dt_c.month,
                    "ano": dt_c.year,
                    "no_mes_atual": no_mes,
                    "total_receitas": 0.0,
                    "total_despesas": 0.0,
                    "despesas_conta": 0.0,
                    "despesas_cartao": 0.0,
                    "qtd_lancamentos": 0,
                    "lancamentos": [],
                }
                vencs_d = mapa_vencs.get(dt_iso) or []
                tem_fatura_aberta = any(
                    _num(f.get("valor_total")) > 0.01 for f in vencs_d
                )

                rec_d = _num(info_d.get("total_receitas"))
                desp_d = _num(info_d.get("total_despesas"))
                inv_d = _num(info_d.get("total_investimentos"))
                if inv_d <= 0.0 and "total_investimentos" not in info_d:
                    inv_d = round(
                        sum(
                            _num(l.get("valor"))
                            for l in (info_d.get("lancamentos") or [])
                            if eh_lancamento_investimento(l)
                        ),
                        2,
                    )
                desp_cons_d = _num(info_d.get("total_despesas_consumo", max(0.0, desp_d - inv_d)))
                info_cx = resumir_gastos_dembox_visual(info_d.get("lancamentos") or [], is_dark=is_dark)
                cx_d = _num(info_cx.get("total"))

                # Superfície e borda da célula
                if not no_mes:
                    bg_c = T.cor_com_opacidade("#0B0F17" if is_dark else "#F1F5F9", 0.45 if is_dark else 0.70)
                    bd_c = borda(1, T.cor_com_opacidade(pal["outline"], 0.45 if is_dark else 0.80))
                elif modo_eff == "calor":
                    bg_c = _cor_calor_saida(desp_cons_d, maior_saida, is_dark)
                    bd_c = borda(1, pal["outline"])
                elif modo_eff == "entradas":
                    bg_c = _cor_calor_entrada(rec_d, maior_entrada, is_dark)
                    bd_c = borda(1, pal["outline"])
                elif eh_hoje:
                    bg_c = T.cor_com_opacidade("#0E2923" if is_dark else "#ECFDF5", 0.50 if is_dark else 0.75)
                    bd_c = borda(2, "#10B981" if is_dark else "#059669")
                elif tem_fatura_aberta:
                    bg_c = T.cor_com_opacidade("#2A1F0D", 0.32) if is_dark else "#FFFBEB"
                    bd_c = borda(1, "#F59E0B")
                else:
                    bg_c = pal["surface_cell"]
                    bd_c = borda(1, pal["outline"])

                if eh_sel and no_mes:
                    bg_c = (
                        T.cor_com_opacidade("#10B981", 0.14)
                        if is_dark
                        else "#ECFDF5"
                    )
                    bd_c = borda(2, "#10B981" if is_dark else "#059669")

                # Pílulas internas
                pilulas: list[ft.Control] = []
                if modo_eff == "calor":
                    if desp_cons_d > 0.005 and no_mes:
                        pilulas.append(
                            ft.Text(
                                _fmt_curto_cel(desp_cons_d, privacy_hidden=privacy_hidden, mobile=mobile),
                                size=9 if mobile else 10.5,
                                weight=ft.FontWeight.W_700,
                                color="#FFFFFF" if (not is_dark and maior_saida > 0 and desp_cons_d / maior_saida >= 0.72) else pal["text_primary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            )
                        )
                elif modo_eff == "entradas":
                    if rec_d > 0.005 and no_mes:
                        pilulas.append(
                            ft.Text(
                                _fmt_curto_cel(rec_d, privacy_hidden=privacy_hidden, mobile=mobile),
                                size=9 if mobile else 10.5,
                                weight=ft.FontWeight.W_700,
                                color="#FFFFFF" if (not is_dark and maior_entrada > 0 and rec_d / maior_entrada >= 0.68) else pal["on_primary_container"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            )
                        )
                else:
                    sz_p = 8.0 if mobile else 9.8
                    p_h = 2.5 if mobile else 4.5
                    p_v = 0.8 if mobile else 1.5
                    if camadas_ativas.get("entradas", True) and rec_d > 0.005:
                        pilulas.append(
                            ft.Container(
                                padding=pad(h=p_h, v=p_v),
                                border_radius=5,
                                bgcolor=pal["primary_container"],
                                alignment=ft.Alignment(0, 0),
                                content=ft.Text(
                                    _fmt_curto_cel(rec_d, privacy_hidden=privacy_hidden, mobile=mobile),
                                    size=sz_p,
                                    weight=ft.FontWeight.W_600,
                                    color=pal["on_primary_container"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            )
                        )
                    if camadas_ativas.get("saidas", True) and desp_cons_d > 0.005:
                        pilulas.append(
                            ft.Container(
                                padding=pad(h=p_h, v=p_v),
                                border_radius=5,
                                bgcolor=pal["error_container"],
                                alignment=ft.Alignment(0, 0),
                                content=ft.Text(
                                    _fmt_curto_cel(desp_cons_d, privacy_hidden=privacy_hidden, mobile=mobile),
                                    size=sz_p,
                                    weight=ft.FontWeight.W_600,
                                    color=pal["on_error_container"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            )
                        )
                    if camadas_ativas.get("investimentos", True) and inv_d > 0.005:
                        pilulas.append(
                            ft.Container(
                                padding=pad(h=p_h, v=p_v),
                                border_radius=5,
                                bgcolor=pal["invest_bg"],
                                alignment=ft.Alignment(0, 0),
                                content=ft.Text(
                                    _fmt_curto_cel(inv_d, privacy_hidden=privacy_hidden, mobile=mobile),
                                    size=sz_p,
                                    weight=ft.FontWeight.W_600,
                                    color=pal["invest_fg"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            )
                        )
                    if camadas_ativas.get("cofrinhos", True) and cx_d > 0.005:
                        pilulas.append(
                            construir_pilula_dembox_calendario(
                                info_cx,
                                texto_valor=_fmt_curto_cel(cx_d, privacy_hidden=privacy_hidden, mobile=mobile),
                                pad_h=p_h,
                                pad_v=p_v,
                                border_radius=5,
                                font_size=sz_p,
                            )
                        )

                topo_dir: list[ft.Control] = []
                if eh_hoje and not mobile:
                    topo_dir.append(
                        ft.Text(
                            "Hoje",
                            size=9,
                            weight=ft.FontWeight.W_700,
                            color=pal["primary"],
                        )
                    )
                if tem_fatura_aberta:
                    topo_dir.append(
                        ft.Icon(
                            ft.Icons.CREDIT_CARD_ROUNDED,
                            size=10 if mobile else 12,
                            color="#F59E0B" if is_dark else "#B45309",
                        )
                    )

                cor_dia_txt = (
                    pal["primary"]
                    if eh_hoje
                    else (pal["text_primary"] if no_mes else pal["text_muted"])
                )

                cel = ft.Container(
                    data=f"analises_cal_cell_{dt_iso}",
                    expand=1,
                    height=58 if mobile else 78,
                    padding=pad(h=3 if mobile else 6, v=3 if mobile else 5),
                    bgcolor=bg_c,
                    border_radius=8 if mobile else 10,
                    border=bd_c,
                    opacity=1.0 if no_mes else 0.50,
                    ink=True,
                    on_click=(
                        (lambda _, _iso=dt_iso, _di=info_d, _vf=vencs_d: on_day_click(_iso, _di, _vf))
                        if callable(on_day_click)
                        else None
                    ),
                    content=ft.Column(
                        spacing=2,
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(
                                        str(dt_c.day),
                                        size=10 if mobile else 11.5,
                                        weight=ft.FontWeight.W_700 if (eh_hoje or eh_sel) else ft.FontWeight.W_500,
                                        color=cor_dia_txt,
                                    ),
                                    ft.Row(spacing=2, tight=True, controls=topo_dir),
                                ],
                            ),
                            ft.Column(
                                spacing=1.5,
                                tight=True,
                                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                                controls=pilulas[:3],
                            ),
                        ],
                    ),
                )
                celulas_row.append(cel)
            linhas_grade.append(ft.Row(spacing=4 if mobile else 6, controls=celulas_row))

        corpo_calendario = ft.Column(spacing=4 if mobile else 6, tight=True, controls=linhas_grade)

    # ── Rodapé comparativo de 1 linha ──
    rf = rodape_comparativo if isinstance(rodape_comparativo, dict) else {}
    dias_s_at = int(_num(rf.get("dias_com_saida_atual", rf.get("dias_com_saida", 0))))
    dias_s_cp = rf.get("dias_com_saida_comp")
    pico_at_obj = rf.get("pico_diario") if isinstance(rf.get("pico_diario"), dict) else {}
    pico_cp_obj = rf.get("pico_diario_comp") if isinstance(rf.get("pico_diario_comp"), dict) else {}
    pico_dt_at = rf.get("pico_data_atual") or pico_at_obj.get("data")
    pico_val_at = _num(rf.get("pico_valor_atual", pico_at_obj.get("valor", 0.0)))
    pico_dt_cp = rf.get("pico_data_comp") or pico_cp_obj.get("data")
    pico_val_cp = rf.get("pico_valor_comp", pico_cp_obj.get("valor"))

    txt_dias_s = f"Dias c/ saída: {dias_s_at}"
    if tem_comp and dias_s_cp is not None:
        txt_dias_s += f" ({rotulo_comp_curto}: {int(_num(dias_s_cp))})"

    if pico_dt_at and pico_val_at > 0.005:
        txt_pico = f"Pico diário: {_formatar_dd_mm(pico_dt_at)} {_fmt_moeda(pico_val_at, privacy_hidden)}"
    else:
        txt_pico = "Pico diário: —"
    if tem_comp and pico_dt_cp and pico_val_cp is not None and _num(pico_val_cp) > 0.005:
        txt_pico += f" ({rotulo_comp_curto}: {_formatar_dd_mm(pico_dt_cp)} {_fmt_moeda(pico_val_cp, privacy_hidden)})"

    rodape_cal = ft.Column(
        spacing=8,
        tight=True,
        controls=[
            ft.Divider(height=1, thickness=1, color=pal["outline"]),
            ft.Row(
                data="analises_cal_footer",
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                wrap=True,
                spacing=8,
                run_spacing=4,
                controls=[
                    ft.Text(txt_dias_s, size=11.5, color=pal["text_muted"]),
                    ft.Text(txt_pico, size=11.5, color=pal["text_muted"]),
                ],
            ),
        ],
    )

    return ft.Container(
        data="analises_card_calendario",
        padding=pad(all_=14 if mobile else 18),
        bgcolor=pal["surface"],
        border_radius=16,
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        content=ft.Column(
            spacing=12,
            tight=True,
            controls=[
                header_cal,
                row_layers,
                checkpoint_strip,
                corpo_calendario,
                rodape_cal,
            ],
        ),
    )


# =============================================================================
# E. RAIO-X DE CATEGORIAS (COM ACCORDION INLINE DE SUBCATEGORIAS)
# =============================================================================

def construir_card_raio_x_categorias(
    *,
    categorias: list[dict[str, Any]],
    total: float,
    tipo_ativo: str = "despesas",
    modo_lista: str = "categorias",
    categoria_expandida_id: str | None = None,
    mostrar_todas: bool = False,
    rotulo_comp_curto: str | None = None,
    on_tipo_change: Callable[[str], None] | None = None,
    on_modo_change: Callable[[str], None] | None = None,
    on_toggle_categoria: Callable[[str], None] | None = None,
    on_ver_tudo_categoria: Callable[[str, str], None] | None = None,
    on_toggle_mostrar_todas: Callable[[], None] | None = None,
    page_ou_dark: ft.Page | bool | str | None = None,
    privacy_hidden: bool = False,
) -> ft.Container:
    """
    Card `Raio-X de Categorias`:
    - Toggle `[Despesas | Receitas]` e `[Categorias | Subcategorias]`.
    - Badge cyan `vs Nov/26` (oculto sem comparação).
    - Donut interativo com destaque na categoria expandida/selecionada.
    - Accordion inline de Subcategorias ao clicar na categoria + `Ver tudo ›`.
    """
    pal = obter_paleta_analises(page_ou_dark)
    is_dark = pal["is_dark"]
    eh_desp = str(tipo_ativo or "despesas").lower().startswith("desp")
    eh_sub_mode = str(modo_lista or "categorias").lower().startswith("sub")
    tem_comp = bool(rotulo_comp_curto)

    def _seg_pill(data_id: str, lbl: str, ativo: bool, on_clk) -> ft.Container:
        return ft.Container(
            data=data_id,
            padding=pad(h=10, v=4),
            border_radius=8,
            bgcolor=pal["primary"] if ativo else ft.Colors.TRANSPARENT,
            ink=True,
            on_click=(lambda _: on_clk()) if callable(on_clk) else None,
            content=ft.Text(
                lbl,
                size=11,
                weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_500,
                color=pal["on_primary"] if ativo else pal["text_muted"],
                max_lines=1,
            ),
        )

    toggle_tipo = ft.Container(
        padding=pad(all_=2.5),
        border_radius=10,
        bgcolor=pal["surface_subtle"],
        border=borda(1, pal["outline"]),
        content=ft.Row(
            spacing=2,
            tight=True,
            controls=[
                _seg_pill(
                    "analises_cat_tipo_despesas",
                    "Despesas",
                    eh_desp,
                    (lambda: on_tipo_change("despesas")) if callable(on_tipo_change) else None,
                ),
                _seg_pill(
                    "analises_cat_tipo_receitas",
                    "Receitas",
                    not eh_desp,
                    (lambda: on_tipo_change("receitas")) if callable(on_tipo_change) else None,
                ),
            ],
        ),
    )

    toggle_modo = ft.Container(
        padding=pad(all_=2.5),
        border_radius=10,
        bgcolor=pal["surface_subtle"],
        border=borda(1, pal["outline"]),
        content=ft.Row(
            spacing=2,
            tight=True,
            controls=[
                _seg_pill(
                    "analises_cat_modo_categorias",
                    "Categorias",
                    not eh_sub_mode,
                    (lambda: on_modo_change("categorias")) if callable(on_modo_change) else None,
                ),
                _seg_pill(
                    "analises_cat_modo_subcategorias",
                    "Subcategorias",
                    eh_sub_mode,
                    (lambda: on_modo_change("subcategorias")) if callable(on_modo_change) else None,
                ),
            ],
        ),
    )

    linha_hdr_2_controls: list[ft.Control] = []
    if tem_comp:
        linha_hdr_2_controls.append(
            ft.Container(
                padding=pad(h=7, v=2),
                border_radius=999,
                bgcolor=pal["cyan_pill_bg"],
                border=borda(1, pal["cyan_pill_border"]),
                content=ft.Text(
                    f"⇄ vs {rotulo_comp_curto}",
                    size=10,
                    weight=ft.FontWeight.W_600,
                    color=pal["cyan_pill_fg"],
                ),
            )
        )
    else:
        linha_hdr_2_controls.append(ft.Container(width=1))
    linha_hdr_2_controls.append(toggle_modo)

    # Prepara lista para modo Subcategorias ou Categorias
    itens_exibir: list[dict[str, Any]] = []
    if eh_sub_mode:
        for idx_c, cat in enumerate(categorias):
            if not isinstance(cat, dict):
                continue
            cor_c = str(cat.get("cor") or PALETA_CATEGORIAS_ANALISES[idx_c % len(PALETA_CATEGORIAS_ANALISES)])
            cat_nome = str(cat.get("categoria") or cat.get("nome") or "Sem Categoria")
            cat_id = str(cat.get("categoria_id") or cat.get("id") or cat_nome)
            subs = cat.get("subcategorias") or []
            if subs:
                for s in subs:
                    if not isinstance(s, dict):
                        continue
                    v_s = _num(s.get("total", s.get("valor", 0.0)))
                    itens_exibir.append(
                        {
                            "id": f"{cat_id}::{s.get('subcategoria_id') or s.get('nome') or 'geral'}",
                            "categoria_id": cat_id,
                            "nome": str(s.get("nome") or s.get("subcategoria") or "Geral"),
                            "categoria_pai": cat_nome,
                            "total": v_s,
                            "percentual": (v_s / total * 100.0) if total > 0.005 else 0.0,
                            "cor": cor_c,
                            "delta": s.get("delta"),
                            "delta_pct": s.get("delta_pct"),
                            "qtd_lancamentos": int(_num(s.get("qtd_lancamentos", s.get("qtd", 0)))),
                        }
                    )
            else:
                v_c = _num(cat.get("total", cat.get("valor", 0.0)))
                itens_exibir.append(
                    {
                        "id": cat_id,
                        "categoria_id": cat_id,
                        "nome": cat_nome,
                        "categoria_pai": "",
                        "total": v_c,
                        "percentual": _num(cat.get("percentual"), (v_c / total * 100.0) if total > 0.005 else 0.0),
                        "cor": cor_c,
                        "delta": cat.get("delta"),
                        "delta_pct": cat.get("delta_pct"),
                        "qtd_lancamentos": int(_num(cat.get("qtd_lancamentos", cat.get("qtd", 0)))),
                    }
                )
        itens_exibir.sort(key=lambda x: _num(x.get("total")), reverse=True)
    else:
        itens_exibir = [c for c in categorias if isinstance(c, dict)]

    limite = len(itens_exibir) if mostrar_todas else 5
    visiveis = itens_exibir[:limite]

    donut_ctrl = construir_donut_categorias_analises(
        itens_exibir if not eh_sub_mode else categorias,
        total,
        selected_id=categoria_expandida_id if not eh_sub_mode else None,
        page_ou_dark=page_ou_dark,
        privacy_hidden=privacy_hidden,
        tamanho=144,
        espessura=15,
        subtitulo_padrao="em despesas" if eh_desp else "em receitas",
    )

    linhas_cat: list[ft.Control] = []
    if not visiveis or _num(total) <= 0.005:
        linhas_cat.append(
            ft.Container(
                padding=pad(v=14),
                alignment=ft.Alignment(0, 0),
                content=ft.Text(
                    f"Sem {'despesas' if eh_desp else 'receitas'} registradas neste período.",
                    size=12,
                    color=pal["text_muted"],
                ),
            )
        )
    else:
        for idx, item in enumerate(visiveis):
            cat_id = str(item.get("categoria_id") or item.get("id") or item.get("chave") or item.get("categoria") or item.get("nome") or idx)
            nome_it = str(item.get("categoria") or item.get("nome") or "Sem Categoria")
            val_it = _num(item.get("total", item.get("valor", 0.0)))
            pct_it = _num(
                item.get("percentual") if item.get("percentual") is not None else item.get("pct"),
                (val_it / total * 100.0) if total > 0.005 else 0.0,
            )
            cor_it = str(item.get("cor") or PALETA_CATEGORIAS_ANALISES[idx % len(PALETA_CATEGORIAS_ANALISES)])
            delta_it = (
                item.get("delta") if item.get("delta") is not None else item.get("delta_pct")
            ) if tem_comp else None
            qtd_it = int(_num(item.get("qtd_lancamentos", item.get("qtd", 0))))
            media_it = _num(item.get("media"), (val_it / qtd_it) if qtd_it > 0 else val_it)
            subs_it = item.get("subcategorias") or []

            eh_exp = (not eh_sub_mode) and (categoria_expandida_id is not None) and (str(categoria_expandida_id) == cat_id)

            badge_d = construir_badge_delta(
                delta_it,
                rotulo_comp=rotulo_comp_curto,
                inverso=eh_desp,
                pal=pal,
                compacto=True,
            )

            sub_pai = str(item.get("categoria_pai") or "")
            nome_exib = f"{nome_it} · {sub_pai}" if (eh_sub_mode and sub_pai) else nome_it

            linha_topo = ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=6,
                controls=[
                    ft.Row(
                        spacing=7,
                        expand=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(width=9, height=9, border_radius=999, bgcolor=cor_it),
                            ft.Text(
                                nome_exib,
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=pal["text_primary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=4,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                _fmt_moeda(val_it, privacy_hidden),
                                size=12,
                                weight=ft.FontWeight.W_700,
                                color=pal["text_primary"],
                            ),
                            ft.Text(
                                f"· {pct_it:.0f}%",
                                size=11,
                                color=pal["text_muted"],
                            ),
                            *(
                                [
                                    ft.Icon(
                                        ft.Icons.EXPAND_LESS_ROUNDED if eh_exp else ft.Icons.EXPAND_MORE_ROUNDED,
                                        size=15,
                                        color=pal["text_muted"],
                                    )
                                ]
                                if not eh_sub_mode
                                else []
                            ),
                        ],
                    ),
                ],
            )

            linha_barra = ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        expand=True,
                        content=ft.ProgressBar(
                            value=_clamp01(pct_it / 100.0),
                            color=cor_it,
                            bgcolor=pal["surface_alt"],
                            height=6,
                            border_radius=999,
                        ),
                    ),
                    *([badge_d] if badge_d is not None else []),
                ],
            )

            col_item_controls: list[ft.Control] = [linha_topo, linha_barra]

            if eh_exp:
                sub_rows: list[ft.Control] = []
                if subs_it:
                    for sub in subs_it:
                        if not isinstance(sub, dict):
                            continue
                        s_nome = str(sub.get("nome") or sub.get("subcategoria") or "Geral")
                        s_val = _num(sub.get("total", sub.get("valor", 0.0)))
                        s_pct = _num(
                            sub.get("percentual") if sub.get("percentual") is not None else sub.get("pct"),
                            (s_val / val_it * 100.0) if val_it > 0.005 else 0.0,
                        )
                        sub_rows.append(
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(
                                        s_nome,
                                        size=11.5,
                                        color=pal["text_primary"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                        expand=True,
                                    ),
                                    ft.Text(
                                        f"{_fmt_moeda(s_val, privacy_hidden)} ({s_pct:.0f}%)",
                                        size=11,
                                        weight=ft.FontWeight.W_600,
                                        color=pal["text_muted"],
                                    ),
                                ],
                            )
                        )
                else:
                    sub_rows.append(
                        ft.Text(
                            "Sem subcategorias detalhadas neste período.",
                            size=11,
                            color=pal["text_muted"],
                        )
                    )

                tipo_drill = "Despesa" if eh_desp else "Receita"
                micro_footer = ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            f"{qtd_it} lançamento(s) · média {_fmt_moeda(media_it, privacy_hidden)}",
                            size=10.5,
                            color=pal["text_muted"],
                        ),
                        ft.Container(
                            data=f"analises_cat_ver_tudo_{cat_id}",
                            padding=pad(h=6, v=2),
                            border_radius=6,
                            ink=True,
                            on_click=(
                                (lambda _, _cid=cat_id, _tp=tipo_drill: on_ver_tudo_categoria(_cid, _tp))
                                if callable(on_ver_tudo_categoria)
                                else None
                            ),
                            content=ft.Text(
                                "Ver tudo ›",
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=pal["primary"],
                            ),
                        ),
                    ],
                )

                col_item_controls.append(
                    ft.Container(
                        data=f"analises_cat_accordion_{cat_id}",
                        margin=ft.Margin(top=6, left=0, right=0, bottom=0),
                        padding=pad(left=12, top=4, bottom=2),
                        border=ft.Border(left=ft.BorderSide(2, T.cor_com_opacidade(cor_it, 0.40))),
                        content=ft.Column(
                            spacing=6,
                            tight=True,
                            controls=[
                                *sub_rows,
                                ft.Divider(height=1, thickness=1, color=pal["outline"]),
                                micro_footer,
                            ],
                        ),
                    )
                )

            bg_card_it = (
                (
                    T.cor_com_opacidade("#0B0F17", 0.90)
                    if is_dark
                    else T.blend_hex("#FFFFFF", cor_it, 0.06)
                )
                if eh_exp
                else ft.Colors.TRANSPARENT
            )
            bd_card_it = (
                borda(1, T.cor_com_opacidade(cor_it, 0.40))
                if eh_exp
                else None
            )

            def _click_it(_, _cid=cat_id):
                if eh_sub_mode:
                    if callable(on_ver_tudo_categoria):
                        on_ver_tudo_categoria(_cid, "Despesa" if eh_desp else "Receita")
                elif callable(on_toggle_categoria):
                    on_toggle_categoria(_cid)

            linhas_cat.append(
                ft.Container(
                    data=f"analises_cat_item_{cat_id}",
                    padding=pad(h=10 if eh_exp else 4, v=9 if eh_exp else 5),
                    border_radius=12,
                    bgcolor=bg_card_it,
                    border=bd_card_it,
                    ink=True,
                    on_click=_click_it,
                    content=ft.Column(spacing=5, tight=True, controls=col_item_controls),
                )
            )

        if len(itens_exibir) > 5:
            linhas_cat.append(
                ft.Container(
                    data="analises_cat_ver_todas",
                    alignment=ft.Alignment(0, 0),
                    padding=pad(top=4),
                    ink=True,
                    on_click=(lambda _: on_toggle_mostrar_todas()) if callable(on_toggle_mostrar_todas) else None,
                    content=ft.Text(
                        "Recolher lista" if mostrar_todas else f"Ver todas ({len(itens_exibir)}) ›",
                        size=11.5,
                        weight=ft.FontWeight.W_600,
                        color=pal["primary"],
                    ),
                )
            )

    return ft.Container(
        data="analises_card_raio_x_categorias",
        padding=pad(all_=16),
        bgcolor=pal["surface"],
        border_radius=16,
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        content=ft.Column(
            spacing=12,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=8,
                    run_spacing=6,
                    controls=[
                        ft.Text(
                            "Raio-X de Categorias",
                            size=15,
                            weight=ft.FontWeight.W_700,
                            color=pal["text_primary"],
                        ),
                        toggle_tipo,
                    ],
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=8,
                    controls=linha_hdr_2_controls,
                ),
                ft.Container(alignment=ft.Alignment(0, 0), content=donut_ctrl),
                ft.Column(spacing=4, tight=True, controls=linhas_cat),
            ],
        ),
    )


# =============================================================================
# F. RAIO-X DO CRÉDITO (DIREITA BASE / ABA 1 MOBILE)
# =============================================================================

def construir_card_raio_x_credito(
    *,
    total_a_vista: float,
    total_parcelado: float,
    pct_a_vista: float | None = None,
    pct_parcelado: float | None = None,
    cartoes_faturas: list[dict[str, Any]],
    on_ver_todos: Callable[[], None] | None = None,
    on_click_cartao: Callable[[str], None] | None = None,
    page_ou_dark: ft.Page | bool | str | None = None,
    privacy_hidden: bool = False,
    max_cartoes: int = 4,
) -> ft.Container:
    """
    Card `Raio-X do Crédito`:
    - Header + `Ver todos ›` -> Relatórios `Cartões & Parcelas`.
    - Barra segmentada À vista (cyan) vs Parcelado (amber).
    - Lista enxuta SOMENTE com cartões de fatura `> R$ 0` (Top 3–4), clicáveis.
    """
    pal = obter_paleta_analises(page_ou_dark)
    is_dark = pal["is_dark"]

    barra_mix = construir_barra_avista_parcelado(
        total_a_vista,
        total_parcelado,
        pct_a_vista=pct_a_vista,
        pct_parcelado=pct_parcelado,
        page_ou_dark=page_ou_dark,
        privacy_hidden=privacy_hidden,
    )

    ativos: list[dict[str, Any]] = [
        c
        for c in (cartoes_faturas or [])
        if isinstance(c, dict) and _num(c.get("valor_total", c.get("valor_fatura", c.get("total", 0.0)))) > 0.005
    ]
    ativos.sort(
        key=lambda c: _num(c.get("valor_total", c.get("valor_fatura", c.get("total", 0.0)))),
        reverse=True,
    )

    lista_cartoes: list[ft.Control] = []
    if not ativos:
        lista_cartoes.append(
            ft.Container(
                padding=pad(v=12),
                alignment=ft.Alignment(0, 0),
                content=ft.Text(
                    "Nenhuma fatura ativa neste período.",
                    size=12,
                    color=pal["text_muted"],
                ),
            )
        )
    else:
        for cf in ativos[:max(1, int(max_cartoes))]:
            cid = str(cf.get("cartao_id") or cf.get("id") or "")
            nome_c = str(cf.get("cartao_nome") or cf.get("nome") or "Cartão")
            val_f = _num(cf.get("valor_total", cf.get("valor_fatura", cf.get("total", 0.0))))
            dia_v = int(_num(cf.get("dia_vencimento_efetivo", cf.get("dia_vencimento", 10)), 10))
            lim_tot = _num(cf.get("limite_total", cf.get("limite", 0.0)))
            lim_disp = cf.get("limite_disponivel")
            if lim_tot > 0.005:
                if lim_disp is not None:
                    pct_lim = max(0.0, min(100.0, (lim_tot - _num(lim_disp)) / lim_tot * 100.0))
                else:
                    pct_lim = max(0.0, min(100.0, val_f / lim_tot * 100.0))
            else:
                pct_lim = 0.0

            lista_cartoes.append(
                ft.Container(
                    data=f"analises_credito_card_{cid or nome_c.lower()}",
                    padding=pad(h=12, v=10),
                    bgcolor=pal["surface_subtle"],
                    border_radius=12,
                    border=borda(1, pal["outline"]),
                    ink=callable(on_click_cartao) and bool(cid),
                    on_click=(
                        (lambda _, _cid=cid: on_click_cartao(_cid))
                        if (callable(on_click_cartao) and cid)
                        else None
                    ),
                    content=ft.Column(
                        spacing=6,
                        tight=True,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Column(
                                        spacing=1,
                                        tight=True,
                                        controls=[
                                            ft.Text(
                                                nome_c,
                                                size=12.5,
                                                weight=ft.FontWeight.W_600,
                                                color=pal["text_primary"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            ft.Text(
                                                f"Vence dia {dia_v:02d}",
                                                size=10.5,
                                                color=pal["text_muted"],
                                            ),
                                        ],
                                    ),
                                    ft.Text(
                                        _fmt_moeda(val_f, privacy_hidden),
                                        size=13.5,
                                        weight=ft.FontWeight.W_700,
                                        color="#FBBF24" if is_dark else "#B45309",
                                    ),
                                ],
                            ),
                            ft.ProgressBar(
                                value=_clamp01(pct_lim / 100.0),
                                color="#F59E0B",
                                bgcolor=pal["surface_alt"],
                                height=4,
                                border_radius=999,
                            ),
                        ],
                    ),
                )
            )

    return ft.Container(
        data="analises_card_raio_x_credito",
        padding=pad(all_=16),
        bgcolor=pal["surface"],
        border_radius=16,
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        content=ft.Column(
            spacing=12,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Row(
                            spacing=7,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(
                                    ft.Icons.CREDIT_CARD_ROUNDED,
                                    size=17,
                                    color="#F59E0B" if is_dark else "#B45309",
                                ),
                                ft.Text(
                                    "Raio-X do Crédito",
                                    size=15,
                                    weight=ft.FontWeight.W_700,
                                    color=pal["text_primary"],
                                ),
                            ],
                        ),
                        ft.Container(
                            data="analises_credito_ver_todos",
                            padding=pad(h=6, v=2),
                            border_radius=6,
                            ink=True,
                            on_click=(lambda _: on_ver_todos()) if callable(on_ver_todos) else None,
                            content=ft.Text(
                                "Ver todos ›",
                                size=11.5,
                                weight=ft.FontWeight.W_600,
                                color=pal["primary"],
                            ),
                        ),
                    ],
                ),
                barra_mix,
                ft.Column(spacing=8, tight=True, controls=lista_cartoes),
            ],
        ),
    )


# =============================================================================
# G. RITMO & SAÚDE DOS 6 POTES (RODAPÉ FULL-WIDTH 3×2 + MARCADOR "HOJE")
# =============================================================================

def _barra_pote_com_marcador_hoje(
    pct_usado: float,
    cor_pote: str,
    *,
    pct_mes_decorrido: float | None,
    mostrar_marcador_hoje: bool,
    pal: dict[str, Any],
) -> ft.Stack:
    """
    Barra de progresso 100% responsiva com marcador vertical 'Hoje'
    (`#FFFFFF` Dark / `#0F172A` Light; oculto em meses passados/futuros).
    ZERO `expand=0` em qualquer cenário!
    """
    p_usado = int(round(max(0.0, min(100.0, _num(pct_usado)))))
    fill_row_controls: list[ft.Control] = []
    if p_usado > 0:
        fill_row_controls.append(
            ft.Container(
                expand=max(1, p_usado),
                height=8,
                border_radius=999,
                bgcolor=cor_pote,
            )
        )
    if p_usado < 100:
        fill_row_controls.append(
            ft.Container(
                expand=max(1, 100 - p_usado),
                height=8,
                bgcolor=ft.Colors.TRANSPARENT,
            )
        )

    track = ft.Container(
        height=8,
        margin=ft.Margin(top=2, bottom=2, left=0, right=0),
        border_radius=999,
        bgcolor=pal["surface_alt"],
        clip_behavior=ft.ClipBehavior.HARD_EDGE,
        content=ft.Row(spacing=0, controls=fill_row_controls),
    )

    camadas: list[ft.Control] = [track]
    if mostrar_marcador_hoje and pct_mes_decorrido is not None:
        raw_pm = _num(pct_mes_decorrido)
        frac_pm = (raw_pm / 100.0) if raw_pm > 1.005 else raw_pm
        p_hoje = max(0, min(100, int(round(frac_pm * 100.0))))
        marker = ft.Container(
            data="analises_pote_hoje_marker",
            width=2,
            height=12,
            border_radius=2,
            bgcolor=pal["hoje_marker"],
        )
        row_m_controls: list[ft.Control] = []
        if p_hoje > 0:
            row_m_controls.append(ft.Container(expand=max(1, p_hoje), height=12))
        row_m_controls.append(marker)
        if p_hoje < 100:
            row_m_controls.append(ft.Container(expand=max(1, 100 - p_hoje), height=12))
        camadas.append(ft.Row(spacing=0, controls=row_m_controls))

    return ft.Stack(height=12, controls=camadas)


def _estilo_badge_pote(status_lbl: str, pal: dict[str, Any]) -> tuple[str, str]:
    s = str(status_lbl or "").strip().lower()
    is_dark = pal["is_dark"]
    if "estour" in s or "crític" in s or "critic" in s:
        return pal["error_container"], pal["on_error_container"]
    if "alto" in s or "aten" in s or "alerta" in s:
        return pal["secondary_container"], pal["on_secondary_container"]
    if "100%" in s:
        if is_dark:
            return T.cor_com_opacidade("#A855F7", 0.18), "#C084FC"
        return "#F3E8FF", "#7E22CE"
    if "pend" in s:
        return pal["surface_alt"], pal["text_muted"]
    return pal["primary_container"], pal["on_primary_container"]


def construir_card_seis_potes_analises(
    *,
    potes: list[dict[str, Any]],
    subtitulo_ritmo: str,
    pct_mes_decorrido: float | None = None,
    mostrar_marcador_hoje: bool = True,
    dia_hoje_label: int | None = None,
    rotulo_comp_curto: str | None = None,
    on_ajustar_metas: Callable[[], None] | None = None,
    on_click_pote: Callable[[str], None] | None = None,
    page_ou_dark: ft.Page | bool | str | None = None,
    privacy_hidden: bool = False,
    mobile: bool = False,
) -> ft.Container:
    """
    Seção full-width `Ritmo & Saúde dos 6 Potes`:
    - Desktop: grid 3×2 (`col={"xs": 12, "sm": 6, "lg": 4}`).
    - Mobile: cards empilhados 1 coluna (`col={"xs": 12}`).
    - Marcador vertical "Hoje" (`#FFFFFF` Dark / `#0F172A` Light), oculto em
      meses passados ou futuros (`mostrar_marcador_hoje=False`).
    """
    pal = obter_paleta_analises(page_ou_dark)
    is_dark = pal["is_dark"]
    tem_comp = bool(rotulo_comp_curto)

    hdr_dir_controls: list[ft.Control] = []
    if mostrar_marcador_hoje and dia_hoje_label is not None:
        hdr_dir_controls.append(
            ft.Row(
                data="analises_potes_legenda_hoje",
                spacing=5,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        width=2,
                        height=12,
                        border_radius=2,
                        bgcolor=pal["hoje_marker"],
                    ),
                    ft.Text(
                        f"Hoje (dia {int(dia_hoje_label)})",
                        size=11,
                        weight=ft.FontWeight.W_500,
                        color=pal["text_muted"],
                    ),
                ],
            )
        )
    hdr_dir_controls.append(
        ft.Container(
            data="analises_potes_ajustar_metas",
            padding=pad(h=8, v=4),
            border_radius=8,
            ink=True,
            on_click=(lambda _: on_ajustar_metas()) if callable(on_ajustar_metas) else None,
            content=ft.Text(
                "Ajustar metas ›",
                size=11.5,
                weight=ft.FontWeight.W_600,
                color=pal["primary"],
            ),
        )
    )

    cards_potes: list[ft.Control] = []
    for idx, p in enumerate(potes or []):
        if not isinstance(p, dict):
            continue
        pid = str(p.get("pote_id") or p.get("id") or f"pote-{idx}")
        nome_p = str(p.get("nome") or f"Pote {idx + 1}")
        cor_p = str(p.get("cor") or PALETA_CATEGORIAS_ANALISES[idx % len(PALETA_CATEGORIAS_ANALISES)])
        pct_meta = _num(p.get("percentual_meta", p.get("meta_pct", 0.0)))
        gasto_p = _num(p.get("gasto", p.get("gasto_atual", 0.0)))
        prev_p = _num(p.get("previsto", p.get("meta_mensal", 0.0)))
        pct_usado = _num(p.get("pct_usado", p.get("percentual", (gasto_p / prev_p * 100.0) if prev_p > 0.005 else 0.0)))
        status_lbl = str(p.get("status_badge") or p.get("status_label") or p.get("status_ritmo") or "Folgado")
        cota_txt = str(p.get("metrica_direita") or p.get("cota_texto") or "")
        if privacy_hidden and "R$" in cota_txt:
            cota_txt = "R$ ••••/dia"
        maior_cat = str(p.get("maior_categoria") or "—")
        delta_p = (
            p.get("delta_comp") if p.get("delta_comp") is not None else p.get("delta_pct")
        ) if tem_comp else None

        st_bg, st_fg = _estilo_badge_pote(status_lbl, pal)
        cor_cota = (
            pal["on_secondary_container"]
            if ("alto" in status_lbl.lower() or "estour" in status_lbl.lower())
            else pal["on_primary_container"]
        )

        rodape_pote_items: list[ft.Control] = [
            ft.Text(
                f"Maior peso: {maior_cat}",
                size=10.5,
                color=pal["text_muted"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
                expand=True,
            ),
        ]
        badge_dp = construir_badge_delta(
            delta_p,
            rotulo_comp=rotulo_comp_curto,
            inverso=True,
            pal=pal,
            compacto=True,
        )
        if badge_dp is not None:
            rodape_pote_items.append(badge_dp)

        cards_potes.append(
            ft.Container(
                data=f"analises_pote_card_{pid}",
                col={"xs": 12} if mobile else {"xs": 12, "sm": 6, "lg": 4},
                padding=pad(all_=12),
                bgcolor=pal["surface_subtle"],
                border_radius=12,
                border=borda(1, pal["outline"]),
                ink=callable(on_click_pote),
                on_click=(lambda _, _pid=pid: on_click_pote(_pid)) if callable(on_click_pote) else None,
                content=ft.Column(
                    spacing=8,
                    tight=True,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Row(
                                    spacing=6,
                                    expand=True,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.Container(width=9, height=9, border_radius=999, bgcolor=cor_p),
                                        ft.Text(
                                            nome_p,
                                            size=12.5,
                                            weight=ft.FontWeight.W_700,
                                            color=pal["text_primary"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                        ft.Text(
                                            f"{pct_meta:.0f}%",
                                            size=11,
                                            color=pal["text_muted"],
                                        ),
                                    ],
                                ),
                                ft.Container(
                                    padding=pad(h=7, v=2),
                                    border_radius=999,
                                    bgcolor=st_bg,
                                    content=ft.Text(
                                        status_lbl,
                                        size=10,
                                        weight=ft.FontWeight.W_600,
                                        color=st_fg,
                                    ),
                                ),
                            ],
                        ),
                        _barra_pote_com_marcador_hoje(
                            pct_usado,
                            cor_p,
                            pct_mes_decorrido=pct_mes_decorrido,
                            mostrar_marcador_hoje=mostrar_marcador_hoje,
                            pal=pal,
                        ),
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            wrap=True,
                            spacing=6,
                            controls=[
                                ft.Text(
                                    f"{_fmt_moeda(gasto_p, privacy_hidden)} / {_fmt_moeda(prev_p, privacy_hidden)}",
                                    size=11.5,
                                    weight=ft.FontWeight.W_600,
                                    color=pal["text_primary"],
                                ),
                                *(
                                    [
                                        ft.Text(
                                            cota_txt,
                                            size=10.5,
                                            weight=ft.FontWeight.W_600,
                                            color=cor_cota,
                                            max_lines=1,
                                        )
                                    ]
                                    if cota_txt
                                    else []
                                ),
                            ],
                        ),
                        ft.Divider(height=1, thickness=1, color=pal["outline"]),
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=6,
                            controls=rodape_pote_items,
                        ),
                    ],
                ),
            )
        )

    corpo_potes: ft.Control = (
        ft.ResponsiveRow(
            data="analises_potes_grid",
            columns=12,
            spacing=12,
            run_spacing=12,
            controls=cards_potes,
        )
        if cards_potes
        else ft.Container(
            padding=pad(v=16),
            alignment=ft.Alignment(0, 0),
            content=ft.Text(
                "Configure os 6 Potes para acompanhar seu ritmo mensal.",
                size=12.5,
                color=pal["text_muted"],
            ),
        )
    )

    return ft.Container(
        data="analises_card_seis_potes",
        padding=pad(all_=16 if mobile else 18),
        bgcolor=pal["surface"],
        border_radius=16,
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        content=ft.Column(
            spacing=14,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=10,
                    run_spacing=6,
                    controls=[
                        ft.Row(
                            spacing=8,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(
                                    ft.Icons.WORKSPACES_ROUNDED,
                                    size=18,
                                    color="#818CF8" if is_dark else "#4F46E5",
                                ),
                                ft.Column(
                                    spacing=1,
                                    tight=True,
                                    controls=[
                                        ft.Text(
                                            "Ritmo & Saúde dos 6 Potes",
                                            size=15,
                                            weight=ft.FontWeight.W_700,
                                            color=pal["text_primary"],
                                        ),
                                        ft.Text(
                                            subtitulo_ritmo,
                                            size=11.5,
                                            color=pal["text_muted"],
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        ft.Row(
                            spacing=10,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=hdr_dir_controls,
                        ),
                    ],
                ),
                corpo_potes,
            ],
        ),
    )


# =============================================================================
# H. DAY DETAILS MODAL (DESKTOP) / BOTTOMSHEET (MOBILE)
# =============================================================================

def construir_conteudo_detalhes_dia(
    *,
    dia_iso: str,
    dia_info: dict[str, Any],
    vencimentos_dia: list[dict[str, Any]],
    checkpoint_info: dict[str, Any] | None = None,
    rotulo_comp_curto: str | None = None,
    on_close: Callable[[], None] | None = None,
    on_toggle_pago: Callable[[dict[str, Any]], None] | None = None,
    on_edit_item: Callable[[dict[str, Any]], None] | None = None,
    on_delete_item: Callable[[dict[str, Any]], None] | None = None,
    on_ver_extrato: Callable[[str], None] | None = None,
    on_novo_lancamento: Callable[[str], None] | None = None,
    page_ou_dark: ft.Page | bool | str | None = None,
    privacy_hidden: bool = False,
    mobile: bool = False,
) -> ft.Container:
    """
    Constrói o conteúdo completo do Modal/BottomSheet de Detalhes do Dia:
    Header (`DD de Mês, AAAA` + dia da semana + `×`), Checkpoint Strip
    comparativo, mini-resumo 3 pílulas, lista rolável de lançamentos com
    ações rápidas (Pago/Editar/Excluir) e rodapé (`Ver no Extrato` + `+ Lançar`).
    """
    pal = obter_paleta_analises(page_ou_dark)
    dt_extenso, dia_sem = _formatar_data_extenso_pt(dia_iso)
    rec_d = _num(dia_info.get("total_receitas"))
    desp_d = _num(dia_info.get("total_despesas"))
    fat_d = sum(_num(f.get("valor_total")) for f in (vencimentos_dia or []))
    lancs = [l for l in (dia_info.get("lancamentos") or []) if isinstance(l, dict)]

    # 1. Header
    header = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Column(
                spacing=1,
                tight=True,
                controls=[
                    ft.Text(
                        dt_extenso,
                        size=16,
                        weight=ft.FontWeight.W_700,
                        color=pal["text_primary"],
                    ),
                    ft.Text(dia_sem, size=12, color=pal["text_muted"]),
                ],
            ),
            ft.IconButton(
                data="analises_day_modal_close",
                icon=ft.Icons.CLOSE_ROUNDED,
                icon_color=pal["text_muted"],
                icon_size=20,
                tooltip="Fechar",
                on_click=(lambda _: on_close()) if callable(on_close) else None,
            ),
        ],
    )

    # 2. Checkpoint comparativo
    cp = checkpoint_info if isinstance(checkpoint_info, dict) else {}
    val_cp_m = cp.get("saldo_acum_atual") if cp.get("saldo_acum_atual") is not None else cp.get("valor_atual", rec_d - desp_d)
    val_cp_c = cp.get("saldo_acum_comp") if cp.get("saldo_acum_comp") is not None else cp.get("valor_comp")
    delta_cp_m = cp.get("delta_valor", cp.get("diferenca"))
    cp_controls: list[ft.Control] = [
        ft.Text(
            f"Até dia {_formatar_dd_mm(dia_iso)}: {_fmt_moeda(val_cp_m, privacy_hidden)}",
            size=12,
            weight=ft.FontWeight.W_600,
            color=pal["text_primary"],
        ),
    ]
    if rotulo_comp_curto and cp.get("data_comp") and val_cp_c is not None:
        cp_controls.append(ft.Text("|", size=12, color=pal["outline_variant"]))
        cp_controls.append(
            ft.Text(
                f"Em {_formatar_dd_mm(cp.get('data_comp'))}: {_fmt_moeda(val_cp_c, privacy_hidden)}",
                size=12,
                color=pal["text_muted"],
            )
        )
        if delta_cp_m is not None and not privacy_hidden:
            dv = _num(delta_cp_m)
            eh_pos_d = dv >= -0.005
            sinal_d = "▲ +" if dv > 0.005 else ("▼ -" if dv < -0.005 else "= ")
            cp_controls.append(
                ft.Container(
                    data="analises_day_modal_delta_badge",
                    padding=pad(h=7, v=2),
                    border_radius=999,
                    bgcolor=pal["primary_container"] if eh_pos_d else pal["error_container"],
                    content=ft.Text(
                        f"{sinal_d}{formatar_moeda(abs(dv))}",
                        size=10.5,
                        weight=ft.FontWeight.W_600,
                        color=pal["on_primary_container"] if eh_pos_d else pal["on_error_container"],
                    ),
                )
            )

    strip_cp = ft.Container(
        padding=pad(h=12, v=8),
        bgcolor=pal["surface_subtle"],
        border_radius=10,
        border=borda(1, pal["outline"]),
        content=ft.Row(spacing=6, wrap=True, controls=cp_controls),
    )

    # 3. Mini-resumo 3 pílulas
    def _mini_pill(rot: str, val: float, bg: str, fg: str) -> ft.Container:
        return ft.Container(
            expand=1,
            padding=pad(h=8, v=6),
            border_radius=10,
            bgcolor=bg,
            content=ft.Column(
                spacing=1,
                tight=True,
                controls=[
                    ft.Text(rot, size=10, weight=ft.FontWeight.W_600, color=fg),
                    ft.Text(
                        _fmt_moeda(val, privacy_hidden),
                        size=12,
                        weight=ft.FontWeight.W_700,
                        color=fg,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

    resumo_pills = ft.Row(
        spacing=8,
        controls=[
            _mini_pill("↑ Entradas", rec_d, pal["primary_container"], pal["on_primary_container"]),
            _mini_pill("↓ Saídas", desp_d, pal["error_container"], pal["on_error_container"]),
            _mini_pill("Faturas", fat_d, pal["secondary_container"], pal["on_secondary_container"]),
        ],
    )

    # 4. Lista de lançamentos com altura finita (anti-Gray-Box!)
    linhas_lancs: list[ft.Control] = []
    if not lancs:
        linhas_lancs.append(
            ft.Container(
                padding=pad(v=20),
                alignment=ft.Alignment(0, 0),
                content=ft.Text(
                    "Nenhum lançamento registrado nesta data.",
                    size=12.5,
                    color=pal["text_muted"],
                ),
            )
        )
    else:
        for it in lancs:
            it_id = str(it.get("id") or "")
            eh_rec = str(it.get("tipo") or "").lower() == "receita"
            val_it = _num(it.get("valor"))
            desc_it = str(it.get("descricao") or it.get("categoria_nome") or (it.get("categorias") or {}).get("nome") or "Lançamento")
            cat_it = str(it.get("categoria_nome") or (it.get("categorias") or {}).get("nome") or "Sem categoria")
            st_it = str(it.get("status") or "Pago")
            eh_pago = st_it.lower() == "pago"
            cor_val = pal["primary"] if eh_rec else pal["error"]
            bg_ic = pal["primary_container"] if eh_rec else pal["error_container"]

            acoes_it: list[ft.Control] = []
            if callable(on_toggle_pago) and it_id:
                acoes_it.append(
                    ft.IconButton(
                        data=f"analises_day_toggle_pago_{it_id}",
                        icon=ft.Icons.CHECK_CIRCLE_ROUNDED if eh_pago else ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED,
                        icon_color=pal["primary"] if eh_pago else pal["text_muted"],
                        icon_size=18,
                        tooltip="Marcar como Pendente" if eh_pago else "Marcar como Pago",
                        on_click=lambda _, _it=it: on_toggle_pago(_it),
                    )
                )
            if callable(on_edit_item) and it_id:
                acoes_it.append(
                    ft.IconButton(
                        data=f"analises_day_edit_{it_id}",
                        icon=ft.Icons.EDIT_OUTLINED,
                        icon_color=pal["text_muted"],
                        icon_size=18,
                        tooltip="Editar lançamento",
                        on_click=lambda _, _it=it: on_edit_item(_it),
                    )
                )
            if callable(on_delete_item) and it_id:
                acoes_it.append(
                    ft.IconButton(
                        data=f"analises_day_delete_{it_id}",
                        icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                        icon_color=pal["error_soft"],
                        icon_size=18,
                        tooltip="Excluir lançamento",
                        on_click=lambda _, _it=it: on_delete_item(_it),
                    )
                )

            linhas_lancs.append(
                ft.Container(
                    padding=pad(h=10, v=8),
                    bgcolor=pal["surface_subtle"],
                    border_radius=10,
                    border=borda(1, pal["outline"]),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Row(
                                spacing=8,
                                expand=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(
                                        width=30,
                                        height=30,
                                        border_radius=8,
                                        bgcolor=bg_ic,
                                        alignment=ft.Alignment(0, 0),
                                        content=ft.Icon(
                                            ft.Icons.ARROW_UPWARD_ROUNDED if eh_rec else ft.Icons.ARROW_DOWNWARD_ROUNDED,
                                            size=15,
                                            color=cor_val,
                                        ),
                                    ),
                                    ft.Column(
                                        spacing=1,
                                        expand=True,
                                        tight=True,
                                        controls=[
                                            ft.Text(
                                                desc_it,
                                                size=12.5,
                                                weight=ft.FontWeight.W_600,
                                                color=pal["text_primary"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            ft.Text(
                                                f"{cat_it} · {st_it}",
                                                size=10.5,
                                                color=pal["text_muted"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Row(
                                spacing=2,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(
                                        f"{'+' if eh_rec else '-'} {_fmt_moeda(val_it, privacy_hidden)}",
                                        size=12.5,
                                        weight=ft.FontWeight.W_700,
                                        color=cor_val,
                                    ),
                                    *acoes_it,
                                ],
                            ),
                        ],
                    ),
                )
            )

    lista_scroll = ft.Container(
        height=260 if mobile else 300,
        content=ft.Column(
            spacing=8,
            scroll=ft.ScrollMode.AUTO,
            controls=linhas_lancs,
        ),
    )

    # 5. Rodapé de ações
    rodape = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=10,
        controls=[
            ft.Container(
                data="analises_day_modal_ver_extrato",
                padding=pad(h=12, v=9),
                border_radius=10,
                bgcolor=pal["surface_subtle"],
                border=borda(1, pal["outline"]),
                ink=True,
                on_click=(lambda _: on_ver_extrato(dia_iso)) if callable(on_ver_extrato) else None,
                content=ft.Text(
                    "Ver no Extrato",
                    size=12,
                    weight=ft.FontWeight.W_600,
                    color=pal["text_primary"],
                ),
            ),
            ft.Container(
                data="analises_day_modal_lancar",
                padding=pad(h=14, v=9),
                border_radius=10,
                bgcolor=pal["primary"],
                ink=True,
                on_click=(lambda _: on_novo_lancamento(dia_iso)) if callable(on_novo_lancamento) else None,
                content=ft.Text(
                    "+ Lançar",
                    size=12,
                    weight=ft.FontWeight.W_700,
                    color=pal["on_primary"],
                ),
            ),
        ],
    )

    return ft.Container(
        data="analises_day_details_content",
        width=None if mobile else 540,
        padding=pad(all_=16 if mobile else 4),
        content=ft.Column(
            spacing=12,
            tight=True,
            controls=[
                header,
                strip_cp,
                resumo_pills,
                lista_scroll,
                rodape,
            ],
        ),
    )


def abrir_modal_detalhes_dia_analises(
    page: ft.Page,
    *,
    dia_iso: str,
    dia_info: dict[str, Any],
    vencimentos_dia: list[dict[str, Any]],
    checkpoint_info: dict[str, Any] | None = None,
    rotulo_comp_curto: str | None = None,
    on_toggle_pago: Callable[[dict[str, Any]], None] | None = None,
    on_edit_item: Callable[[dict[str, Any]], None] | None = None,
    on_delete_item: Callable[[dict[str, Any]], None] | None = None,
    on_ver_extrato: Callable[[str], None] | None = None,
    on_novo_lancamento: Callable[[str], None] | None = None,
    privacy_hidden: bool = False,
    mobile: bool = False,
) -> ft.Control:
    """Abre AlertDialog (Desktop) ou BottomSheet (Mobile) com detalhes do dia."""
    pal = obter_paleta_analises(page)
    ref_modal: list[Any] = [None]

    def _fechar():
        m_ctrl = ref_modal[0]
        if m_ctrl is not None:
            fechar_dialogo(page, m_ctrl)

    def _wrap_close_then(fn):
        if not callable(fn):
            return None
        return lambda *a, **kw: (_fechar(), fn(*a, **kw))

    conteudo = construir_conteudo_detalhes_dia(
        dia_iso=dia_iso,
        dia_info=dia_info,
        vencimentos_dia=vencimentos_dia,
        checkpoint_info=checkpoint_info,
        rotulo_comp_curto=rotulo_comp_curto,
        on_close=_fechar,
        on_toggle_pago=_wrap_close_then(on_toggle_pago),
        on_edit_item=_wrap_close_then(on_edit_item),
        on_delete_item=_wrap_close_then(on_delete_item),
        on_ver_extrato=_wrap_close_then(on_ver_extrato),
        on_novo_lancamento=_wrap_close_then(on_novo_lancamento),
        page_ou_dark=page,
        privacy_hidden=privacy_hidden,
        mobile=mobile,
    )

    if mobile:
        bs = ft.BottomSheet(
            bgcolor=pal["surface"],
            scrollable=True,
            show_drag_handle=True,
            content=conteudo,
        )
        ref_modal[0] = bs
        abrir_dialogo(page, bs)
        return bs

    dlg = ft.AlertDialog(
        modal=False,
        bgcolor=pal["surface"],
        shape=ft.RoundedRectangleBorder(radius=16),
        content=conteudo,
    )
    ref_modal[0] = dlg
    abrir_dialogo(page, dlg)
    return dlg


# =============================================================================
# I. MOBILE HERO CARD & 2-TAB SEGMENTED CONTROL (`Calendário | Gráficos`)
# =============================================================================

def construir_hero_mobile_analises(
    *,
    saldo_mes: float,
    entradas: float,
    saidas: float,
    guardado: float,
    comprometimento_pct: float,
    modo_saldo: str = "isolado",
    rotulo_comp_curto: str | None = None,
    on_modo_saldo_change: Callable[[str], None] | None = None,
    on_abrir_comparacao: Callable[[], None] | None = None,
    page_ou_dark: ft.Page | bool | str | None = None,
    privacy_hidden: bool = False,
) -> ft.Container:
    """
    Hero Card Mobile (`Análises`):
    - `Saldo do Mês`, toggle `[Movimento | Com Saldo]`, valor 30px W_700,
      pílula `% comprometido` + pílula cyan clicável `⇄ vs Nov`, barra 4px,
      rodapé 3 colunas (`↑ Entradas`, `↓ Saídas`, `★ Guardado`).
    """
    pal = obter_paleta_analises(page_ou_dark)
    eh_isolado = str(modo_saldo or "isolado") != "com_saldo"
    pct_c = max(0.0, _num(comprometimento_pct))
    cor_comp = (
        pal["primary"]
        if pct_c <= 70.0
        else (pal["secondary"] if pct_c <= 90.0 else pal["error"])
    )

    def _pill_ms(chave: str, rot: str, ativo: bool) -> ft.Container:
        return ft.Container(
            data=f"analises_mobile_modo_{chave}",
            padding=pad(h=9, v=4),
            border_radius=999,
            bgcolor=pal["primary"] if ativo else ft.Colors.TRANSPARENT,
            ink=True,
            on_click=(lambda _, _m=chave: on_modo_saldo_change(_m)) if callable(on_modo_saldo_change) else None,
            content=ft.Text(
                rot,
                size=10.5,
                weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_500,
                color=pal["on_primary"] if ativo else pal["text_muted"],
            ),
        )

    btn_comp = ft.Container(
        data="analises_mobile_btn_comparar",
        padding=pad(h=9, v=4),
        border_radius=999,
        bgcolor=pal["cyan_pill_bg"],
        border=borda(1, pal["cyan_pill_border"]),
        ink=True,
        on_click=(lambda _: on_abrir_comparacao()) if callable(on_abrir_comparacao) else None,
        content=ft.Text(
            f"⇄ vs {rotulo_comp_curto}" if rotulo_comp_curto else "⇄ Comparar",
            size=10.5,
            weight=ft.FontWeight.W_600,
            color=pal["cyan_pill_fg"],
        ),
    )

    def _col_metrica(rot: str, val: float, cor: str) -> ft.Container:
        return ft.Container(
            expand=1,
            content=ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Text(rot, size=10.5, color=pal["text_muted"]),
                    ft.Text(
                        _fmt_moeda(val, privacy_hidden),
                        size=12.5,
                        weight=ft.FontWeight.W_700,
                        color=cor,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

    return ft.Container(
        data="analises_mobile_hero",
        padding=pad(all_=16),
        bgcolor=pal["surface"],
        border_radius=16,
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            "Saldo do Mês",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=pal["text_muted"],
                        ),
                        ft.Container(
                            padding=pad(all_=2),
                            border_radius=999,
                            bgcolor=pal["surface_subtle"],
                            border=borda(1, pal["outline"]),
                            content=ft.Row(
                                spacing=2,
                                tight=True,
                                controls=[
                                    _pill_ms("isolado", "Movimento", eh_isolado),
                                    _pill_ms("com_saldo", "Com Saldo", not eh_isolado),
                                ],
                            ),
                        ),
                    ],
                ),
                ft.Text(
                    _fmt_moeda(saldo_mes, privacy_hidden, com_sinal=True),
                    data="analises_mobile_hero_valor",
                    size=30,
                    weight=ft.FontWeight.W_700,
                    color=pal["text_primary"] if saldo_mes >= -0.005 else pal["error"],
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=8,
                    controls=[
                        ft.Container(
                            padding=pad(h=8, v=3),
                            border_radius=999,
                            bgcolor=pal["surface_alt"],
                            content=ft.Text(
                                "•••% comprometido" if privacy_hidden else f"{pct_c:.0f}% comprometido",
                                size=10.5,
                                weight=ft.FontWeight.W_600,
                                color=cor_comp,
                            ),
                        ),
                        btn_comp,
                    ],
                ),
                ft.ProgressBar(
                    value=_clamp01(pct_c / 100.0),
                    color=cor_comp,
                    bgcolor=pal["surface_alt"],
                    height=4,
                    border_radius=999,
                ),
                ft.Row(
                    spacing=8,
                    controls=[
                        _col_metrica("↑ Entradas", entradas, pal["primary"]),
                        _col_metrica("↓ Saídas", saidas, pal["error"]),
                        _col_metrica("★ Guardado", guardado, pal["invest_fg"]),
                    ],
                ),
            ],
        ),
    )


def construir_segmented_tabs_mobile_analises(
    aba_ativa: str,
    *,
    on_change: Callable[[str], None] | None = None,
    page_ou_dark: ft.Page | bool | str | None = None,
) -> ft.Container:
    """Segmented Control 2 abas full-width Mobile: `Calendário | Gráficos`."""
    pal = obter_paleta_analises(page_ou_dark)
    eh_cal = str(aba_ativa or "calendario") != "graficos"

    def _tab(tid: str, lbl: str, icone: Any, ativo: bool) -> ft.Container:
        return ft.Container(
            data=f"analises_mobile_tab_{tid}",
            expand=1,
            padding=pad(v=9),
            border_radius=10,
            bgcolor=pal["primary_active_bg"] if ativo else ft.Colors.TRANSPARENT,
            border=borda(1, pal["primary_active_border"]) if ativo else None,
            alignment=ft.Alignment(0, 0),
            ink=True,
            on_click=(lambda _, _t=tid: on_change(_t)) if callable(on_change) else None,
            content=ft.Row(
                spacing=6,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        icone,
                        size=16,
                        color=pal["primary_active_txt"] if ativo else pal["text_muted"],
                    ),
                    ft.Text(
                        lbl,
                        size=12.5,
                        weight=ft.FontWeight.W_700 if ativo else ft.FontWeight.W_500,
                        color=pal["primary_active_txt"] if ativo else pal["text_muted"],
                    ),
                ],
            ),
        )

    return ft.Container(
        data="analises_mobile_tabs",
        padding=pad(all_=3),
        border_radius=12,
        bgcolor=pal["surface_subtle"],
        border=borda(1, pal["outline"]),
        content=ft.Row(
            spacing=4,
            controls=[
                _tab("calendario", "Calendário", ft.Icons.CALENDAR_MONTH_ROUNDED, eh_cal),
                _tab("graficos", "Gráficos", ft.Icons.PIE_CHART_ROUNDED, not eh_cal),
            ],
        ),
    )
