"""
=============================================================================
DemBase v3 — views/widgets/investimentos_desktop.py  (Flet 1.0.1)
Tela dedicada "Investimentos" Desktop (`width >= 1024px`, Dark & Light Mode),
fiel aos protótipos Stitch Desktop e à paridade visual com Início,
Contas & Cartões, DemBoxes e Plano de Ondas Desktop:

  1. Barra de Subtítulo + Ações em 1 linha limpa (`data="inv_header_bar"`):
     - Subtítulo discreto à esquerda
     - Botões à direita: `↻` (recarregar), `CDI XX,XX% a.a.` (config CDI) e
       `+ Novo Aporte` (primário verde esmeralda)
  2. Linha de 4 KPIs Executivos (100% opaco via `T.build_kpi_subtle_gradient`):
     - Patrimônio Acumulado
     - Meu Suor (Aportado) + barra fina de proporção Suor (índigo) vs. Juros (verde)
     - Juros Compostos (Lucro)
     - Máquina de Renda Passiva
  3. Seção "Meus Ativos no Cofre" (grade 2 colunas 50%/50%):
     - Cards limpos sem borda neon nem sub-caixas pesadas, degradê suave
       100% opaco no topo via `T.blend_hex`, barra de meta + lápis clicável,
       cobertura real de sobrevivência na Reserva de Emergência e 3 botões
       compactos (`+ Aportar`, `↗ Rendimento / Saldo`, `↙ Resgatar`)
  4. Seção de Gráficos Lado a Lado (delegada para `investimentos_charts_desktop`)
  5. Seção "Conquistas e Marcos Patrimoniais" (1 linha compacta com 6 medalhas)
  6. Seção "Histórico Recente de Movimentações" (card único com divisores 1px)

Blindagem Flet 1.0.1 Anti-Gray-Box:
  - ZERO `expand` em filhos diretos de `Row(wrap=True)` ou `Column(wrap=True)`.
  - ZERO `expand=True` vertical dentro de ancestrais com `scroll`.
  - Todos os `expand` numéricos são estritamente `int >= 1`.
  - ZERO `with_opacity` em `LinearGradient` (somente hex `#RRGGBB` 100% opaco
    via `T.build_kpi_subtle_gradient` e `T.blend_hex`).
  - ZERO `None` em `controls=[...]` e ZERO literais hex de 8 dígitos.
  - `ProgressBar.value` sempre clampado em `[0.0, 1.0]` com guarda `math.isfinite`.
  - Proteção total contra `ZeroDivisionError` e valores negativos / `NaN` / `Inf`.
=============================================================================
"""
from __future__ import annotations

import inspect
import math
from typing import Any, Callable

import flet as ft

from core import theme as T
from core.constants import formatar_data_br, formatar_moeda
from core.theme import (
    RADIUS_FULL,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    borda,
    pad,
)
from views.widgets.investimentos_charts_desktop import construir_secao_graficos_desktop


PRIVACY_MASK = "R$ •••"
_CENT = 0.005
_KPI_CARD_HEIGHT = 128

_MAPA_ICONES_BADGE: dict[str, Any] = {
    "emoji_events": ft.Icons.EMOJI_EVENTS_ROUNDED,
    "military_tech": ft.Icons.MILITARY_TECH_ROUNDED,
    "shield": ft.Icons.SHIELD_ROUNDED,
    "workspace_premium": ft.Icons.WORKSPACE_PREMIUM_ROUNDED,
    "local_fire_department": ft.Icons.LOCAL_FIRE_DEPARTMENT_ROUNDED,
    "auto_awesome": ft.Icons.AUTO_AWESOME_ROUNDED,
}

_DEFAULT_BADGES_VAZIO: tuple[dict[str, Any], ...] = (
    {
        "id": "primeiro_passo",
        "titulo": "Primeiro Tijolo",
        "descricao": "Primeiro aporte realizado no cofre.",
        "icone": "emoji_events",
        "atingido": False,
        "meta_label": "1º Aporte",
        "progresso": 0.0,
    },
    {
        "id": "mil_reais",
        "titulo": "Reserva Inicial",
        "descricao": "Atingiu R$ 1.000,00 de patrimônio.",
        "icone": "military_tech",
        "atingido": False,
        "meta_label": "R$ 1.000",
        "progresso": 0.0,
    },
    {
        "id": "cinco_mil",
        "titulo": "Clube dos 5K",
        "descricao": "Acumulou R$ 5.000,00 de patrimônio.",
        "icone": "shield",
        "atingido": False,
        "meta_label": "R$ 5.000",
        "progresso": 0.0,
    },
    {
        "id": "dez_mil",
        "titulo": "Fortaleza 10K",
        "descricao": "Alcançou R$ 10.000,00 no cofre.",
        "icone": "workspace_premium",
        "atingido": False,
        "meta_label": "R$ 10.000",
        "progresso": 0.0,
    },
    {
        "id": "constancia",
        "titulo": "Constância Lendária",
        "descricao": "Aportou em 3 ou mais meses recentes.",
        "icone": "local_fire_department",
        "atingido": False,
        "meta_label": "0/3 Meses",
        "progresso": 0.0,
    },
    {
        "id": "renda_ativa",
        "titulo": "Máquina Ligada",
        "descricao": "Ganhou mais de R$ 50,00 só com juros.",
        "icone": "auto_awesome",
        "atingido": False,
        "meta_label": "R$ 0 / R$ 50",
        "progresso": 0.0,
    },
)


