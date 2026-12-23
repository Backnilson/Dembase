"""
=============================================================================
DemBase v3 — views/widgets/relatorios_auditoria_ui.py  (Flet 1.0.1)
Componentes visuais puros (sem chamadas ao Supabase) da tela unificada
`Relatórios & Auditoria` (Fase 1), seguindo o Blueprint Stitch Dark & Light
Mode e as 5 Regras Anti-Gray-Box de `regras_dembase.md`.
=============================================================================
"""
from __future__ import annotations

from datetime import date
import math
from typing import Any, Callable

import flet as ft

from core import theme as T
from core import theme_tokens as TT
from core.theme import pad, borda, borda_bottom
from core.constants import formatar_moeda, formatar_data_br


_MESES_LONGO_PT = (
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
)

_MESES_CURTO_PT = (
    "Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
    "Jul", "Ago", "Set", "Out", "Nov", "Dez",
)

ORDENACAO_OPCOES: list[tuple[str, str]] = [
    ("data_desc", "Data ↓"),
    ("data_asc", "Data ↑"),
    ("valor_desc", "Maior valor"),
    ("valor_asc", "Menor valor"),
]

STATUS_OPCOES: list[tuple[str, str]] = [
    ("todos", "Status: Todos"),
    ("pago", "Status: Pago"),
    ("pendente", "Status: Pendente"),
]


# =============================================================================
# 1. PALETA STITCH ISOLADA POR SESSÃO (DARK & LIGHT MODE — SEM #RRGGBBAA)
# =============================================================================
def obter_paleta_relatorios(page_ou_dark: ft.Page | bool | str | None = None) -> dict[str, Any]:
    """
    Constrói o conjunto completo de tokens visuais de `Relatórios & Auditoria`
    a partir de `T.get_desktop_tokens(page)` + tokens específicos do Stitch.
    """
    tk = T.get_desktop_tokens(page_ou_dark)
    is_dark = bool(tk["is_dark"])

    if is_dark:
        return {
            "is_dark": True,
            "bg": tk["surface"],                                        # #0B0F17
            "surface": tk["surface_container"],                         # #141B26
            "surface_alt": tk["surface_container_high"],                # #1C2534
            "surface_subtle": "#0E131B",                                # 70% #0B0F17 sobre #141B26
            "outline": tk["outline"],                                   # #222D3D
            "outline_variant": tk["outline_variant"],                   # #2E3B4E
            "row_divider": tk["outline"],                               # #222D3D
            "text_primary": tk["on_surface"],                           # #F3F4F6
            "text_muted": tk["on_surface_variant"],                     # #9CA3AF
            "text_hint": tk["on_surface_variant"],                      # #9CA3AF
            "text_pill": tk["on_surface_variant"],                      # #9CA3AF
            "primary": tk["primary"],                                   # #10B981
            "primary_active_bg": tk["primary"],                         # #10B981
            "primary_active_txt": tk["on_primary"],                     # #052E1E
            "primary_accent": tk["primary"],                            # #10B981
            "bank_inactive_bg": ft.Colors.TRANSPARENT,
            "bank_inactive_border": T.cor_com_opacidade("#222D3D", 0.80),
            "view_active_bg": T.cor_com_opacidade("#0E2923", 0.35),
            "view_active_border": T.cor_com_opacidade("#10B981", 0.60),
            "view_active_txt": "#F3F4F6",
            "view_inactive_bg": ft.Colors.TRANSPARENT,
            "view_inactive_border": T.cor_com_opacidade("#222D3D", 0.80),
            "receita": "#10B981",
            "despesa": "#EF4444",
            "despesa_soft": "#F87171",
            "cyan": "#22D3EE",
            "amber": "#F59E0B",
            "info": "#60A5FA",
            "neutral": "#9CA3AF",
            "saldo_pos_border": T.cor_com_opacidade("#10B981", 0.35),
            "saldo_neg_border": T.cor_com_opacidade("#EF4444", 0.35),
            "saldo_pos_grad": None,
            "saldo_neg_grad": None,
            "badge_pago_bg": "#0E2923",
            "badge_pago_border": T.cor_com_opacidade("#10B981", 0.30),
            "badge_pago_txt": "#34D399",
            "badge_pendente_bg": "#2A1F0D",
            "badge_pendente_border": T.cor_com_opacidade("#F59E0B", 0.30),
            "badge_pendente_txt": "#FBBF24",
            "badge_pendentes_count_bg": "#F59E0B",
            "badge_pendentes_count_txt": "#1F1402",
            "badge_conta_bg": "#0B0F17",
            "badge_conta_border": "#222D3D",
            "badge_conta_txt": "#F3F4F6",
            "badge_transf_bg": T.cor_com_opacidade("#3B82F6", 0.14),
            "badge_transf_border": T.cor_com_opacidade("#3B82F6", 0.32),
            "badge_transf_txt": "#60A5FA",
            "selected_row_bg": T.cor_com_opacidade("#0E2923", 0.40),
            "hover_row_bg": T.cor_com_opacidade("#1C2534", 0.45),
            "group_header_bg": T.cor_com_opacidade("#1C2534", 0.50),
            "input_bg": "#0B0F17",
            "input_border": "#222D3D",
            "bulk_bg": "#1C2534",
            "bulk_border": T.cor_com_opacidade("#10B981", 0.40),
            "bulk_shadow": [
                ft.BoxShadow(
                    spread_radius=0,
                    blur_radius=20,
                    color=T.cor_com_opacidade("#000000", 0.40),
                    offset=ft.Offset(0, 8),
                )
            ],
            "card_shadow": None,
        }

    return {
        "is_dark": False,
        "bg": tk["surface"],                                            # #F4F6F9
        "surface": tk["surface_container"],                             # #FFFFFF
        "surface_alt": tk["surface_container_high"],                    # #F1F5F9
        "surface_subtle": "#F8FAFC",
        "outline": "#E2E8F0",
        "outline_variant": "#CBD5E1",
        "row_divider": "#F1F5F9",
        "text_primary": "#0F172A",
        "text_muted": "#475569",
        "text_hint": "#64748B",
        "text_pill": "#334155",
        "primary": "#059669",
        "primary_active_bg": "#047857",
        "primary_active_txt": "#FFFFFF",
        "primary_accent": "#047857",
        "bank_inactive_bg": "#F1F5F9",
        "bank_inactive_border": "#E2E8F0",
        "view_active_bg": "#ECFDF5",
        "view_active_border": "#10B981",
        "view_active_txt": "#047857",
        "view_inactive_bg": "#F8FAFC",
        "view_inactive_border": "#E2E8F0",
        "receita": "#047857",
        "despesa": "#B91C1C",
        "despesa_soft": "#B91C1C",
        "cyan": "#0E7490",
        "amber": "#B45309",
        "info": "#2563EB",
        "neutral": "#475569",
        "saldo_pos_border": "#A7F3D0",
        "saldo_neg_border": "#FECACA",
        "saldo_pos_grad": ft.LinearGradient(
            begin=ft.Alignment.TOP_LEFT,
            end=ft.Alignment.BOTTOM_RIGHT,
            colors=["#F0FDF4", "#FFFFFF"],
        ),
        "saldo_neg_grad": ft.LinearGradient(
            begin=ft.Alignment.TOP_LEFT,
            end=ft.Alignment.BOTTOM_RIGHT,
            colors=["#FEF2F2", "#FFFFFF"],
        ),
        "badge_pago_bg": "#ECFDF5",
        "badge_pago_border": "#A7F3D0",
        "badge_pago_txt": "#047857",
        "badge_pendente_bg": "#FFFBEB",
        "badge_pendente_border": "#FDE68A",
        "badge_pendente_txt": "#B45309",
        "badge_pendentes_count_bg": "#FEF3C7",
        "badge_pendentes_count_txt": "#B45309",
        "badge_conta_bg": "#F1F5F9",
        "badge_conta_border": "#E2E8F0",
        "badge_conta_txt": "#334155",
        "badge_transf_bg": "#EFF6FF",
        "badge_transf_border": "#BFDBFE",
        "badge_transf_txt": "#1D4ED8",
        "selected_row_bg": T.cor_com_opacidade("#ECFDF5", 0.65),
        "hover_row_bg": "#F8FAFC",
        "group_header_bg": "#F8FAFC",
        "input_bg": "#F8FAFC",
        "input_border": "#CBD5E1",
        "bulk_bg": "#FFFFFF",
        "bulk_border": "#10B981",
        "bulk_shadow": [
            ft.BoxShadow(
                spread_radius=0,
                blur_radius=25,
                color=T.cor_com_opacidade("#0F172A", 0.12),
                offset=ft.Offset(0, 10),
            )
        ],
        "card_shadow": T.card_shadow(False),
    }


# =============================================================================
# 2. HELPERS DE FORMATAÇÃO E SEGURANÇA ANTI-GRAY-BOX
# =============================================================================
def _clamp_progress(v: float | int | None) -> float:
    try:
        fv = float(v or 0.0)
        if not math.isfinite(fv):
            return 0.0
        return max(0.0, min(1.0, fv))
    except (TypeError, ValueError):
        return 0.0


def formatar_valor_privacidade(
    valor: float,
    privacidade: bool = False,
    *,
    sinal_explicito: bool = False,
    sinal_fixo: str | None = None,
) -> str:
    """Formata valor monetário respeitando o modo privacidade (`R$ ••••`)."""
    if privacidade:
        return "R$ ••••"
    try:
        v = float(valor or 0.0)
        if not math.isfinite(v):
            v = 0.0
    except (TypeError, ValueError):
        v = 0.0

    abs_fmt = formatar_moeda(abs(v))
    if sinal_fixo is not None:
        return f"{sinal_fixo}{abs_fmt}"
    if abs(v) < 0.005:
        return formatar_moeda(0.0)
    if sinal_explicito:
        return f"+{abs_fmt}" if v > 0 else f"-{abs_fmt}"
    return f"-{abs_fmt}" if v < 0 else abs_fmt


def formatar_periodo_curto(d_ini: date, d_fim: date) -> str:
    return f"Período: {d_ini.day:02d}/{d_ini.month:02d} a {d_fim.day:02d}/{d_fim.month:02d}"


def formatar_data_curta_item(data_iso: str | None) -> str:
    s = str(data_iso or "").strip()[:10]
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}/{s[5:7]}"
    return "—"


def formatar_cabecalho_dia(data_iso: str | None, mobile: bool = False) -> str:
    s = str(data_iso or "").strip()[:10]
    try:
        d = date.fromisoformat(s)
        meses = _MESES_CURTO_PT if mobile else _MESES_LONGO_PT
        return f"{d.day:02d} de {meses[d.month - 1]}, {d.year}"
    except Exception:
        return s or "Sem data"


def _eh_item_transferencia(item: dict) -> bool:
    tipo = str(item.get("tipo") or "").strip().lower()
    return "trans" in tipo


def _eh_item_dembox_neutro(item: dict) -> bool:
    if bool(item.get("neutro_caixinha")):
        return True
    subtipo = str(item.get("subtipo") or "").strip().lower()
    forma = str(item.get("forma_movimentacao") or "").strip().lower()
    if "consumo" in subtipo and ("caixinha" in subtipo or item.get("caixinha_id")):
        return True
    if forma == "caixinha" and item.get("caixinha_id"):
        return True
    return False


def _eh_item_receita(item: dict) -> bool:
    direcao = str(item.get("direcao_conta") or "").strip().lower()
    if direcao == "entrada":
        return True
    if direcao == "saida":
        return False
    tipo = str(item.get("tipo") or "").strip().lower()
    return "rec" in tipo


def _eh_item_cartao(item: dict) -> bool:
    return bool(item.get("cartao_id") or item.get("fatura_id"))


# =============================================================================
# 3. BANNER DE FILTRO INICIAL (CONTRATO `relatorio_filtro_inicial`)
# =============================================================================
def construir_banner_filtro_inicial(
    paleta: dict[str, Any],
    *,
    rotulo: str,
    periodo_completo: str,
    on_limpar: Callable | None,
    visivel: bool = True,
) -> ft.Container:
    """
    Exibe a pílula ativa de contexto quando o usuário navega a partir de
    drill-downs (Categorias do Mês, Histórico Financeiro ou futura tela Análises).
    Preserva os rótulos canônicos `Filtro: ...` e `× Limpar`.
    """
    btn_limpar = ft.Container(
        data="relatorios_btn_limpar_filtro_inicial",
        padding=pad(h=8, v=3),
        border_radius=T.RADIUS_FULL,
        bgcolor=T.cor_com_opacidade(paleta["primary_accent"], 0.14),
        ink=True,
        on_click=(lambda _: on_limpar()) if callable(on_limpar) else None,
        content=ft.Text(
            "× Limpar",
            color=paleta["primary_accent"],
            size=11.5,
            weight=ft.FontWeight.W_600,
        ),
    )

    return ft.Container(
        data="relatorios_banner_filtro_inicial",
        visible=bool(visivel and rotulo),
        padding=pad(h=12, v=8),
        border_radius=T.RADIUS_FULL,
        bgcolor=T.cor_com_opacidade(paleta["primary_accent"], 0.08),
        border=borda(1, T.cor_com_opacidade(paleta["primary_accent"], 0.30)),
        content=ft.Row(
            spacing=8,
            wrap=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.FILTER_ALT_ROUNDED, color=paleta["primary_accent"], size=15),
                ft.Text(
                    f"Filtro: {rotulo}",
                    color=paleta["text_primary"],
                    size=12,
                    weight=ft.FontWeight.W_600,
                ),
                ft.Text(
                    f"({periodo_completo})",
                    color=paleta["text_muted"],
                    size=11.5,
                ),
                btn_limpar,
            ],
        ),
    )


