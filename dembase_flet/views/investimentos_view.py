"""
=============================================================================
DemBase v3 — views/investimentos_view.py (Flet 1.0.1)
Módulo de Investimentos & Patrimônio ("Meu Cofre").
Experiência Wealth Management de Altíssimo Nível:
- Header de Impacto: O Efeito Bola de Neve (Patrimônio Total Acumulado).
- Card "Meu Suor vs. Juros": Total Aportado vs Rendimentos Acumulados + % Lucro.
- Card "Máquina de Renda Passiva": Estimativa em R$/mês e R$/dia a 102% do CDI.
- Cards dos Ativos: Porquinho (Reserva de Emergência) + Renda Fixa (102% CDI).
- Experiência Dupla de Rendimento:
    * Opção A: Lançar Rendimento Direto (+ R$ no dia/mês).
    * Opção B: Ajuste por Saldo Atual (Inteligente - calcula diferença automaticamente).
- Gráficos Estimulantes: Evolução Patrimonial (Bola de Neve) e Histórico Mensal.
- Gamificação: Badges de Conquistas e Marcos Patrimoniais (R$ 1k, 5k, 10k, Constância).
- Reatividade Imediata (.update()) em todas as operações sem reload.
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime
import inspect
import math
from typing import Any, Callable
import flet as ft
from core import nav_guard

from core import theme as T
from core.theme import (
    RADIUS_FULL,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    pad,
    borda,
    mostrar_feedback,
    abrir_dialogo,
    fechar_dialogo,
)
from core import security as _sec
from core.constants import (
    formatar_moeda,
    formatar_moeda_input,
    parse_moeda_seguro,
    formatar_data_br,
    MESES_NOMES,
    session_get,
)
from core.responsive import is_mobile
from core.storage import obter_modo_privacidade
from views.shell_view import criar_shell, is_mobile_contas_cartoes
from views.widgets.clickable_card import kpi_clicavel
from views.widgets.custom_date_picker import abrir_seletor_data_modal
from views.widgets.date_picker_field import DatePickerField
from views.widgets.investimentos_charts_desktop import (
    compute_evolucao_chart_geometry,
    compute_historico_mensal_geometry,
    _formatar_valor_barra_compacto,
    _formatar_moeda_tooltip,
)
from views.widgets.investimentos_desktop import (
    PRIVACY_MASK,
    _DEFAULT_BADGES_VAZIO,
    _MAPA_ICONES_BADGE,
    construir_investimentos_desktop,
)
import services.supabase_client as db

ROTA_INVESTIMENTOS = "/investimentos"

MOBILE_CHART_HEIGHT: int = 180
MOBILE_BAR_PLOT_HEIGHT: int = 114
MOBILE_MAX_BAR_HEIGHT: float = 104.0
MOBILE_BADGE_CARD_WIDTH: int = 132
_CENT_MOBILE: float = 0.005

# Paleta de Investimentos e Dopamina Visual (Modais e Retrocompatibilidade)
COR_PORQUINHO = "#10B981"     # Esmeralda Vibrante (Reserva)
COR_CDI       = "#00E676"     # Verde Neon Primário (102% CDI)
COR_SUOR      = "#6366F1"     # Índigo / Roxo Suave (Meu Suor / Aportes)
COR_JUROS     = "#00E676"     # Verde Neon (Juros Compostos)
COR_RESGATE   = "#F59E0B"     # Âmbar (Resgates)
COR_RENDA_PAS = "#06B6D4"     # Ciano Luminoso (Máquina de Renda Passiva)


# =============================================================================
# HELPERS PUROS — INVESTIMENTOS MOBILE (DARK & LIGHT MODE, ANTI-GRAY-BOX)
# =============================================================================
def _fm(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or isinstance(val, bool):
            return default
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _clamp01_mobile(val: Any) -> float:
    return max(0.0, min(1.0, _fm(val, 0.0)))


def _fmt_brl_mobile(val: Any, *, ocultar: bool = False) -> str:
    if ocultar:
        return PRIVACY_MASK
    num = round(_fm(val, 0.0), 2)
    if num < -_CENT_MOBILE:
        return f"-{formatar_moeda(abs(num))}"
    if abs(num) <= _CENT_MOBILE:
        return formatar_moeda(0.0)
    return formatar_moeda(num)


def _fmt_brl_compacto_juros(val: Any, *, ocultar: bool = False) -> str:
    if ocultar:
        return PRIVACY_MASK
    num = round(_fm(val, 0.0), 2)
    if abs(num) <= _CENT_MOBILE:
        return "R$ 0"
    if num < -_CENT_MOBILE:
        return f"-{formatar_moeda(abs(num))}"
    return formatar_moeda(num)


def _fmt_pct_mobile(val: Any, *, casas: int = 2, sinal: bool = True) -> str:
    num = _fm(val, 0.0)
    if abs(num) < 1e-9:
        num = 0.0
    if sinal and num >= 0.0:
        return f"+{num:.{casas}f}%".replace(".", ",")
    return f"{num:.{casas}f}%".replace(".", ",")


def _fmt_taxa_cdi_mobile(taxa: Any) -> str:
    num = _fm(taxa, 10.75)
    return f"{num:.2f}%".replace(".", ",")


def _fmt_data_mobile(raw: Any) -> str:
    if not raw:
        return ""
    try:
        return formatar_data_br(raw)
    except Exception:
        return str(raw).strip()[:10]


def _nome_curto_ativo_mobile(nome: str) -> str:
    limpo = str(nome or "Cofre").strip()
    if "(" in limpo:
        parte = limpo.split("(", 1)[0].strip()
        if parte:
            return parte
    return limpo


def _label_mes_curto_mobile(lbl: str) -> str:
    s = str(lbl or "").strip()
    if "/" in s:
        parte = s.split("/", 1)[0].strip()
        if parte:
            return parte
    return s


def _invocar_cb_evento(cb: Callable | None, e: Any) -> None:
    if not callable(cb):
        return
    try:
        sig = inspect.signature(cb)
        params = [
            p
            for p in sig.parameters.values()
            if p.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
        ]
        tem_varargs = any(
            p.kind == inspect.Parameter.VAR_POSITIONAL
            for p in sig.parameters.values()
        )
        if tem_varargs or len(params) >= 1:
            cb(e)
        else:
            cb()
    except (ValueError, TypeError):
        cb(e)


def _invocar_cb_arg(cb: Callable | None, arg: Any) -> None:
    if callable(cb):
        cb(arg)


def _obter_paleta_inv_mobile(is_dark: bool) -> dict[str, Any]:
    """Paleta exata Stitch Investimentos Mobile (Dark & Light Mode)."""
    if is_dark:
        return {
            "is_dark": True,
            "bg": "#0B0F17",
            "card_bg": "#141B26",
            "card_high": "#1C2534",
            "subcard_bg": "#0B0F17",
            "border": "#222D3D",
            "border_variant": "#2E3B4E",
            "text_primary": "#F3F4F6",
            "text_secondary": "#9CA3AF",
            "text_muted": "#9CA3AF",
            "primary": "#10B981",
            "primary_accent": "#10B981",
            "primary_text": "#10B981",
            "on_primary": "#052E1E",
            "primary_container": "#0E2923",
            "primary_container_border": "#134E3A",
            "on_primary_container": "#34D399",
            "indigo_accent": "#6366F1",
            "indigo_text": "#818CF8",
            "indigo_bar": "#6366F1",
            "indigo_container": T.blend_hex("#141B26", "#6366F1", 0.16),
            "cyan_accent": "#38BDF8",
            "cyan_text": "#38BDF8",
            "cyan_bar": "#06B6D4",
            "cyan_container": T.blend_hex("#141B26", "#38BDF8", 0.15),
            "secondary": "#F59E0B",
            "secondary_text": "#FBBF24",
            "secondary_container": "#2A1F0D",
            "on_secondary_container": "#FBBF24",
            "amber_border": "#78531A",
            "track_bg": "#1C2534",
            "btn_primary_bg": "#10B981",
            "btn_primary_fg": "#052E1E",
            "btn_sec_bg": "#1C2534",
            "btn_sec_border": "#222D3D",
            "btn_sec_fg": "#F3F4F6",
            "btn_util_bg": "#141B26",
            "btn_util_border": "#222D3D",
            "btn_util_fg": "#F3F4F6",
            "btn_util_icon": "#9CA3AF",
            "btn_resg_bg": "#2A1F0D",
            "btn_resg_border": "#78531A",
            "btn_resg_fg": "#FBBF24",
            "seg_track_bg": "#0B0F17",
            "error": "#EF4444",
            "coral": "#F87171",
            "gridline": "#1E293B",
            "axis_line": "#222D3D",
            "stub_bg": "#1C2534",
            "chart_val_pos": "#34D399",
            "chart_val_zero": "#9CA3AF",
        }

    return {
        "is_dark": False,
        "bg": "#F4F6F9",
        "card_bg": "#FFFFFF",
        "card_high": "#F1F5F9",
        "subcard_bg": "#F8FAFC",
        "border": "#E5E7EB",
        "border_variant": "#CBD5E1",
        "text_primary": "#0F172A",
        "text_secondary": "#475569",
        "text_muted": "#475569",
        "primary": "#059669",
        "primary_accent": "#047857",
        "primary_text": "#047857",
        "on_primary": "#FFFFFF",
        "primary_container": "#ECFDF5",
        "primary_container_border": "#A7F3D0",
        "on_primary_container": "#047857",
        "indigo_accent": "#4F46E5",
        "indigo_text": "#4F46E5",
        "indigo_bar": "#4F46E5",
        "indigo_container": "#EEF2FF",
        "cyan_accent": "#0EA5E9",
        "cyan_text": "#0369A1",
        "cyan_bar": "#0369A1",
        "cyan_container": "#E0F2FE",
        "secondary": "#B45309",
        "secondary_text": "#B45309",
        "secondary_container": "#FEF3C7",
        "on_secondary_container": "#B45309",
        "amber_border": "#FCD34D",
        "track_bg": "#E2E8F0",
        "btn_primary_bg": "#047857",
        "btn_primary_fg": "#FFFFFF",
        "btn_sec_bg": "#F8FAFC",
        "btn_sec_border": "#E5E7EB",
        "btn_sec_fg": "#0F172A",
        "btn_util_bg": "#F8FAFC",
        "btn_util_border": "#E5E7EB",
        "btn_util_fg": "#0F172A",
        "btn_util_icon": "#475569",
        "btn_resg_bg": "#FEF3C7",
        "btn_resg_border": "#FCD34D",
        "btn_resg_fg": "#B45309",
        "seg_track_bg": "#F8FAFC",
        "error": "#DC2626",
        "coral": "#DC2626",
        "gridline": "#F1F5F9",
        "axis_line": "#E5E7EB",
        "stub_bg": "#E2E8F0",
        "chart_val_pos": "#4F46E5",
        "chart_val_zero": "#475569",
    }


def _build_opaque_top_gradient_mobile(
    accent_hex: str,
    *,
    is_dark: bool,
    ratio: float = 0.06,
    mid_stop: float = 0.40,
) -> ft.LinearGradient:
    """Gradiente vertical 100% opaco (#RRGGBB) via T.blend_hex (zero with_opacity)."""
    surface = "#141B26" if is_dark else "#FFFFFF"
    r = max(0.0, min(1.0, _fm(ratio, 0.06)))
    stop_m = max(0.05, min(0.95, _fm(mid_stop, 0.40)))
    top_hex = T.blend_hex(surface, accent_hex, r)
    return ft.LinearGradient(
        begin=ft.Alignment.TOP_CENTER,
        end=ft.Alignment.BOTTOM_CENTER,
        colors=[top_hex, surface, surface],
        stops=[0.0, stop_m, 1.0],
    )


def _cor_faixa_cobertura_mobile(meses: float, p: dict[str, Any]) -> str:
    """Retorna cor semântica da faixa de segurança (verde >= 6m, âmbar >= 3m, coral < 3m)."""
    m = _fm(meses, 0.0)
    if m >= 6.0:
        return p["primary_text"]
    if m >= 3.0:
        return p["secondary_text"]
    return p["coral"]


def _extrair_cobertura_mobile(
    saldo: float,
    cobertura: dict[str, Any] | None,
) -> tuple[float, float, float, float]:
    """Calcula e sanitiza (meses_individual, meses_casa, custo_individual, custo_casa) sem ZeroDivisionError."""
    cob = cobertura if isinstance(cobertura, dict) else {}
    custo_ind = max(0.0, _fm(cob.get("custo_individual"), 0.0))
    custo_casa = max(0.0, _fm(cob.get("custo_casa"), 0.0))
    saldo_base = max(0.0, _fm(saldo, 0.0))

    m_ind_raw = cob.get("meses_individual")
    if m_ind_raw is not None:
        m_ind = max(0.0, _fm(m_ind_raw, 0.0))
    elif custo_ind > _CENT_MOBILE:
        m_ind = saldo_base / custo_ind
    else:
        m_ind = 0.0

    m_casa_raw = cob.get("meses_casa")
    if m_casa_raw is not None:
        m_casa = max(0.0, _fm(m_casa_raw, 0.0))
    elif custo_casa > _CENT_MOBILE:
        m_casa = saldo_base / custo_casa
    else:
        m_casa = 0.0

    return m_ind, m_casa, custo_ind, custo_casa


def _mascarar_meta_badge_mobile(badge: dict[str, Any], ocultar_valores: bool) -> str:
    lbl = str(badge.get("meta_label") or "Bloqueado")
    if not ocultar_valores:
        return lbl
    if badge.get("id") == "renda_ativa" or ("/" in lbl and "R$" in lbl):
        partes = lbl.split("/", 1)
        if len(partes) == 2:
            return f"{PRIVACY_MASK} /{partes[1]}"
    return lbl


def _construir_barra_utilitaria_mobile(
    taxa_cdi: float,
    *,
    is_dark: bool,
    carregando: bool,
    on_refresh: Callable | None,
    on_config_cdi: Callable | None,
) -> ft.Container:
    p = _obter_paleta_inv_mobile(is_dark)
    taxa_txt = f"CDI {_fmt_taxa_cdi_mobile(taxa_cdi)}"

    btn_refresh = ft.Container(
        data="inv_mobile_btn_refresh",
        width=28,
        height=28,
        border_radius=RADIUS_SM,
        bgcolor=p["btn_util_bg"],
        border=borda(1, p["btn_util_border"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Atualizar rendimentos",
        on_click=lambda e: _invocar_cb_evento(on_refresh, e),
        content=ft.Icon(
            ft.Icons.REFRESH_ROUNDED,
            size=15,
            color=p["btn_util_icon"],
        ),
    )

    btn_cdi = ft.Container(
        data="inv_mobile_btn_cdi",
        height=28,
        padding=pad(h=8, v=0),
        border_radius=RADIUS_SM,
        bgcolor=p["btn_util_bg"],
        border=borda(1, p["btn_util_border"]),
        ink=True,
        tooltip="Configurar taxa CDI Base",
        on_click=lambda e: _invocar_cb_evento(on_config_cdi, e),
        content=ft.Row(
            height=28,
            spacing=4,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.SETTINGS_ROUNDED, size=13, color=p["btn_util_icon"]),
                ft.Text(
                    taxa_txt,
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["btn_util_fg"],
                    no_wrap=True,
                ),
            ],
        ),
    )

    acoes_dir: list[ft.Control] = []
    if carregando:
        acoes_dir.append(
            ft.ProgressRing(
                data="inv_mobile_loading_ring",
                width=16,
                height=16,
                stroke_width=2.0,
                color=p["primary"],
            )
        )
    acoes_dir.extend([btn_refresh, btn_cdi])

    return ft.Container(
        data="inv_mobile_utility_bar",
        padding=pad(bottom=4),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Text(
                    "Patrimônio & juros compostos",
                    size=12,
                    color=p["text_secondary"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    expand=True,
                ),
                ft.Row(
                    spacing=6,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=acoes_dir,
                ),
            ],
        ),
    )