# =============================================================================
# HELPERS PUROS (SANITIZAÇÃO, FORMATAÇÃO, PRIVACIDADE, CALLBACKS E PALETA)
# =============================================================================
def _f(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or isinstance(val, bool):
            return default
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _clamp01(val: Any) -> float:
    return max(0.0, min(1.0, _f(val, 0.0)))


def _fmt_brl(val: Any, *, ocultar: bool = False) -> str:
    if ocultar:
        return PRIVACY_MASK
    num = round(_f(val, 0.0), 2)
    if num < -_CENT:
        return f"-{formatar_moeda(abs(num))}"
    if abs(num) <= _CENT:
        return formatar_moeda(0.0)
    return formatar_moeda(num)


def _fmt_pct(val: Any, *, casas: int = 2, sinal: bool = True) -> str:
    num = _f(val, 0.0)
    if abs(num) < 1e-9:
        num = 0.0
    if sinal and num >= 0.0:
        return f"+{num:.{casas}f}%".replace(".", ",")
    return f"{num:.{casas}f}%".replace(".", ",")


def _fmt_taxa_cdi(taxa: Any) -> str:
    num = _f(taxa, 10.75)
    return f"{num:.2f}%".replace(".", ",")


def _fmt_data_segura(raw: Any) -> str:
    if not raw:
        return ""
    try:
        return formatar_data_br(raw)
    except Exception:
        return str(raw).strip()[:10]


def _invocar_com_evento(cb: Callable | None, e: Any) -> None:
    """Invoca callback de evento `cb(e)` (com suporte transparente a lambdas sem args)."""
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


def _invocar_com_arg(cb: Callable | None, arg: Any) -> None:
    if callable(cb):
        cb(arg)


def _obter_paleta_inv_desktop(is_dark: bool) -> dict[str, Any]:
    """Tokens exatos dos protótipos Stitch Desktop Dark & Light Mode."""
    if is_dark:
        return {
            "is_dark": True,
            "bg": "#0B0F17",
            "card_bg": "#141B26",
            "card_high": "#1C2534",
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
            "on_primary_container": "#34D399",
            "indigo_accent": "#6366F1",
            "indigo_text": "#818CF8",
            "indigo_bar": "#6366F1",
            "indigo_container": T.cor_com_opacidade("#6366F1", 0.15),
            "cyan_accent": "#0EA5E9",
            "cyan_text": "#38BDF8",
            "cyan_bar": "#06B6D4",
            "cyan_container": T.cor_com_opacidade("#38BDF8", 0.15),
            "secondary": "#F59E0B",
            "secondary_text": "#FBBF24",
            "secondary_container": "#2A1F0D",
            "on_secondary_container": "#FBBF24",
            "amber_border": "#B45309",
            "track_bg": "#1C2534",
            "btn_primary_bg": "#10B981",
            "btn_primary_fg": "#052E1E",
            "btn_sec_bg": "#1C2534",
            "btn_sec_border": "#222D3D",
            "btn_sec_fg": "#F3F4F6",
            "btn_sec_icon": "#34D399",
            "btn_resg_bg": T.cor_com_opacidade("#2A1F0D", 0.85),
            "btn_resg_border": T.cor_com_opacidade("#F59E0B", 0.30),
            "btn_resg_fg": "#FBBF24",
            "resg_icon": "#FBBF24",
            "error": "#EF4444",
        }

    return {
        "is_dark": False,
        "bg": "#F4F6F9",
        "card_bg": "#FFFFFF",
        "card_high": "#F1F5F9",
        "border": "#E5E7EB",
        "border_variant": "#CBD5E1",
        "text_primary": "#0F172A",
        "text_secondary": "#475569",
        "text_muted": "#64748B",
        "primary": "#059669",
        "primary_accent": "#047857",
        "primary_text": "#047857",
        "on_primary": "#FFFFFF",
        "primary_container": "#ECFDF5",
        "on_primary_container": "#047857",
        "indigo_accent": "#4F46E5",
        "indigo_text": "#4F46E5",
        "indigo_bar": "#4F46E5",
        "indigo_container": "#EEF2FF",
        "cyan_accent": "#0284C7",
        "cyan_text": "#0369A1",
        "cyan_bar": "#0369A1",
        "cyan_container": "#E0F2FE",
        "secondary": "#D97706",
        "secondary_text": "#B45309",
        "secondary_container": "#FEF3C7",
        "on_secondary_container": "#92400E",
        "amber_border": "#FCD34D",
        "track_bg": "#E5E7EB",
        "btn_primary_bg": "#047857",
        "btn_primary_fg": "#FFFFFF",
        "btn_sec_bg": "#F8FAFC",
        "btn_sec_border": "#E5E7EB",
        "btn_sec_fg": "#0F172A",
        "btn_sec_icon": "#047857",
        "btn_resg_bg": "#FEF3C7",
        "btn_resg_border": "#FCD34D",
        "btn_resg_fg": "#92400E",
        "resg_icon": "#92400E",
        "error": "#DC2626",
    }


def _build_opaque_top_gradient(
    accent_hex: str,
    *,
    is_dark: bool,
    ratio: float = 0.055,
    mid_stop: float = 0.36,
) -> ft.LinearGradient:
    """
    Constrói `ft.LinearGradient` vertical 100% opaco (`#RRGGBB`, 7 chars)
    via `T.blend_hex` — ZERO `with_opacity` em gradientes.
    """
    surface = "#141B26" if is_dark else "#FFFFFF"
    r = max(0.0, min(1.0, _f(ratio, 0.055)))
    stop_m = max(0.05, min(0.95, _f(mid_stop, 0.36)))
    top_hex = T.blend_hex(surface, accent_hex, r)
    return ft.LinearGradient(
        begin=ft.Alignment.TOP_CENTER,
        end=ft.Alignment.BOTTOM_CENTER,
        colors=[top_hex, surface, surface],
        stops=[0.0, stop_m, 1.0],
    )


# =============================================================================
# 1. BARRA DE SUBTÍTULO + AÇÕES (1 LINHA LIMPA)
# =============================================================================
def _construir_barra_acoes_desktop(
    taxa_cdi: float,
    *,
    is_dark: bool,
    carregando: bool,
    on_refresh: Callable | None,
    on_config_cdi: Callable | None,
    on_novo_aporte: Callable | None,
) -> ft.Row:
    p = _obter_paleta_inv_desktop(is_dark)
    sombra = T.card_shadow(is_dark)
    taxa_txt = f"CDI {_fmt_taxa_cdi(taxa_cdi)} a.a."

    btn_refresh = ft.Container(
        data="inv_btn_refresh",
        width=36,
        height=36,
        border_radius=RADIUS_MD,
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        shadow=sombra,
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Atualizar dados",
        on_click=lambda e: _invocar_com_evento(on_refresh, e),
        content=ft.Icon(
            ft.Icons.REFRESH_ROUNDED,
            size=18,
            color=p["text_secondary"],
        ),
    )

    btn_cdi = ft.Container(
        data="inv_btn_cdi",
        height=36,
        padding=pad(h=12, v=0),
        border_radius=RADIUS_MD,
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        shadow=sombra,
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Configurar taxa CDI Base",
        on_click=lambda e: _invocar_com_evento(on_config_cdi, e),
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.SETTINGS_ROUNDED, size=16, color=p["text_muted"]),
                ft.Text(
                    taxa_txt,
                    size=12,
                    weight=ft.FontWeight.W_500,
                    color=p["text_primary"],
                    no_wrap=True,
                ),
            ],
        ),
    )

    btn_novo_aporte = ft.Container(
        data="inv_btn_novo_aporte",
        height=36,
        padding=pad(h=16, v=0),
        border_radius=RADIUS_MD,
        bgcolor=p["btn_primary_bg"],
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Registrar novo aporte no cofre",
        on_click=lambda e: _invocar_com_evento(on_novo_aporte, e),
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.ADD_ROUNDED, size=16, color=p["btn_primary_fg"]),
                ft.Text(
                    "Novo Aporte",
                    size=14,
                    weight=ft.FontWeight.W_600,
                    color=p["btn_primary_fg"],
                    no_wrap=True,
                ),
            ],
        ),
    )

    acoes_dir: list[ft.Control] = []
    if carregando:
        acoes_dir.append(
            ft.ProgressRing(
                data="inv_loading_ring",
                width=16,
                height=16,
                stroke_width=2.0,
                color=p["primary"],
            )
        )
    acoes_dir.extend([btn_refresh, btn_cdi, btn_novo_aporte])

    return ft.Row(
        data="inv_header_bar",
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=16,
        controls=[
            ft.Container(
                expand=True,
                content=ft.Text(
                    "Acompanhe seu patrimônio acumulado, juros compostos e renda passiva em um só lugar",
                    size=14,
                    color=p["text_secondary"],
                    max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ),
            ft.Row(
                spacing=8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=acoes_dir,
            ),
        ],
    )


# =============================================================================
# 2. LINHA DE 4 KPIs EXECUTIVOS (GRADIENTE 100% OPACO VIA build_kpi_subtle_gradient)
# =============================================================================
def _construir_kpis_desktop(
    resumo: dict[str, Any],
    *,
    is_dark: bool,
    ocultar_valores: bool,
) -> ft.Row:
    p = _obter_paleta_inv_desktop(is_dark)
    sombra = T.card_shadow(is_dark)

    patr = _f(resumo.get("patrimonio_total"))
    suor = _f(resumo.get("total_aportado_liquido"))
    juros = _f(resumo.get("total_rendimentos"))
    lucro_pct = _f(resumo.get("lucro_pct"))
    r_mes = _f(resumo.get("renda_mensal_estimada"))
    r_dia = _f(resumo.get("renda_diaria_estimada"))
    taxa_cdi = _f(resumo.get("taxa_cdi_anual"), 10.75)
    cdi_efet = taxa_cdi * 1.02

    # Proporção segura Suor vs. Juros (sem ZeroDivisionError e clamped [0, 1])
    suor_pos = max(0.0, suor)
    juros_pos = max(0.0, juros)
    soma_base = suor_pos + juros_pos
    if soma_base > _CENT:
        ratio_suor = _clamp01(suor_pos / soma_base)
        pct_suor_int = int(round(ratio_suor * 100))
    else:
        ratio_suor = 0.0
        pct_suor_int = 0

    def _icon_badge(icone: Any, bg: str, fg: str) -> ft.Container:
        return ft.Container(
            width=28,
            height=28,
            border_radius=RADIUS_SM,
            bgcolor=bg,
            alignment=ft.Alignment(0, 0),
            content=ft.Icon(icone, size=16, color=fg),
        )

    def _kpi_card(
        *,
        data_id: str,
        accent_hex: str,
        titulo: str,
        badge: ft.Control,
        valor: str,
        valor_cor: str,
        rodape: ft.Control,
    ) -> ft.Container:
        return ft.Container(
            data=data_id,
            expand=1,
            height=_KPI_CARD_HEIGHT,
            bgcolor=p["card_bg"],
            gradient=T.build_kpi_subtle_gradient(accent_hex, is_dark),
            border_radius=RADIUS_LG,
            border=borda(1, p["border"]),
            shadow=sombra,
            padding=pad(all_=16),
            content=ft.Column(
                spacing=8,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Text(
                                titulo,
                                size=12,
                                weight=ft.FontWeight.W_500,
                                color=p["text_secondary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            badge,
                        ],
                    ),
                    ft.Text(
                        valor,
                        size=20,
                        weight=ft.FontWeight.W_700,
                        color=valor_cor,
                        no_wrap=True,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    rodape,
                ],
            ),
        )

    # KPI 1: Patrimônio Acumulado
    cor_patr = p["error"] if patr < -_CENT else p["primary_text"]
    cor_lucro_sub = p["error"] if lucro_pct < -_CENT else p["on_primary_container"]
    kpi_patrimonio = _kpi_card(
        data_id="inv_kpi_patrimonio",
        accent_hex=p["primary_accent"],
        titulo="Patrimônio Acumulado",
        badge=_icon_badge(ft.Icons.SAVINGS_ROUNDED, p["primary_container"], p["primary_text"]),
        valor=_fmt_brl(patr, ocultar=ocultar_valores),
        valor_cor=cor_patr,
        rodape=ft.Text(
            f"{_fmt_pct(lucro_pct, casas=2, sinal=True)} de lucro geral",
            size=12,
            color=cor_lucro_sub,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
    )

    # KPI 2: Meu Suor (Aportado) + barra fina 6px Suor (índigo) vs. Juros (esmeralda)
    bar_bg_suor = p["primary"] if (soma_base > _CENT and juros_pos > _CENT) else p["track_bg"]
    barra_suor = ft.ProgressBar(
        data="inv_kpi_suor_bar",
        value=ratio_suor,
        color=p["indigo_bar"],
        bgcolor=bar_bg_suor,
        height=6,
        border_radius=3,
    )
    kpi_suor = _kpi_card(
        data_id="inv_kpi_suor",
        accent_hex=p["indigo_accent"],
        titulo="Meu Suor (Aportado)",
        badge=_icon_badge(
            ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED,
            p["indigo_container"],
            p["indigo_text"],
        ),
        valor=_fmt_brl(suor, ocultar=ocultar_valores),
        valor_cor=p["indigo_text"],
        rodape=ft.Column(
            spacing=6,
            tight=True,
            controls=[
                ft.Text(
                    f"{pct_suor_int}% do patrimônio",
                    size=12,
                    color=p["text_muted"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
                barra_suor,
            ],
        ),
    )

    # KPI 3: Juros Compostos (Lucro)
    cor_juros = p["error"] if juros < -_CENT else p["primary_text"]
    kpi_juros = _kpi_card(
        data_id="inv_kpi_juros",
        accent_hex=p["primary_accent"],
        titulo="Juros Compostos (Lucro)",
        badge=_icon_badge(ft.Icons.AUTO_AWESOME_ROUNDED, p["primary_container"], p["primary_text"]),
        valor=_fmt_brl(juros, ocultar=ocultar_valores),
        valor_cor=cor_juros,
        rodape=ft.Text(
            "Rendimento acumulado",
            size=12,
            color=p["text_muted"],
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
    )

    # KPI 4: Máquina de Renda Passiva
    renda_mes_txt = f"{PRIVACY_MASK} / mês" if ocultar_valores else f"{_fmt_brl(r_mes)} / mês"
    renda_dia_txt = PRIVACY_MASK if ocultar_valores else _fmt_brl(r_dia)
    kpi_renda = _kpi_card(
        data_id="inv_kpi_renda_passiva",
        accent_hex=p["cyan_accent"],
        titulo="Máquina de Renda Passiva",
        badge=_icon_badge(ft.Icons.BOLT_ROUNDED, p["cyan_container"], p["cyan_text"]),
        valor=renda_mes_txt,
        valor_cor=p["cyan_text"],
        rodape=ft.Text(
            f"{renda_dia_txt} / dia · 102% CDI ({_fmt_taxa_cdi(cdi_efet)} a.a.)",
            size=11.5,
            color=p["text_muted"],
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
    )

    return ft.Row(
        data="inv_kpis_row",
        spacing=12,
        vertical_alignment=ft.CrossAxisAlignment.START,
        controls=[kpi_patrimonio, kpi_suor, kpi_juros, kpi_renda],
    )


# =============================================================================
# 3. SEÇÃO "MEUS ATIVOS NO COFRE" (GRADE DE 2 COLUNAS — 50% / 50%)
# =============================================================================
def _extrair_cobertura_reserva(
    saldo: float,
    cobertura: dict[str, Any] | None,
) -> tuple[float | None, float | None, float, float]:
    """Calcula/sanitiza meses de cobertura real (individual e casa) da reserva."""
    if not isinstance(cobertura, dict) or not cobertura:
        return None, None, 0.0, 0.0

    custo_ind = max(0.0, _f(cobertura.get("custo_individual")))
    custo_casa = max(0.0, _f(cobertura.get("custo_casa")))
    m_ind_raw = cobertura.get("meses_individual")
    m_casa_raw = cobertura.get("meses_casa")

    saldo_base = max(0.0, _f(saldo))
    meses_ind: float | None = None
    meses_casa: float | None = None

    if m_ind_raw is not None:
        meses_ind = max(0.0, _f(m_ind_raw))
    elif custo_ind > _CENT:
        meses_ind = saldo_base / custo_ind

    if m_casa_raw is not None:
        meses_casa = max(0.0, _f(m_casa_raw))
    elif custo_casa > _CENT:
        meses_casa = saldo_base / custo_casa

    return meses_ind, meses_casa, custo_ind, custo_casa


def _construir_card_ativo(
    cofre: dict[str, Any],
    *,
    cobertura: dict[str, Any] | None,
    is_dark: bool,
    ocultar_valores: bool,
    on_editar_meta: Callable[[dict[str, Any]], Any] | None,
    on_aportar_cofre: Callable[[dict[str, Any]], Any] | None,
    on_rendimento_cofre: Callable[[dict[str, Any]], Any] | None,
    on_resgatar_cofre: Callable[[dict[str, Any]], Any] | None,
) -> ft.Container:
    p = _obter_paleta_inv_desktop(is_dark)
    sombra = T.card_shadow(is_dark)

    cid = str(cofre.get("id") or "")
    nome = str(cofre.get("nome") or "Ativo")
    tipo = str(cofre.get("tipo") or "").strip().lower()
    saldo = _f(cofre.get("saldo_atual"))
    tot_ap = _f(cofre.get("total_aportado"))
    tot_resg = _f(cofre.get("total_resgatado"))
    ap_liq = max(0.0, tot_ap - tot_resg)
    tot_rend = _f(cofre.get("total_rendimentos"))
    meta = max(0.0, _f(cofre.get("meta_valor")))
    pct_cdi = _f(cofre.get("percentual_cdi"), 102.0)

    if tipo == "reserva_emergencia":
        icone_d = ft.Icons.SAVINGS_ROUNDED
        sub_rotulo = "Reserva de Emergência · Liquidez Imediata"
        accent_hex = p["primary_accent"]
        icon_bg = p["primary_container"]
        icon_fg = p["primary_text"]
        bar_color = p["primary"]
    elif tipo == "renda_fixa":
        icone_d = ft.Icons.ROCKET_LAUNCH_ROUNDED
        sub_rotulo = f"{pct_cdi:.0f}% do CDI · Acumulação & Juros Compostos"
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
        bar_color = p["primary"]

    lucro_ativo = round((tot_rend / ap_liq) * 100.0, 1) if ap_liq > _CENT else 0.0
    lucro_badge_txt = f"{_fmt_pct(lucro_ativo, casas=1, sinal=True)} lucro"
    destaque_lucro = (saldo > _CENT and lucro_ativo >= 0.0) or (tipo == "reserva_emergencia" and saldo > _CENT)

    badge_lucro = ft.Container(
        padding=pad(h=10, v=3),
        border_radius=RADIUS_FULL,
        bgcolor=p["primary_container"] if destaque_lucro else p["card_high"],
        border=None if destaque_lucro else borda(1, p["border"]),
        content=ft.Text(
            lucro_badge_txt,
            size=11,
            weight=ft.FontWeight.W_600,
            color=p["on_primary_container"] if destaque_lucro else p["text_secondary"],
            no_wrap=True,
        ),
    )

    # Linha 1: ícone 36x36 + nome + subtítulo | badge lucro
    linha_topo = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=10,
        controls=[
            ft.Row(
                expand=True,
                spacing=12,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        width=36,
                        height=36,
                        border_radius=RADIUS_MD,
                        bgcolor=icon_bg,
                        alignment=ft.Alignment(0, 0),
                        content=ft.Icon(icone_d, size=19, color=icon_fg),
                    ),
                    ft.Column(
                        expand=True,
                        spacing=2,
                        tight=True,
                        controls=[
                            ft.Text(
                                nome,
                                size=14,
                                weight=ft.FontWeight.W_600,
                                color=p["text_primary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                sub_rotulo,
                                size=12,
                                color=p["text_muted"],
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

    # Linha 2: saldos limpos sem sub-caixas pesadas
    if saldo < -_CENT:
        saldo_cor = p["error"]
    elif saldo > _CENT:
        saldo_cor = p["primary_text"]
    else:
        saldo_cor = p["text_primary"]

    if ocultar_valores:
        juros_linha_txt = f"Juros: {PRIVACY_MASK}"
    elif tot_rend < -_CENT:
        juros_linha_txt = f"Juros: {_fmt_brl(tot_rend)}"
    else:
        juros_linha_txt = f"Juros: +{_fmt_brl(tot_rend)}"

    linha_saldos = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.END,
        spacing=12,
        controls=[
            ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Text("Saldo Acumulado", size=12, color=p["text_muted"]),
                    ft.Text(
                        _fmt_brl(saldo, ocultar=ocultar_valores),
                        size=20,
                        weight=ft.FontWeight.W_700,
                        color=saldo_cor,
                        no_wrap=True,
                    ),
                ],
            ),
            ft.Column(
                horizontal_alignment=ft.CrossAxisAlignment.END,
                spacing=2,
                tight=True,
                controls=[
                    ft.Text(
                        f"Aportes: {_fmt_brl(ap_liq, ocultar=ocultar_valores)}",
                        size=12,
                        color=p["text_muted"],
                        no_wrap=True,
                    ),
                    ft.Text(
                        juros_linha_txt,
                        size=12,
                        weight=ft.FontWeight.W_500,
                        color=p["error"] if tot_rend < -_CENT else p["on_primary_container"],
                        no_wrap=True,
                    ),
                ],
            ),
        ],
    )

    # Linha 3: Meta da Reserva / Meta do Cofre + lápis clicável + barra fina
    titulo_meta = "Meta da Reserva" if tipo == "reserva_emergencia" else "Meta do Cofre"
    progresso_meta = _clamp01(max(0.0, saldo) / meta) if meta > _CENT else 0.0
    pct_meta_txt = f"{progresso_meta * 100:.1f}%".replace(".", ",")
    if meta > _CENT:
        meta_label_txt = (
            f"{_fmt_brl(saldo, ocultar=ocultar_valores)} de "
            f"{_fmt_brl(meta, ocultar=ocultar_valores)} ({pct_meta_txt})"
        )
    else:
        meta_label_txt = "Sem meta definida"

    btn_editar_meta = ft.Container(
        data=f"inv_btn_editar_meta_{cid}",
        width=22,
        height=22,
        border_radius=RADIUS_SM,
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Editar meta do ativo",
        on_click=lambda _, cf=cofre: _invocar_com_arg(on_editar_meta, cf),
        content=ft.Icon(ft.Icons.EDIT_ROUNDED, size=14, color=p["text_muted"]),
    )

    meta_controles: list[ft.Control] = [
        ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Text(titulo_meta, size=12, color=p["text_muted"]),
                ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            meta_label_txt,
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=p["on_primary_container"] if (meta > _CENT and saldo > _CENT) else p["text_muted"],
                            no_wrap=True,
                        ),
                        btn_editar_meta,
                    ],
                ),
            ],
        ),
        ft.ProgressBar(
            value=progresso_meta,
            color=bar_color,
            bgcolor=p["track_bg"],
            height=6,
            border_radius=3,
        ),
    ]

    # Cobertura Real de Sobrevivência (discreta na Reserva de Emergência)
    if tipo == "reserva_emergencia":
        m_ind, m_casa, custo_ind, custo_casa = _extrair_cobertura_reserva(saldo, cobertura)
        if m_ind is not None or m_casa is not None:
            if ocultar_valores:
                texto_cob = "Cobertura real: ••• meses (individual · casa)"
                tip_cob = "Cobertura oculta no modo privacidade"
            else:
                partes_cob: list[str] = []
                partes_tip: list[str] = []
                if m_ind is not None:
                    partes_cob.append(f"{m_ind:.1f}m individual".replace(".", ","))
                    if custo_ind > _CENT:
                        partes_tip.append(f"Meu custo: {_fmt_brl(custo_ind)}/mês")
                if m_casa is not None:
                    partes_cob.append(f"{m_casa:.1f}m casa".replace(".", ","))
                    if custo_casa > _CENT:
                        partes_tip.append(f"Custo casa: {_fmt_brl(custo_casa)}/mês")
                texto_cob = "Cobertura real: " + " · ".join(partes_cob)
                tip_cob = " | ".join(partes_tip) if partes_tip else "Meses cobertos pela reserva atual"

            meta_controles.append(
                ft.Container(
                    data=f"inv_cobertura_reserva_{cid}",
                    padding=pad(h=8, v=4),
                    border_radius=RADIUS_SM,
                    bgcolor=p["primary_container"],
                    tooltip=tip_cob,
                    content=ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(
                                ft.Icons.SHIELD_ROUNDED,
                                size=13,
                                color=p["on_primary_container"],
                            ),
                            ft.Text(
                                texto_cob,
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=p["on_primary_container"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                    ),
                )
            )

    linha_meta = ft.Column(spacing=6, tight=True, controls=meta_controles)

    # Rodapé: 3 botões compactos lado a lado (height=36, border_radius=12, spacing=8)
    btn_aportar = ft.Container(
        data=f"inv_btn_aportar_{cid}",
        expand=1,
        height=36,
        border_radius=RADIUS_MD,
        bgcolor=p["btn_primary_bg"],
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip=f"Aportar em {nome}",
        on_click=lambda _, cf=cofre: _invocar_com_arg(on_aportar_cofre, cf),
        content=ft.Row(
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.ADD_ROUNDED, size=16, color=p["btn_primary_fg"]),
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
        data=f"inv_btn_rendimento_{cid}",
        expand=1,
        height=36,
        border_radius=RADIUS_MD,
        bgcolor=p["btn_sec_bg"],
        border=borda(1, p["btn_sec_border"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Lançar rendimento ou ajustar saldo",
        on_click=lambda _, cf=cofre: _invocar_com_arg(on_rendimento_cofre, cf),
        content=ft.Row(
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.TRENDING_UP_ROUNDED, size=16, color=p["btn_sec_icon"]),
                ft.Text(
                    "Rendimento / Saldo",
                    size=12,
                    weight=ft.FontWeight.W_500,
                    color=p["btn_sec_fg"],
                    no_wrap=True,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ],
        ),
    )

    btn_resgatar = ft.Container(
        data=f"inv_btn_resgatar_{cid}",
        height=36,
        padding=pad(h=12, v=0),
        border_radius=RADIUS_MD,
        bgcolor=p["btn_resg_bg"],
        border=borda(1, p["btn_resg_border"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip=f"Resgatar de {nome}",
        on_click=lambda _, cf=cofre: _invocar_com_arg(on_resgatar_cofre, cf),
        content=ft.Row(
            spacing=4,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.SOUTH_WEST_ROUNDED, size=15, color=p["btn_resg_fg"]),
                ft.Text(
                    "Resgatar",
                    size=12,
                    weight=ft.FontWeight.W_500,
                    color=p["btn_resg_fg"],
                    no_wrap=True,
                ),
            ],
        ),
    )

    rodape_botoes = ft.Row(
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[btn_aportar, btn_rendimento, btn_resgatar],
    )

    return ft.Container(
        data=f"inv_asset_card_{cid}",
        expand=1,
        bgcolor=p["card_bg"],
        gradient=_build_opaque_top_gradient(accent_hex, is_dark=is_dark, ratio=0.055, mid_stop=0.36),
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=16),
        content=ft.Column(
            spacing=12,
            controls=[
                linha_topo,
                linha_saldos,
                linha_meta,
                rodape_botoes,
            ],
        ),
    )


def _construir_secao_ativos_desktop(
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
) -> ft.Column:
    p = _obter_paleta_inv_desktop(is_dark)
    sombra = T.card_shadow(is_dark)
    lista = [c for c in (cofres or []) if isinstance(c, dict)]
    qtd = len(lista)
    badge_txt = f"{qtd} {'ativo' if qtd == 1 else 'ativos'}"

    cabecalho = ft.Row(
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Icon(ft.Icons.ACCOUNT_BALANCE_ROUNDED, size=18, color=p["primary_text"]),
            ft.Text(
                "Meus Ativos no Cofre",
                size=16,
                weight=ft.FontWeight.W_600,
                color=p["text_primary"],
            ),
            ft.Container(
                data="inv_ativos_count",
                padding=pad(h=8, v=2),
                border_radius=RADIUS_FULL,
                bgcolor=p["card_bg"],
                border=borda(1, p["border"]),
                content=ft.Text(
                    badge_txt,
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["text_secondary"],
                ),
            ),
        ],
    )

    if not lista:
        vazio_card = ft.Container(
            data="inv_ativos_empty",
            bgcolor=p["card_bg"],
            border_radius=18,
            border=borda(1, p["border"]),
            shadow=sombra,
            padding=pad(all_=24),
            alignment=ft.Alignment(0, 0),
            content=ft.Column(
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=10,
                tight=True,
                controls=[
                    ft.Icon(ft.Icons.SAVINGS_ROUNDED, size=32, color=p["text_muted"]),
                    ft.Text(
                        "Nenhum ativo encontrado no seu cofre ainda.",
                        size=14,
                        weight=ft.FontWeight.W_600,
                        color=p["text_primary"],
                    ),
                    ft.Text(
                        "Faça seu primeiro aporte para começar a construir patrimônio e renda passiva.",
                        size=12,
                        color=p["text_muted"],
                    ),
                    ft.Container(
                        height=36,
                        padding=pad(h=16, v=0),
                        border_radius=RADIUS_MD,
                        bgcolor=p["btn_primary_bg"],
                        alignment=ft.Alignment(0, 0),
                        ink=True,
                        on_click=lambda e: _invocar_com_evento(on_novo_aporte, e),
                        content=ft.Text(
                            "+ Novo Aporte",
                            size=13,
                            weight=ft.FontWeight.W_600,
                            color=p["btn_primary_fg"],
                        ),
                    ),
                ],
            ),
        )
        return ft.Column(
            data="inv_ativos_section",
            spacing=12,
            controls=[cabecalho, vazio_card],
        )

    linhas_grade: list[ft.Control] = []
    for idx in range(0, qtd, 2):
        card_esq = _construir_card_ativo(
            lista[idx],
            cobertura=cobertura,
            is_dark=is_dark,
            ocultar_valores=ocultar_valores,
            on_editar_meta=on_editar_meta,
            on_aportar_cofre=on_aportar_cofre,
            on_rendimento_cofre=on_rendimento_cofre,
            on_resgatar_cofre=on_resgatar_cofre,
        )
        if idx + 1 < qtd:
            card_dir: ft.Control = _construir_card_ativo(
                lista[idx + 1],
                cobertura=cobertura,
                is_dark=is_dark,
                ocultar_valores=ocultar_valores,
                on_editar_meta=on_editar_meta,
                on_aportar_cofre=on_aportar_cofre,
                on_rendimento_cofre=on_rendimento_cofre,
                on_resgatar_cofre=on_resgatar_cofre,
            )
        else:
            card_dir = ft.Container(expand=1)

        linhas_grade.append(
            ft.Row(
                spacing=16,
                vertical_alignment=ft.CrossAxisAlignment.START,
                controls=[card_esq, card_dir],
            )
        )

    return ft.Column(
        data="inv_ativos_section",
        spacing=12,
        controls=[
            cabecalho,
            ft.Column(spacing=16, controls=linhas_grade),
        ],
    )


# =============================================================================
# 4. SEÇÃO "CONQUISTAS E MARCOS PATRIMONIAIS" (1 LINHA COM 6 MEDALHAS)
# =============================================================================
def _mascarar_meta_badge(badge: dict[str, Any], ocultar_valores: bool) -> str:
    lbl = str(badge.get("meta_label") or "Bloqueado")
    if not ocultar_valores:
        return lbl
    if badge.get("id") == "renda_ativa" or ("/" in lbl and "R$" in lbl):
        partes = lbl.split("/", 1)
        if len(partes) == 2:
            return f"{PRIVACY_MASK} /{partes[1]}"
    return lbl


def _construir_secao_conquistas_desktop(
    badges: list[dict[str, Any]],
    *,
    is_dark: bool,
    ocultar_valores: bool,
) -> ft.Column:
    p = _obter_paleta_inv_desktop(is_dark)
    sombra = T.card_shadow(is_dark)
    lista = [b for b in (badges or []) if isinstance(b, dict)]
    if not lista:
        lista = [dict(b) for b in _DEFAULT_BADGES_VAZIO]

    total = len(lista)
    conquistadas = sum(1 for b in lista if bool(b.get("atingido", False)))

    cabecalho = ft.Row(
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Icon(ft.Icons.EMOJI_EVENTS_ROUNDED, size=18, color=p["secondary"]),
            ft.Text(
                "Conquistas e Marcos Patrimoniais",
                size=16,
                weight=ft.FontWeight.W_600,
                color=p["text_primary"],
            ),
            ft.Container(
                data="inv_conquistas_count",
                padding=pad(h=10, v=2),
                border_radius=RADIUS_FULL,
                bgcolor=p["secondary_container"],
                content=ft.Text(
                    f"{conquistadas} de {total} conquistadas",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["on_secondary_container"],
                ),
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

        if atingido:
            rodape_medalha: ft.Control = ft.Container(
                padding=pad(h=8, v=2),
                border_radius=RADIUS_FULL,
                bgcolor=p["secondary_container"],
                content=ft.Text(
                    "★ Conquistado",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["on_secondary_container"],
                    no_wrap=True,
                ),
            )
            card_grad = _build_opaque_top_gradient(
                "#F59E0B",
                is_dark=is_dark,
                ratio=0.075 if is_dark else 0.065,
                mid_stop=0.55,
            )
            card_border = borda(1, p["amber_border"])
            ic_color = p["secondary"]
            tit_color = p["text_primary"]
        else:
            rodape_medalha = ft.Text(
                _mascarar_meta_badge(b, ocultar_valores),
                size=11,
                weight=ft.FontWeight.W_600,
                color=p["text_muted"],
                text_align=ft.TextAlign.CENTER,
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
            card_grad = None
            card_border = borda(1, p["border"])
            ic_color = p["text_muted"]
            tit_color = p["text_secondary"]

        cards_medalhas.append(
            ft.Container(
                data=f"inv_badge_{bid}",
                expand=1,
                bgcolor=p["card_bg"],
                gradient=card_grad,
                border_radius=14,
                border=card_border,
                shadow=sombra,
                padding=pad(all_=12),
                tooltip=f"{titulo}: {descricao}" if descricao else titulo,
                content=ft.Column(
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=6,
                    tight=True,
                    controls=[
                        ft.Icon(ic_data, size=20, color=ic_color),
                        ft.Text(
                            titulo,
                            size=12,
                            weight=ft.FontWeight.W_500,
                            color=tit_color,
                            text_align=ft.TextAlign.CENTER,
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        rodape_medalha,
                    ],
                ),
            )
        )

    return ft.Column(
        data="inv_conquistas_section",
        spacing=12,
        controls=[
            cabecalho,
            ft.Row(
                data="inv_conquistas_row",
                spacing=12,
                vertical_alignment=ft.CrossAxisAlignment.START,
                controls=cards_medalhas,
            ),
        ],
    )


# =============================================================================
# 5. SEÇÃO "HISTÓRICO RECENTE DE MOVIMENTAÇÕES" (CARD ÚNICO COM DIVISORES 1PX)
# =============================================================================
def _construir_historico_desktop(
    movimentacoes: list[dict[str, Any]],
    *,
    is_dark: bool,
    ocultar_valores: bool,
    on_excluir_movimentacao: Callable[[str], Any] | None,
) -> ft.Container:
    p = _obter_paleta_inv_desktop(is_dark)
    sombra = T.card_shadow(is_dark)
    movs = [m for m in (movimentacoes or []) if isinstance(m, dict)]

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=12,
        controls=[
            ft.Text(
                "Histórico Recente de Movimentações",
                size=16,
                weight=ft.FontWeight.W_600,
                color=p["text_primary"],
            ),
            ft.Text(
                "Últimos lançamentos no cofre",
                size=12,
                color=p["text_muted"],
            ),
        ],
    )

    if not movs:
        corpo: list[ft.Control] = [
            cabecalho,
            ft.Divider(height=1, thickness=1, color=p["border"]),
            ft.Container(
                data="inv_historico_empty",
                padding=pad(v=22, h=12),
                alignment=ft.Alignment(0, 0),
                content=ft.Row(
                    spacing=8,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.HISTORY_ROUNDED, size=18, color=p["text_muted"]),
                        ft.Text(
                            "Nenhuma movimentação registrada no cofre ainda. Faça seu 1º aporte acima!",
                            size=12.5,
                            color=p["text_muted"],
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
            val = abs(_f(m.get("valor")))
            dt_br = _fmt_data_segura(m.get("data"))
            desc = str(m.get("descricao") or "").strip()
            cf_nome = str(m.get("cofre_nome") or "Cofre")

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
                ic_fg = p["resg_icon"]
                cor_txt = p["secondary_text"]
                prefixo = "-"
                label_tp = "Resgate"

            if not desc:
                desc = label_tp

            sub_linha = f"{dt_br} · {desc}" if dt_br else desc
            valor_fmt = PRIVACY_MASK if ocultar_valores else f"{prefixo}{_fmt_brl(val)}"

            if idx > 0:
                linhas_ctrl.append(ft.Divider(height=1, thickness=1, color=p["border"]))

            btn_excluir = ft.IconButton(
                data=f"inv_btn_excluir_mov_{mid}",
                icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                icon_size=16,
                icon_color=p["text_muted"],
                tooltip=f"Excluir {label_tp.lower()} de {dt_br}" if dt_br else "Excluir movimentação",
                width=32,
                height=32,
                padding=0,
                on_click=lambda _, mov_id=mid: _invocar_com_arg(on_excluir_movimentacao, mov_id),
            )

            linhas_ctrl.append(
                ft.Container(
                    data=f"inv_mov_row_{mid}",
                    padding=pad(v=10),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=16,
                        controls=[
                            ft.Row(
                                expand=True,
                                spacing=12,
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
                                                spacing=8,
                                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                                controls=[
                                                    ft.Text(
                                                        label_tp,
                                                        size=14,
                                                        weight=ft.FontWeight.W_600,
                                                        color=p["text_primary"],
                                                        no_wrap=True,
                                                    ),
                                                    ft.Container(
                                                        padding=pad(h=8, v=2),
                                                        border_radius=RADIUS_FULL,
                                                        bgcolor=p["primary_container"],
                                                        content=ft.Text(
                                                            cf_nome,
                                                            size=11,
                                                            weight=ft.FontWeight.W_600,
                                                            color=p["on_primary_container"],
                                                            no_wrap=True,
                                                        ),
                                                    ),
                                                ],
                                            ),
                                            ft.Text(
                                                sub_linha,
                                                size=12,
                                                color=p["text_muted"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Row(
                                spacing=10,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(
                                        valor_fmt,
                                        size=14,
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
            ft.Column(spacing=0, controls=linhas_ctrl),
        ]

    return ft.Container(
        data="inv_historico_card",
        bgcolor=p["card_bg"],
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=16),
        content=ft.Column(
            spacing=8,
            controls=corpo,
        ),
    )


# =============================================================================
# CONTROLADOR REATIVO ISOLADO POR INSTÂNCIA (MULTI-USUÁRIO SAFE)
# =============================================================================
class InvestimentosDesktopController:
    """
    Controlador isolado por instância da tela Investimentos Desktop (Dark & Light Mode).
    Expõe `self.root` (`ft.Container`), `set_data(...)`, `set_loading(...)` e
    `set_privacidade(...)` com atualização segura de UI.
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
    ) -> None:
        self.page = page
        self.is_dark: bool = bool(is_dark)
        self.ocultar_valores: bool = bool(ocultar_valores)
        self.carregando: bool = False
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

        self._layout_column = ft.Column(
            data="inv_desktop_layout",
            spacing=16,
            controls=[],
        )
        self.root: ft.Container = ft.Container(
            data="inv_desktop_root",
            padding=pad(left=0, right=0, top=0, bottom=24),
            content=self._layout_column,
        )
        self._render(atualizar_ui=False)

    def set_data(
        self,
        resumo: dict[str, Any] | None,
        cobertura: dict[str, Any] | None = None,
        *,
        is_dark: bool | None = None,
        ocultar_valores: bool | None = None,
        carregando: bool = False,
        atualizar_ui: bool = True,
    ) -> None:
        self.resumo = resumo if isinstance(resumo, dict) else {}
        self.cobertura = cobertura if isinstance(cobertura, dict) else {}
        if is_dark is not None:
            self.is_dark = bool(is_dark)
        if ocultar_valores is not None:
            self.ocultar_valores = bool(ocultar_valores)
        self.carregando = bool(carregando)
        self._render(atualizar_ui=atualizar_ui)

    def set_loading(self, carregando: bool, atualizar_ui: bool = True) -> None:
        self.carregando = bool(carregando)
        self._render(atualizar_ui=atualizar_ui)

    def set_privacidade(self, ocultar_valores: bool, atualizar_ui: bool = True) -> None:
        self.ocultar_valores = bool(ocultar_valores)
        self._render(atualizar_ui=atualizar_ui)

    def _safe_update(self) -> None:
        try:
            self.root.update()
        except Exception:
            pass
        if self.page is not None:
            try:
                self.page.update()
            except Exception:
                pass

    def _render(self, *, atualizar_ui: bool = True) -> None:
        res = self.resumo if isinstance(self.resumo, dict) else {}
        cob = self.cobertura if isinstance(self.cobertura, dict) else {}
        taxa_cdi = _f(res.get("taxa_cdi_anual"), 10.75)
        cofres = res.get("cofres") or []
        evol = res.get("evolucao_patrimonial") or []
        hist = res.get("historico_mensal") or []
        badges = res.get("badges") or []
        movs = res.get("movimentacoes_recentes") or []

        self._layout_column.controls = [
            ft.Column(
                spacing=12,
                controls=[
                    _construir_barra_acoes_desktop(
                        taxa_cdi,
                        is_dark=self.is_dark,
                        carregando=self.carregando,
                        on_refresh=self._on_refresh,
                        on_config_cdi=self._on_config_cdi,
                        on_novo_aporte=self._on_novo_aporte,
                    ),
                    _construir_kpis_desktop(
                        res,
                        is_dark=self.is_dark,
                        ocultar_valores=self.ocultar_valores,
                    ),
                ],
            ),
            _construir_secao_ativos_desktop(
                cofres,
                cobertura=cob,
                is_dark=self.is_dark,
                ocultar_valores=self.ocultar_valores,
                on_editar_meta=self._on_editar_meta,
                on_aportar_cofre=self._on_aportar_cofre,
                on_rendimento_cofre=self._on_rendimento_cofre,
                on_resgatar_cofre=self._on_resgatar_cofre,
                on_novo_aporte=self._on_novo_aporte,
            ),
            construir_secao_graficos_desktop(
                evol,
                hist,
                is_dark=self.is_dark,
                ocultar_valores=self.ocultar_valores,
            ),
            _construir_secao_conquistas_desktop(
                badges,
                is_dark=self.is_dark,
                ocultar_valores=self.ocultar_valores,
            ),
            _construir_historico_desktop(
                movs,
                is_dark=self.is_dark,
                ocultar_valores=self.ocultar_valores,
                on_excluir_movimentacao=self._on_excluir_movimentacao,
            ),
        ]

        if atualizar_ui:
            self._safe_update()


def construir_investimentos_desktop(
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
) -> InvestimentosDesktopController:
    """Factory pública do controlador da tela Investimentos Desktop."""
    return InvestimentosDesktopController(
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
    )