# =============================================================================
# 4. CHIPS REUTILIZÁVEIS (BANCOS, VISÕES, ATALHOS)
# =============================================================================
def _chip_banco(
    paleta: dict[str, Any],
    *,
    label: str,
    ativo: bool,
    on_click: Callable,
    data_id: str,
    mobile: bool = False,
) -> ft.Container:
    return ft.Container(
        data=data_id,
        padding=pad(h=12 if mobile else 10, v=6 if mobile else 4),
        border_radius=T.RADIUS_FULL,
        bgcolor=paleta["primary_active_bg"] if ativo else paleta["bank_inactive_bg"],
        border=None if ativo else borda(1, paleta["bank_inactive_border"]),
        ink=True,
        on_click=on_click,
        content=ft.Text(
            label,
            size=11.5 if mobile else 11,
            weight=ft.FontWeight.W_600,
            color=paleta["primary_active_txt"] if ativo else paleta["text_pill"],
            max_lines=1,
        ),
    )


def _chip_atalho(
    paleta: dict[str, Any],
    *,
    label: str,
    icone,
    cor_icone: str,
    ativo: bool,
    on_click: Callable,
    data_id: str,
    badge_num: int | None = None,
    mobile: bool = False,
) -> ft.Container:
    controles_row: list[ft.Control] = [
        ft.Icon(
            icone,
            size=14,
            color=paleta["primary_accent"] if ativo else cor_icone,
        ),
        ft.Text(
            label,
            size=11.5 if mobile else 11,
            weight=ft.FontWeight.W_600,
            color=paleta["view_active_txt"] if ativo else paleta["text_pill"],
            max_lines=1,
        ),
    ]
    if badge_num is not None and badge_num > 0:
        controles_row.append(
            ft.Container(
                data="relatorios_badge_pendentes",
                padding=pad(h=5, v=1),
                border_radius=T.RADIUS_FULL,
                bgcolor=paleta["badge_pendentes_count_bg"],
                alignment=ft.Alignment(0, 0),
                content=ft.Text(
                    "99+" if badge_num > 99 else str(badge_num),
                    size=10,
                    weight=ft.FontWeight.W_700,
                    color=paleta["badge_pendentes_count_txt"],
                ),
            )
        )

    return ft.Container(
        data=data_id,
        padding=pad(h=10 if mobile else 9, v=6 if mobile else 5),
        border_radius=10,
        bgcolor=paleta["view_active_bg"] if ativo else paleta["view_inactive_bg"],
        border=borda(1, paleta["view_active_border"] if ativo else paleta["view_inactive_border"]),
        ink=True,
        on_click=on_click,
        content=ft.Row(
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=controles_row,
        ),
    )


def _construir_lista_atalhos(
    paleta: dict[str, Any],
    *,
    view_mode: str,
    preset_ativo: str | None,
    qtd_pendentes: int,
    on_select_view: Callable[[str], None],
    on_toggle_preset: Callable[[str], None],
    mobile: bool = False,
) -> list[ft.Control]:
    """Constrói os chips da linha ATALHOS (Visões | Divisor | Presets 1-clique)."""
    return [
        _chip_atalho(
            paleta,
            label="Extrato Geral",
            icone=ft.Icons.DESCRIPTION_OUTLINED,
            cor_icone=paleta["primary_accent"],
            ativo=(view_mode == "extrato_geral" and not preset_ativo),
            on_click=lambda _: on_select_view("extrato_geral"),
            data_id="relatorios_view_extrato_geral",
            mobile=mobile,
        ),
        _chip_atalho(
            paleta,
            label="Saldo por Banco",
            icone=ft.Icons.ACCOUNT_BALANCE_OUTLINED,
            cor_icone=paleta["cyan"],
            ativo=(view_mode == "saldo_por_banco"),
            on_click=lambda _: on_select_view("saldo_por_banco"),
            data_id="relatorios_view_saldo_por_banco",
            mobile=mobile,
        ),
        _chip_atalho(
            paleta,
            label="Cartões & Parcelas",
            icone=ft.Icons.CREDIT_CARD_OUTLINED,
            cor_icone=paleta["amber"],
            ativo=(view_mode == "cartoes_parcelas"),
            on_click=lambda _: on_select_view("cartoes_parcelas"),
            data_id="relatorios_view_cartoes_parcelas",
            mobile=mobile,
        ),
        ft.Container(
            width=1,
            height=18,
            bgcolor=paleta["outline"],
            margin=ft.Margin.symmetric(horizontal=4),
        ),
        _chip_atalho(
            paleta,
            label="Só Receitas",
            icone=ft.Icons.ARROW_UPWARD_ROUNDED,
            cor_icone=paleta["receita"],
            ativo=(preset_ativo == "receitas"),
            on_click=lambda _: on_toggle_preset("receitas"),
            data_id="relatorios_preset_receitas",
            mobile=mobile,
        ),
        _chip_atalho(
            paleta,
            label="Só Despesas",
            icone=ft.Icons.ARROW_DOWNWARD_ROUNDED,
            cor_icone=paleta["despesa_soft"],
            ativo=(preset_ativo == "despesas"),
            on_click=lambda _: on_toggle_preset("despesas"),
            data_id="relatorios_preset_despesas",
            mobile=mobile,
        ),
        _chip_atalho(
            paleta,
            label="Pendentes",
            icone=ft.Icons.SCHEDULE_ROUNDED,
            cor_icone=paleta["amber"],
            ativo=(preset_ativo == "pendentes"),
            on_click=lambda _: on_toggle_preset("pendentes"),
            data_id="relatorios_preset_pendentes",
            badge_num=qtd_pendentes,
            mobile=mobile,
        ),
        _chip_atalho(
            paleta,
            label="Maiores Gastos",
            icone=ft.Icons.LOCAL_FIRE_DEPARTMENT_ROUNDED,
            cor_icone=paleta["despesa_soft"],
            ativo=(preset_ativo == "maiores_gastos"),
            on_click=lambda _: on_toggle_preset("maiores_gastos"),
            data_id="relatorios_preset_maiores_gastos",
            mobile=mobile,
        ),
    ]


# =============================================================================
# 5. CARD UNIFICADO DE COMANDO (DESKTOP — 3 CAMADAS INTERNAS)
# =============================================================================
def construir_command_card_desktop(
    paleta: dict[str, Any],
    *,
    state: Any,
    contas: list[dict],
    categorias: list[dict],
    potes: list[dict],
    qtd_pendentes: int,
    txt_busca_control: ft.TextField,
    on_export_csv: Callable,
    on_export_pdf: Callable,
    on_select_banco: Callable[[str | None], None],
    on_select_view: Callable[[str], None],
    on_toggle_preset: Callable[[str], None],
    on_open_periodo: Callable,
    on_select_periodo_preset: Callable[[str], None],
    on_select_categoria: Callable[[str | None], None],
    on_select_pote: Callable[[str | None], None],
    on_select_status: Callable[[str], None],
    on_toggle_internos: Callable[[bool], None],
    on_limpar_filtros: Callable,
) -> ft.Container:
    """
    Card Unificado de Comando (Desktop >= 768px) com exatamente 3 camadas internas:
      1. Topo: Campo de busca instantânea + Exportar CSV + Exportar PDF
      2. Trilhos rápidos: BANCOS (dinâmicos) e ATALHOS (Visões | Presets 1-clique)
      3. Rodapé integrado: Período + Mês/30d/6m + Categoria/Pote/Status + Switch Internos + Limpar
    """
    # --- Camada 1: Busca + Exportar CSV / PDF ---
    btn_csv = ft.Container(
        data="relatorios_btn_exportar_csv",
        height=40,
        padding=pad(h=12, v=0),
        border_radius=T.RADIUS_MD,
        bgcolor=paleta["surface"],
        border=borda(1, paleta["outline_variant"] if not paleta["is_dark"] else paleta["outline"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Exportar o recorte filtrado atual em CSV",
        on_click=lambda _: on_export_csv(),
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.DOWNLOAD_ROUNDED, size=15, color=paleta["primary_accent"]),
                ft.Text("Exportar CSV", size=11.5, weight=ft.FontWeight.W_600, color=paleta["text_primary"]),
            ],
        ),
    )

    btn_pdf = ft.Container(
        data="relatorios_btn_exportar_pdf",
        height=40,
        padding=pad(h=12, v=0),
        border_radius=T.RADIUS_MD,
        bgcolor=paleta["surface"],
        border=borda(1, paleta["outline_variant"] if not paleta["is_dark"] else paleta["outline"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Exportar o recorte filtrado atual em PDF",
        on_click=lambda _: on_export_pdf(),
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.PICTURE_AS_PDF_ROUNDED, size=15, color=paleta["despesa"]),
                ft.Text("Exportar PDF", size=11.5, weight=ft.FontWeight.W_600, color=paleta["text_primary"]),
            ],
        ),
    )

    camada_1 = ft.Container(
        padding=pad(left=16, top=16, right=16, bottom=12),
        content=ft.Row(
            spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                txt_busca_control,
                btn_csv,
                btn_pdf,
            ],
        ),
    )

    # --- Camada 2: Trilhos BANCOS & ATALHOS ---
    conta_sel = str(getattr(state, "conta_cartao_id", None) or "").strip()
    if conta_sel.lower() == "todos":
        conta_sel = ""

    chips_bancos: list[ft.Control] = [
        _chip_banco(
            paleta,
            label="Todos",
            ativo=(not conta_sel),
            on_click=lambda _: on_select_banco(None),
            data_id="relatorios_chip_banco_todos",
        )
    ]
    for conta in contas:
        cid = str(conta.get("id") or "").strip()
        if not cid:
            continue
        nome_c = str(conta.get("nome") or conta.get("banco") or "Conta").strip()
        chips_bancos.append(
            _chip_banco(
                paleta,
                label=nome_c,
                ativo=(conta_sel == cid),
                on_click=lambda _, _cid=cid: on_select_banco(_cid),
                data_id=f"relatorios_chip_banco_{cid}",
            )
        )

    linha_bancos = ft.Row(
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Container(
                width=72,
                content=ft.Text(
                    "BANCOS",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=paleta["text_muted"],
                ),
            ),
            ft.Row(
                spacing=6,
                wrap=True,
                run_spacing=6,
                expand=True,
                controls=chips_bancos,
            ),
        ],
    )

    linha_atalhos = ft.Row(
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Container(
                width=72,
                content=ft.Text(
                    "ATALHOS",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=paleta["text_muted"],
                ),
            ),
            ft.Row(
                spacing=6,
                expand=True,
                scroll=ft.ScrollMode.AUTO,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=_construir_lista_atalhos(
                    paleta,
                    view_mode=str(getattr(state, "view_mode", "extrato_geral") or "extrato_geral"),
                    preset_ativo=getattr(state, "preset_ativo", None),
                    qtd_pendentes=qtd_pendentes,
                    on_select_view=on_select_view,
                    on_toggle_preset=on_toggle_preset,
                    mobile=False,
                ),
            ),
        ],
    )

    camada_2 = ft.Container(
        padding=pad(left=16, right=16, bottom=14),
        content=ft.Column(
            spacing=8,
            controls=[linha_bancos, linha_atalhos],
        ),
    )

    # --- Camada 3: Rodapé Integrado de Filtros Avançados ---
    d_ini = getattr(state, "data_inicio", date.today())
    d_fim = getattr(state, "data_fim", date.today())
    periodo_preset = str(getattr(state, "periodo_preset", "mes") or "custom").lower()

    btn_periodo = ft.Container(
        data="relatorios_btn_periodo",
        height=32,
        padding=pad(h=10, v=0),
        border_radius=10,
        bgcolor=paleta["surface"],
        border=borda(1, paleta["outline_variant"] if not paleta["is_dark"] else paleta["outline"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Clique para selecionar intervalo de datas personalizado",
        on_click=lambda _: on_open_periodo(),
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.DATE_RANGE_ROUNDED, size=14, color=paleta["primary_accent"]),
                ft.Text(
                    formatar_periodo_curto(d_ini, d_fim),
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=paleta["text_primary"],
                ),
            ],
        ),
    )

    def _pill_range(chave: str, rotulo: str) -> ft.Container:
        ativo = periodo_preset == chave
        return ft.Container(
            data=f"relatorios_periodo_{chave}",
            height=26,
            padding=pad(h=9, v=0),
            border_radius=8,
            bgcolor=paleta["primary_active_bg"] if ativo else ft.Colors.TRANSPARENT,
            alignment=ft.Alignment(0, 0),
            ink=True,
            on_click=lambda _, c=chave: on_select_periodo_preset(c),
            content=ft.Text(
                rotulo,
                size=11,
                weight=ft.FontWeight.W_600,
                color=paleta["primary_active_txt"] if ativo else paleta["text_muted"],
            ),
        )

    grupo_range = ft.Container(
        height=32,
        padding=pad(all_=2),
        border_radius=10,
        bgcolor=paleta["surface"],
        border=borda(1, paleta["outline_variant"] if not paleta["is_dark"] else paleta["outline"]),
        content=ft.Row(
            spacing=2,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                _pill_range("mes", "Mês"),
                _pill_range("30d", "30d"),
                _pill_range("6m", "6m"),
            ],
        ),
    )

    dd_kwargs = dict(
        dense=True,
        filled=True,
        fill_color=paleta["surface"],
        border_color=paleta["outline_variant"] if not paleta["is_dark"] else paleta["outline"],
        border_radius=10,
        text_size=11.5,
        color=paleta["text_primary"],
        content_padding=pad(h=10, v=4),
    )

    cat_val = str(getattr(state, "categoria_id", None) or "")
    cat_opts = [ft.dropdown.Option(key="", text="Categoria: Todas")]
    for c in categorias:
        cid = str(c.get("id") or "").strip()
        if cid:
            cat_opts.append(ft.dropdown.Option(key=cid, text=str(c.get("nome") or "Categoria")))
    if cat_val and not any(o.key == cat_val for o in cat_opts):
        cat_opts.append(ft.dropdown.Option(key=cat_val, text="Categoria selecionada"))

    dd_categoria = ft.Dropdown(
        data="relatorios_dd_categoria",
        width=164,
        value=cat_val,
        options=cat_opts,
        on_select=lambda e: on_select_categoria((e.control.value or None) if e and e.control else None),
        **dd_kwargs,
    )

    pote_val = str(getattr(state, "pote_id", None) or "")
    pote_opts = [ft.dropdown.Option(key="", text="Pote: Todos")]
    for p in potes:
        pid = str(p.get("id") or "").strip()
        if pid:
            pote_opts.append(ft.dropdown.Option(key=pid, text=str(p.get("nome") or "Pote")))
    if pote_val and not any(o.key == pote_val for o in pote_opts):
        pote_opts.append(ft.dropdown.Option(key=pote_val, text="Pote selecionado"))

    dd_pote = ft.Dropdown(
        data="relatorios_dd_pote",
        width=150,
        value=pote_val,
        options=pote_opts,
        on_select=lambda e: on_select_pote((e.control.value or None) if e and e.control else None),
        **dd_kwargs,
    )

    status_val = str(getattr(state, "status", "todos") or "todos").lower()
    if status_val not in ("todos", "pago", "pendente"):
        status_val = "todos"
    dd_status = ft.Dropdown(
        data="relatorios_dd_status",
        width=142,
        value=status_val,
        options=[ft.dropdown.Option(key=k, text=lbl) for k, lbl in STATUS_OPCOES],
        on_select=lambda e: on_select_status((e.control.value or "todos") if e and e.control else "todos"),
        **dd_kwargs,
    )

    sw_internos = ft.Switch(
        data="relatorios_switch_internos",
        value=bool(getattr(state, "incluir_transferencias_demboxes", False)),
        active_color=paleta["primary_active_txt"],
        active_track_color=paleta["primary_active_bg"],
        scale=0.72,
        on_change=lambda e: on_toggle_internos(bool(e.control.value) if e and e.control else False),
    )

    btn_limpar = ft.Container(
        data="relatorios_btn_limpar",
        padding=pad(h=8, v=4),
        border_radius=8,
        ink=True,
        tooltip="Restaurar todos os filtros para o padrão do mês",
        on_click=lambda _: on_limpar_filtros(),
        content=ft.Text(
            "Limpar",
            size=11.5,
            weight=ft.FontWeight.W_600,
            color=paleta["text_muted"],
        ),
    )

    camada_3 = ft.Container(
        bgcolor=paleta["surface_subtle"],
        border=ft.Border(top=ft.BorderSide(1, paleta["outline"])),
        padding=pad(h=16, v=10),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            wrap=True,
            run_spacing=8,
            spacing=10,
            controls=[
                ft.Row(
                    spacing=8,
                    wrap=True,
                    run_spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        btn_periodo,
                        grupo_range,
                        dd_categoria,
                        dd_pote,
                        dd_status,
                    ],
                ),
                ft.Row(
                    spacing=8,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Row(
                            spacing=2,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                sw_internos,
                                ft.Text(
                                    "Transferências / DemBoxes",
                                    size=11,
                                    weight=ft.FontWeight.W_600,
                                    color=paleta["text_muted"],
                                ),
                            ],
                        ),
                        ft.Container(width=1, height=16, bgcolor=paleta["outline"]),
                        btn_limpar,
                    ],
                ),
            ],
        ),
    )

    return ft.Container(
        data="relatorios_command_card_desktop",
        bgcolor=paleta["surface"],
        border_radius=T.RADIUS_XL,
        border=borda(1, paleta["outline"]),
        shadow=paleta["card_shadow"],
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Column(
            spacing=0,
            controls=[camada_1, camada_2, camada_3],
        ),
    )