def _construir_heros_mobile(
    resumo: dict[str, Any],
    *,
    is_dark: bool,
    ocultar_valores: bool,
) -> ft.Column:
    p = _obter_paleta_inv_mobile(is_dark)
    sombra = T.card_shadow(is_dark)

    patr = _fm(resumo.get("patrimonio_total"))
    suor = _fm(resumo.get("total_aportado_liquido"))
    juros = _fm(resumo.get("total_rendimentos"))
    lucro_pct = _fm(resumo.get("lucro_pct"))
    r_mes = _fm(resumo.get("renda_mensal_estimada"))
    r_dia = _fm(resumo.get("renda_diaria_estimada"))
    taxa_cdi = _fm(resumo.get("taxa_cdi_anual"), 10.75)

    cofres_lista = [c for c in (resumo.get("cofres") or []) if isinstance(c, dict)]
    rf_cofre = next((c for c in cofres_lista if str(c.get("tipo") or "").strip().lower() == "renda_fixa"), None)
    pct_cdi_ref = _fm((rf_cofre or {}).get("percentual_cdi"), 102.0)
    if pct_cdi_ref <= 0.0:
        pct_cdi_ref = 102.0
    cdi_efet = taxa_cdi * (pct_cdi_ref / 100.0)

    suor_pos = max(0.0, suor)
    juros_pos = max(0.0, juros)
    soma_base = suor_pos + juros_pos
    ratio_suor = _clamp01_mobile(suor_pos / soma_base) if soma_base > _CENT_MOBILE else 0.0
    bar_bg_suor = p["primary"] if (soma_base > _CENT_MOBILE and juros_pos > _CENT_MOBILE) else p["track_bg"]

    cor_patr = p["error"] if patr < -_CENT_MOBILE else p["primary_text"]
    cor_juros = p["error"] if juros < -_CENT_MOBILE else p["primary_text"]
    cor_lucro_fg = p["error"] if lucro_pct < -_CENT_MOBILE else p["on_primary_container"]

    badge_lucro = ft.Container(
        data="inv_mobile_badge_lucro",
        padding=pad(h=8, v=3),
        border_radius=RADIUS_FULL,
        bgcolor=p["primary_container"],
        border=borda(1, p["primary_container_border"]) if not is_dark else None,
        content=ft.Text(
            f"{_fmt_pct_mobile(lucro_pct, casas=2, sinal=True)} lucro",
            size=11,
            weight=ft.FontWeight.W_600,
            color=cor_lucro_fg,
            no_wrap=True,
        ),
    )

    barra_suor_juros = ft.ProgressBar(
        data="inv_mobile_suor_bar",
        value=ratio_suor,
        color=p["indigo_bar"],
        bgcolor=bar_bg_suor,
        height=6,
        border_radius=3,
    )

    card_patrimonio = ft.Container(
        data="inv_mobile_hero_patrimonio",
        bgcolor=p["card_bg"],
        gradient=T.build_kpi_subtle_gradient(p["primary_accent"], is_dark),
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=14),
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Text(
                            "Patrimônio Acumulado",
                            size=12,
                            weight=ft.FontWeight.W_500,
                            color=p["text_secondary"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            expand=True,
                        ),
                        badge_lucro,
                    ],
                ),
                ft.Text(
                    _fmt_brl_mobile(patr, ocultar=ocultar_valores),
                    data="inv_mobile_patrimonio_valor",
                    size=28,
                    weight=ft.FontWeight.W_700,
                    color=cor_patr,
                    no_wrap=True,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
                ft.Column(
                    spacing=6,
                    tight=True,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.END,
                            spacing=8,
                            controls=[
                                ft.Column(
                                    spacing=1,
                                    tight=True,
                                    controls=[
                                        ft.Text("Meu Suor", size=11.5, color=p["text_secondary"]),
                                        ft.Text(
                                            _fmt_brl_mobile(suor, ocultar=ocultar_valores),
                                            size=14,
                                            weight=ft.FontWeight.W_600,
                                            color=p["indigo_text"],
                                            no_wrap=True,
                                        ),
                                    ],
                                ),
                                ft.Column(
                                    horizontal_alignment=ft.CrossAxisAlignment.END,
                                    spacing=1,
                                    tight=True,
                                    controls=[
                                        ft.Text("Juros Compostos", size=11.5, color=p["text_secondary"]),
                                        ft.Text(
                                            _fmt_brl_mobile(juros, ocultar=ocultar_valores),
                                            size=14,
                                            weight=ft.FontWeight.W_600,
                                            color=cor_juros,
                                            no_wrap=True,
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        barra_suor_juros,
                    ],
                ),
            ],
        ),
    )

    renda_mes_txt = f"{PRIVACY_MASK} / mês" if ocultar_valores else f"{_fmt_brl_mobile(r_mes)} / mês"
    renda_dia_txt = f"{PRIVACY_MASK} / dia" if ocultar_valores else f"{_fmt_brl_mobile(r_dia)} / dia"

    card_renda = ft.Container(
        data="inv_mobile_hero_renda",
        bgcolor=p["card_bg"],
        gradient=T.build_kpi_subtle_gradient(p["cyan_accent"], is_dark),
        border_radius=16,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=12),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=10,
            controls=[
                ft.Row(
                    expand=True,
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            width=34,
                            height=34,
                            border_radius=10,
                            bgcolor=p["cyan_container"],
                            alignment=ft.Alignment(0, 0),
                            content=ft.Icon(ft.Icons.BOLT_ROUNDED, size=18, color=p["cyan_text"]),
                        ),
                        ft.Column(
                            expand=True,
                            spacing=1,
                            tight=True,
                            controls=[
                                ft.Text(
                                    "Renda Passiva Estimada",
                                    size=11.5,
                                    weight=ft.FontWeight.W_500,
                                    color=p["text_secondary"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    renda_mes_txt,
                                    size=15.5,
                                    weight=ft.FontWeight.W_700,
                                    color=p["cyan_text"],
                                    no_wrap=True,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    ],
                ),
                ft.Column(
                    horizontal_alignment=ft.CrossAxisAlignment.END,
                    spacing=3,
                    tight=True,
                    controls=[
                        ft.Container(
                            data="inv_mobile_renda_dia_pill",
                            padding=pad(h=8, v=2),
                            border_radius=RADIUS_FULL,
                            bgcolor=p["cyan_container"],
                            content=ft.Text(
                                renda_dia_txt,
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=p["cyan_text"],
                                no_wrap=True,
                            ),
                        ),
                        ft.Text(
                            f"{pct_cdi_ref:.0f}% CDI · {_fmt_taxa_cdi_mobile(cdi_efet)} a.a.",
                            size=10.5,
                            color=p["text_secondary"],
                            no_wrap=True,
                        ),
                    ],
                ),
            ],
        ),
    )

    return ft.Column(
        data="inv_mobile_heros_section",
        spacing=10,
        tight=True,
        controls=[card_patrimonio, card_renda],
    )


def _construir_card_ativo_mobile(
    cofre: dict[str, Any],
    *,
    cobertura: dict[str, Any] | None,
    is_dark: bool,
    ocultar_valores: bool,
    on_editar_meta: Callable[[dict[str, Any]], Any] | None,
    on_aportar_cofre: Callable[[dict[str, Any]], Any] | None,
    on_rendimento_cofre: Callable[[dict[str, Any]], Any] | None,
    on_resgatar_cofre: Callable[[dict[str, Any]], Any] | None,
    on_help_cobertura: Callable | None,
) -> ft.Container:
    p = _obter_paleta_inv_mobile(is_dark)
    sombra = T.card_shadow(is_dark)

    cid = str(cofre.get("id") or "")
    nome = str(cofre.get("nome") or "Ativo")
    tipo = str(cofre.get("tipo") or "").strip().lower()
    saldo = _fm(cofre.get("saldo_atual"))
    tot_ap = _fm(cofre.get("total_aportado"))
    tot_resg = _fm(cofre.get("total_resgatado"))
    ap_liq = max(0.0, tot_ap - tot_resg)
    tot_rend = _fm(cofre.get("total_rendimentos"))
    meta = max(0.0, _fm(cofre.get("meta_valor")))

    if tipo == "reserva_emergencia":
        icone_d = ft.Icons.SAVINGS_ROUNDED
        sub_rotulo = "Liquidez Imediata"
        accent_hex = p["primary_accent"]
        icon_bg = p["primary_container"]
        icon_fg = p["primary_text"]
        bar_color = p["primary_accent"] if not is_dark else p["primary"]
    elif tipo == "renda_fixa":
        icone_d = ft.Icons.ROCKET_LAUNCH_ROUNDED
        sub_rotulo = "Acumulação & Juros Compostos"
        accent_hex = p["cyan_accent"]
        icon_bg = p["cyan_container"]
        icon_fg = p["cyan_text"]
        bar_color = p["cyan_bar"]
    else:
        icone_d = ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED
        sub_rotulo = "Cofrinho Personalizado"
        accent_hex = p["primary_accent"]
        icon_bg = p["primary_container"]
        icon_fg = p["primary_text"]
        bar_color = p["primary_accent"] if not is_dark else p["primary"]

    lucro_ativo = round((tot_rend / ap_liq) * 100.0, 1) if ap_liq > _CENT_MOBILE else 0.0
    lucro_txt = _fmt_pct_mobile(lucro_ativo, casas=1, sinal=True)
    badge_lucro = ft.Container(
        data=f"inv_mobile_asset_lucro_{cid}",
        padding=pad(h=8, v=2),
        border_radius=RADIUS_FULL,
        bgcolor=p["primary_container"],
        border=borda(1, p["primary_container_border"]) if not is_dark else None,
        content=ft.Text(
            lucro_txt,
            size=11,
            weight=ft.FontWeight.W_600,
            color=p["error"] if lucro_ativo < -_CENT_MOBILE else p["on_primary_container"],
            no_wrap=True,
        ),
    )

    # Linha 1: ícone 34x34 + nome + subtítulo | badge +%
    linha_1 = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Row(
                expand=True,
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        width=34,
                        height=34,
                        border_radius=10,
                        bgcolor=icon_bg,
                        alignment=ft.Alignment(0, 0),
                        content=ft.Icon(icone_d, size=18, color=icon_fg),
                    ),
                    ft.Column(
                        expand=True,
                        spacing=1,
                        tight=True,
                        controls=[
                            ft.Text(
                                nome,
                                size=13.5,
                                weight=ft.FontWeight.W_600,
                                color=p["text_primary"],
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                sub_rotulo,
                                size=11.5,
                                color=p["text_secondary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                    ),
                ],
            ),
            badge_lucro,
        ],
    )

    # Linha 2: saldo grande à esquerda | Aportes · Juros à direita
    if saldo < -_CENT_MOBILE:
        saldo_cor = p["error"]
    elif saldo > _CENT_MOBILE:
        saldo_cor = p["primary_text"]
    else:
        saldo_cor = p["text_primary"]

    detalhe_ap_jr = (
        f"Aportes {PRIVACY_MASK} · Juros {PRIVACY_MASK}"
        if ocultar_valores
        else f"Aportes {_fmt_brl_mobile(ap_liq)} · Juros {_fmt_brl_compacto_juros(tot_rend)}"
    )
    linha_2 = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.END,
        spacing=8,
        controls=[
            ft.Text(
                _fmt_brl_mobile(saldo, ocultar=ocultar_valores),
                size=20,
                weight=ft.FontWeight.W_700,
                color=saldo_cor,
                no_wrap=True,
            ),
            ft.Text(
                detalhe_ap_jr,
                size=11,
                color=p["text_secondary"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
                text_align=ft.TextAlign.RIGHT,
                expand=True,
            ),
        ],
    )

    # Linha 3: Meta + lápis clicável + barra fina de progresso
    progresso_meta = _clamp01_mobile(max(0.0, saldo) / meta) if meta > _CENT_MOBILE else 0.0
    pct_meta_txt = f"{progresso_meta * 100:.1f}%".replace(".", ",")
    if meta > _CENT_MOBILE:
        if ocultar_valores:
            meta_txt = f"Meta: {PRIVACY_MASK} de {PRIVACY_MASK}"
        else:
            meta_txt = f"Meta: {_fmt_brl_mobile(saldo)} de {_fmt_brl_mobile(meta)} ({pct_meta_txt})"
    else:
        meta_txt = "Meta: Sem meta definida"

    btn_editar_meta = ft.Container(
        data=f"inv_mobile_btn_editar_meta_{cid}",
        width=24,
        height=24,
        border_radius=6,
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip=f"Editar meta de {nome}",
        on_click=lambda _, cf=cofre: _invocar_cb_arg(on_editar_meta, cf),
        content=ft.Icon(ft.Icons.EDIT_ROUNDED, size=14, color=p["text_secondary"]),
    )

    linha_3 = ft.Column(
        spacing=5,
        tight=True,
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=6,
                controls=[
                    ft.Text(
                        meta_txt,
                        size=11,
                        weight=ft.FontWeight.W_500,
                        color=p["text_secondary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                    btn_editar_meta,
                ],
            ),
            ft.ProgressBar(
                data=f"inv_mobile_meta_bar_{cid}",
                value=progresso_meta,
                color=bar_color,
                bgcolor=p["track_bg"],
                height=6,
                border_radius=3,
            ),
        ],
    )

    controles_card: list[ft.Control] = [linha_1, linha_2, linha_3]

    # Bloco Condicional EXCLUSIVO para Reserva de Emergência (Porquinho)
    if tipo == "reserva_emergencia":
        m_ind, m_casa, custo_ind, custo_casa = _extrair_cobertura_mobile(saldo, cobertura)
        txt_m_ind = "••• meses" if ocultar_valores else f"{m_ind:.1f} meses".replace(".", ",")
        txt_m_casa = "••• meses" if ocultar_valores else f"{m_casa:.1f} meses".replace(".", ",")
        txt_c_ind = f"{_fmt_brl_mobile(custo_ind, ocultar=ocultar_valores)}/mês"
        txt_c_casa = f"{_fmt_brl_mobile(custo_casa, ocultar=ocultar_valores)}/mês"

        btn_help_cob = ft.Container(
            data=f"inv_mobile_btn_help_cobertura_{cid}",
            width=22,
            height=22,
            border_radius=RADIUS_FULL,
            bgcolor=p["subcard_bg"],
            border=borda(1, p["border"]),
            alignment=ft.Alignment(0, 0),
            ink=True,
            tooltip="Meses que sua reserva atual cobre apenas seus custos vs os custos da casa inteira (Contas Fixas + Dia a Dia)",
            on_click=lambda e: _invocar_cb_evento(on_help_cobertura, e),
            content=ft.Icon(ft.Icons.HELP_OUTLINE_ROUNDED, size=13, color=p["text_secondary"]),
        )

        mini_ind = ft.Container(
            data=f"inv_mobile_cobertura_ind_{cid}",
            expand=1,
            bgcolor=p["subcard_bg"],
            border=borda(1, p["border"]),
            border_radius=12,
            padding=pad(all_=10),
            content=ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Text(
                        "Apenas Meu Custo",
                        size=10.5,
                        weight=ft.FontWeight.W_600,
                        color=p["text_secondary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        txt_m_ind,
                        size=13.5,
                        weight=ft.FontWeight.W_700,
                        color=_cor_faixa_cobertura_mobile(m_ind, p),
                        no_wrap=True,
                    ),
                    ft.Text(
                        txt_c_ind,
                        size=10.5,
                        color=p["text_secondary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

        mini_casa = ft.Container(
            data=f"inv_mobile_cobertura_casa_{cid}",
            expand=1,
            bgcolor=p["subcard_bg"],
            border=borda(1, p["border"]),
            border_radius=12,
            padding=pad(all_=10),
            content=ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Text(
                        "Custo da Casa (Total)",
                        size=10.5,
                        weight=ft.FontWeight.W_600,
                        color=p["text_secondary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        txt_m_casa,
                        size=13.5,
                        weight=ft.FontWeight.W_700,
                        color=_cor_faixa_cobertura_mobile(m_casa, p),
                        no_wrap=True,
                    ),
                    ft.Text(
                        txt_c_casa,
                        size=10.5,
                        color=p["text_secondary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

        bloco_cobertura = ft.Column(
            data=f"inv_mobile_cobertura_{cid}",
            spacing=8,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Row(
                            expand=True,
                            spacing=6,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(ft.Icons.SHIELD_ROUNDED, size=15, color=p["primary_text"]),
                                ft.Text(
                                    "Cobertura Real de Sobrevivência",
                                    size=12,
                                    weight=ft.FontWeight.W_600,
                                    color=p["text_primary"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    expand=True,
                                ),
                            ],
                        ),
                        btn_help_cob,
                    ],
                ),
                ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                    controls=[mini_ind, mini_casa],
                ),
            ],
        )
        controles_card.append(bloco_cobertura)

    # Rodapé: 3 botões compactos na mesma linha (height=36, border_radius=12, spacing=8, expand=1)
    btn_aportar = ft.Container(
        data=f"inv_mobile_btn_aportar_{cid}",
        expand=1,
        height=36,
        border_radius=RADIUS_MD,
        bgcolor=p["btn_primary_bg"],
        ink=True,
        tooltip=f"Aportar em {nome}",
        on_click=lambda _, cf=cofre: _invocar_cb_arg(on_aportar_cofre, cf),
        content=ft.Row(
            height=36,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=4,
            controls=[
                ft.Icon(ft.Icons.ADD_ROUNDED, size=15, color=p["btn_primary_fg"]),
                ft.Text(
                    "Aportar",
                    size=12,
                    weight=ft.FontWeight.W_600,
                    color=p["btn_primary_fg"],
                    no_wrap=True,
                ),
            ],
        ),
    )

    btn_rendimento = ft.Container(
        data=f"inv_mobile_btn_rendimento_{cid}",
        expand=1,
        height=36,
        border_radius=RADIUS_MD,
        bgcolor=p["btn_sec_bg"],
        border=borda(1, p["btn_sec_border"]),
        ink=True,
        tooltip="Lançar rendimento ou ajustar saldo",
        on_click=lambda _, cf=cofre: _invocar_cb_arg(on_rendimento_cofre, cf),
        content=ft.Row(
            height=36,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=0,
            controls=[
                ft.Text(
                    "Rendimento",
                    size=12,
                    weight=ft.FontWeight.W_500,
                    color=p["btn_sec_fg"],
                    no_wrap=True,
                ),
            ],
        ),
    )

    btn_resgatar = ft.Container(
        data=f"inv_mobile_btn_resgatar_{cid}",
        expand=1,
        height=36,
        border_radius=RADIUS_MD,
        bgcolor=p["btn_resg_bg"],
        border=borda(1, p["btn_resg_border"]),
        ink=True,
        tooltip=f"Resgatar de {nome}",
        on_click=lambda _, cf=cofre: _invocar_cb_arg(on_resgatar_cofre, cf),
        content=ft.Row(
            height=36,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=4,
            controls=[
                ft.Icon(ft.Icons.SOUTH_WEST_ROUNDED, size=14, color=p["btn_resg_fg"]),
                ft.Text(
                    "Resgatar",
                    size=12,
                    weight=ft.FontWeight.W_600,
                    color=p["btn_resg_fg"],
                    no_wrap=True,
                ),
            ],
        ),
    )

    controles_card.append(
        ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[btn_aportar, btn_rendimento, btn_resgatar],
        )
    )

    return ft.Container(
        data=f"inv_mobile_asset_card_{cid}",
        bgcolor=p["card_bg"],
        gradient=T.build_kpi_subtle_gradient(accent_hex, is_dark),
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=14),
        content=ft.Column(
            spacing=12,
            tight=True,
            controls=controles_card,
        ),
    )


def _construir_secao_ativos_mobile(
    cofres: list[dict[str, Any]],
    *,
    cobertura: dict[str, Any] | None,
    is_dark: bool,
    ocultar_valores: bool,
    on_editar_meta: Callable[[dict[str, Any]], Any] | None,
    on_aportar_cofre: Callable[[dict[str, Any]], Any] | None,
    on_rendimento_cofre: Callable[[dict[str, Any]], Any] | None,
    on_resgatar_cofre: Callable[[dict[str, Any]], Any] | None,
    on_novo_aporte: Callable | None,
    on_help_cobertura: Callable | None,
) -> ft.Column:
    p = _obter_paleta_inv_mobile(is_dark)
    sombra = T.card_shadow(is_dark)
    lista = [c for c in (cofres or []) if isinstance(c, dict)]
    qtd = len(lista)
    badge_txt = f"{qtd} {'ativo' if qtd == 1 else 'ativos'}"

    cabecalho = ft.Row(
        data="inv_mobile_ativos_header",
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Row(
                spacing=8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.ACCOUNT_BALANCE_ROUNDED, size=18, color=p["primary_text"]),
                    ft.Text(
                        "Meus Ativos no Cofre",
                        size=15.5,
                        weight=ft.FontWeight.W_600,
                        color=p["text_primary"],
                    ),
                ],
            ),
            ft.Container(
                data="inv_mobile_ativos_count",
                padding=pad(h=8, v=2),
                border_radius=RADIUS_FULL,
                bgcolor=p["card_bg"],
                border=borda(1, p["border"]),
                content=ft.Text(
                    badge_txt,
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["text_secondary"],
                    no_wrap=True,
                ),
            ),
        ],
    )

    if not lista:
        vazio_card = ft.Container(
            data="inv_mobile_ativos_empty",
            bgcolor=p["card_bg"],
            border_radius=18,
            border=borda(1, p["border"]),
            shadow=sombra,
            padding=pad(all_=20),
            content=ft.Column(
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                tight=True,
                controls=[
                    ft.Icon(ft.Icons.SAVINGS_ROUNDED, size=28, color=p["text_secondary"]),
                    ft.Text(
                        "Nenhum ativo encontrado no cofre ainda.",
                        size=13.5,
                        weight=ft.FontWeight.W_600,
                        color=p["text_primary"],
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ft.Text(
                        "Faça seu primeiro aporte para começar a acumular patrimônio.",
                        size=12,
                        color=p["text_secondary"],
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ft.Container(
                        height=36,
                        padding=pad(h=16, v=0),
                        border_radius=RADIUS_MD,
                        bgcolor=p["btn_primary_bg"],
                        ink=True,
                        on_click=lambda e: _invocar_cb_evento(on_novo_aporte, e),
                        content=ft.Row(
                            height=36,
                            tight=True,
                            spacing=4,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(ft.Icons.ADD_ROUNDED, size=15, color=p["btn_primary_fg"]),
                                ft.Text(
                                    "Aporte",
                                    size=12.5,
                                    weight=ft.FontWeight.W_600,
                                    color=p["btn_primary_fg"],
                                    no_wrap=True,
                                ),
                            ],
                        ),
                    ),
                ],
            ),
        )
        return ft.Column(
            data="inv_mobile_ativos_section",
            spacing=10,
            tight=True,
            controls=[cabecalho, vazio_card],
        )

    cards_ctrl = [
        _construir_card_ativo_mobile(
            c,
            cobertura=cobertura,
            is_dark=is_dark,
            ocultar_valores=ocultar_valores,
            on_editar_meta=on_editar_meta,
            on_aportar_cofre=on_aportar_cofre,
            on_rendimento_cofre=on_rendimento_cofre,
            on_resgatar_cofre=on_resgatar_cofre,
            on_help_cobertura=on_help_cobertura,
        )
        for c in lista
    ]

    return ft.Column(
        data="inv_mobile_ativos_section",
        spacing=12,
        tight=True,
        controls=[cabecalho, *cards_ctrl],
    )


def _construir_card_graficos_mobile(
    evolucao_patrimonial: list[dict[str, Any]] | None,
    historico_mensal: list[dict[str, Any]] | None,
    *,
    aba_ativa: str,
    is_dark: bool,
    ocultar_valores: bool,
    on_tab_change: Callable[[str], Any] | None,
) -> ft.Container:
    p = _obter_paleta_inv_mobile(is_dark)
    sombra = T.card_shadow(is_dark)
    aba = "aportes_juros" if aba_ativa == "aportes_juros" else "bola_neve"
    ativo_bola = aba == "bola_neve"

    tab_bola = ft.Container(
        data="inv_mobile_tab_bola_neve",
        expand=1,
        height=32,
        border_radius=9,
        bgcolor=p["btn_primary_bg"] if ativo_bola else ft.Colors.TRANSPARENT,
        ink=True,
        on_click=lambda _: _invocar_cb_arg(on_tab_change, "bola_neve"),
        content=ft.Row(
            height=32,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    "Bola de Neve",
                    size=12,
                    weight=ft.FontWeight.W_600 if ativo_bola else ft.FontWeight.W_500,
                    color=p["btn_primary_fg"] if ativo_bola else p["text_secondary"],
                    no_wrap=True,
                )
            ],
        ),
    )

    tab_aportes = ft.Container(
        data="inv_mobile_tab_aportes_juros",
        expand=1,
        height=32,
        border_radius=9,
        bgcolor=p["btn_primary_bg"] if not ativo_bola else ft.Colors.TRANSPARENT,
        ink=True,
        on_click=lambda _: _invocar_cb_arg(on_tab_change, "aportes_juros"),
        content=ft.Row(
            height=32,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    "Aportes vs. Juros",
                    size=12,
                    weight=ft.FontWeight.W_600 if not ativo_bola else ft.FontWeight.W_500,
                    color=p["btn_primary_fg"] if not ativo_bola else p["text_secondary"],
                    no_wrap=True,
                )
            ],
        ),
    )

    controle_abas = ft.Container(
        data="inv_mobile_charts_tabs",
        bgcolor=p["seg_track_bg"],
        border=borda(1, p["border"]),
        border_radius=RADIUS_MD,
        padding=pad(all_=4),
        content=ft.Row(
            spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[tab_bola, tab_aportes],
        ),
    )

    subtitulo_txt = (
        "Evolução do patrimônio mês a mês"
        if ativo_bola
        else "Aportes vs. rendimento mensal"
    )
    legenda_row = ft.Row(
        data="inv_mobile_chart_legend_row",
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Text(
                subtitulo_txt,
                data="inv_mobile_chart_subtitle",
                size=11.5,
                color=p["text_secondary"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
                expand=True,
            ),
            ft.Row(
                spacing=10,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Row(
                        spacing=4,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(width=8, height=8, border_radius=4, bgcolor=p["indigo_bar"]),
                            ft.Text("Seu Suor", size=11, weight=ft.FontWeight.W_500, color=p["text_secondary"], no_wrap=True),
                        ],
                    ),
                    ft.Row(
                        spacing=4,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(width=8, height=8, border_radius=4, bgcolor=p["primary"]),
                            ft.Text("Juros", size=11, weight=ft.FontWeight.W_500, color=p["text_secondary"], no_wrap=True),
                        ],
                    ),
                ],
            ),
        ],
    )

    # Construção do painel ativo dentro de Stack com altura finita explícita (180px)
    gridlines = ft.Column(
        left=0,
        right=0,
        top=20,
        bottom=26,
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        controls=[
            ft.Container(height=1, bgcolor=p["gridline"]),
            ft.Container(height=1, bgcolor=p["gridline"]),
            ft.Container(height=1, bgcolor=p["gridline"]),
        ],
    )
    axis_line = ft.Container(
        left=0,
        right=0,
        bottom=22,
        height=1,
        bgcolor=p["axis_line"],
    )

    bar_cols: list[ft.Control] = []
    panel_id = "inv_mobile_chart_panel_bola_neve" if ativo_bola else "inv_mobile_chart_panel_aportes_juros"

    if ativo_bola:
        geom = compute_evolucao_chart_geometry(
            evolucao_patrimonial,
            max_bar_height=MOBILE_MAX_BAR_HEIGHT,
            stub_height=4.0,
            max_items=6,
        )
        for b in geom["bars"]:
            lbl_full = str(b["label"])
            lbl_curto = _label_mes_curto_mobile(lbl_full)
            tot_val = float(b["patrimonio_total"])
            ap_val = float(b["aporte_acumulado"])
            jr_val = float(b["rendimento_acumulado"])
            is_zero = bool(b["is_zero"])
            is_latest = bool(b["is_latest"])

            val_txt = _formatar_valor_barra_compacto(tot_val, ocultar_valores=ocultar_valores)
            val_cor = p["chart_val_zero"] if is_zero else (p["error"] if tot_val < -_CENT_MOBILE else p["chart_val_pos"])

            dica = (
                f"{lbl_full}\n"
                f"Patrimônio: {_formatar_moeda_tooltip(tot_val, ocultar_valores=ocultar_valores)}\n"
                f"Seu Suor: {_formatar_moeda_tooltip(ap_val, ocultar_valores=ocultar_valores)}\n"
                f"Juros: {_formatar_moeda_tooltip(jr_val, ocultar_valores=ocultar_valores)}"
            )

            segs: list[ft.Control] = []
            if is_zero:
                segs.append(
                    ft.Container(
                        width=20,
                        height=4,
                        bgcolor=p["stub_bg"],
                        border_radius=ft.BorderRadius(top_left=3, top_right=3, bottom_left=0, bottom_right=0),
                    )
                )
            else:
                h_jr = float(b["rendimento_height"])
                h_ap = float(b["aporte_height"])
                if h_jr > 0.0:
                    segs.append(
                        ft.Container(
                            width=20,
                            height=max(2.0, round(h_jr, 1)),
                            bgcolor=p["primary"],
                            border_radius=ft.BorderRadius(top_left=4, top_right=4, bottom_left=0, bottom_right=0),
                        )
                    )
                if h_ap > 0.0:
                    segs.append(
                        ft.Container(
                            width=20,
                            height=max(2.0, round(h_ap, 1)),
                            bgcolor=p["indigo_bar"],
                            border_radius=ft.BorderRadius(
                                top_left=4 if h_jr <= 0.0 else 0,
                                top_right=4 if h_jr <= 0.0 else 0,
                                bottom_left=0,
                                bottom_right=0,
                            ),
                        )
                    )
                if not segs:
                    segs.append(
                        ft.Container(
                            width=20,
                            height=4,
                            bgcolor=p["stub_bg"],
                            border_radius=ft.BorderRadius(top_left=3, top_right=3, bottom_left=0, bottom_right=0),
                        )
                    )

            bar_cols.append(
                ft.Container(
                    expand=1,
                    tooltip=dica,
                    content=ft.Column(
                        spacing=4,
                        alignment=ft.MainAxisAlignment.END,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                val_txt,
                                size=9.5,
                                weight=ft.FontWeight.W_600,
                                color=val_cor,
                                no_wrap=True,
                                max_lines=1,
                                overflow=ft.TextOverflow.CLIP,
                            ),
                            ft.Container(
                                width=20,
                                height=MOBILE_BAR_PLOT_HEIGHT,
                                alignment=ft.Alignment(0, 1),
                                content=ft.Column(
                                    spacing=0,
                                    alignment=ft.MainAxisAlignment.END,
                                    controls=segs,
                                ),
                            ),
                            ft.Text(
                                lbl_curto,
                                size=11,
                                weight=ft.FontWeight.W_600 if is_latest else ft.FontWeight.W_400,
                                color=p["text_primary"] if is_latest else p["text_secondary"],
                                no_wrap=True,
                            ),
                        ],
                    ),
                )
            )
    else:
        geom_h = compute_historico_mensal_geometry(
            historico_mensal,
            max_bar_height=MOBILE_MAX_BAR_HEIGHT,
            stub_height=4.0,
            max_items=6,
        )
        for b in geom_h["bars"]:
            lbl_full = str(b["label"])
            lbl_curto = _label_mes_curto_mobile(lbl_full)
            ap_val = float(b["aportes"])
            jr_val = float(b["rendimentos"])
            is_latest = bool(b["is_latest"])
            h_ap = max(4.0, round(float(b["aporte_height"]), 1))
            h_jr = max(4.0, round(float(b["rendimento_height"]), 1))
            cor_ap = p["indigo_bar"] if ap_val > _CENT_MOBILE else p["stub_bg"]
            cor_jr = p["primary"] if jr_val > _CENT_MOBILE else p["stub_bg"]

            tot_m = max(0.0, ap_val) + max(0.0, jr_val)
            val_txt = _formatar_valor_barra_compacto(tot_m, ocultar_valores=ocultar_valores)
            val_cor = p["chart_val_zero"] if tot_m <= _CENT_MOBILE else p["chart_val_pos"]

            dica = (
                f"{lbl_full}\n"
                f"Aportes: {_formatar_moeda_tooltip(ap_val, ocultar_valores=ocultar_valores)}\n"
                f"Juros: {_formatar_moeda_tooltip(jr_val, ocultar_valores=ocultar_valores)}"
            )

            bar_cols.append(
                ft.Container(
                    expand=1,
                    tooltip=dica,
                    content=ft.Column(
                        spacing=4,
                        alignment=ft.MainAxisAlignment.END,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                val_txt,
                                size=9.5,
                                weight=ft.FontWeight.W_600,
                                color=val_cor,
                                no_wrap=True,
                                max_lines=1,
                                overflow=ft.TextOverflow.CLIP,
                            ),
                            ft.Row(
                                height=MOBILE_BAR_PLOT_HEIGHT,
                                spacing=2,
                                alignment=ft.MainAxisAlignment.CENTER,
                                vertical_alignment=ft.CrossAxisAlignment.END,
                                controls=[
                                    ft.Container(
                                        width=10,
                                        height=h_ap,
                                        bgcolor=cor_ap,
                                        border_radius=ft.BorderRadius(top_left=3, top_right=3, bottom_left=0, bottom_right=0),
                                    ),
                                    ft.Container(
                                        width=10,
                                        height=h_jr,
                                        bgcolor=cor_jr,
                                        border_radius=ft.BorderRadius(top_left=3, top_right=3, bottom_left=0, bottom_right=0),
                                    ),
                                ],
                            ),
                            ft.Text(
                                lbl_curto,
                                size=11,
                                weight=ft.FontWeight.W_600 if is_latest else ft.FontWeight.W_400,
                                color=p["text_primary"] if is_latest else p["text_secondary"],
                                no_wrap=True,
                            ),
                        ],
                    ),
                )
            )

    if bar_cols:
        plot_layer: ft.Control = ft.Container(
            data=panel_id,
            left=0,
            right=0,
            top=0,
            bottom=0,
            padding=pad(top=2, bottom=2, left=2, right=2),
            content=ft.Row(
                spacing=4,
                vertical_alignment=ft.CrossAxisAlignment.END,
                controls=bar_cols,
            ),
        )
    else:
        plot_layer = ft.Container(
            data=panel_id,
            left=0,
            right=0,
            top=0,
            bottom=0,
            content=ft.Row(
                height=MOBILE_CHART_HEIGHT,
                alignment=ft.MainAxisAlignment.CENTER,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text(
                        "Sem histórico suficiente para exibir o gráfico.",
                        size=12,
                        color=p["text_secondary"],
                        text_align=ft.TextAlign.CENTER,
                    )
                ],
            ),
        )

    area_plot = ft.Stack(
        data="inv_mobile_chart_plot",
        height=MOBILE_CHART_HEIGHT,
        controls=[gridlines, axis_line, plot_layer],
    )

    return ft.Container(
        data="inv_mobile_charts_card",
        bgcolor=p["card_bg"],
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=14),
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=[controle_abas, legenda_row, area_plot],
        ),
    )