# =============================================================================
# 6. COMANDO MOBILE + BOTTOMSHEET DE FILTROS AVANÇADOS (< 768px)
# =============================================================================
def construir_command_mobile(
    paleta: dict[str, Any],
    *,
    state: Any,
    contas: list[dict],
    qtd_pendentes: int,
    qtd_filtros_avancados: int,
    txt_busca_control: ft.TextField,
    on_open_filtros_sheet: Callable,
    on_select_banco: Callable[[str | None], None],
    on_select_view: Callable[[str], None],
    on_toggle_preset: Callable[[str], None],
    on_open_periodo: Callable,
) -> ft.Column:
    """Área superior mobile: busca + funil com badge numérico + trilhos horizontais."""
    badge_funil = ft.Container(
        data="relatorios_mobile_badge_filtros",
        visible=(qtd_filtros_avancados > 0),
        width=18,
        height=18,
        border_radius=T.RADIUS_FULL,
        bgcolor=paleta["primary_active_bg"],
        alignment=ft.Alignment(0, 0),
        right=-3,
        top=-3,
        content=ft.Text(
            str(qtd_filtros_avancados),
            size=10,
            weight=ft.FontWeight.W_700,
            color=paleta["primary_active_txt"],
        ),
    )

    btn_funil = ft.Stack(
        width=42,
        height=42,
        clip_behavior=ft.ClipBehavior.NONE,
        controls=[
            ft.Container(
                data="relatorios_mobile_btn_filtros",
                width=42,
                height=42,
                border_radius=T.RADIUS_MD,
                bgcolor=paleta["surface"],
                border=borda(1, paleta["outline"]),
                alignment=ft.Alignment(0, 0),
                ink=True,
                tooltip="Filtros avançados e exportação",
                on_click=lambda _: on_open_filtros_sheet(),
                content=ft.Icon(
                    ft.Icons.TUNE_ROUNDED,
                    size=20,
                    color=paleta["primary_accent"] if qtd_filtros_avancados > 0 else paleta["text_muted"],
                ),
            ),
            badge_funil,
        ],
    )

    topo_busca = ft.Row(
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[txt_busca_control, btn_funil],
    )

    conta_sel = str(getattr(state, "conta_cartao_id", None) or "").strip()
    if conta_sel.lower() == "todos":
        conta_sel = ""
    chips_bancos: list[ft.Control] = [
        _chip_banco(
            paleta,
            label="Todos",
            ativo=(not conta_sel),
            on_click=lambda _: on_select_banco(None),
            data_id="relatorios_chip_banco_todos",
            mobile=True,
        )
    ]
    for conta in contas:
        cid = str(conta.get("id") or "").strip()
        if not cid:
            continue
        chips_bancos.append(
            _chip_banco(
                paleta,
                label=str(conta.get("nome") or conta.get("banco") or "Conta").strip(),
                ativo=(conta_sel == cid),
                on_click=lambda _, _cid=cid: on_select_banco(_cid),
                data_id=f"relatorios_chip_banco_{cid}",
                mobile=True,
            )
        )

    d_ini = getattr(state, "data_inicio", date.today())
    d_fim = getattr(state, "data_fim", date.today())

    faixa_periodo_mobile = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Text(
                "Relatórios & Auditoria",
                size=15,
                weight=ft.FontWeight.W_700,
                color=paleta["text_primary"],
            ),
            ft.Container(
                data="relatorios_btn_periodo",
                padding=pad(h=10, v=5),
                border_radius=T.RADIUS_FULL,
                bgcolor=paleta["surface"],
                border=borda(1, paleta["outline"]),
                ink=True,
                on_click=lambda _: on_open_periodo(),
                content=ft.Row(
                    spacing=5,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.DATE_RANGE_ROUNDED, size=13, color=paleta["primary_accent"]),
                        ft.Text(
                            f"{d_ini.day:02d}/{d_ini.month:02d} – {d_fim.day:02d}/{d_fim.month:02d}",
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=paleta["text_primary"],
                        ),
                    ],
                ),
            ),
        ],
    )

    trilho_bancos = ft.Row(
        spacing=6,
        scroll=ft.ScrollMode.AUTO,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=chips_bancos,
    )

    trilho_atalhos = ft.Row(
        spacing=6,
        scroll=ft.ScrollMode.AUTO,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=_construir_lista_atalhos(
            paleta,
            view_mode=str(getattr(state, "view_mode", "extrato_geral") or "extrato_geral"),
            preset_ativo=getattr(state, "preset_ativo", None),
            qtd_pendentes=qtd_pendentes,
            on_select_view=on_select_view,
            on_toggle_preset=on_toggle_preset,
            mobile=True,
        ),
    )

    return ft.Column(
        data="relatorios_command_card_mobile",
        spacing=8,
        controls=[
            faixa_periodo_mobile,
            topo_busca,
            trilho_bancos,
            trilho_atalhos,
        ],
    )


def abrir_bottom_sheet_filtros_mobile(
    page: ft.Page,
    paleta: dict[str, Any],
    *,
    state: Any,
    categorias: list[dict],
    potes: list[dict],
    on_aplicar: Callable[[dict[str, Any]], None],
    on_limpar: Callable,
    on_open_periodo: Callable,
    on_select_periodo_preset: Callable[[str], None],
    on_export_csv: Callable,
    on_export_pdf: Callable,
) -> ft.BottomSheet:
    """Abre o BottomSheet mobile de filtros avançados, ordenação e exportação."""
    sel_cat = [str(getattr(state, "categoria_id", None) or "")]
    sel_pote = [str(getattr(state, "pote_id", None) or "")]
    sel_status = [str(getattr(state, "status", "todos") or "todos").lower()]
    sel_ord = [str(getattr(state, "ordenacao", "data_desc") or "data_desc")]
    sel_internos = [bool(getattr(state, "incluir_transferencias_demboxes", False))]

    dd_style = dict(
        dense=True,
        filled=True,
        fill_color=paleta["surface_subtle"],
        border_color=paleta["outline"],
        border_radius=12,
        text_size=13,
        color=paleta["text_primary"],
    )

    dd_cat = ft.Dropdown(
        label="Categoria",
        value=sel_cat[0],
        options=[ft.dropdown.Option(key="", text="Todas as categorias")] + [
            ft.dropdown.Option(key=str(c["id"]), text=str(c.get("nome") or "Categoria"))
            for c in categorias if c.get("id")
        ],
        on_select=lambda e: sel_cat.__setitem__(0, str(e.control.value or "")) if e and e.control else None,
        **dd_style,
    )
    dd_pote = ft.Dropdown(
        label="Pote Financeiro",
        value=sel_pote[0],
        options=[ft.dropdown.Option(key="", text="Todos os potes")] + [
            ft.dropdown.Option(key=str(p["id"]), text=str(p.get("nome") or "Pote"))
            for p in potes if p.get("id")
        ],
        on_select=lambda e: sel_pote.__setitem__(0, str(e.control.value or "")) if e and e.control else None,
        **dd_style,
    )
    dd_status = ft.Dropdown(
        label="Status",
        value=sel_status[0] if sel_status[0] in ("todos", "pago", "pendente") else "todos",
        options=[ft.dropdown.Option(key=k, text=lbl.replace("Status: ", "")) for k, lbl in STATUS_OPCOES],
        on_select=lambda e: sel_status.__setitem__(0, str(e.control.value or "todos")) if e and e.control else None,
        **dd_style,
    )
    dd_ord = ft.Dropdown(
        label="Ordenação",
        value=sel_ord[0],
        options=[ft.dropdown.Option(key=k, text=lbl) for k, lbl in ORDENACAO_OPCOES],
        on_select=lambda e: sel_ord.__setitem__(0, str(e.control.value or "data_desc")) if e and e.control else None,
        **dd_style,
    )
    sw_int = ft.Switch(
        value=sel_internos[0],
        active_color=paleta["primary_active_txt"],
        active_track_color=paleta["primary_active_bg"],
        on_change=lambda e: sel_internos.__setitem__(0, bool(e.control.value)) if e and e.control else None,
    )

    sheet_ref: list[ft.BottomSheet | None] = [None]

    def _fechar():
        T.fechar_dialogo(page, sheet_ref[0])

    def _confirmar(_=None):
        _fechar()
        on_aplicar({
            "categoria_id": sel_cat[0] or None,
            "pote_id": sel_pote[0] or None,
            "status": sel_status[0] or "todos",
            "ordenacao": sel_ord[0] or "data_desc",
            "incluir_transferencias_demboxes": sel_internos[0],
        })

    def _limpar(_=None):
        _fechar()
        on_limpar()

    periodo_preset = str(getattr(state, "periodo_preset", "mes") or "custom").lower()
    d_ini = getattr(state, "data_inicio", date.today())
    d_fim = getattr(state, "data_fim", date.today())

    def _pill_p(chave: str, rot: str) -> ft.Container:
        at = periodo_preset == chave
        return ft.Container(
            expand=1,
            height=34,
            border_radius=10,
            bgcolor=paleta["primary_active_bg"] if at else paleta["surface_subtle"],
            border=None if at else borda(1, paleta["outline"]),
            alignment=ft.Alignment(0, 0),
            ink=True,
            on_click=lambda _, c=chave: (_fechar(), on_select_periodo_preset(c)),
            content=ft.Text(
                rot,
                size=12,
                weight=ft.FontWeight.W_600,
                color=paleta["primary_active_txt"] if at else paleta["text_primary"],
            ),
        )

    sheet = ft.BottomSheet(
        bgcolor=paleta["surface"],
        scrollable=True,
        show_drag_handle=True,
        content=ft.Container(
            padding=pad(left=18, right=18, top=6, bottom=24),
            content=ft.Column(
                spacing=12,
                tight=True,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Filtros & Exportação", size=16, weight=ft.FontWeight.W_700, color=paleta["text_primary"]),
                            ft.IconButton(ft.Icons.CLOSE_ROUNDED, icon_size=20, icon_color=paleta["text_muted"], on_click=lambda _: _fechar()),
                        ],
                    ),
                    ft.Container(
                        padding=pad(h=12, v=10),
                        border_radius=12,
                        bgcolor=paleta["surface_subtle"],
                        border=borda(1, paleta["outline"]),
                        ink=True,
                        on_click=lambda _: (_fechar(), on_open_periodo()),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Row(
                                    spacing=8,
                                    controls=[
                                        ft.Icon(ft.Icons.DATE_RANGE_ROUNDED, size=18, color=paleta["primary_accent"]),
                                        ft.Text(formatar_periodo_curto(d_ini, d_fim), size=13, weight=ft.FontWeight.W_600, color=paleta["text_primary"]),
                                    ],
                                ),
                                ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, size=18, color=paleta["text_muted"]),
                            ],
                        ),
                    ),
                    ft.Row(
                        spacing=8,
                        controls=[
                            _pill_p("mes", "Mês"),
                            _pill_p("30d", "30 dias"),
                            _pill_p("6m", "6 meses"),
                        ],
                    ),
                    dd_cat,
                    dd_pote,
                    dd_status,
                    dd_ord,
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text("Incluir Transferências / DemBoxes", size=13, weight=ft.FontWeight.W_500, color=paleta["text_primary"]),
                            sw_int,
                        ],
                    ),
                    ft.Divider(height=1, color=paleta["outline"]),
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Container(
                                expand=1,
                                height=40,
                                border_radius=12,
                                bgcolor=paleta["surface_subtle"],
                                border=borda(1, paleta["outline"]),
                                alignment=ft.Alignment(0, 0),
                                ink=True,
                                on_click=lambda _: (_fechar(), on_export_csv()),
                                content=ft.Row(
                                    spacing=6,
                                    tight=True,
                                    controls=[
                                        ft.Icon(ft.Icons.DOWNLOAD_ROUNDED, size=16, color=paleta["primary_accent"]),
                                        ft.Text("Exportar CSV", size=12, weight=ft.FontWeight.W_600, color=paleta["text_primary"]),
                                    ],
                                ),
                            ),
                            ft.Container(
                                expand=1,
                                height=40,
                                border_radius=12,
                                bgcolor=paleta["surface_subtle"],
                                border=borda(1, paleta["outline"]),
                                alignment=ft.Alignment(0, 0),
                                ink=True,
                                on_click=lambda _: (_fechar(), on_export_pdf()),
                                content=ft.Row(
                                    spacing=6,
                                    tight=True,
                                    controls=[
                                        ft.Icon(ft.Icons.PICTURE_AS_PDF_ROUNDED, size=16, color=paleta["despesa"]),
                                        ft.Text("Exportar PDF", size=12, weight=ft.FontWeight.W_600, color=paleta["text_primary"]),
                                    ],
                                ),
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.Container(
                                expand=1,
                                height=42,
                                border_radius=12,
                                bgcolor=paleta["surface_subtle"],
                                border=borda(1, paleta["outline"]),
                                alignment=ft.Alignment(0, 0),
                                ink=True,
                                on_click=_limpar,
                                content=ft.Text("Limpar", size=13, weight=ft.FontWeight.W_600, color=paleta["text_muted"]),
                            ),
                            ft.Container(
                                expand=2,
                                height=42,
                                border_radius=12,
                                bgcolor=paleta["primary_active_bg"],
                                alignment=ft.Alignment(0, 0),
                                ink=True,
                                on_click=_confirmar,
                                content=ft.Text("Aplicar Filtros", size=13, weight=ft.FontWeight.W_700, color=paleta["primary_active_txt"]),
                            ),
                        ],
                    ),
                ],
            ),
        ),
    )
    sheet_ref[0] = sheet
    T.abrir_dialogo(page, sheet)
    return sheet