def _construir_secao_conquistas_mobile(
    badges: list[dict[str, Any]] | None,
    *,
    is_dark: bool,
    ocultar_valores: bool,
    on_badge_click: Callable[[dict[str, Any]], Any] | None,
) -> ft.Column:
    p = _obter_paleta_inv_mobile(is_dark)
    sombra = T.card_shadow(is_dark)
    lista = [b for b in (badges or []) if isinstance(b, dict)]
    if not lista:
        lista = [dict(b) for b in _DEFAULT_BADGES_VAZIO]

    total = len(lista)
    conquistadas = sum(1 for b in lista if bool(b.get("atingido", False)))

    cabecalho = ft.Row(
        data="inv_mobile_conquistas_header",
        spacing=6,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Icon(ft.Icons.EMOJI_EVENTS_ROUNDED, size=18, color=p["secondary"]),
            ft.Text(
                f"Conquistas ({conquistadas} de {total})",
                size=15.5,
                weight=ft.FontWeight.W_600,
                color=p["text_primary"],
            ),
        ],
    )

    cards_medalhas: list[ft.Control] = []
    for idx, b in enumerate(lista):
        bid = str(b.get("id") or f"badge_{idx}")
        titulo = str(b.get("titulo") or "Conquista")
        descricao = str(b.get("descricao") or "")
        atingido = bool(b.get("atingido", False))
        ic_data = _MAPA_ICONES_BADGE.get(str(b.get("icone") or ""), ft.Icons.STAR_ROUNDED)
        tip_txt = f"{titulo}: {descricao}" if descricao else titulo

        if atingido:
            rodape_m: ft.Control = ft.Container(
                padding=pad(h=8, v=2),
                border_radius=RADIUS_FULL,
                bgcolor=p["secondary_container"],
                content=ft.Text(
                    "★ Conquistado",
                    size=10.5,
                    weight=ft.FontWeight.W_600,
                    color=p["on_secondary_container"],
                    no_wrap=True,
                ),
            )
            card_grad = _build_opaque_top_gradient_mobile(
                "#F59E0B",
                is_dark=is_dark,
                ratio=0.08 if is_dark else 0.07,
                mid_stop=0.50,
            )
            card_border = borda(1, p["amber_border"])
            ic_color = p["secondary"]
            tit_color = p["text_primary"]
        else:
            rodape_m = ft.Text(
                _mascarar_meta_badge_mobile(b, ocultar_valores),
                size=11,
                weight=ft.FontWeight.W_600,
                color=p["text_secondary"],
                text_align=ft.TextAlign.CENTER,
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
            card_grad = None
            card_border = borda(1, p["border"])
            ic_color = p["text_secondary"]
            tit_color = p["text_secondary"]

        cards_medalhas.append(
            ft.Container(
                data=f"inv_mobile_badge_{bid}",
                width=MOBILE_BADGE_CARD_WIDTH,
                bgcolor=p["card_bg"],
                gradient=card_grad,
                border_radius=14,
                border=card_border,
                shadow=sombra,
                padding=pad(all_=12),
                ink=True,
                tooltip=tip_txt,
                on_click=lambda _, bd=dict(b): _invocar_cb_arg(on_badge_click, bd),
                content=ft.Column(
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=6,
                    tight=True,
                    controls=[
                        ft.Icon(ic_data, size=22, color=ic_color),
                        ft.Text(
                            titulo,
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=tit_color,
                            text_align=ft.TextAlign.CENTER,
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        rodape_m,
                    ],
                ),
            )
        )

    carrossel = ft.Row(
        data="inv_mobile_conquistas_carousel",
        scroll=ft.ScrollMode.HIDDEN,
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.START,
        controls=cards_medalhas,
    )

    return ft.Column(
        data="inv_mobile_conquistas_section",
        spacing=8,
        tight=True,
        controls=[cabecalho, carrossel],
    )


def _construir_historico_mobile(
    movimentacoes: list[dict[str, Any]] | None,
    *,
    is_dark: bool,
    ocultar_valores: bool,
    on_excluir_movimentacao: Callable[[str], Any] | None,
) -> ft.Container:
    p = _obter_paleta_inv_mobile(is_dark)
    sombra = T.card_shadow(is_dark)
    movs = [m for m in (movimentacoes or []) if isinstance(m, dict)]

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Text(
                "Histórico Recente",
                size=15.5,
                weight=ft.FontWeight.W_600,
                color=p["text_primary"],
            ),
            ft.Text(
                "Últimos lançamentos",
                size=11.5,
                color=p["text_secondary"],
            ),
        ],
    )

    if not movs:
        corpo: list[ft.Control] = [
            cabecalho,
            ft.Divider(height=1, thickness=1, color=p["border"]),
            ft.Container(
                data="inv_mobile_historico_empty",
                padding=pad(v=16, h=8),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.CENTER,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=6,
                    controls=[
                        ft.Icon(ft.Icons.HISTORY_ROUNDED, size=16, color=p["text_secondary"]),
                        ft.Text(
                            "Nenhuma movimentação registrada ainda.",
                            size=12,
                            color=p["text_secondary"],
                        ),
                    ],
                ),
            ),
        ]
    else:
        linhas_ctrl: list[ft.Control] = []
        for idx, m in enumerate(movs):
            mid = str(m.get("id") or f"mov_{idx}")
            tp = str(m.get("tipo") or "aporte").strip().lower()
            val = abs(_fm(m.get("valor")))
            dt_br = _fmt_data_mobile(m.get("data"))
            desc = str(m.get("descricao") or "").strip()
            cf_nome_curto = _nome_curto_ativo_mobile(str(m.get("cofre_nome") or "Cofre"))

            if tp == "aporte":
                icone_m = ft.Icons.ARROW_UPWARD_ROUNDED
                ic_bg = p["indigo_container"]
                ic_fg = p["indigo_text"]
                cor_txt = p["indigo_text"]
                prefixo = "+"
                label_tp = "Aporte"
            elif tp == "rendimento":
                icone_m = ft.Icons.TRENDING_UP_ROUNDED
                ic_bg = p["primary_container"]
                ic_fg = p["on_primary_container"]
                cor_txt = p["on_primary_container"]
                prefixo = "+"
                label_tp = "Rendimento"
            else:
                icone_m = ft.Icons.ARROW_DOWNWARD_ROUNDED
                ic_bg = p["secondary_container"]
                ic_fg = p["on_secondary_container"]
                cor_txt = p["on_secondary_container"]
                prefixo = "-"
                label_tp = "Resgate"

            if not desc:
                desc = label_tp
            sub_linha = f"{dt_br} · {desc}" if dt_br else desc
            valor_fmt = PRIVACY_MASK if ocultar_valores else f"{prefixo}{_fmt_brl_mobile(val)}"

            if idx > 0:
                linhas_ctrl.append(ft.Divider(height=1, thickness=1, color=p["border"]))

            pill_ativo = ft.Container(
                data=f"inv_mobile_mov_pill_{mid}",
                padding=pad(h=7, v=2),
                border_radius=RADIUS_FULL,
                bgcolor=p["primary_container"],
                border=borda(1, p["primary_container_border"]),
                content=ft.Text(
                    cf_nome_curto,
                    size=10.5,
                    weight=ft.FontWeight.W_600,
                    color=p["on_primary_container"],
                    no_wrap=True,
                ),
            )

            btn_excluir = ft.IconButton(
                data=f"inv_mobile_btn_excluir_mov_{mid}",
                icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                icon_size=18,
                icon_color=p["text_secondary"],
                tooltip=f"Excluir {label_tp.lower()} de {dt_br}" if dt_br else "Excluir movimentação",
                width=30,
                height=30,
                padding=0,
                on_click=lambda _, mov_id=mid: _invocar_cb_arg(on_excluir_movimentacao, mov_id),
            )

            linhas_ctrl.append(
                ft.Container(
                    data=f"inv_mobile_mov_row_{mid}",
                    padding=pad(v=9),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Row(
                                expand=True,
                                spacing=10,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(
                                        width=32,
                                        height=32,
                                        border_radius=RADIUS_FULL,
                                        bgcolor=ic_bg,
                                        alignment=ft.Alignment(0, 0),
                                        content=ft.Icon(icone_m, size=16, color=ic_fg),
                                    ),
                                    ft.Column(
                                        expand=True,
                                        spacing=2,
                                        tight=True,
                                        controls=[
                                            ft.Row(
                                                spacing=6,
                                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                                controls=[
                                                    ft.Text(
                                                        label_tp,
                                                        size=13,
                                                        weight=ft.FontWeight.W_600,
                                                        color=p["text_primary"],
                                                        no_wrap=True,
                                                    ),
                                                    pill_ativo,
                                                ],
                                            ),
                                            ft.Text(
                                                sub_linha,
                                                size=11.5,
                                                color=p["text_secondary"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Row(
                                spacing=4,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(
                                        valor_fmt,
                                        size=13,
                                        weight=ft.FontWeight.W_600,
                                        color=cor_txt,
                                        no_wrap=True,
                                    ),
                                    btn_excluir,
                                ],
                            ),
                        ],
                    ),
                )
            )

        corpo = [
            cabecalho,
            ft.Column(spacing=0, tight=True, controls=linhas_ctrl),
        ]

    return ft.Container(
        data="inv_mobile_historico_card",
        bgcolor=p["card_bg"],
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=14),
        content=ft.Column(
            spacing=8,
            tight=True,
            controls=corpo,
        ),
    )


class InvestimentosMobileController:
    """
    Controlador isolado por instância da tela Investimentos Mobile (`width < 1024px`,
    Dark & Light Mode). Multi-usuário safe (zero estado global compartilhado).
    """

    def __init__(
        self,
        page: ft.Page | None,
        *,
        is_dark: bool = True,
        ocultar_valores: bool = False,
        on_refresh: Callable | None = None,
        on_config_cdi: Callable | None = None,
        on_novo_aporte: Callable | None = None,
        on_editar_meta: Callable[[dict[str, Any]], Any] | None = None,
        on_aportar_cofre: Callable[[dict[str, Any]], Any] | None = None,
        on_rendimento_cofre: Callable[[dict[str, Any]], Any] | None = None,
        on_resgatar_cofre: Callable[[dict[str, Any]], Any] | None = None,
        on_excluir_movimentacao: Callable[[str], Any] | None = None,
        on_help_cobertura: Callable | None = None,
        on_badge_click: Callable[[dict[str, Any]], Any] | None = None,
    ) -> None:
        self.page = page
        self.is_dark: bool = bool(is_dark)
        self.ocultar_valores: bool = bool(ocultar_valores)
        self.carregando: bool = False
        self.aba_grafico: str = "bola_neve"
        self.resumo: dict[str, Any] = {}
        self.cobertura: dict[str, Any] = {}

        self._on_refresh = on_refresh
        self._on_config_cdi = on_config_cdi
        self._on_novo_aporte = on_novo_aporte
        self._on_editar_meta = on_editar_meta
        self._on_aportar_cofre = on_aportar_cofre
        self._on_rendimento_cofre = on_rendimento_cofre
        self._on_resgatar_cofre = on_resgatar_cofre
        self._on_excluir_movimentacao = on_excluir_movimentacao
        self._on_help_cobertura = on_help_cobertura
        self._on_badge_click = on_badge_click

        self._body_col = ft.Column(spacing=16, tight=True, controls=[])
        self.root = ft.Container(
            data="inv_mobile_root",
            content=self._body_col,
        )
        self._rebuild(atualizar_ui=False)

    def _atualizar_ui_seguro(self) -> None:
        try:
            self.root.update()
        except Exception:
            if self.page is not None:
                try:
                    self.page.update()
                except Exception:
                    pass

    def _rebuild(self, *, atualizar_ui: bool = True) -> None:
        res = self.resumo if isinstance(self.resumo, dict) else {}
        cob = self.cobertura if isinstance(self.cobertura, dict) else {}
        taxa_cdi = _fm(res.get("taxa_cdi_anual"), 10.75)

        secoes: list[ft.Control] = [
            _construir_barra_utilitaria_mobile(
                taxa_cdi,
                is_dark=self.is_dark,
                carregando=self.carregando,
                on_refresh=self._on_refresh,
                on_config_cdi=self._on_config_cdi,
            ),
            _construir_heros_mobile(
                res,
                is_dark=self.is_dark,
                ocultar_valores=self.ocultar_valores,
            ),
            _construir_secao_ativos_mobile(
                res.get("cofres") or [],
                cobertura=cob,
                is_dark=self.is_dark,
                ocultar_valores=self.ocultar_valores,
                on_editar_meta=self._on_editar_meta,
                on_aportar_cofre=self._on_aportar_cofre,
                on_rendimento_cofre=self._on_rendimento_cofre,
                on_resgatar_cofre=self._on_resgatar_cofre,
                on_novo_aporte=self._on_novo_aporte,
                on_help_cobertura=self._on_help_cobertura,
            ),
            _construir_card_graficos_mobile(
                res.get("evolucao_patrimonial") or [],
                res.get("historico_mensal") or [],
                aba_ativa=self.aba_grafico,
                is_dark=self.is_dark,
                ocultar_valores=self.ocultar_valores,
                on_tab_change=lambda nova_aba: self.set_aba_grafico(nova_aba, atualizar_ui=True),
            ),
            _construir_secao_conquistas_mobile(
                res.get("badges") or [],
                is_dark=self.is_dark,
                ocultar_valores=self.ocultar_valores,
                on_badge_click=self._on_badge_click,
            ),
            _construir_historico_mobile(
                res.get("movimentacoes_recentes") or [],
                is_dark=self.is_dark,
                ocultar_valores=self.ocultar_valores,
                on_excluir_movimentacao=self._on_excluir_movimentacao,
            ),
        ]

        self._body_col.controls = secoes
        if atualizar_ui:
            self._atualizar_ui_seguro()

    def set_data(
        self,
        resumo: dict[str, Any] | None,
        cobertura: dict[str, Any] | None = None,
        *,
        is_dark: bool | None = None,
        ocultar_valores: bool | None = None,
        carregando: bool | None = None,
        atualizar_ui: bool = True,
    ) -> None:
        self.resumo = dict(resumo) if isinstance(resumo, dict) else {}
        self.cobertura = dict(cobertura) if isinstance(cobertura, dict) else {}
        if is_dark is not None:
            self.is_dark = bool(is_dark)
        if ocultar_valores is not None:
            self.ocultar_valores = bool(ocultar_valores)
        if carregando is not None:
            self.carregando = bool(carregando)
        self._rebuild(atualizar_ui=atualizar_ui)

    def set_loading(self, carregando: bool, *, atualizar_ui: bool = True) -> None:
        novo = bool(carregando)
        if self.carregando == novo:
            return
        self.carregando = novo
        self._rebuild(atualizar_ui=atualizar_ui)

    def set_privacidade(self, ocultar_valores: bool, *, atualizar_ui: bool = True) -> None:
        novo = bool(ocultar_valores)
        if self.ocultar_valores == novo:
            return
        self.ocultar_valores = novo
        self._rebuild(atualizar_ui=atualizar_ui)

    def set_aba_grafico(self, aba: str, *, atualizar_ui: bool = True) -> None:
        nova = "aportes_juros" if aba == "aportes_juros" else "bola_neve"
        if self.aba_grafico == nova:
            return
        self.aba_grafico = nova
        self._rebuild(atualizar_ui=atualizar_ui)


def construir_investimentos_mobile(
    page: ft.Page | None,
    *,
    is_dark: bool = True,
    ocultar_valores: bool = False,
    on_refresh: Callable | None = None,
    on_config_cdi: Callable | None = None,
    on_novo_aporte: Callable | None = None,
    on_editar_meta: Callable[[dict[str, Any]], Any] | None = None,
    on_aportar_cofre: Callable[[dict[str, Any]], Any] | None = None,
    on_rendimento_cofre: Callable[[dict[str, Any]], Any] | None = None,
    on_resgatar_cofre: Callable[[dict[str, Any]], Any] | None = None,
    on_excluir_movimentacao: Callable[[str], Any] | None = None,
    on_help_cobertura: Callable | None = None,
    on_badge_click: Callable[[dict[str, Any]], Any] | None = None,
) -> InvestimentosMobileController:
    """Constrói e retorna o controlador isolado da tela Investimentos Mobile."""
    return InvestimentosMobileController(
        page,
        is_dark=is_dark,
        ocultar_valores=ocultar_valores,
        on_refresh=on_refresh,
        on_config_cdi=on_config_cdi,
        on_novo_aporte=on_novo_aporte,
        on_editar_meta=on_editar_meta,
        on_aportar_cofre=on_aportar_cofre,
        on_rendimento_cofre=on_rendimento_cofre,
        on_resgatar_cofre=on_resgatar_cofre,
        on_excluir_movimentacao=on_excluir_movimentacao,
        on_help_cobertura=on_help_cobertura,
        on_badge_click=on_badge_click,
    )


def _eh_tema_escuro_investimentos(page: ft.Page | None) -> bool:
    """Resolve Dark/Light Mode isoladamente para a sessão (e mocks com theme_mode)."""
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


def _invalidar_caches_investimentos() -> None:
    """Invalida caches de sessão/RAM após qualquer mutação de investimentos."""
    fn_inv = getattr(db, "invalidar_cache", None)
    if not callable(fn_inv):
        return
    for chave in ("cofres_investimento", "dashboard", "contas", "potes", "lancamentos"):
        try:
            fn_inv(chave)
        except Exception:
            pass
    try:
        fn_user = getattr(db, "usuario_atual", None)
        u_atual = fn_user() if callable(fn_user) else None
        if u_atual is not None and getattr(u_atual, "id", None):
            fn_inv(f"cofres_investimento_{u_atual.id}")
    except Exception:
        pass


def criar_view_investimentos(page: ft.Page, match=None) -> ft.View:
    eh_desktop = not is_mobile_contas_cartoes(page)
    desktop_ctrl_ref: list = [None]
    mobile_ctrl_ref: list = [None]

    # Estado local mutável para reatividade imediata
    estado: dict = {
        "resumo": {},
        "cobertura": {},
        "cofres": [],
        "carregando": True,
        "filtro_cofre_id": None,
    }

    def _set_ctrl_loading(flag: bool, *, atualizar_ui: bool = True) -> None:
        if desktop_ctrl_ref[0] is not None:
            desktop_ctrl_ref[0].set_loading(flag, atualizar_ui=atualizar_ui)
        if mobile_ctrl_ref[0] is not None:
            mobile_ctrl_ref[0].set_loading(flag, atualizar_ui=atualizar_ui)

    # ── Função Central de Carregamento e Reatividade ──────────────────────────
    def carregar_dados(forcar: bool = False):
        from core.periodo import obter_estado_periodo_atual
        est_p = obter_estado_periodo_atual(page)
        d_ini = str(est_p["data_inicio"])[:10]
        d_fim = str(est_p["data_fim"])[:10]

        loop_check = getattr(page, "loop", None)
        eh_loop_ativo = isinstance(loop_check, asyncio.AbstractEventLoop) and loop_check.is_running() and hasattr(page, "run_task")

        if eh_loop_ativo:
            _tok_nav = nav_guard.capturar(page)
            estado["carregando"] = True
            _set_ctrl_loading(True, atualizar_ui=True)

            async def _carregar_inv_async():
                try:
                    res = await asyncio.gather(
                        asyncio.to_thread(db.obter_resumo_investimentos_patrimonio, forcar),
                        asyncio.to_thread(db.obter_cobertura_reserva, d_ini, d_fim),
                        return_exceptions=True,
                    )
                    if not nav_guard.vigente(page, _tok_nav):
                        return  # R8: resposta atrasada de tela anterior
                    dados = res[0] if not isinstance(res[0], Exception) else {}
                    cob = res[1] if not isinstance(res[1], Exception) else {}
                    estado["resumo"] = dados if isinstance(dados, dict) else {}
                    estado["cobertura"] = cob if isinstance(cob, dict) else {}
                    estado["cofres"] = estado["resumo"].get("cofres", [])
                    _renderizar_tudo()
                except Exception as ex:
                    if not nav_guard.vigente(page, _tok_nav):
                        return
                    print(f"[ERRO] carregar_dados investimentos: {_sec.sanitizar_mensagem_log(ex)}")
                    mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao carregar investimentos. Tente novamente."), "erro")
                finally:
                    estado["carregando"] = False
                    if nav_guard.vigente(page, _tok_nav):
                        if desktop_ctrl_ref[0] is not None and desktop_ctrl_ref[0].carregando:
                            desktop_ctrl_ref[0].set_loading(False, atualizar_ui=True)
                        if mobile_ctrl_ref[0] is not None and mobile_ctrl_ref[0].carregando:
                            mobile_ctrl_ref[0].set_loading(False, atualizar_ui=True)

            page.run_task(_carregar_inv_async)
            return

        _tok_sync = nav_guard.capturar(page)
        estado["carregando"] = True
        try:
            if nav_guard.vigente(page, _tok_sync):
                page.update()
        except Exception:
            pass
        try:
            dados = db.obter_resumo_investimentos_patrimonio(forcar_atualizacao=forcar)
            estado["resumo"] = dados if isinstance(dados, dict) else {}
            try:
                cob = db.obter_cobertura_reserva(d_ini, d_fim)
                estado["cobertura"] = cob if isinstance(cob, dict) else {}
            except Exception as ex_cob:
                print(f"[InvestimentosView] Aviso ao carregar cobertura da reserva: {_sec.sanitizar_mensagem_log(ex_cob)}")
                estado["cobertura"] = {}
            estado["cofres"] = estado["resumo"].get("cofres", [])
            _renderizar_tudo()
        except Exception as ex:
            print(f"[ERRO] carregar_dados investimentos: {_sec.sanitizar_mensagem_log(ex)}")
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao carregar investimentos. Tente novamente."), "erro")
        finally:
            estado["carregando"] = False
            if nav_guard.vigente(page, _tok_sync):
                if desktop_ctrl_ref[0] is not None and desktop_ctrl_ref[0].carregando:
                    desktop_ctrl_ref[0].set_loading(False, atualizar_ui=True)
                if mobile_ctrl_ref[0] is not None and mobile_ctrl_ref[0].carregando:
                    mobile_ctrl_ref[0].set_loading(False, atualizar_ui=True)
                try:
                    page.update()
                except Exception:
                    pass

    def _renderizar_tudo():
        res = estado.get("resumo") or {}
        cob = estado.get("cobertura") or {}
        escuro = _eh_tema_escuro_investimentos(page)
        oculto = bool(obter_modo_privacidade(page))
        if desktop_ctrl_ref[0] is not None:
            desktop_ctrl_ref[0].set_data(
                res,
                cob,
                is_dark=escuro,
                ocultar_valores=oculto,
                carregando=False,
                atualizar_ui=True,
            )
            return
        if mobile_ctrl_ref[0] is not None:
            mobile_ctrl_ref[0].set_data(
                res,
                cob,
                is_dark=escuro,
                ocultar_valores=oculto,
                carregando=False,
                atualizar_ui=True,
            )

    def _abrir_modal_ajuda_cobertura(_=None):
        p = _obter_paleta_inv_mobile(_eh_tema_escuro_investimentos(page))
        dlg = ft.AlertDialog(
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.SHIELD_ROUNDED, color=p["primary_text"], size=22),
                    ft.Text(
                        "Cobertura Real de Sobrevivência",
                        size=15,
                        weight=ft.FontWeight.BOLD,
                        color=p["text_primary"],
                    ),
                ],
            ),
            content=ft.Container(
                width=360,
                content=ft.Column(
                    spacing=8,
                    tight=True,
                    controls=[
                        ft.Text(
                            "Calcula quantos meses sua Reserva de Emergência atual (Porquinho) sustenta seu padrão de vida real, com base nos gastos de Contas Fixas + Dia a Dia.",
                            size=12.5,
                            color=p["text_secondary"],
                        ),
                        ft.Text(
                            "• Apenas Meu Custo: considera somente suas despesas individuais.",
                            size=12,
                            color=p["text_primary"],
                        ),
                        ft.Text(
                            "• Custo da Casa (Total): considera as despesas somadas de toda a casa.",
                            size=12,
                            color=p["text_primary"],
                        ),
                        ft.Text(
                            "Faixas de segurança: abaixo de 3 meses (alerta), 3 a 6 meses (atenção) e 6+ meses (blindado).",
                            size=11.5,
                            color=p["text_secondary"],
                        ),
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Entendi", on_click=lambda _: fechar_dialogo(page, dlg)),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, dlg)

    def _mostrar_detalhe_conquista(badge: dict[str, Any]):
        if not isinstance(badge, dict):
            return
        titulo_b = str(badge.get("titulo") or "Conquista")
        desc_b = str(badge.get("descricao") or "").strip()
        atingido_b = bool(badge.get("atingido", False))
        oculto_b = bool(obter_modo_privacidade(page))
        status_b = "★ Conquistado" if atingido_b else f"Meta: {_mascarar_meta_badge_mobile(badge, oculto_b)}"
        msg = f"{titulo_b}: {desc_b} ({status_b})" if desc_b else f"{titulo_b} ({status_b})"
        mostrar_feedback(page, msg, "sucesso" if atingido_b else "info")

    def _confirmar_exclusao_movimentacao(mov_id: str):
        def _executar(_):
            fechar_dialogo(page, dlg)
            try:
                db.excluir_movimentacao_cofre(mov_id)
                _invalidar_caches_investimentos()
                mostrar_feedback(page, "Movimentação excluída e saldos recalculados!", "sucesso")
                carregar_dados(forcar=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao excluir. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Text("Excluir Movimentação?", color=T.TEXT_PRIMARY),
            content=ft.Text("O saldo do cofre será recalculado atomicamente.", color=T.TEXT_MUTED, size=13),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg)),
                ft.FilledButton("Excluir", style=ft.ButtonStyle(bgcolor=T.DESPESA, color=T.TEXT_PRIMARY), on_click=_executar),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, dlg)

    # ── MODAL DE NOVO APORTE ──────────────────────────────────────────────────
    def _abrir_modal_aporte(cofre_alvo: dict | None = None, valor_predefinido: float = 0.0):
        cofres = estado.get("cofres", [])
        if not cofres and isinstance(cofre_alvo, dict):
            cofres = [cofre_alvo]
        if not cofres:
            mostrar_feedback(page, "Nenhum cofre disponível.", "alerta")
            return

        cid_inicial = cofre_alvo["id"] if cofre_alvo else cofres[0]["id"]
        cofre_sel_ref = [next((c for c in cofres if c["id"] == cid_inicial), cofres[0])]

        contas = []
        try:
            contas = db.listar_contas()
        except Exception:
            pass

        txt_valor = ft.TextField(
            label="Valor do Aporte (R$)",
            value=formatar_moeda_input(valor_predefinido) if valor_predefinido > 0 else "",
            hint_text="Ex: 500,00",
            keyboard_type=ft.KeyboardType.NUMBER,
            **T.campo_estilo(),
            autofocus=True,
        )

        dt_sel_ref = [date.today().isoformat()]
        from core.potes import obter_pote_investimento, eh_pote_investimento
        from views.widgets.competencia_pote6_widget import CompetenciaPote6Selector

        seletor_comp_aporte = CompetenciaPote6Selector(
            data_ref=date.today(),
            competencia_inicial=None,
            visible=False,
        )

        def _ao_mudar_data_aporte(nova_dt: date):
            dt_sel_ref[0] = nova_dt.isoformat()
            seletor_comp_aporte.atualizar_data_ref(nova_dt, atualizar_ui=True)

        campo_data_aporte = DatePickerField(
            page=page,
            label="Data do Aporte",
            data_inicial=date.today(),
            on_change=_ao_mudar_data_aporte,
            mostrar_atalhos=True,
            atalhos=("ontem", "hoje"),
            titulo_modal="Data do Aporte",
            compacto=True,
        )

        txt_desc = ft.TextField(
            label="Descrição (Opcional)",
            hint_text="Ex: Aporte da sobra do mês",
            **T.campo_estilo(),
        )

        # Seleção de Cofre (Porquinho vs CDI vs outros)
        def _criar_opcoes_cofres():
            chips = []
            for c in cofres:
                ativo = c["id"] == cofre_sel_ref[0]["id"]
                cor_c = c.get("cor") or COR_PORQUINHO
                chips.append(
                    ft.Container(
                        padding=pad(h=12, v=8),
                        border_radius=10,
                        bgcolor=T.cor_com_opacidade(cor_c, 0.15) if ativo else T.SURFACE_ALT,
                        border=borda(1.2, cor_c if ativo else T.BORDER),
                        ink=True,
                        on_click=lambda _, cf=c: _selecionar_cofre(cf),
                        content=ft.Row(
                            spacing=6,
                            tight=True,
                            controls=[
                                ft.Icon(ft.Icons.SAVINGS_ROUNDED if c["tipo"] == "reserva_emergencia" else ft.Icons.ROCKET_LAUNCH_ROUNDED, color=cor_c, size=15),
                                ft.Text(c["nome"].split("(")[0].strip(), size=12, weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.NORMAL, color=T.TEXT_PRIMARY),
                            ],
                        ),
                    )
                )
            return chips

        row_cofres = ft.Row(spacing=8, wrap=True, controls=_criar_opcoes_cofres())

        def _selecionar_cofre(cf):
            cofre_sel_ref[0] = cf
            row_cofres.controls = _criar_opcoes_cofres()
            row_cofres.update()

        # Debitar da Conta Bancária e vincular a um dos 6 Potes (identificação por posicao == 6)
        potes_disp = []
        try:
            potes_disp = db.listar_potes() or []
        except Exception:
            potes_disp = []
        pote_padrao_id = None
        if potes_disp:
            p_inv = obter_pote_investimento(potes_disp) or potes_disp[0]
            pote_padrao_id = str(p_inv["id"])

        sw_debitar_conta = ft.Switch(value=True, active_color=T.PRIMARY)
        dropdown_conta = ft.Dropdown(
            label="Conta Bancária de Origem *",
            options=[ft.dropdown.Option(str(c["id"]), c["nome"]) for c in contas],
            value=str(contas[0]["id"]) if contas else None,
            visible=True,
            **T.dropdown_estilo(),
        )
        dropdown_pote = ft.Dropdown(
            label="Pote Financeiro (6 Potes) *",
            options=[
                ft.dropdown.Option(str(p["id"]), f"{p.get('nome', 'Pote')} ({p.get('percentual', 0)}%)")
                for p in potes_disp
            ],
            value=pote_padrao_id,
            visible=True,
            **T.dropdown_estilo(),
        )

        def _atualizar_comp_aporte_vis(_=None):
            mostrar = bool(sw_debitar_conta.value) and eh_pote_investimento(dropdown_pote.value, potes_disp)
            seletor_comp_aporte.definir_visivel(mostrar, resetar_se_oculto=True, atualizar_ui=True)

        def _toggle_debitar(_):
            dropdown_conta.visible = sw_debitar_conta.value
            dropdown_pote.visible = sw_debitar_conta.value
            dropdown_conta.update()
            dropdown_pote.update()
            _atualizar_comp_aporte_vis()

        sw_debitar_conta.on_change = _toggle_debitar
        dropdown_pote.on_select = _atualizar_comp_aporte_vis
        seletor_comp_aporte.definir_visivel(
            bool(sw_debitar_conta.value) and eh_pote_investimento(pote_padrao_id, potes_disp),
            resetar_se_oculto=False,
            atualizar_ui=False,
        )

        def _salvar_aporte(_):
            val = parse_moeda_seguro(txt_valor.value)
            if val <= 0:
                mostrar_feedback(page, "Informe um valor válido para o aporte.", "alerta")
                return
            if sw_debitar_conta.value and not dropdown_conta.value:
                mostrar_feedback(page, "Selecione a Conta Bancária de origem.", "alerta")
                return
            if sw_debitar_conta.value and not dropdown_pote.value:
                mostrar_feedback(page, "Selecione o Pote Financeiro (6 Potes).", "alerta")
                return

            comp_sel = (
                seletor_comp_aporte.competencia_mes.isoformat()
                if (sw_debitar_conta.value and seletor_comp_aporte.visible and seletor_comp_aporte.competencia_mes)
                else None
            )
            fechar_dialogo(page, dlg)
            try:
                db.registrar_aporte_cofre(
                    cofre_id=cofre_sel_ref[0]["id"],
                    valor=val,
                    data=dt_sel_ref[0],
                    descricao=txt_desc.value.strip(),
                    conta_origem_id=dropdown_conta.value if sw_debitar_conta.value else None,
                    lancar_no_extrato=sw_debitar_conta.value,
                    pote_id=dropdown_pote.value if sw_debitar_conta.value else None,
                    competencia_mes=comp_sel,
                )
                _invalidar_caches_investimentos()
                mostrar_feedback(page, f"Aporte de {formatar_moeda(val)} registrado com sucesso!", "sucesso")
                carregar_dados(forcar=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao registrar aporte. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.ADD_CIRCLE_ROUNDED, color=T.PRIMARY, size=24),
                    ft.Text("Novo Aporte no Cofre", size=16, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                ],
            ),
            content=ft.Container(
                width=440,
                content=ft.Column(
                    spacing=12,
                    tight=True,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[
                        ft.Text("Escolha o cofre de destino:", size=12, color=T.TEXT_MUTED),
                        row_cofres,
                        txt_valor,
                        campo_data_aporte,
                        txt_desc,
                        ft.Divider(color=T.BORDER, height=1),
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Text("Debitar da conta bancária e consumir Pote?", size=12, color=T.TEXT_PRIMARY),
                                sw_debitar_conta,
                            ],
                        ),
                        dropdown_conta,
                        dropdown_pote,
                        seletor_comp_aporte,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg)),
                T.botao_primario("Confirmar Aporte", on_click=_salvar_aporte),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, dlg)

    # ── MODAL DUPLO: RENDIMENTO DIRETO VS AJUSTE INTELIGENTE ─────────────────
    def _abrir_modal_rendimento_duplo(cofre_alvo: dict):
        aba_ativa_ref = ["saldo_inteligente"]  # Padrão: Opção B (Mais rápida e inteligente)

        saldo_atual_cofre = float(cofre_alvo.get("saldo_atual", 0.0) or 0.0)
        cid = cofre_alvo["id"]
        cor_c = cofre_alvo.get("cor") or COR_CDI

        # ── Componentes Opção B: Ajuste por Saldo Atual (Inteligente) ────────
        txt_saldo_banco = ft.TextField(
            label="Saldo Líquido que está no Banco Hoje (R$)",
            hint_text=f"Ex: {formatar_moeda_input(saldo_atual_cofre + 50)}",
            keyboard_type=ft.KeyboardType.NUMBER,
            **T.campo_estilo(),
            autofocus=True,
        )

        txt_preview_diferenca = ft.Text(
            f"Saldo atual no DemBase: {formatar_moeda(saldo_atual_cofre)}\nDigite o saldo atual do app do seu banco para calcular o rendimento automático.",
            size=12,
            color=T.TEXT_MUTED,
        )

        def _recalcular_preview_diferenca(_):
            val_digitado = parse_moeda_seguro(txt_saldo_banco.value)
            diff = round(val_digitado - saldo_atual_cofre, 2)
            if abs(diff) < 0.005:
                txt_preview_diferenca.value = f"Saldo atual: {formatar_moeda(saldo_atual_cofre)}\nSem alteração no saldo."
                txt_preview_diferenca.color = T.TEXT_MUTED
            elif diff > 0:
                txt_preview_diferenca.value = (
                    f"🎉 Rendimento Identificado: +{formatar_moeda(diff)}!\n"
                    f"O saldo passará de {formatar_moeda(saldo_atual_cofre)} para {formatar_moeda(val_digitado)}."
                )
                txt_preview_diferenca.color = COR_JUROS
            else:
                txt_preview_diferenca.value = (
                    f"⚠️ Saldo digitado é menor (-{formatar_moeda(abs(diff))}).\n"
                    f"Será registrado como ajuste/resgate de saldo."
                )
                txt_preview_diferenca.color = T.WARNING
            txt_preview_diferenca.update()

        txt_saldo_banco.on_change = _recalcular_preview_diferenca

        # ── Componentes Opção A: Lançar Rendimento Direto ─────────────────────
        txt_valor_rendimento = ft.TextField(
            label="Valor que Rendeu (R$)",
            hint_text="Ex: 38,50",
            keyboard_type=ft.KeyboardType.NUMBER,
            **T.campo_estilo(),
        )

        dt_sel_rend_ref = [date.today().isoformat()]
        campo_data_rend = DatePickerField(
            page=page,
            label="Data do Rendimento",
            data_inicial=date.today(),
            on_change=lambda nova_dt: dt_sel_rend_ref.__setitem__(0, nova_dt.isoformat()),
            mostrar_atalhos=True,
            atalhos=("ontem", "hoje"),
            titulo_modal="Data do Rendimento",
            compacto=True,
        )

        txt_desc_rend = ft.TextField(
            label="Descrição (Opcional)",
            hint_text="Ex: Rendimento CDI Novembro",
            **T.campo_estilo(),
        )

        # Alternador Visual de Abas (Opção A vs Opção B)
        container_conteudo_aba = ft.Column(spacing=12)

        def _construir_conteudo_aba():
            if aba_ativa_ref[0] == "saldo_inteligente":
                return ft.Column(
                    spacing=12,
                    controls=[
                        ft.Container(
                            padding=pad(h=12, v=10),
                            bgcolor=T.cor_com_opacidade(COR_JUROS, 0.08),
                            border=borda(1, T.cor_com_opacidade(COR_JUROS, 0.25)),
                            border_radius=10,
                            content=ft.Row(
                                spacing=8,
                                controls=[
                                    ft.Icon(ft.Icons.AUTO_AWESOME_ROUNDED, color=COR_JUROS, size=18),
                                    ft.Text(
                                        "Basta olhar o saldo líquido hoje no app do seu banco e digitar abaixo. "
                                        "O DemBase compara com o saldo anterior e grava os juros ganhos automaticamente!",
                                        size=11.5,
                                        color=T.TEXT_PRIMARY,
                                        expand=True,
                                    ),
                                ],
                            ),
                        ),
                        txt_saldo_banco,
                        txt_preview_diferenca,
                    ],
                )
            else:
                return ft.Column(
                    spacing=12,
                    controls=[
                        ft.Container(
                            padding=pad(h=12, v=10),
                            bgcolor=T.SURFACE_ALT,
                            border=borda(1, T.BORDER),
                            border_radius=10,
                            content=ft.Row(
                                spacing=8,
                                controls=[
                                    ft.Icon(ft.Icons.INFO_OUTLINE_ROUNDED, color=T.INFO, size=18),
                                    ft.Text(
                                        "Informe o valor exato que rendeu no dia ou no fechamento do mês.",
                                        size=11.5,
                                        color=T.TEXT_PRIMARY,
                                        expand=True,
                                    ),
                                ],
                            ),
                        ),
                        txt_valor_rendimento,
                        campo_data_rend,
                        txt_desc_rend,
                    ],
                )

        btn_aba_inteligente = ft.Container()
        btn_aba_direta = ft.Container()

        def _atualizar_botoes_aba():
            ativo_int = aba_ativa_ref[0] == "saldo_inteligente"
            btn_aba_inteligente.bgcolor = T.cor_com_opacidade(COR_JUROS, 0.15) if ativo_int else T.SURFACE_ALT
            btn_aba_inteligente.border = borda(1.2, COR_JUROS if ativo_int else T.BORDER)
            btn_aba_direta.bgcolor = T.cor_com_opacidade(COR_JUROS, 0.15) if not ativo_int else T.SURFACE_ALT
            btn_aba_direta.border = borda(1.2, COR_JUROS if not ativo_int else T.BORDER)

        def _selecionar_aba(aba_nome):
            aba_ativa_ref[0] = aba_nome
            _atualizar_botoes_aba()
            container_conteudo_aba.controls = [_construir_conteudo_aba()]
            dlg.update()

        btn_aba_inteligente = ft.Container(
            expand=True,
            padding=pad(v=8),
            border_radius=10,
            ink=True,
            alignment=ft.Alignment(0, 0),
            on_click=lambda _: _selecionar_aba("saldo_inteligente"),
            content=ft.Text("⚡ Ajuste Inteligente por Saldo", size=12, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
        )
        btn_aba_direta = ft.Container(
            expand=True,
            padding=pad(v=8),
            border_radius=10,
            ink=True,
            alignment=ft.Alignment(0, 0),
            on_click=lambda _: _selecionar_aba("direto"),
            content=ft.Text("✍️ Lançar Rendimento Direto", size=12, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
        )
        _atualizar_botoes_aba()

        container_conteudo_aba.controls = [_construir_conteudo_aba()]

        def _confirmar_rendimento(_):
            fechar_dialogo(page, dlg)
            try:
                if aba_ativa_ref[0] == "saldo_inteligente":
                    novo_s = parse_moeda_seguro(txt_saldo_banco.value)
                    if novo_s <= 0:
                        mostrar_feedback(page, "Informe o saldo atual exibido no banco.", "alerta")
                        return
                    res = db.registrar_ajuste_por_saldo_atual(
                        cofre_id=cid,
                        saldo_digitado=novo_s,
                    )
                    mostrar_feedback(page, res.get("mensagem", "Saldo atualizado!"), "sucesso")
                else:
                    v_rend = parse_moeda_seguro(txt_valor_rendimento.value)
                    if v_rend <= 0:
                        mostrar_feedback(page, "Informe um valor de rendimento válido.", "alerta")
                        return
                    db.registrar_rendimento_direto(
                        cofre_id=cid,
                        valor=v_rend,
                        data=dt_sel_rend_ref[0],
                        descricao=txt_desc_rend.value.strip(),
                    )
                    mostrar_feedback(page, f"Rendimento de {formatar_moeda(v_rend)} registrado com sucesso!", "sucesso")

                _invalidar_caches_investimentos()
                carregar_dados(forcar=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao registrar rendimento. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.TRENDING_UP_ROUNDED, color=COR_JUROS, size=24),
                    ft.Text(f"Atualizar Rendimento · {cofre_alvo['nome']}", size=15, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                ],
            ),
            content=ft.Container(
                width=450,
                content=ft.Column(
                    spacing=12,
                    tight=True,
                    controls=[
                        # Seletor de Opção A vs Opção B
                        ft.Row(spacing=8, controls=[btn_aba_inteligente, btn_aba_direta]),
                        ft.Divider(color=T.BORDER, height=1),
                        container_conteudo_aba,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg)),
                T.botao_primario("Confirmar Atualização", on_click=_confirmar_rendimento),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, dlg)

    # ── MODAL DE RESGATE ──────────────────────────────────────────────────────
    def _abrir_modal_resgate(cofre_alvo: dict):
        cid = cofre_alvo["id"]
        saldo_disp = float(cofre_alvo.get("saldo_atual", 0.0) or 0.0)
        if saldo_disp <= 0:
            mostrar_feedback(page, "Este cofre não possui saldo disponível para resgate.", "alerta")
            return

        contas = []
        try:
            contas = db.listar_contas()
        except Exception:
            pass

        txt_valor_resg = ft.TextField(
            label=f"Valor a Resgatar (Máx: {formatar_moeda(saldo_disp)})",
            hint_text=f"Ex: {formatar_moeda_input(saldo_disp)}",
            keyboard_type=ft.KeyboardType.NUMBER,
            **T.campo_estilo(),
            autofocus=True,
        )

        dt_sel_resg_ref = [date.today().isoformat()]
        campo_data_resg = DatePickerField(
            page=page,
            label="Data do Resgate",
            data_inicial=date.today(),
            on_change=lambda nova_dt: dt_sel_resg_ref.__setitem__(0, nova_dt.isoformat()),
            mostrar_atalhos=True,
            atalhos=("ontem", "hoje"),
            titulo_modal="Data do Resgate",
            compacto=True,
        )

        sw_creditar_conta = ft.Switch(value=False, active_color=T.PRIMARY)
        dropdown_conta_resg = ft.Dropdown(
            label="Conta Bancária de Destino",
            options=[ft.dropdown.Option(str(c["id"]), c["nome"]) for c in contas],
            value=str(contas[0]["id"]) if contas else None,
            visible=False,
            **T.dropdown_estilo(),
        )

        def _toggle_creditar(_):
            dropdown_conta_resg.visible = sw_creditar_conta.value
            dropdown_conta_resg.update()

        sw_creditar_conta.on_change = _toggle_creditar

        def _executar_resgate(_):
            val = parse_moeda_seguro(txt_valor_resg.value)
            if val <= 0:
                mostrar_feedback(page, "Informe um valor válido para resgate.", "alerta")
                return
            if val > (saldo_disp + 0.005):
                mostrar_feedback(page, f"Valor excede o saldo disponível ({formatar_moeda(saldo_disp)}).", "erro")
                return

            fechar_dialogo(page, dlg)
            try:
                db.registrar_resgate_cofre(
                    cofre_id=cid,
                    valor=val,
                    data=dt_sel_resg_ref[0],
                    conta_destino_id=dropdown_conta_resg.value if sw_creditar_conta.value else None,
                    lancar_no_extrato=sw_creditar_conta.value,
                )
                _invalidar_caches_investimentos()
                mostrar_feedback(page, f"Resgate de {formatar_moeda(val)} realizado com sucesso!", "sucesso")
                carregar_dados(forcar=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao realizar resgate. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.CALL_RECEIVED_ROUNDED, color=T.WARNING, size=24),
                    ft.Text(f"Resgatar · {cofre_alvo['nome']}", size=16, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                ],
            ),
            content=ft.Container(
                width=420,
                content=ft.Column(
                    spacing=12,
                    tight=True,
                    controls=[
                        ft.Text(f"Saldo atual disponível: {formatar_moeda(saldo_disp)}", size=12, color=T.TEXT_MUTED),
                        txt_valor_resg,
                        campo_data_resg,
                        ft.Divider(color=T.BORDER, height=1),
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Text("Creditar em conta bancária?", size=12, color=T.TEXT_PRIMARY),
                                sw_creditar_conta,
                            ],
                        ),
                        dropdown_conta_resg,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg)),
                T.botao_primario("Confirmar Resgate", on_click=_executar_resgate),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, dlg)

    # ── MODAL DE EDITAR META DA RESERVA ───────────────────────────────────────
    def _abrir_modal_editar_meta(cofre_alvo: dict):
        cid = cofre_alvo["id"]
        meta_atual = float(cofre_alvo.get("meta_valor", 0.0) or 0.0)

        txt_meta = ft.TextField(
            label="Meta da Reserva de Emergência (R$)",
            value=formatar_moeda_input(meta_atual),
            keyboard_type=ft.KeyboardType.NUMBER,
            **T.campo_estilo(),
            autofocus=True,
        )

        def _salvar_meta(_):
            n_meta = parse_moeda_seguro(txt_meta.value)
            fechar_dialogo(page, dlg)
            try:
                db.atualizar_cofre_investimento(cid, {"meta_valor": n_meta})
                _invalidar_caches_investimentos()
                mostrar_feedback(page, f"Meta atualizada para {formatar_moeda(n_meta)}!", "sucesso")
                carregar_dados(forcar=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao atualizar meta. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.TRACK_CHANGES_ROUNDED, color=COR_PORQUINHO, size=24),
                    ft.Text("Meta da Reserva de Emergência", size=15, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                ],
            ),
            content=ft.Container(
                width=380,
                content=ft.Column(
                    spacing=10,
                    tight=True,
                    controls=[
                        ft.Text("Defina o valor alvo que você deseja atingir para sua segurança total (ex: 6 meses do seu custo de vida).", size=12, color=T.TEXT_MUTED),
                        txt_meta,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg)),
                T.botao_primario("Salvar Meta", on_click=_salvar_meta),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, dlg)

    # ── MODAL DE CONFIGURAÇÃO DO CDI ──────────────────────────────────────────
    def _abrir_modal_config_cdi(_=None):
        res = estado.get("resumo") or {}
        cdi_atual = float(res.get("taxa_cdi_anual", 10.75) or 10.75)

        txt_cdi = ft.TextField(
            label="Taxa CDI Anual Vigente (% a.a.)",
            value=f"{cdi_atual:.2f}".replace(".", ","),
            hint_text="Ex: 10,75",
            keyboard_type=ft.KeyboardType.NUMBER,
            **T.campo_estilo(),
            autofocus=True,
        )

        def _salvar_cdi(_):
            s_val = txt_cdi.value.replace("%", "").strip()
            val_cdi = parse_moeda_seguro(s_val)
            if val_cdi <= 0 or val_cdi > 100:
                mostrar_feedback(page, "Informe uma taxa CDI válida entre 1% e 50%.", "alerta")
                return

            fechar_dialogo(page, dlg)
            try:
                db.salvar_config_taxa_cdi(val_cdi)
                _invalidar_caches_investimentos()
                mostrar_feedback(page, f"Taxa CDI definida em {val_cdi:.2f}% a.a.!", "sucesso")
                carregar_dados(forcar=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar CDI. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.SETTINGS_ROUNDED, color=COR_RENDA_PAS, size=24),
                    ft.Text("Configurar Taxa do CDI", size=16, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                ],
            ),
            content=ft.Container(
                width=380,
                content=ft.Column(
                    spacing=10,
                    tight=True,
                    controls=[
                        ft.Text(
                            "O DemBase utiliza a taxa CDI anual para projetar os rendimentos passivos diários e mensais do seu patrimônio acumulado.",
                            size=12,
                            color=T.TEXT_MUTED,
                        ),
                        txt_cdi,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg)),
                T.botao_primario("Salvar Taxa", on_click=_salvar_cdi),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, dlg)

    # ── Montagem do Layout (Desktop >= 1024px vs Mobile < 1024px Stitch) ──────
    if eh_desktop:
        desktop_ctrl = construir_investimentos_desktop(
            page,
            is_dark=_eh_tema_escuro_investimentos(page),
            ocultar_valores=bool(obter_modo_privacidade(page)),
            on_refresh=lambda *_: carregar_dados(forcar=True),
            on_config_cdi=lambda *_: _abrir_modal_config_cdi(),
            on_novo_aporte=lambda *_: _abrir_modal_aporte(),
            on_editar_meta=lambda cf: _abrir_modal_editar_meta(cf),
            on_aportar_cofre=lambda cf: _abrir_modal_aporte(cofre_alvo=cf),
            on_rendimento_cofre=lambda cf: _abrir_modal_rendimento_duplo(cf),
            on_resgatar_cofre=lambda cf: _abrir_modal_resgate(cf),
            on_excluir_movimentacao=lambda mov_id: _confirmar_exclusao_movimentacao(mov_id),
        )
        desktop_ctrl_ref[0] = desktop_ctrl
        conteudo_final: ft.Control = desktop_ctrl.root
    else:
        mobile_ctrl = construir_investimentos_mobile(
            page,
            is_dark=_eh_tema_escuro_investimentos(page),
            ocultar_valores=bool(obter_modo_privacidade(page)),
            on_refresh=lambda *_: carregar_dados(forcar=True),
            on_config_cdi=lambda *_: _abrir_modal_config_cdi(),
            on_novo_aporte=lambda *_: _abrir_modal_aporte(),
            on_editar_meta=lambda cf: _abrir_modal_editar_meta(cf),
            on_aportar_cofre=lambda cf: _abrir_modal_aporte(cofre_alvo=cf),
            on_rendimento_cofre=lambda cf: _abrir_modal_rendimento_duplo(cf),
            on_resgatar_cofre=lambda cf: _abrir_modal_resgate(cf),
            on_excluir_movimentacao=lambda mov_id: _confirmar_exclusao_movimentacao(mov_id),
            on_help_cobertura=lambda *_: _abrir_modal_ajuda_cobertura(),
            on_badge_click=lambda bd: _mostrar_detalhe_conquista(bd),
        )
        mobile_ctrl_ref[0] = mobile_ctrl
        conteudo_final = mobile_ctrl.root

    def _on_privacy_change_inv(novo_oculto: bool | None = None):
        oculto_val = (
            bool(obter_modo_privacidade(page))
            if novo_oculto is None
            else bool(novo_oculto)
        )
        if desktop_ctrl_ref[0] is not None:
            desktop_ctrl_ref[0].set_privacidade(oculto_val, atualizar_ui=True)
        if mobile_ctrl_ref[0] is not None:
            mobile_ctrl_ref[0].set_privacidade(oculto_val, atualizar_ui=True)

    # Carregamento inicial dos dados do cofre
    try:
        carregar_dados(forcar=False)
    except Exception as ex:
        print(f"[AVISO] Carregamento inicial investimentos: {_sec.sanitizar_mensagem_log(ex)}")

    view = criar_shell(
        page=page,
        rota_ativa=ROTA_INVESTIMENTOS,
        titulo="Investimentos",
        conteudo=conteudo_final,
        mostrar_voltar=False,
        on_mes_ano_change=lambda *_: carregar_dados(forcar=True),
        on_periodo_change=lambda *_: carregar_dados(forcar=True),
        on_lancamento_saved=lambda *_: carregar_dados(forcar=True),
        on_perfil_change=lambda *_: carregar_dados(forcar=True),
        on_privacy_change=_on_privacy_change_inv,
        on_refresh=lambda *_: carregar_dados(forcar=True),
        on_novo_aporte_click=lambda *_: _abrir_modal_aporte(),
    )

    # Alternância limpa Mobile (<1024px) <-> Desktop (>=1024px) em resize
    _tok_view = nav_guard.capturar(page)
    _prev_on_resize = getattr(page, "on_resize", None)

    def _on_resize_investimentos(e=None) -> None:
        if callable(_prev_on_resize):
            try:
                _prev_on_resize(e)
            except Exception:
                pass
        if nav_guard.vigente(page, _tok_view) and ((not is_mobile_contas_cartoes(page)) != eh_desktop):
            fn_reb = getattr(page, "_reconstruir_rota", None)
            if callable(fn_reb):
                try:
                    fn_reb(forcar_rebuild=True)
                except Exception:
                    pass

    try:
        page.on_resize = _on_resize_investimentos
    except Exception:
        pass

    if eh_desktop and desktop_ctrl_ref[0] is not None:
        view._investimentos_desktop_controller = desktop_ctrl_ref[0]
        view._investimentos_desktop_actions = {
            "refresh": lambda *_: carregar_dados(forcar=True),
            "config_cdi": _abrir_modal_config_cdi,
            "novo_aporte": lambda *_: _abrir_modal_aporte(),
            "editar_meta": _abrir_modal_editar_meta,
            "aportar_cofre": lambda cf: _abrir_modal_aporte(cofre_alvo=cf),
            "rendimento_cofre": _abrir_modal_rendimento_duplo,
            "resgatar_cofre": _abrir_modal_resgate,
            "excluir_movimentacao": _confirmar_exclusao_movimentacao,
            "carregar_dados": carregar_dados,
            "privacy": _on_privacy_change_inv,
        }
    elif (not eh_desktop) and mobile_ctrl_ref[0] is not None:
        view._investimentos_mobile_controller = mobile_ctrl_ref[0]
        view._investimentos_mobile_actions = {
            "refresh": lambda *_: carregar_dados(forcar=True),
            "config_cdi": _abrir_modal_config_cdi,
            "novo_aporte": lambda *_: _abrir_modal_aporte(),
            "editar_meta": _abrir_modal_editar_meta,
            "aportar_cofre": lambda cf: _abrir_modal_aporte(cofre_alvo=cf),
            "rendimento_cofre": _abrir_modal_rendimento_duplo,
            "resgatar_cofre": _abrir_modal_resgate,
            "excluir_movimentacao": _confirmar_exclusao_movimentacao,
            "help_cobertura": _abrir_modal_ajuda_cobertura,
            "badge_click": _mostrar_detalhe_conquista,
            "carregar_dados": carregar_dados,
            "privacy": _on_privacy_change_inv,
        }
    return view