# =============================================================================
# 7. FAIXA DE 4 CARDS DE MÉTRICAS (CLICÁVEIS + MODO PRIVACIDADE)
# =============================================================================
def construir_metric_cards_strip(
    paleta: dict[str, Any],
    *,
    metricas: dict[str, Any],
    preset_ativo: str | None,
    privacidade: bool,
    mobile: bool,
    on_click_entradas: Callable,
    on_click_saidas: Callable,
) -> ft.ResponsiveRow:
    """
    Constrói a faixa de 4 cards de resumo do recorte atual:
      1. Lançamentos Filtrados (contagem inteira — nunca mascarada)
      2. Total Entradas (+R$ ... > — clicável, alterna Só Receitas)
      3. Total Saídas (-R$ ... > — clicável, alterna Só Despesas)
      4. Saldo do Recorte (destaque semântico com borda/gradiente adaptativo)
    """
    qtd = int(metricas.get("quantidade", metricas.get("qtd", 0)) or 0)
    entradas = float(metricas.get("total_entradas", metricas.get("entradas", 0.0)) or 0.0)
    saidas = float(metricas.get("total_saidas", metricas.get("saidas", 0.0)) or 0.0)
    saldo = float(metricas.get("saldo_recorte", metricas.get("saldo", entradas - saidas)) or 0.0)

    if saldo > 0.005:
        cor_saldo = paleta["receita"]
        borda_saldo = paleta["saldo_pos_border"]
        grad_saldo = paleta["saldo_pos_grad"]
    elif saldo < -0.005:
        cor_saldo = paleta["despesa"]
        borda_saldo = paleta["saldo_neg_border"]
        grad_saldo = paleta["saldo_neg_grad"]
    else:
        cor_saldo = paleta["neutral"]
        borda_saldo = paleta["outline"]
        grad_saldo = None

    def _card_metrica(
        *,
        data_id: str,
        rotulo: str,
        valor_str: str,
        cor_valor: str,
        clicavel: bool = False,
        ativo: bool = False,
        on_click: Callable | None = None,
        borda_custom: str | None = None,
        gradiente: ft.LinearGradient | None = None,
    ) -> ft.Container:
        cor_borda = borda_custom or (paleta["view_active_border"] if ativo else paleta["outline"])
        val_controls: list[ft.Control] = [
            ft.Text(
                valor_str,
                size=14,
                weight=ft.FontWeight.W_700 if mobile else ft.FontWeight.W_600,
                color=cor_valor,
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        ]
        if clicavel:
            val_controls.append(
                ft.Icon(
                    ft.Icons.CHEVRON_RIGHT_ROUNDED,
                    size=14,
                    color=paleta["text_muted"],
                )
            )

        if mobile:
            interno: ft.Control = ft.Column(
                spacing=4,
                tight=True,
                controls=[
                    ft.Text(
                        rotulo,
                        size=11,
                        weight=ft.FontWeight.W_500,
                        color=paleta["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Row(
                        spacing=4,
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=val_controls,
                    ),
                ],
            )
        else:
            interno = ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Text(
                        rotulo,
                        size=12,
                        weight=ft.FontWeight.W_500,
                        color=paleta["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Row(
                        spacing=3,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=val_controls,
                    ),
                ],
            )

        return ft.Container(
            data=data_id,
            col={"xs": 6, "md": 3},
            bgcolor=None if gradiente is not None else paleta["surface"],
            gradient=gradiente,
            border_radius=T.RADIUS_MD,
            border=borda(1, cor_borda),
            shadow=paleta["card_shadow"],
            padding=pad(h=12 if mobile else 14, v=10),
            ink=clicavel,
            on_click=on_click if clicavel else None,
            content=interno,
        )

    return ft.ResponsiveRow(
        data="relatorios_metric_cards_strip",
        spacing=8 if mobile else 12,
        run_spacing=8 if mobile else 12,
        controls=[
            _card_metrica(
                data_id="relatorios_metric_qtd",
                rotulo="Lançamentos Filtrados",
                valor_str=str(qtd),
                cor_valor=paleta["text_primary"],
            ),
            _card_metrica(
                data_id="relatorios_metric_entradas",
                rotulo="Total Entradas",
                valor_str=formatar_valor_privacidade(entradas, privacidade, sinal_fixo="+"),
                cor_valor=paleta["receita"],
                clicavel=True,
                ativo=(preset_ativo == "receitas"),
                on_click=lambda _: on_click_entradas(),
            ),
            _card_metrica(
                data_id="relatorios_metric_saidas",
                rotulo="Total Saídas",
                valor_str=formatar_valor_privacidade(saidas, privacidade, sinal_fixo="-"),
                cor_valor=paleta["despesa"],
                clicavel=True,
                ativo=(preset_ativo == "despesas"),
                on_click=lambda _: on_click_saidas(),
            ),
            _card_metrica(
                data_id="relatorios_metric_saldo",
                rotulo="Saldo do Recorte",
                valor_str=formatar_valor_privacidade(saldo, privacidade, sinal_explicito=True),
                cor_valor=cor_saldo,
                borda_custom=borda_saldo,
                gradiente=grad_saldo,
            ),
        ],
    )


# =============================================================================
# 8. PÍLULAS DE LINHA (CONTA/CARTÃO, POTE, STATUS)
# =============================================================================
def _pilula_conta_ou_cartao(
    paleta: dict[str, Any],
    item: dict,
    on_filter_conta: Callable[[str], None] | None = None,
) -> ft.Container:
    eh_cartao = _eh_item_cartao(item)
    nome = str(
        item.get("cartao_nome")
        or item.get("conta_nome")
        or ("Cartão" if eh_cartao else "Conta")
    ).strip()
    alvo_id = str(item.get("cartao_id") or item.get("conta_id") or "").strip()

    if eh_cartao:
        bg = paleta["badge_pendente_bg"]
        bd = paleta["badge_pendente_border"]
        fg = paleta["badge_pendente_txt"]
    else:
        bg = paleta["badge_conta_bg"]
        bd = paleta["badge_conta_border"]
        fg = paleta["badge_conta_txt"]

    clicavel = bool(alvo_id and callable(on_filter_conta))
    return ft.Container(
        data=f"relatorios_badge_conta_{item.get('id', '')}",
        padding=pad(h=8, v=3),
        border_radius=T.RADIUS_SM,
        bgcolor=bg,
        border=borda(1, bd),
        ink=clicavel,
        tooltip=f"Filtrar por {nome}" if clicavel else None,
        on_click=(lambda _, _id=alvo_id: on_filter_conta(_id)) if clicavel else None,
        content=ft.Text(
            nome,
            size=11,
            weight=ft.FontWeight.W_600,
            color=fg,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
    )


def _pilula_pote_item(paleta: dict[str, Any], item: dict) -> ft.Container:
    if _eh_item_transferencia(item):
        return ft.Container(
            padding=pad(h=9, v=3),
            border_radius=T.RADIUS_FULL,
            bgcolor=paleta["badge_transf_bg"],
            border=borda(1, paleta["badge_transf_border"]),
            content=ft.Text(
                "Transferência",
                size=10.5,
                weight=ft.FontWeight.W_600,
                color=paleta["badge_transf_txt"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
        )

    if _eh_item_dembox_neutro(item):
        nome_box = str(item.get("caixinha_nome") or "DemBox").strip()
        return ft.Container(
            padding=pad(h=9, v=3),
            border_radius=T.RADIUS_FULL,
            bgcolor=paleta["badge_transf_bg"],
            border=borda(1, paleta["badge_transf_border"]),
            content=ft.Text(
                f"DemBox · {nome_box}" if nome_box != "DemBox" else "DemBox",
                size=10.5,
                weight=ft.FontWeight.W_600,
                color=paleta["badge_transf_txt"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
        )

    pote_nome = str(item.get("pote_nome") or "").strip()
    pote_pos = item.get("pote_posicao")
    if _eh_item_receita(item) and not pote_nome and pote_pos is None:
        return ft.Container(
            padding=pad(h=9, v=3),
            border_radius=T.RADIUS_FULL,
            bgcolor=paleta["badge_pago_bg"],
            border=borda(1, paleta["badge_pago_border"]),
            content=ft.Text(
                "Entrada",
                size=10.5,
                weight=ft.FontWeight.W_600,
                color=paleta["badge_pago_txt"],
                max_lines=1,
            ),
        )
    if not pote_nome and pote_pos is None:
        return ft.Container(
            padding=pad(h=9, v=3),
            border_radius=T.RADIUS_FULL,
            bgcolor=paleta["surface_alt"],
            border=borda(1, paleta["outline"]),
            content=ft.Text(
                "Sem pote",
                size=10.5,
                weight=ft.FontWeight.W_500,
                color=paleta["text_muted"],
                max_lines=1,
            ),
        )

    cor_pote = TT.cor_pote_adaptativa(
        posicao=int(pote_pos) if pote_pos is not None else None,
        nome=pote_nome,
        cor_salva=item.get("pote_cor"),
        is_dark=paleta["is_dark"],
    )
    bg_p, bd_p, txt_p = TT.estilo_banner_adaptativo(cor_pote, is_dark=paleta["is_dark"])
    rotulo = pote_nome or TT.nome_pote_padrao(int(pote_pos))
    return ft.Container(
        padding=pad(h=9, v=3),
        border_radius=T.RADIUS_FULL,
        bgcolor=bg_p,
        border=borda(1, bd_p),
        content=ft.Text(
            rotulo,
            size=10.5,
            weight=ft.FontWeight.W_600,
            color=txt_p,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
    )


def _pilula_status_item(paleta: dict[str, Any], item: dict) -> ft.Container:
    status_raw = str(item.get("status") or "Pago").strip()
    eh_pago = status_raw.lower() == "pago"
    return ft.Container(
        padding=pad(h=8, v=3),
        border_radius=T.RADIUS_FULL,
        bgcolor=paleta["badge_pago_bg"] if eh_pago else paleta["badge_pendente_bg"],
        border=borda(1, paleta["badge_pago_border"] if eh_pago else paleta["badge_pendente_border"]),
        content=ft.Text(
            "Pago" if eh_pago else "Pendente",
            size=10.5,
            weight=ft.FontWeight.W_600,
            color=paleta["badge_pago_txt"] if eh_pago else paleta["badge_pendente_txt"],
            max_lines=1,
        ),
    )


def _valor_e_cor_item(paleta: dict[str, Any], item: dict, privacidade: bool) -> tuple[str, str]:
    valor = float(item.get("valor") or 0.0)
    if _eh_item_transferencia(item):
        return (
            "R$ ••••" if privacidade else f"⇄ {formatar_moeda(abs(valor))}",
            paleta["info"],
        )
    if _eh_item_dembox_neutro(item):
        return (
            "R$ ••••" if privacidade else f"• {formatar_moeda(abs(valor))}",
            paleta["neutral"],
        )
    if _eh_item_receita(item) or valor < -0.005:
        return (
            formatar_valor_privacidade(abs(valor), privacidade, sinal_fixo="+"),
            paleta["receita"],
        )
    return (
        formatar_valor_privacidade(abs(valor), privacidade, sinal_fixo="-"),
        paleta["despesa"],
    )


def _botoes_acoes_item(
    paleta: dict[str, Any],
    item: dict,
    *,
    on_toggle_status: Callable[[dict], None],
    on_edit: Callable[[dict], None],
    on_delete: Callable[[dict], None],
    mobile: bool = False,
) -> ft.Row:
    item_id = str(item.get("id") or "")
    eh_pago = str(item.get("status") or "Pago").strip().lower() == "pago"
    eh_cartao = _eh_item_cartao(item)
    sz = 28 if mobile else 26

    def _btn(data_id: str, icone, cor: str, tooltip: str, handler: Callable) -> ft.Container:
        return ft.Container(
            data=data_id,
            width=sz,
            height=sz,
            border_radius=T.RADIUS_SM,
            alignment=ft.Alignment(0, 0),
            ink=True,
            tooltip=tooltip,
            on_click=lambda _: handler(item),
            content=ft.Icon(icone, size=16, color=cor),
        )

    return ft.Row(
        spacing=2 if mobile else 4,
        tight=True,
        alignment=ft.MainAxisAlignment.END,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            _btn(
                f"relatorios_acao_status_{item_id}",
                ft.Icons.CHECK_CIRCLE_ROUNDED if eh_pago else ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED,
                paleta["neutral"] if eh_cartao else (paleta["primary_accent"] if eh_pago else paleta["amber"]),
                "Compras no cartão são quitadas via fatura" if eh_cartao else ("Marcar como Pendente" if eh_pago else "Marcar como Pago"),
                on_toggle_status,
            ),
            _btn(
                f"relatorios_acao_editar_{item_id}",
                ft.Icons.EDIT_OUTLINED,
                paleta["text_muted"],
                "Editar lançamento",
                on_edit,
            ),
            _btn(
                f"relatorios_acao_excluir_{item_id}",
                ft.Icons.DELETE_OUTLINE_ROUNDED,
                paleta["despesa_soft"],
                "Excluir lançamento",
                on_delete,
            ),
        ],
    )


# =============================================================================
# 9. VISÃO 1: EXTRATO DETALHADO (DESKTOP TABLE + MOBILE CARDS + EMPTY STATE)
# =============================================================================
def _linha_extrato_desktop(
    paleta: dict[str, Any],
    item: dict,
    *,
    selecionado: bool,
    privacidade: bool,
    on_toggle_select: Callable[[str, bool], None],
    on_filter_conta: Callable[[str], None],
    on_toggle_status: Callable[[dict], None],
    on_edit: Callable[[dict], None],
    on_delete: Callable[[dict], None],
) -> ft.Container:
    item_id = str(item.get("id") or "")
    dt_str = formatar_data_curta_item(
        item.get("data_efetiva") or item.get("data_vencimento") or item.get("data")
    )
    desc = str(item.get("descricao") or item.get("categoria_nome") or "Lançamento").strip()
    cat_nome = str(item.get("categoria_nome") or "Sem categoria").strip()
    sub_nome = str(item.get("subcategoria_nome") or "").strip()
    partes_sub = [cat_nome]
    if sub_nome:
        partes_sub.append(sub_nome)
    p_at = item.get("parcela_atual")
    p_tot = item.get("total_parcelas")
    if p_at and p_tot and int(p_tot) > 1:
        partes_sub.append(f"Parcela {int(p_at)}/{int(p_tot)}")
    sub_texto = " · ".join(partes_sub)

    cor_dot = TT.cor_categoria_adaptativa(
        cat_nome,
        cor_salva=item.get("categoria_cor"),
        is_dark=paleta["is_dark"],
    )
    val_txt, val_cor = _valor_e_cor_item(paleta, item, privacidade)

    chk = ft.Checkbox(
        data=f"relatorios_chk_item_{item_id}",
        value=selecionado,
        active_color=paleta["primary_active_bg"],
        check_color=paleta["primary_active_txt"],
        scale=0.85,
        on_change=lambda e, _id=item_id: on_toggle_select(_id, bool(e.control.value) if e and e.control else False),
    )

    return ft.Container(
        data=f"relatorios_row_item_{item_id}",
        padding=pad(h=16, v=11),
        bgcolor=paleta["selected_row_bg"] if selecionado else paleta["surface"],
        border=borda_bottom(1, paleta["row_divider"]),
        content=ft.Row(
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(width=24, alignment=ft.Alignment(0, 0), content=chk),
                ft.Container(
                    width=48,
                    content=ft.Text(dt_str, size=12, color=paleta["text_muted"]),
                ),
                ft.Row(
                    spacing=10,
                    expand=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(width=10, height=10, border_radius=5, bgcolor=cor_dot),
                        ft.Column(
                            spacing=1,
                            expand=True,
                            controls=[
                                ft.Text(
                                    desc,
                                    size=12.5,
                                    weight=ft.FontWeight.W_500,
                                    color=paleta["text_primary"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    sub_texto,
                                    size=11.5,
                                    color=paleta["text_muted"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    ],
                ),
                ft.Container(
                    width=116,
                    alignment=ft.Alignment(-1, 0),
                    content=_pilula_conta_ou_cartao(paleta, item, on_filter_conta=on_filter_conta),
                ),
                ft.Container(
                    width=116,
                    alignment=ft.Alignment(-1, 0),
                    content=_pilula_pote_item(paleta, item),
                ),
                ft.Container(
                    width=82,
                    alignment=ft.Alignment(-1, 0),
                    content=_pilula_status_item(paleta, item),
                ),
                ft.Container(
                    width=112,
                    alignment=ft.Alignment(1, 0),
                    content=ft.Text(
                        val_txt,
                        size=13.5,
                        weight=ft.FontWeight.W_600,
                        color=val_cor,
                        text_align=ft.TextAlign.RIGHT,
                        max_lines=1,
                    ),
                ),
                ft.Container(
                    width=88,
                    alignment=ft.Alignment(1, 0),
                    content=_botoes_acoes_item(
                        paleta,
                        item,
                        on_toggle_status=on_toggle_status,
                        on_edit=on_edit,
                        on_delete=on_delete,
                        mobile=False,
                    ),
                ),
            ],
        ),
    )


def _card_extrato_mobile(
    paleta: dict[str, Any],
    item: dict,
    *,
    selecionado: bool,
    privacidade: bool,
    on_toggle_select: Callable[[str, bool], None],
    on_filter_conta: Callable[[str], None],
    on_toggle_status: Callable[[dict], None],
    on_edit: Callable[[dict], None],
    on_delete: Callable[[dict], None],
) -> ft.Container:
    item_id = str(item.get("id") or "")
    dt_str = formatar_data_curta_item(
        item.get("data_efetiva") or item.get("data_vencimento") or item.get("data")
    )
    desc = str(item.get("descricao") or item.get("categoria_nome") or "Lançamento").strip()
    cat_nome = str(item.get("categoria_nome") or "Sem categoria").strip()
    sub_nome = str(item.get("subcategoria_nome") or "").strip()
    meta_partes = [dt_str, cat_nome]
    if sub_nome:
        meta_partes.append(sub_nome)
    p_at = item.get("parcela_atual")
    p_tot = item.get("total_parcelas")
    if p_at and p_tot and int(p_tot) > 1:
        meta_partes.append(f"{int(p_at)}/{int(p_tot)}")

    cor_dot = TT.cor_categoria_adaptativa(
        cat_nome,
        cor_salva=item.get("categoria_cor"),
        is_dark=paleta["is_dark"],
    )
    val_txt, val_cor = _valor_e_cor_item(paleta, item, privacidade)

    chk = ft.Checkbox(
        data=f"relatorios_chk_item_{item_id}",
        value=selecionado,
        active_color=paleta["primary_active_bg"],
        check_color=paleta["primary_active_txt"],
        scale=0.85,
        on_change=lambda e, _id=item_id: on_toggle_select(_id, bool(e.control.value) if e and e.control else False),
    )

    return ft.Container(
        data=f"relatorios_row_item_{item_id}",
        padding=pad(all_=12),
        border_radius=T.RADIUS_MD,
        bgcolor=paleta["selected_row_bg"] if selecionado else paleta["surface"],
        border=borda(1, paleta["view_active_border"] if selecionado else paleta["outline"]),
        content=ft.Column(
            spacing=6,
            controls=[
                ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(width=24, height=24, alignment=ft.Alignment(0, 0), content=chk),
                        ft.Container(width=8, height=8, border_radius=4, bgcolor=cor_dot),
                        ft.Text(
                            desc,
                            size=13,
                            weight=ft.FontWeight.W_600,
                            color=paleta["text_primary"],
                            expand=True,
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        ft.Text(
                            val_txt,
                            size=13.5,
                            weight=ft.FontWeight.W_700,
                            color=val_cor,
                            max_lines=1,
                        ),
                    ],
                ),
                ft.Container(
                    padding=pad(left=32),
                    content=ft.Text(
                        " · ".join(meta_partes),
                        size=11.5,
                        color=paleta["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=6,
                    controls=[
                        ft.Row(
                            spacing=4,
                            wrap=True,
                            run_spacing=4,
                            expand=True,
                            controls=[
                                _pilula_conta_ou_cartao(paleta, item, on_filter_conta=on_filter_conta),
                                _pilula_pote_item(paleta, item),
                                _pilula_status_item(paleta, item),
                            ],
                        ),
                        _botoes_acoes_item(
                            paleta,
                            item,
                            on_toggle_status=on_toggle_status,
                            on_edit=on_edit,
                            on_delete=on_delete,
                            mobile=True,
                        ),
                    ],
                ),
            ],
        ),
    )


def construir_empty_state_relatorios(
    paleta: dict[str, Any],
    *,
    tem_filtros_ativos: bool,
    on_limpar_filtros: Callable,
    on_novo_lancamento: Callable,
) -> ft.Container:
    botoes: list[ft.Control] = []
    if tem_filtros_ativos:
        botoes.append(
            ft.Container(
                data="relatorios_empty_btn_limpar",
                padding=pad(h=16, v=10),
                border_radius=10,
                bgcolor=paleta["surface_alt"],
                border=borda(1, paleta["outline"]),
                ink=True,
                on_click=lambda _: on_limpar_filtros(),
                content=ft.Text(
                    "Limpar filtros",
                    size=12.5,
                    weight=ft.FontWeight.W_600,
                    color=paleta["text_primary"],
                ),
            )
        )
    botoes.append(
        ft.Container(
            data="relatorios_empty_btn_novo",
            padding=pad(h=16, v=10),
            border_radius=10,
            bgcolor=paleta["primary_active_bg"],
            ink=True,
            on_click=lambda _: on_novo_lancamento(),
            content=ft.Row(
                spacing=6,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.ADD_ROUNDED, size=16, color=paleta["primary_active_txt"]),
                    ft.Text(
                        "Novo Lançamento",
                        size=12.5,
                        weight=ft.FontWeight.W_600,
                        color=paleta["primary_active_txt"],
                    ),
                ],
            ),
        )
    )

    return ft.Container(
        data="relatorios_empty_state",
        padding=pad(h=24, v=44),
        alignment=ft.Alignment(0, 0),
        content=ft.Column(
            spacing=10,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    width=60,
                    height=60,
                    border_radius=30,
                    bgcolor=paleta["surface_alt"],
                    alignment=ft.Alignment(0, 0),
                    content=ft.Icon(ft.Icons.RECEIPT_LONG_OUTLINED, size=30, color=paleta["text_muted"]),
                ),
                ft.Text(
                    "Nenhum lançamento encontrado",
                    size=15.5,
                    weight=ft.FontWeight.W_700,
                    color=paleta["text_primary"],
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Text(
                    "Ajuste os filtros ou o período selecionado para auditar suas movimentações.",
                    size=12.5,
                    color=paleta["text_muted"],
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Container(height=4),
                ft.Row(
                    spacing=10,
                    wrap=True,
                    alignment=ft.MainAxisAlignment.CENTER,
                    controls=botoes,
                ),
            ],
        ),
    )


def construir_card_extrato_detalhado(
    paleta: dict[str, Any],
    *,
    lancamentos: list[dict],
    grupos_dia: list[dict] | None,
    agrupado_por_dia: bool,
    ordenacao: str,
    selecionados_ids: set[str],
    privacidade: bool,
    mobile: bool,
    tem_filtros_ativos: bool,
    on_change_ordenacao: Callable[[str], None],
    on_toggle_select_all: Callable[[bool], None],
    on_toggle_select_item: Callable[[str, bool], None],
    on_filter_conta: Callable[[str], None],
    on_toggle_status: Callable[[dict], None],
    on_edit_item: Callable[[dict], None],
    on_delete_item: Callable[[dict], None],
    on_limpar_filtros: Callable,
    on_novo_lancamento: Callable,
    limite_visivel: int | None = 50,
    passo_paginacao: int = 50,
    on_carregar_mais: Callable[[], None] | None = None,
) -> ft.Container:
    """Card principal `Extrato Detalhado` (Desktop tabular + Mobile cards empilhados)."""
    dd_ord = ft.Dropdown(
        data="relatorios_dd_ordenacao",
        width=154,
        dense=True,
        filled=True,
        fill_color=paleta["input_bg"],
        border_color=paleta["outline"],
        border_radius=T.RADIUS_FULL,
        text_size=11.5,
        color=paleta["text_primary"],
        content_padding=pad(h=12, v=4),
        value=ordenacao if any(k == ordenacao for k, _ in ORDENACAO_OPCOES) else "data_desc",
        options=[ft.dropdown.Option(key=k, text=f"Ordenar: {lbl}") for k, lbl in ORDENACAO_OPCOES],
        on_select=lambda e: on_change_ordenacao(str(e.control.value or "data_desc")) if e and e.control else None,
    )

    cabecalho_card = ft.Container(
        padding=pad(h=16, v=14),
        border=borda_bottom(1, paleta["outline"]),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Row(
                    spacing=8,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.RECEIPT_LONG_ROUNDED, size=18, color=paleta["primary_accent"]),
                        ft.Text(
                            "Extrato Detalhado",
                            size=15 if mobile else 16,
                            weight=ft.FontWeight.W_600,
                            color=paleta["text_primary"],
                        ),
                    ],
                ),
                dd_ord,
            ],
        ),
    )

    ids_visiveis = [str(it.get("id")) for it in lancamentos if it.get("id")]
    todos_selecionados = bool(ids_visiveis) and all(iid in selecionados_ids for iid in ids_visiveis)

    corpo_controls: list[ft.Control] = [cabecalho_card]

    if not lancamentos:
        corpo_controls.append(
            construir_empty_state_relatorios(
                paleta,
                tem_filtros_ativos=tem_filtros_ativos,
                on_limpar_filtros=on_limpar_filtros,
                on_novo_lancamento=on_novo_lancamento,
            )
        )
    else:
        if not mobile:
            # Cabeçalho das colunas Desktop
            chk_todos = ft.Checkbox(
                data="relatorios_chk_todos",
                value=todos_selecionados,
                active_color=paleta["primary_active_bg"],
                check_color=paleta["primary_active_txt"],
                scale=0.85,
                on_change=lambda e: on_toggle_select_all(bool(e.control.value) if e and e.control else False),
            )
            header_cols = ft.Container(
                padding=pad(h=16, v=9),
                bgcolor=paleta["surface_subtle"],
                border=borda_bottom(1, paleta["outline"]),
                content=ft.Row(
                    spacing=12,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(width=24, alignment=ft.Alignment(0, 0), content=chk_todos),
                        ft.Container(width=48, content=ft.Text("DATA", size=11, weight=ft.FontWeight.W_600, color=paleta["text_muted"])),
                        ft.Text("DESCRIÇÃO & SUBCATEGORIA", size=11, weight=ft.FontWeight.W_600, color=paleta["text_muted"], expand=True),
                        ft.Container(width=116, content=ft.Text("CONTA / CARTÃO", size=11, weight=ft.FontWeight.W_600, color=paleta["text_muted"])),
                        ft.Container(width=116, content=ft.Text("POTE FINANCEIRO", size=11, weight=ft.FontWeight.W_600, color=paleta["text_muted"])),
                        ft.Container(width=82, content=ft.Text("STATUS", size=11, weight=ft.FontWeight.W_600, color=paleta["text_muted"])),
                        ft.Container(width=112, alignment=ft.Alignment(1, 0), content=ft.Text("VALOR", size=11, weight=ft.FontWeight.W_600, color=paleta["text_muted"])),
                        ft.Container(width=88, alignment=ft.Alignment(1, 0), content=ft.Text("AÇÕES", size=11, weight=ft.FontWeight.W_600, color=paleta["text_muted"])),
                    ],
                ),
            )
            corpo_controls.append(header_cols)

        total_lancamentos = len(lancamentos)
        cap = (
            max(1, int(limite_visivel))
            if (limite_visivel is not None and int(limite_visivel) > 0)
            else total_lancamentos
        )
        renderizados_count = 0

        lista_linhas: list[ft.Control] = []
        if agrupado_por_dia and grupos_dia:
            for grp in grupos_dia:
                if renderizados_count >= cap:
                    break
                dt_key = str(grp.get("data_iso") or grp.get("data") or "")
                titulo_grp = str(
                    (grp.get("titulo_curto") if mobile else grp.get("titulo"))
                    or formatar_cabecalho_dia(dt_key, mobile=mobile)
                )
                subtotal_dia = float(grp.get("saldo_dia", grp.get("subtotal", 0.0)) or 0.0)
                itens_dia_bruto = list(grp.get("itens") or [])
                restante_cap = cap - renderizados_count
                itens_dia = itens_dia_bruto[:restante_cap]
                if not itens_dia:
                    continue
                subtotal_str = formatar_valor_privacidade(subtotal_dia, privacidade, sinal_explicito=True)
                lista_linhas.append(
                    ft.Container(
                        data=f"relatorios_grupo_dia_{dt_key}",
                        padding=pad(h=12 if mobile else 16, v=7 if mobile else 8),
                        bgcolor=paleta["group_header_bg"],
                        border=ft.Border(
                            top=ft.BorderSide(1, paleta["outline"]),
                            bottom=ft.BorderSide(1, paleta["outline"]),
                        ) if not mobile else None,
                        border_radius=8 if mobile else 0,
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Text(
                                    titulo_grp,
                                    size=11.5,
                                    weight=ft.FontWeight.W_600,
                                    color=paleta["text_primary"],
                                ),
                                ft.Text(
                                    f"Saldo do dia: {subtotal_str}" if not mobile else f"Saldo: {subtotal_str}",
                                    size=11.5,
                                    color=paleta["text_muted"],
                                ),
                            ],
                        ),
                    )
                )
                for it in itens_dia:
                    iid = str(it.get("id") or "")
                    renderizados_count += 1
                    if mobile:
                        lista_linhas.append(
                            _card_extrato_mobile(
                                paleta,
                                it,
                                selecionado=(iid in selecionados_ids),
                                privacidade=privacidade,
                                on_toggle_select=on_toggle_select_item,
                                on_filter_conta=on_filter_conta,
                                on_toggle_status=on_toggle_status,
                                on_edit=on_edit_item,
                                on_delete=on_delete_item,
                            )
                        )
                    else:
                        lista_linhas.append(
                            _linha_extrato_desktop(
                                paleta,
                                it,
                                selecionado=(iid in selecionados_ids),
                                privacidade=privacidade,
                                on_toggle_select=on_toggle_select_item,
                                on_filter_conta=on_filter_conta,
                                on_toggle_status=on_toggle_status,
                                on_edit=on_edit_item,
                                on_delete=on_delete_item,
                            )
                        )
        else:
            # Lista plana (ordenação por valor: Maior valor / Menor valor)
            for it in lancamentos[:cap]:
                iid = str(it.get("id") or "")
                renderizados_count += 1
                if mobile:
                    lista_linhas.append(
                        _card_extrato_mobile(
                            paleta,
                            it,
                            selecionado=(iid in selecionados_ids),
                            privacidade=privacidade,
                            on_toggle_select=on_toggle_select_item,
                            on_filter_conta=on_filter_conta,
                            on_toggle_status=on_toggle_status,
                            on_edit=on_edit_item,
                            on_delete=on_delete_item,
                        )
                    )
                else:
                    lista_linhas.append(
                        _linha_extrato_desktop(
                            paleta,
                            it,
                            selecionado=(iid in selecionados_ids),
                            privacidade=privacidade,
                            on_toggle_select=on_toggle_select_item,
                            on_filter_conta=on_filter_conta,
                            on_toggle_status=on_toggle_status,
                            on_edit=on_edit_item,
                            on_delete=on_delete_item,
                        )
                    )

        if mobile:
            corpo_controls.append(
                ft.Container(
                    padding=pad(all_=12),
                    content=ft.Column(spacing=8, controls=lista_linhas),
                )
            )
        else:
            corpo_controls.append(ft.Column(spacing=0, controls=lista_linhas))

        # Paginação incremental segura (Anti-Gray-Box: sem expand vertical dentro de scroll)
        restantes_total = max(0, total_lancamentos - renderizados_count)
        if restantes_total > 0:
            prox_lote = min(max(1, int(passo_paginacao or 50)), restantes_total)
            corpo_controls.append(
                ft.Container(
                    data="relatorios_paginacao_rodape",
                    padding=pad(h=16, v=12),
                    border=ft.Border(top=ft.BorderSide(1, paleta["outline"])),
                    alignment=ft.Alignment(0, 0),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.CENTER,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=12,
                        wrap=True,
                        controls=[
                            ft.Text(
                                f"Exibindo {renderizados_count} de {total_lancamentos} lançamentos",
                                size=12,
                                color=paleta["text_muted"],
                            ),
                            ft.OutlinedButton(
                                data="relatorios_btn_carregar_mais",
                                content=ft.Text(
                                    f"Carregar mais {prox_lote}",
                                    size=12,
                                    weight=ft.FontWeight.W_600,
                                    color=paleta["primary_accent"],
                                ),
                                icon=ft.Icons.EXPAND_MORE_ROUNDED,
                                style=ft.ButtonStyle(
                                    color=paleta["primary_accent"],
                                    side=ft.BorderSide(1, paleta["primary_accent"]),
                                    shape=ft.RoundedRectangleBorder(radius=T.RADIUS_FULL),
                                ),
                                on_click=(lambda _e: on_carregar_mais()) if callable(on_carregar_mais) else None,
                            ),
                        ],
                    ),
                )
            )

    return ft.Container(
        data="relatorios_card_extrato",
        bgcolor=paleta["surface"],
        border_radius=T.RADIUS_LG,
        border=borda(1, paleta["outline"]),
        shadow=paleta["card_shadow"],
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Column(spacing=0, controls=corpo_controls),
    )


# =============================================================================
# 10. VISÃO 2: SALDO POR BANCO (CONCILIAÇÃO BANCÁRIA EMBUTIDA)
# =============================================================================
def construir_visao_saldo_por_banco(
    paleta: dict[str, Any],
    *,
    contas_resumo: list[dict],
    conta_selecionada_id: str | None,
    relatorio_conta: dict | None,
    privacidade: bool,
    mobile: bool,
    on_select_banco: Callable[[str], None],
) -> ft.Column:
    """
    Visão embutida `Saldo por Banco`:
    - Grade clicável de contas com saldo atual/previsto
    - Fluxo de conciliação da conta ativa (ou 1ª conta destacada quando 'Todos'):
      Saldo Inicial → + Entradas → - Saídas → ± Transferências → Saldo Final
    - Extrato resumido da conta selecionada
    """
    controles: list[ft.Control] = []

    if not contas_resumo:
        controles.append(
            ft.Container(
                data="relatorios_saldo_banco_vazio",
                padding=pad(h=24, v=40),
                bgcolor=paleta["surface"],
                border_radius=T.RADIUS_LG,
                border=borda(1, paleta["outline"]),
                alignment=ft.Alignment(0, 0),
                content=ft.Column(
                    spacing=8,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.ACCOUNT_BALANCE_OUTLINED, size=32, color=paleta["cyan"]),
                        ft.Text("Nenhuma conta bancária cadastrada", size=14.5, weight=ft.FontWeight.W_600, color=paleta["text_primary"]),
                        ft.Text("Cadastre uma conta em Contas & Cartões para acompanhar a conciliação.", size=12, color=paleta["text_muted"]),
                    ],
                ),
            )
        )
        return ft.Column(data="relatorios_visao_saldo_por_banco", spacing=14, controls=controles)

    conta_ativa_id = conta_selecionada_id or str(contas_resumo[0].get("id") or "")

    cards_contas: list[ft.Control] = []
    for conta in contas_resumo:
        cid = str(conta.get("id") or "")
        nome = str(conta.get("nome") or conta.get("banco") or "Conta").strip()
        tipo_c = str(conta.get("tipo_conta") or "Conta Bancária").replace("_", " ").title()
        saldo_atual = float(conta.get("saldo_atual", conta.get("saldo_inicial", 0.0)) or 0.0)
        ativo = (cid == conta_ativa_id)
        cor_saldo = paleta["receita"] if saldo_atual >= 0 else paleta["despesa"]

        cards_contas.append(
            ft.Container(
                data=f"relatorios_banco_card_{cid}",
                col={"xs": 12, "sm": 6, "md": 4},
                padding=pad(h=14, v=12),
                border_radius=T.RADIUS_MD,
                bgcolor=paleta["view_active_bg"] if ativo else paleta["surface"],
                border=borda(1, paleta["view_active_border"] if ativo else paleta["outline"]),
                shadow=paleta["card_shadow"],
                ink=True,
                on_click=lambda _, _cid=cid: on_select_banco(_cid),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Row(
                            spacing=10,
                            expand=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Container(
                                    width=34,
                                    height=34,
                                    border_radius=10,
                                    bgcolor=T.cor_com_opacidade(paleta["cyan"], 0.14),
                                    alignment=ft.Alignment(0, 0),
                                    content=ft.Icon(ft.Icons.ACCOUNT_BALANCE_ROUNDED, size=18, color=paleta["cyan"]),
                                ),
                                ft.Column(
                                    spacing=1,
                                    expand=True,
                                    controls=[
                                        ft.Text(nome, size=13, weight=ft.FontWeight.W_600, color=paleta["text_primary"], max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                                        ft.Text(tipo_c, size=11, color=paleta["text_muted"], max_lines=1),
                                    ],
                                ),
                            ],
                        ),
                        ft.Text(
                            formatar_valor_privacidade(saldo_atual, privacidade),
                            size=13.5,
                            weight=ft.FontWeight.W_700,
                            color=cor_saldo,
                        ),
                    ],
                ),
            )
        )

    controles.append(
        ft.ResponsiveRow(spacing=10, run_spacing=10, controls=cards_contas)
    )

    # Fluxo de Conciliação da Conta Destacada
    conta_obj = next((c for c in contas_resumo if str(c.get("id") or "") == conta_ativa_id), contas_resumo[0])
    kpis = (relatorio_conta or {}).get("kpis") if isinstance(relatorio_conta, dict) else {}
    kpis = kpis if isinstance(kpis, dict) else {}

    saldo_ini = float(kpis.get("saldo_inicial_periodo", conta_obj.get("saldo_inicial", 0.0)) or 0.0)
    entradas = float(kpis.get("entradas", conta_obj.get("entradas_periodo", 0.0)) or 0.0)
    saidas = float(kpis.get("saidas", conta_obj.get("saidas_periodo", 0.0)) or 0.0)
    transf_rec = float(kpis.get("transferencias_recebidas", 0.0) or 0.0)
    transf_env = float(kpis.get("transferencias_enviadas", 0.0) or 0.0)
    transf_liq = transf_rec - transf_env
    saldo_fim = float(
        kpis.get("saldo_final_periodo", saldo_ini + entradas - saidas + transf_liq)
        if kpis else conta_obj.get("saldo_atual", saldo_ini + entradas - saidas)
    )

    passos_row = ft.ResponsiveRow(
        columns=12,
        spacing=8,
        run_spacing=8,
        controls=[
            ft.Container(
                col={"xs": 6, "md": 2},
                padding=pad(h=12, v=10),
                border_radius=T.RADIUS_MD,
                bgcolor=paleta["surface_subtle"],
                border=borda(1, paleta["outline"]),
                content=ft.Column(
                    spacing=3,
                    controls=[
                        ft.Text("Saldo Inicial", size=11, weight=ft.FontWeight.W_600, color=paleta["text_muted"]),
                        ft.Text(formatar_valor_privacidade(saldo_ini, privacidade), size=13, weight=ft.FontWeight.W_700, color=paleta["text_primary"]),
                    ],
                ),
            ),
            ft.Container(
                col={"xs": 6, "md": 2},
                padding=pad(h=12, v=10),
                border_radius=T.RADIUS_MD,
                bgcolor=paleta["surface_subtle"],
                border=borda(1, paleta["outline"]),
                content=ft.Column(
                    spacing=3,
                    controls=[
                        ft.Text("+ Entradas", size=11, weight=ft.FontWeight.W_600, color=paleta["text_muted"]),
                        ft.Text(formatar_valor_privacidade(entradas, privacidade, sinal_fixo="+"), size=13, weight=ft.FontWeight.W_700, color=paleta["receita"]),
                    ],
                ),
            ),
            ft.Container(
                col={"xs": 6, "md": 2},
                padding=pad(h=12, v=10),
                border_radius=T.RADIUS_MD,
                bgcolor=paleta["surface_subtle"],
                border=borda(1, paleta["outline"]),
                content=ft.Column(
                    spacing=3,
                    controls=[
                        ft.Text("- Saídas", size=11, weight=ft.FontWeight.W_600, color=paleta["text_muted"]),
                        ft.Text(formatar_valor_privacidade(saidas, privacidade, sinal_fixo="-"), size=13, weight=ft.FontWeight.W_700, color=paleta["despesa"]),
                    ],
                ),
            ),
            ft.Container(
                col={"xs": 6, "md": 3},
                padding=pad(h=12, v=10),
                border_radius=T.RADIUS_MD,
                bgcolor=paleta["surface_subtle"],
                border=borda(1, paleta["outline"]),
                content=ft.Column(
                    spacing=3,
                    controls=[
                        ft.Text("± Transferências", size=11, weight=ft.FontWeight.W_600, color=paleta["text_muted"]),
                        ft.Text(formatar_valor_privacidade(transf_liq, privacidade, sinal_explicito=True), size=13, weight=ft.FontWeight.W_700, color=paleta["info"]),
                    ],
                ),
            ),
            ft.Container(
                col={"xs": 12, "md": 3},
                padding=pad(h=12, v=10),
                border_radius=T.RADIUS_MD,
                bgcolor=paleta["view_active_bg"],
                border=borda(1, paleta["view_active_border"]),
                content=ft.Column(
                    spacing=3,
                    controls=[
                        ft.Text("Saldo Final", size=11, weight=ft.FontWeight.W_700, color=paleta["primary_accent"]),
                        ft.Text(
                            formatar_valor_privacidade(saldo_fim, privacidade),
                            size=14,
                            weight=ft.FontWeight.W_700,
                            color=paleta["receita"] if saldo_fim >= 0 else paleta["despesa"],
                        ),
                    ],
                ),
            ),
        ],
    )

    extrato_conta = list((relatorio_conta or {}).get("lancamentos") or [])
    linhas_extrato: list[ft.Control] = []
    for it in extrato_conta[:25]:
        dt_s = formatar_data_curta_item(it.get("data"))
        desc_s = str(it.get("descricao") or it.get("categoria_nome") or "Movimentação").strip()
        val_s, cor_s = _valor_e_cor_item(paleta, it, privacidade)
        linhas_extrato.append(
            ft.Container(
                padding=pad(h=14, v=10),
                border=borda_bottom(1, paleta["row_divider"]),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=10,
                    controls=[
                        ft.Row(
                            spacing=10,
                            expand=True,
                            controls=[
                                ft.Text(dt_s, size=11.5, color=paleta["text_muted"], width=44),
                                ft.Text(desc_s, size=12.5, weight=ft.FontWeight.W_500, color=paleta["text_primary"], expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                            ],
                        ),
                        ft.Text(val_s, size=13, weight=ft.FontWeight.W_600, color=cor_s),
                    ],
                ),
            )
        )

    if not linhas_extrato:
        linhas_extrato.append(
            ft.Container(
                padding=pad(all_=20),
                alignment=ft.Alignment(0, 0),
                content=ft.Text("Nenhuma movimentação registrada nesta conta no período.", size=12.5, color=paleta["text_muted"]),
            )
        )

    card_conciliacao = ft.Container(
        data="relatorios_card_conciliacao_banco",
        bgcolor=paleta["surface"],
        border_radius=T.RADIUS_LG,
        border=borda(1, paleta["outline"]),
        shadow=paleta["card_shadow"],
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Column(
            spacing=0,
            controls=[
                ft.Container(
                    padding=pad(h=16, v=14),
                    border=borda_bottom(1, paleta["outline"]),
                    content=ft.Row(
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED, size=18, color=paleta["cyan"]),
                            ft.Text(
                                f"Conciliação · {conta_obj.get('nome') or 'Conta'}",
                                size=15.5,
                                weight=ft.FontWeight.W_600,
                                color=paleta["text_primary"],
                            ),
                        ],
                    ),
                ),
                ft.Container(padding=pad(all_=16), content=passos_row),
                ft.Container(
                    padding=pad(h=16, v=8),
                    bgcolor=paleta["surface_subtle"],
                    border=ft.Border(
                        top=ft.BorderSide(1, paleta["outline"]),
                        bottom=ft.BorderSide(1, paleta["outline"]),
                    ),
                    content=ft.Text("EXTRATO DA CONTA", size=11, weight=ft.FontWeight.W_600, color=paleta["text_muted"]),
                ),
                ft.Column(spacing=0, controls=linhas_extrato),
            ],
        ),
    )

    controles.append(card_conciliacao)
    return ft.Column(data="relatorios_visao_saldo_por_banco", spacing=14, controls=controles)