# =============================================================================
# MODAL DE APORTE DA SOBRA DO CAIXA LIVRE (INTEGRAÇÃO COM O DASHBOARD)
# =============================================================================

def abrir_modal_aporte_sobra_dashboard(
    page: ft.Page,
    valor_sugerido: float = 0.0,
    on_saved: callable = None,
):
    """
    Modal de Aporte da Sobra do Caixa Livre integrado com o Dashboard.
    Puxa o valor sugerido (ex: 70% da sobra destinada a investimento) e
    permite ao usuário alocar de forma prática e imediata entre o Porquinho
    (Reserva de Emergência) e a Renda Fixa (102% CDI).
    """
    cofres = db.listar_cofres_investimento()
    porquinho = next((c for c in cofres if c.get("tipo") == "reserva_emergencia"), None)
    cdi_cofre = next((c for c in cofres if c.get("tipo") == "renda_fixa"), None)

    if not porquinho or not cdi_cofre:
        db.garantir_cofres_padrao()
        cofres = db.listar_cofres_investimento(forcar_atualizacao=True)
        porquinho = next((c for c in cofres if c.get("tipo") == "reserva_emergencia"), cofres[0] if cofres else None)
        cdi_cofre = next((c for c in cofres if c.get("tipo") == "renda_fixa"), cofres[-1] if cofres else None)

    val_base = max(0.0, round(float(valor_sugerido or 0.0), 2))

    if porquinho and porquinho.get("meta_valor", 0) > 0 and porquinho.get("saldo_atual", 0) >= porquinho.get("meta_valor", 0):
        val_inicial_porquinho = 0.0
        val_inicial_cdi = val_base
    else:
        val_inicial_porquinho = round(val_base * 0.5, 2)
        val_inicial_cdi = round(val_base - val_inicial_porquinho, 2)

    txt_valor_total = ft.TextField(
        label="Valor Total a Guardar/Investir (R$)",
        value=formatar_moeda_input(val_base) if val_base > 0 else "",
        hint_text="Ex: 500,00",
        keyboard_type=ft.KeyboardType.NUMBER,
        **T.campo_estilo(),
    )

    txt_val_porquinho = ft.TextField(
        label="Para o Porquinho (Reserva de Emergência)",
        value=formatar_moeda_input(val_inicial_porquinho),
        hint_text="R$ 0,00",
        keyboard_type=ft.KeyboardType.NUMBER,
        **T.campo_estilo(),
    )

    txt_val_cdi = ft.TextField(
        label="Para a Renda Fixa (102% do CDI)",
        value=formatar_moeda_input(val_inicial_cdi),
        hint_text="R$ 0,00",
        keyboard_type=ft.KeyboardType.NUMBER,
        **T.campo_estilo(),
    )

    txt_conferencia = ft.Text(
        f"Total alocado: {formatar_moeda(val_base)}",
        size=12,
        color=T.PRIMARY,
        weight=ft.FontWeight.W_600,
    )

    def _conferir_soma(_=None):
        vp = parse_moeda_seguro(txt_val_porquinho.value)
        vc = parse_moeda_seguro(txt_val_cdi.value)
        soma = round(vp + vc, 2)
        v_tot = parse_moeda_seguro(txt_valor_total.value)
        diff = round(v_tot - soma, 2)
        if abs(diff) < 0.005:
            txt_conferencia.value = f"✓ Perfeito! 100% da sobra distribuída ({formatar_moeda(soma)})."
            txt_conferencia.color = T.PRIMARY
        elif diff > 0:
            txt_conferencia.value = f"Ainda falta distribuir {formatar_moeda(diff)} da sobra."
            txt_conferencia.color = T.WARNING
        else:
            txt_conferencia.value = f"Distribuição ultrapassou a sobra em {formatar_moeda(abs(diff))}."
            txt_conferencia.color = T.DESPESA
        try:
            txt_conferencia.update()
        except Exception:
            pass

    txt_val_porquinho.on_change = _conferir_soma
    txt_val_cdi.on_change = _conferir_soma

    def _ao_mudar_total(_):
        vt = parse_moeda_seguro(txt_valor_total.value)
        p1 = round(vt * 0.5, 2)
        p2 = round(vt - p1, 2)
        txt_val_porquinho.value = formatar_moeda_input(p1)
        txt_val_cdi.value = formatar_moeda_input(p2)
        txt_val_porquinho.update()
        txt_val_cdi.update()
        _conferir_soma()

    txt_valor_total.on_change = _ao_mudar_total

    def _aplicar_proporcao(pct_porquinho: float):
        vt = parse_moeda_seguro(txt_valor_total.value)
        if vt <= 0:
            return
        vp = round(vt * (pct_porquinho / 100.0), 2)
        vc = round(vt - vp, 2)
        txt_val_porquinho.value = formatar_moeda_input(vp)
        txt_val_cdi.value = formatar_moeda_input(vc)
        txt_val_porquinho.update()
        txt_val_cdi.update()
        _conferir_soma()

    btn_50_50 = ft.Container(
        padding=pad(h=8, v=6),
        bgcolor=T.SURFACE_ALT,
        border=borda(1, T.BORDER),
        border_radius=8,
        ink=True,
        on_click=lambda _: _aplicar_proporcao(50.0),
        content=ft.Text("50% / 50%", size=11, color=T.TEXT_PRIMARY, weight=ft.FontWeight.W_600),
    )
    btn_100_cdi = ft.Container(
        padding=pad(h=8, v=6),
        bgcolor=T.SURFACE_ALT,
        border=borda(1, T.BORDER),
        border_radius=8,
        ink=True,
        on_click=lambda _: _aplicar_proporcao(0.0),
        content=ft.Text("100% CDI", size=11, color=COR_CDI, weight=ft.FontWeight.W_600),
    )
    btn_100_porq = ft.Container(
        padding=pad(h=8, v=6),
        bgcolor=T.SURFACE_ALT,
        border=borda(1, T.BORDER),
        border_radius=8,
        ink=True,
        on_click=lambda _: _aplicar_proporcao(100.0),
        content=ft.Text("100% Porquinho", size=11, color=COR_PORQUINHO, weight=ft.FontWeight.W_600),
    )

    contas = []
    try:
        contas = db.listar_contas()
    except Exception:
        pass

    from core.potes import obter_pote_investimento, eh_pote_investimento
    from views.widgets.competencia_pote6_widget import CompetenciaPote6Selector

    potes_disp = []
    try:
        potes_disp = db.listar_potes() or []
    except Exception:
        potes_disp = []
    pote_padrao_id = None
    if potes_disp:
        p_inv = obter_pote_investimento(potes_disp) or potes_disp[0]
        pote_padrao_id = str(p_inv["id"])

    seletor_comp_sobra = CompetenciaPote6Selector(
        data_ref=date.today(),
        competencia_inicial=None,
        visible=False,
    )

    sw_debitar = ft.Switch(value=False, active_color=T.PRIMARY)
    dropdown_c = ft.Dropdown(
        label="Debitar da Conta Bancária",
        options=[ft.dropdown.Option(str(c["id"]), c["nome"]) for c in contas],
        value=str(contas[0]["id"]) if contas else None,
        visible=False,
        **T.dropdown_estilo(),
    )
    dropdown_pote_sobra = ft.Dropdown(
        label="Pote Financeiro (6 Potes)",
        options=[
            ft.dropdown.Option(str(p["id"]), f"{p.get('nome', 'Pote')} ({p.get('percentual', 0)}%)")
            for p in potes_disp
        ],
        value=pote_padrao_id,
        visible=False,
        **T.dropdown_estilo(),
    )

    def _atualizar_comp_sobra_vis(_=None):
        mostrar = bool(sw_debitar.value) and eh_pote_investimento(dropdown_pote_sobra.value, potes_disp)
        seletor_comp_sobra.definir_visivel(mostrar, resetar_se_oculto=True, atualizar_ui=True)

    def _toggle_deb(_):
        dropdown_c.visible = sw_debitar.value
        dropdown_pote_sobra.visible = sw_debitar.value
        dropdown_c.update()
        dropdown_pote_sobra.update()
        _atualizar_comp_sobra_vis()
    sw_debitar.on_change = _toggle_deb
    dropdown_pote_sobra.on_select = _atualizar_comp_sobra_vis

    def _salvar(_):
        vp = parse_moeda_seguro(txt_val_porquinho.value)
        vc = parse_moeda_seguro(txt_val_cdi.value)
        if vp <= 0 and vc <= 0:
            mostrar_feedback(page, "Defina ao menos um valor para o Porquinho ou Renda Fixa.", "alerta")
            return

        comp_sel = (
            seletor_comp_sobra.competencia_mes.isoformat()
            if (sw_debitar.value and seletor_comp_sobra.visible and seletor_comp_sobra.competencia_mes)
            else None
        )
        fechar_dialogo(page, dlg)
        try:
            dt_hoje = date.today().isoformat()
            conta_id = dropdown_c.value if sw_debitar.value else None
            pote_id_sel = dropdown_pote_sobra.value if sw_debitar.value else None
            deb = sw_debitar.value

            msgs = []
            if vp > 0 and porquinho:
                db.registrar_aporte_cofre(
                    cofre_id=porquinho["id"],
                    valor=vp,
                    data=dt_hoje,
                    descricao="Aporte Sobra: Porquinho",
                    conta_origem_id=conta_id,
                    lancar_no_extrato=deb,
                    pote_id=pote_id_sel,
                    competencia_mes=comp_sel,
                )
                msgs.append(f"{formatar_moeda(vp)} no Porquinho")

            if vc > 0 and cdi_cofre:
                db.registrar_aporte_cofre(
                    cofre_id=cdi_cofre["id"],
                    valor=vc,
                    data=dt_hoje,
                    descricao="Aporte Sobra: 102% CDI",
                    conta_origem_id=conta_id,
                    lancar_no_extrato=deb,
                    pote_id=pote_id_sel,
                    competencia_mes=comp_sel,
                )
                msgs.append(f"{formatar_moeda(vc)} no 102% CDI")

            mostrar_feedback(page, f"🎉 Aporte realizado com sucesso: {' e '.join(msgs)}!", "sucesso")
            if callable(on_saved):
                on_saved()
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao realizar aporte da sobra. Tente novamente."), "erro")

    dlg = ft.AlertDialog(
        title=ft.Row(
            spacing=8,
            controls=[
                ft.Icon(ft.Icons.SAVINGS_ROUNDED, color=T.PRIMARY, size=24),
                ft.Text("Separar & Investir a Sobra do Caixa", size=16, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
            ],
        ),
        content=ft.Container(
            width=460,
            content=ft.Column(
                spacing=12,
                tight=True,
                scroll=ft.ScrollMode.AUTO,
                controls=[
                    ft.Text(
                        "Distribua o valor separado da sua sobra entre sua Reserva de Emergência e sua Renda Fixa 102% CDI.",
                        size=12,
                        color=T.TEXT_MUTED,
                    ),
                    txt_valor_total,
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text("Divisão rápida:", size=11, color=T.TEXT_MUTED),
                            ft.Row(spacing=6, controls=[btn_50_50, btn_100_cdi, btn_100_porq]),
                        ],
                    ),
                    txt_val_porquinho,
                    txt_val_cdi,
                    txt_conferencia,
                    ft.Divider(color=T.BORDER, height=1),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Debitar da conta bancária?", size=12, color=T.TEXT_PRIMARY),
                            sw_debitar,
                        ],
                    ),
                    dropdown_c,
                    dropdown_pote_sobra,
                    seletor_comp_sobra,
                ],
            ),
        ),
        actions=[
            ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg)),
            T.botao_primario("Confirmar e Guardar", on_click=_salvar),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    abrir_dialogo(page, dlg)