# =============================================================================
# 11. VISÃO 3: CARTÕES & PARCELAS (FATURAS + À VISTA VS PARCELADO)
# =============================================================================
def construir_visao_cartoes_parcelas(
    paleta: dict[str, Any],
    *,
    resumo_cartoes: dict[str, Any],
    cartao_selecionado_id: str | None,
    privacidade: bool,
    mobile: bool,
    on_select_cartao: Callable[[str], None],
) -> ft.Column:
    """
    Visão embutida `Cartões & Parcelas`:
    - Resumo consolidado: Total em Faturas, À Vista vs. Parcelado (com ProgressBar clamped)
    - Cards clicáveis por cartão de crédito
    - Lista de parcelamentos ativos (com Pote Financeiro e Parcela X/Y)
    """
    total_faturas = float(resumo_cartoes.get("total_faturas", 0.0) or 0.0)
    total_avista = float(resumo_cartoes.get("total_a_vista", 0.0) or 0.0)
    total_parcelado = float(resumo_cartoes.get("total_parcelado", 0.0) or 0.0)
    pct_avista = float(resumo_cartoes.get("pct_a_vista", 0.0) or 0.0)
    pct_parcelado = float(resumo_cartoes.get("pct_parcelado", 0.0) or 0.0)
    por_cartao = list(resumo_cartoes.get("por_cartao") or [])
    parcelamentos = list(resumo_cartoes.get("parcelamentos_ativos") or [])

    # 1) Resumo À Vista vs Parcelado
    card_resumo = ft.ResponsiveRow(
        spacing=12,
        run_spacing=12,
        controls=[
            ft.Container(
                col={"xs": 12, "md": 4},
                padding=pad(all_=14),
                border_radius=T.RADIUS_MD,
                bgcolor=paleta["surface"],
                border=borda(1, paleta["outline"]),
                shadow=paleta["card_shadow"],
                content=ft.Column(
                    spacing=4,
                    controls=[
                        ft.Text("Total em Faturas", size=11.5, weight=ft.FontWeight.W_600, color=paleta["text_muted"]),
                        ft.Text(formatar_valor_privacidade(total_faturas, privacidade), size=17, weight=ft.FontWeight.W_700, color=paleta["amber"]),
                        ft.Text(f"{len(por_cartao)} cartão(ões) no recorte", size=11, color=paleta["text_muted"]),
                    ],
                ),
            ),
            ft.Container(
                col={"xs": 12, "md": 4},
                padding=pad(all_=14),
                border_radius=T.RADIUS_MD,
                bgcolor=paleta["surface"],
                border=borda(1, paleta["outline"]),
                shadow=paleta["card_shadow"],
                content=ft.Column(
                    spacing=6,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Text("Compras à Vista", size=11.5, weight=ft.FontWeight.W_600, color=paleta["text_muted"]),
                                ft.Text(f"{pct_avista:.0f}%", size=11.5, weight=ft.FontWeight.W_700, color=paleta["primary_accent"]),
                            ],
                        ),
                        ft.Text(formatar_valor_privacidade(total_avista, privacidade), size=16, weight=ft.FontWeight.W_700, color=paleta["text_primary"]),
                        ft.ProgressBar(
                            value=_clamp_progress(pct_avista / 100.0),
                            color=paleta["primary_accent"],
                            bgcolor=paleta["surface_alt"],
                            height=5,
                            border_radius=3,
                        ),
                    ],
                ),
            ),
            ft.Container(
                col={"xs": 12, "md": 4},
                padding=pad(all_=14),
                border_radius=T.RADIUS_MD,
                bgcolor=paleta["surface"],
                border=borda(1, paleta["outline"]),
                shadow=paleta["card_shadow"],
                content=ft.Column(
                    spacing=6,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Text("Compras Parceladas", size=11.5, weight=ft.FontWeight.W_600, color=paleta["text_muted"]),
                                ft.Text(f"{pct_parcelado:.0f}%", size=11.5, weight=ft.FontWeight.W_700, color=paleta["amber"]),
                            ],
                        ),
                        ft.Text(formatar_valor_privacidade(total_parcelado, privacidade), size=16, weight=ft.FontWeight.W_700, color=paleta["text_primary"]),
                        ft.ProgressBar(
                            value=_clamp_progress(pct_parcelado / 100.0),
                            color=paleta["amber"],
                            bgcolor=paleta["surface_alt"],
                            height=5,
                            border_radius=3,
                        ),
                    ],
                ),
            ),
        ],
    )

    # 2) Cards de Cartões & Faturas
    cards_c: list[ft.Control] = []
    for c in por_cartao:
        cid = str(c.get("cartao_id") or c.get("id") or "")
        nome = str(c.get("nome") or c.get("cartao_nome") or "Cartão").strip()
        bandeira = str(c.get("bandeira") or "Crédito").title()
        total_c = float(c.get("total", c.get("total_fatura", 0.0)) or 0.0)
        status_fat = str(c.get("status_fatura") or "Aberta").strip()
        ativo = bool(cid and cid == str(cartao_selecionado_id or ""))

        cards_c.append(
            ft.Container(
                data=f"relatorios_cartao_card_{cid}",
                col={"xs": 12, "sm": 6, "md": 4},
                padding=pad(h=14, v=12),
                border_radius=T.RADIUS_MD,
                bgcolor=paleta["view_active_bg"] if ativo else paleta["surface"],
                border=borda(1, paleta["view_active_border"] if ativo else paleta["outline"]),
                shadow=paleta["card_shadow"],
                ink=bool(cid),
                on_click=(lambda _, _cid=cid: on_select_cartao(_cid)) if cid else None,
                content=ft.Column(
                    spacing=8,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Row(
                                    spacing=8,
                                    expand=True,
                                    controls=[
                                        ft.Icon(ft.Icons.CREDIT_CARD_ROUNDED, size=18, color=paleta["amber"]),
                                        ft.Text(nome, size=13, weight=ft.FontWeight.W_600, color=paleta["text_primary"], expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                                    ],
                                ),
                                ft.Container(
                                    padding=pad(h=8, v=2),
                                    border_radius=T.RADIUS_FULL,
                                    bgcolor=paleta["badge_pago_bg"] if status_fat.lower() == "paga" else paleta["badge_pendente_bg"],
                                    border=borda(1, paleta["badge_pago_border"] if status_fat.lower() == "paga" else paleta["badge_pendente_border"]),
                                    content=ft.Text(
                                        status_fat,
                                        size=10,
                                        weight=ft.FontWeight.W_600,
                                        color=paleta["badge_pago_txt"] if status_fat.lower() == "paga" else paleta["badge_pendente_txt"],
                                    ),
                                ),
                            ],
                        ),
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Text(bandeira, size=11, color=paleta["text_muted"]),
                                ft.Text(formatar_valor_privacidade(total_c, privacidade), size=14, weight=ft.FontWeight.W_700, color=paleta["text_primary"]),
                            ],
                        ),
                    ],
                ),
            )
        )

    # 3) Lista de Parcelamentos Ativos
    linhas_parc: list[ft.Control] = []
    for p in parcelamentos:
        desc = str(p.get("descricao") or p.get("categoria_nome") or "Compra parcelada").strip()
        p_at = int(p.get("parcela_atual") or 1)
        p_tot = int(p.get("total_parcelas") or 1)
        val_p = float(p.get("valor_parcela", p.get("valor", 0.0)) or 0.0)
        rest_val = float(p.get("valor_restante_estimado", 0.0) or 0.0)
        rest_qtd = int(p.get("parcelas_restantes", max(0, p_tot - p_at)) or 0)
        linhas_parc.append(
            ft.Container(
                padding=pad(h=16, v=11),
                border=borda_bottom(1, paleta["row_divider"]),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=10,
                    controls=[
                        ft.Column(
                            spacing=3,
                            expand=True,
                            controls=[
                                ft.Text(desc, size=13, weight=ft.FontWeight.W_600, color=paleta["text_primary"], max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                                ft.Row(
                                    spacing=6,
                                    wrap=True,
                                    controls=[
                                        _pilula_conta_ou_cartao(paleta, p),
                                        _pilula_pote_item(paleta, p),
                                        ft.Container(
                                            padding=pad(h=7, v=2),
                                            border_radius=T.RADIUS_FULL,
                                            bgcolor=paleta["surface_alt"],
                                            content=ft.Text(f"Parcela {p_at}/{p_tot}", size=10.5, weight=ft.FontWeight.W_600, color=paleta["text_muted"]),
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        ft.Column(
                            spacing=1,
                            horizontal_alignment=ft.CrossAxisAlignment.END,
                            controls=[
                                ft.Text(
                                    formatar_valor_privacidade(val_p, privacidade, sinal_fixo="-"),
                                    size=13.5,
                                    weight=ft.FontWeight.W_700,
                                    color=paleta["despesa"],
                                ),
                                ft.Text(
                                    f"Restam {rest_qtd}x ({formatar_valor_privacidade(rest_val, privacidade)})" if rest_qtd > 0 else "Última parcela",
                                    size=10.5,
                                    color=paleta["text_muted"],
                                ),
                            ],
                        ),
                    ],
                ),
            )
        )

    if not linhas_parc:
        linhas_parc.append(
            ft.Container(
                padding=pad(all_=24),
                alignment=ft.Alignment(0, 0),
                content=ft.Text("Nenhum parcelamento ativo encontrado neste recorte.", size=12.5, color=paleta["text_muted"]),
            )
        )

    card_parcelas = ft.Container(
        data="relatorios_card_parcelamentos",
        bgcolor=paleta["surface"],
        border_radius=T.RADIUS_LG,
        border=borda(1, paleta["outline"]),
        shadow=paleta["card_shadow"],
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Column(
            spacing=0,
            controls=[
                ft.Container(
                    padding=pad(h=16, v=14),
                    border=borda_bottom(1, paleta["outline"]),
                    content=ft.Row(
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.CREDIT_SCORE_ROUNDED, size=18, color=paleta["amber"]),
                            ft.Text("Parcelamentos Ativos", size=15.5, weight=ft.FontWeight.W_600, color=paleta["text_primary"]),
                        ],
                    ),
                ),
                ft.Column(spacing=0, controls=linhas_parc),
            ],
        ),
    )

    blocos: list[ft.Control] = [card_resumo]
    if cards_c:
        blocos.append(ft.ResponsiveRow(spacing=10, run_spacing=10, controls=cards_c))
    blocos.append(card_parcelas)

    return ft.Column(data="relatorios_visao_cartoes_parcelas", spacing=14, controls=blocos)


# =============================================================================
# 12. BARRA FLUTUANTE DE AÇÕES EM LOTE (VISÍVEL APENAS COM SELEÇÃO >= 1)
# =============================================================================
def construir_floating_bulk_bar(
    paleta: dict[str, Any],
    *,
    quantidade: int,
    soma_liquida: float,
    privacidade: bool,
    mobile: bool,
    on_marcar_pago: Callable,
    on_alterar_pote: Callable,
    on_limpar_selecao: Callable,
) -> ft.Container:
    """
    Barra flutuante posicionada na base da viewport (dentro do ft.Stack do shell).
    Visível SOMENTE quando `quantidade >= 1`.
    """
    visivel = quantidade >= 1
    cor_soma = paleta["receita"] if soma_liquida > 0.005 else (paleta["despesa_soft"] if soma_liquida < -0.005 else paleta["neutral"])
    soma_str = formatar_valor_privacidade(soma_liquida, privacidade, sinal_explicito=True)

    badge_qtd = ft.Container(
        width=22,
        height=22,
        border_radius=T.RADIUS_FULL,
        bgcolor=paleta["primary_active_bg"],
        alignment=ft.Alignment(0, 0),
        content=ft.Text(
            str(quantidade),
            size=11,
            weight=ft.FontWeight.W_700,
            color=paleta["primary_active_txt"],
        ),
    )

    info_selecao = ft.Row(
        spacing=8,
        tight=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            badge_qtd,
            ft.Text(
                f"{quantidade} selecionado(s) · Soma:",
                size=12,
                weight=ft.FontWeight.W_500,
                color=paleta["text_primary"],
            ),
            ft.Text(
                soma_str,
                size=12.5,
                weight=ft.FontWeight.W_700,
                color=cor_soma,
            ),
        ],
    )

    btn_marcar_pago = ft.Container(
        data="relatorios_bulk_btn_pago",
        padding=pad(h=14, v=8),
        border_radius=T.RADIUS_FULL,
        bgcolor=paleta["primary_active_bg"],
        alignment=ft.Alignment(0, 0),
        ink=True,
        expand=1 if mobile else None,
        on_click=lambda _: on_marcar_pago(),
        content=ft.Row(
            spacing=5,
            tight=True,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED, size=14, color=paleta["primary_active_txt"]),
                ft.Text(
                    "Marcar como Pago",
                    size=11.5,
                    weight=ft.FontWeight.W_600,
                    color=paleta["primary_active_txt"],
                ),
            ],
        ),
    )

    btn_alterar_pote = ft.Container(
        data="relatorios_bulk_btn_pote",
        padding=pad(h=14, v=8),
        border_radius=T.RADIUS_FULL,
        bgcolor=paleta["bg"] if paleta["is_dark"] else paleta["surface"],
        border=borda(1, paleta["outline_variant"] if not paleta["is_dark"] else paleta["outline"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        expand=1 if mobile else None,
        on_click=lambda _: on_alterar_pote(),
        content=ft.Row(
            spacing=5,
            tight=True,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.WORKSPACES_OUTLINED, size=14, color=paleta["primary_accent"]),
                ft.Text(
                    "Alterar Pote",
                    size=11.5,
                    weight=ft.FontWeight.W_600,
                    color=paleta["text_primary"],
                ),
            ],
        ),
    )

    btn_fechar = ft.Container(
        data="relatorios_bulk_btn_fechar",
        width=28,
        height=28,
        border_radius=T.RADIUS_FULL,
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Limpar seleção",
        on_click=lambda _: on_limpar_selecao(),
        content=ft.Icon(ft.Icons.CLOSE_ROUNDED, size=16, color=paleta["text_muted"]),
    )

    if mobile:
        pill_interna = ft.Container(
            padding=pad(h=12, v=10),
            border_radius=T.RADIUS_LG,
            bgcolor=paleta["bulk_bg"],
            border=borda(1, paleta["bulk_border"]),
            shadow=paleta["bulk_shadow"],
            content=ft.Column(
                spacing=8,
                tight=True,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[info_selecao, btn_fechar],
                    ),
                    ft.Row(
                        spacing=8,
                        controls=[btn_marcar_pago, btn_alterar_pote],
                    ),
                ],
            ),
        )
    else:
        pill_interna = ft.Container(
            padding=pad(h=18, v=10),
            border_radius=T.RADIUS_FULL,
            bgcolor=paleta["bulk_bg"],
            border=borda(1, paleta["bulk_border"]),
            shadow=paleta["bulk_shadow"],
            content=ft.Row(
                spacing=12,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    info_selecao,
                    ft.Container(width=1, height=18, bgcolor=paleta["outline"]),
                    btn_marcar_pago,
                    btn_alterar_pote,
                    btn_fechar,
                ],
            ),
        )

    return ft.Container(
        data="relatorios_floating_bulk_bar",
        visible=visivel,
        left=12 if mobile else 16,
        right=12 if mobile else 16,
        bottom=12 if mobile else 16,
        alignment=ft.Alignment(0, 1),
        content=pill_interna,
    )
