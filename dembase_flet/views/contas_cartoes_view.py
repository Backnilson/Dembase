"""
=============================================================================
DemBase v3 — views/contas_cartoes_view.py  (Flet 1.0.1)
Tela Unificada "Contas & Cartões" (Dark & Light Mode):
  - Cabeçalho de ações (+ Nova Conta | + Novo Cartão)
  - 4 KPIs unificados (Saldo em Contas, Limite Disponível, Faturas Abertas,
    Movimentação do Mês) com suporte a privacidade (Olhinho R$ ••••) e loading
  - Seção 1: Contas Bancárias em trilha horizontal (3 cards completos no desktop;
    4+ ativa scroll lateral + setas < > + roda do mouse), com pílula clicável de
    cartões vinculados para filtrar os cartões abaixo
  - Seção 2: Cartões de Crédito com abas funcionais (Todos | Faturas Abertas |
    Faturas Fechadas), faixa fina de 1 linha "Melhor cartão para comprar hoje"
    e Cartões Físicos Minimalistas em grade 3x2 / scroll horizontal (7+)
  - Blindagem total Anti-Gray-Box (Flet 1.0.1) e contraste WCAG AA+ no Light Mode
=============================================================================
"""
from __future__ import annotations

import asyncio
import calendar
from datetime import date
import math
from typing import Any, Callable

import flet as ft

from core import auth_flow, nav_guard, storage
from core import theme as T
from core.card_styles import (
    ACCOUNT_COLOR_PRESETS,
    get_account_card_style,
    get_bank_badge_colors,
    normalize_hex_color,
    suggest_account_color,
)
from core import security as _sec
from core.constants import (
    ROTA_CONTAS_CARTOES,
    formatar_moeda,
    formatar_moeda_input,
    parse_moeda_seguro,
)
from core.loading import skeleton_box
from core.nav import ir_cartao, ir_conta, ir_relatorio_lancamentos
from core.periodo import obter_estado_periodo_atual
from core.report_context import ReportContext
from core.responsive import is_mobile
from core.theme import (
    GUTTER_LG,
    GUTTER_MD,
    GUTTER_SM,
    RADIUS_FULL,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    abrir_dialogo,
    borda,
    fechar_dialogo,
    mostrar_feedback,
    pad,
)
from views.cartoes_view import calcular_melhor_cartao
from views.contas_view import CORES_PRESET, LABELS_TIPOS_CONTA, TIPOS_CONTA_OPCOES
from views.shell_view import criar_shell, is_mobile_contas_cartoes
from views.widgets.cartao_modal import abrir_modal_cartao
from views.widgets.horizontal_carousel import create_paginated_carousel
from views.widgets.physical_card import build_physical_card
import services.supabase_client as db

MASCARA_PRIVACIDADE = "R$ ••••"

_ABAS_CARTOES: list[tuple[str, str]] = [
    ("todos", "Todos"),
    ("abertas", "Faturas Abertas"),
    ("fechadas", "Faturas Fechadas"),
]


# =============================================================================
# HELPERS PUROS DE DADOS, PRIVACIDADE E CONTRASTE
# =============================================================================
def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _fmt_moeda(val: Any, ocultar: bool = False, com_sinal_pos: bool = False) -> str:
    if ocultar:
        return MASCARA_PRIVACIDADE
    num = _safe_float(val, 0.0)
    if num < -0.005:
        return f"-{formatar_moeda(abs(num))}"
    if com_sinal_pos and num > 0.005:
        return f"+{formatar_moeda(num)}"
    return formatar_moeda(num)


def _primary_solid_colors(tk: dict[str, Any]) -> tuple[str, str]:
    """
    Garante contraste WCAG AA+ em todos os botões/badges sólidos primários:
    - Light Mode: fundo #059669 com texto/ícone branco puro #FFFFFF.
    - Dark Mode: tokens oficiais primary (#10B981) e on_primary (#052E1E).
    """
    if bool(tk.get("is_dark", True)):
        return str(tk.get("primary") or "#10B981"), str(tk.get("on_primary") or "#052E1E")
    return "#059669", "#FFFFFF"


def contar_cartoes_por_conta(cartoes: list[dict] | None) -> dict[str, int]:
    """Retorna {conta_id: qtd_cartoes_vinculados} considerando conta_id, conta_debito_id e conta_pagamento_id."""
    contagem: dict[str, int] = {}
    for c in (cartoes or []):
        if not isinstance(c, dict):
            continue
        cid = c.get("conta_id") or c.get("conta_debito_id") or c.get("conta_pagamento_id")
        if cid:
            chave = str(cid)
            contagem[chave] = contagem.get(chave, 0) + 1
    return contagem


def _resolver_fatura_cartao_no_mes(
    cartao: dict,
    faturas: list[dict],
    resumo_cartoes: dict | None,
    mes: int,
    ano: int,
) -> dict[str, Any]:
    """
    Resolve valor da fatura atual, valor pendente e status da fatura de um cartão
    no mês/ano ativo usando faturas reais e/ou resumo do Supabase.
    """
    cid = str(cartao.get("id") or "")
    f_match = None
    for f in (faturas or []):
        if not isinstance(f, dict):
            continue
        if str(f.get("cartao_id") or "") == cid and int(f.get("mes") or 0) == mes and int(f.get("ano") or 0) == ano:
            f_match = f
            break

    if f_match is not None:
        v_tot = _safe_float(f_match.get("valor_total"), 0.0)
        v_pg = _safe_float(f_match.get("valor_pago"), 0.0)
        v_pend = max(0.0, v_tot - v_pg)
        status_raw = str(f_match.get("status") or "aberta").strip().lower()
        return {
            "valor_total": v_tot,
            "valor_pago": v_pg,
            "valor_pendente": v_pend,
            "status": status_raw,
            "tem_fatura": True,
        }

    # Fallback: resumo_cartoes (get_resumo_cartoes)
    if isinstance(resumo_cartoes, dict):
        for cr in (resumo_cartoes.get("cartoes") or []):
            if isinstance(cr, dict) and str(cr.get("id") or "") == cid:
                v_tot = _safe_float(cr.get("fatura_valor", cr.get("fatura_atual")), 0.0)
                status_raw = str(cr.get("fatura_status") or ("aberta" if v_tot > 0.01 else "")).strip().lower()
                v_pend = 0.0 if status_raw == "paga" else max(0.0, v_tot)
                return {
                    "valor_total": v_tot,
                    "valor_pago": v_tot if status_raw == "paga" else 0.0,
                    "valor_pendente": v_pend,
                    "status": status_raw,
                    "tem_fatura": bool(status_raw) or v_tot > 0.01,
                }

    # Fallback final: campo fatura_atual no próprio dict do cartão
    if cartao.get("fatura_atual") is not None:
        v_tot = max(0.0, _safe_float(cartao.get("fatura_atual"), 0.0))
        status_raw = str(cartao.get("fatura_status") or ("aberta" if v_tot > 0.01 else "")).strip().lower()
        return {
            "valor_total": v_tot,
            "valor_pago": v_tot if status_raw == "paga" else 0.0,
            "valor_pendente": 0.0 if status_raw == "paga" else v_tot,
            "status": status_raw,
            "tem_fatura": v_tot > 0.01,
        }

    lim_tot = max(0.0, _safe_float(cartao.get("limite_total"), 0.0))
    lim_disp = _safe_float(cartao.get("limite_disponivel", lim_tot), lim_tot)
    usado = max(0.0, lim_tot - lim_disp)
    return {
        "valor_total": usado,
        "valor_pago": 0.0,
        "valor_pendente": usado,
        "status": "aberta" if usado > 0.01 else "",
        "tem_fatura": usado > 0.01,
    }


def filtrar_cartoes_por_aba(
    cartoes: list[dict] | None,
    faturas: list[dict] | None,
    aba: str = "todos",
    *,
    mes: int | None = None,
    ano: int | None = None,
    resumo_cartoes: dict | None = None,
    conta_id_filtro: str | None = None,
) -> list[dict]:
    """
    Filtra os cartões conforme:
      - conta_id_filtro (opcional, ao clicar na pílula de cartões vinculados de uma conta)
      - aba: "todos" | "abertas" | "fechadas"
    """
    hoje_dt = date.today()
    m = int(mes or hoje_dt.month)
    a = int(ano or hoje_dt.year)
    aba_norm = str(aba or "todos").strip().lower()
    if aba_norm not in ("todos", "abertas", "fechadas"):
        aba_norm = "todos"

    base: list[dict] = []
    for c in (cartoes or []):
        if not isinstance(c, dict):
            continue
        if conta_id_filtro:
            c_conta = str(c.get("conta_id") or c.get("conta_debito_id") or c.get("conta_pagamento_id") or "")
            if c_conta != str(conta_id_filtro):
                continue
        base.append(c)

    if aba_norm == "todos":
        return base

    filtrados: list[dict] = []
    for c in base:
        info = _resolver_fatura_cartao_no_mes(c, faturas or [], resumo_cartoes, m, a)
        st = info["status"]
        v_pend = info["valor_pendente"]
        if aba_norm == "abertas":
            if st not in ("paga", "fechada") and v_pend > 0.01:
                filtrados.append(c)
        elif aba_norm == "fechadas":
            if st in ("fechada", "paga"):
                filtrados.append(c)
    return filtrados


def _cor_banco_conta(conta: dict, tk: dict[str, Any]) -> tuple[str, str]:
    """Resolve (cor_icone, cor_fundo_icone) da conta bancária via core.card_styles."""
    badge = get_bank_badge_colors(
        conta.get("nome"),
        cor_fallback=conta.get("cor"),
    )
    return str(badge.get("icon") or tk["primary"]), str(badge.get("bg") or tk["primary_container"])


def _invalidar_caches_unificados(page: ft.Page | None) -> None:
    for tipo in ("contas", "cartoes", "dashboard", "faturas"):
        try:
            db.invalidar_cache(tipo)
        except Exception:
            pass
    try:
        from services.dashboard_service import invalidate_dashboard_cache
        invalidate_dashboard_cache(page)
    except Exception:
        pass


def calcular_viewport_width(
    page: ft.Page | None,
    is_mobile_view: bool = False,
) -> float:
    """
    Calcula a largura útil de conteúdo (viewport_width) para o SmoothHorizontalCarousel,
    descontando a sidebar desktop (224px expandida / 72px recolhida) e padding lateral
    da área de conteúdo (48px desktop / 32px mobile), com fallback seguro (960px / 340px).
    """
    fallback = 340.0 if is_mobile_view else 960.0
    if page is None:
        return fallback

    raw_w = getattr(page, "width", None)
    if raw_w is None:
        win = getattr(page, "window", None)
        raw_w = getattr(win, "width", None) if win is not None else None
    try:
        largura_total = float(raw_w)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(largura_total) or largura_total <= 0:
        return fallback

    if is_mobile_view:
        return max(280.0, round(largura_total - 32.0, 1))

    try:
        recolhida = bool(storage.obter_sidebar_recolhida(page))
    except Exception:
        recolhida = False
    largura_sidebar = 72.0 if recolhida else 224.0
    largura_util = largura_total - largura_sidebar - 48.0
    return max(360.0, min(1540.0, round(largura_util, 1)))


# =============================================================================
# CONSTRUTOR PURO DO CONTEÚDO DA TELA (USADO PELA VIEW E TESTÁVEL OFFLINE)
# =============================================================================
def build_contas_cartoes_content(
    *,
    contas: list[dict],
    cartoes: list[dict],
    faturas: list[dict] | None = None,
    resumo_contas: dict | None = None,
    resumo_cartoes: dict | None = None,
    aba_cartoes: str = "todos",
    conta_filtro_id: str | None = None,
    mes: int | None = None,
    ano: int | None = None,
    hoje: date | None = None,
    is_dark: bool = True,
    is_mobile_view: bool = False,
    ocultar_valores: bool = False,
    is_loading: bool = False,
    viewport_width: float | None = None,
    bottom_padding: float = 96.0,
    on_nova_conta: Callable | None = None,
    on_novo_cartao: Callable | None = None,
    on_click_conta_extrato: Callable[[dict], None] | None = None,
    on_transferir_conta: Callable[[dict], None] | None = None,
    on_editar_conta: Callable[[dict], None] | None = None,
    on_ajustar_saldo_conta: Callable[[dict], None] | None = None,
    on_excluir_conta: Callable[[dict], None] | None = None,
    on_filtrar_por_conta: Callable[[str | None], None] | None = None,
    on_mudar_aba_cartoes: Callable[[str], None] | None = None,
    on_click_cartao: Callable[[dict], None] | None = None,
    on_lancar_despesa_cartao: Callable[[dict], None] | None = None,
    on_editar_cartao: Callable[[dict], None] | None = None,
    on_excluir_cartao: Callable[[dict], None] | None = None,
    on_click_kpi_contas: Callable | None = None,
    on_click_kpi_faturas: Callable | None = None,
    on_click_kpi_mov: Callable | None = None,
) -> ft.Column:
    """
    Constrói toda a árvore Flet 1.0.1 da tela unificada Contas & Cartões.
    100% blindada contra Gray Box:
      - Zero Row(wrap=True) com expand
      - Zero expand=True ou ListView sem height finito dentro de scroll vertical
      - Zero None em controls
    """
    if is_mobile_view:
        from views.widgets.contas_cartoes_mobile import build_contas_cartoes_mobile_content

        return build_contas_cartoes_mobile_content(
            contas=contas,
            cartoes=cartoes,
            faturas=faturas,
            resumo_contas=resumo_contas,
            resumo_cartoes=resumo_cartoes,
            aba_cartoes=aba_cartoes,
            conta_filtro_id=conta_filtro_id,
            mes=mes,
            ano=ano,
            hoje=hoje,
            is_dark=is_dark,
            ocultar_valores=ocultar_valores,
            is_loading=is_loading,
            viewport_width=viewport_width,
            bottom_padding=bottom_padding,
            on_nova_conta=on_nova_conta,
            on_novo_cartao=on_novo_cartao,
            on_click_conta_extrato=on_click_conta_extrato,
            on_transferir_conta=on_transferir_conta,
            on_editar_conta=on_editar_conta,
            on_ajustar_saldo_conta=on_ajustar_saldo_conta,
            on_excluir_conta=on_excluir_conta,
            on_filtrar_por_conta=on_filtrar_por_conta,
            on_mudar_aba_cartoes=on_mudar_aba_cartoes,
            on_click_cartao=on_click_cartao,
            on_lancar_despesa_cartao=on_lancar_despesa_cartao,
            on_editar_cartao=on_editar_cartao,
            on_excluir_cartao=on_excluir_cartao,
            on_click_kpi_contas=on_click_kpi_contas,
            on_click_kpi_faturas=on_click_kpi_faturas,
            on_click_kpi_mov=on_click_kpi_mov,
        )
    tk = T.get_desktop_tokens(is_dark)
    sombra = tk.get("card_shadow")
    btn_pri_bg, btn_pri_fg = _primary_solid_colors(tk)

    vw_carousel = (
        float(viewport_width)
        if (viewport_width is not None and math.isfinite(float(viewport_width)) and float(viewport_width) > 0)
        else (340.0 if is_mobile_view else 960.0)
    )
    bundle_contas_ref: Any = None
    bundle_cartoes_ref: Any = None

    hoje_dt = date.today()
    m_ativo = int(mes or hoje_dt.month)
    a_ativo = int(ano or hoje_dt.year)

    contas_validas = [c for c in (contas or []) if isinstance(c, dict)]
    cartoes_validos = [c for c in (cartoes or []) if isinstance(c, dict)]
    faturas_validas = [f for f in (faturas or []) if isinstance(f, dict)]

    # Mapa de contas por ID e contagem de cartões vinculados
    contas_por_id: dict[str, dict] = {
        str(c.get("id")): c for c in contas_validas if c.get("id") is not None
    }
    contagem_vinculados = contar_cartoes_por_conta(cartoes_validos)

    # ── Cálculos consolidados dos 4 KPIs (100% dados reais) ──────────────────
    res_c = resumo_contas if isinstance(resumo_contas, dict) else {}
    saldo_total_contas = (
        _safe_float(res_c.get("saldo_total_atual"), 0.0)
        if res_c.get("saldo_total_atual") is not None
        else sum(_safe_float(c.get("saldo_atual", c.get("saldo_inicial", 0.0))) for c in contas_validas)
    )
    entradas_total = (
        _safe_float(res_c.get("entradas_periodo_total"), 0.0)
        if res_c.get("entradas_periodo_total") is not None
        else sum(_safe_float(c.get("entradas_periodo", 0.0)) for c in contas_validas)
    )
    saidas_total = (
        _safe_float(res_c.get("saidas_periodo_total"), 0.0)
        if res_c.get("saidas_periodo_total") is not None
        else sum(_safe_float(c.get("saidas_periodo", 0.0)) for c in contas_validas)
    )
    movimentacao_mes = entradas_total - saidas_total

    limite_total = sum(max(0.0, _safe_float(c.get("limite_total"), 0.0)) for c in cartoes_validos)
    limite_disponivel = sum(
        _safe_float(c.get("limite_disponivel", c.get("limite_total", 0.0)), 0.0)
        for c in cartoes_validos
    )

    # Faturas abertas no mês ativo
    faturas_abertas_total = sum(
        max(0.0, _safe_float(f.get("valor_total"), 0.0) - _safe_float(f.get("valor_pago"), 0.0))
        for f in faturas_validas
        if int(f.get("mes") or 0) == m_ativo
        and int(f.get("ano") or 0) == a_ativo
        and str(f.get("status") or "").strip().lower() != "paga"
        and _safe_float(f.get("valor_total"), 0.0) > 0.01
    )
    if faturas_abertas_total <= 0.005 and isinstance(resumo_cartoes, dict):
        tot_res = _safe_float(resumo_cartoes.get("total_faturas_abertas", resumo_cartoes.get("total_faturas")), 0.0)
        if tot_res > 0.005:
            faturas_abertas_total = tot_res

    # ── 1. CABEÇALHO DE AÇÕES ────────────────────────────────────────────────
    btn_nova_conta = ft.Container(
        data="btn_nova_conta",
        height=40,
        padding=pad(h=16, v=0),
        bgcolor=tk["surface_container"],
        border=borda(1, tk["outline"]),
        border_radius=RADIUS_MD,
        alignment=ft.Alignment(0, 0),
        ink=callable(on_nova_conta),
        on_click=(lambda _: on_nova_conta()) if callable(on_nova_conta) else None,
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.ADD_ROUNDED, size=18, color=tk["on_surface_variant"]),
                ft.Text(
                    "Nova Conta",
                    size=14,
                    weight=ft.FontWeight.W_600,
                    color=tk["on_surface"],
                ),
            ],
        ),
    )

    btn_novo_cartao = ft.Container(
        data="btn_novo_cartao",
        height=40,
        padding=pad(h=16, v=0),
        bgcolor=btn_pri_bg,
        border_radius=RADIUS_MD,
        alignment=ft.Alignment(0, 0),
        ink=callable(on_novo_cartao),
        on_click=(lambda _: on_novo_cartao()) if callable(on_novo_cartao) else None,
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.ADD_ROUNDED, size=18, color=btn_pri_fg),
                ft.Text(
                    "Novo Cartão",
                    size=14,
                    weight=ft.FontWeight.W_600,
                    color=btn_pri_fg,
                ),
            ],
        ),
    )

    subtitulo_ctrl = ft.Text(
        "Gerencie seus bancos, contas vinculadas, limites e faturas em um só lugar",
        size=13.5 if not is_mobile_view else 12.5,
        color=tk["on_surface_variant"],
        max_lines=2,
        overflow=ft.TextOverflow.ELLIPSIS,
    )

    botoes_acao = ft.Row(
        spacing=GUTTER_SM,
        tight=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[btn_nova_conta, btn_novo_cartao],
    )

    if is_mobile_view:
        cabecalho_acoes: ft.Control = ft.Column(
            spacing=GUTTER_MD,
            controls=[subtitulo_ctrl, botoes_acao],
        )
    else:
        cabecalho_acoes = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=GUTTER_LG,
            controls=[
                ft.Container(expand=True, content=subtitulo_ctrl),
                botoes_acao,
            ],
        )

    # ── 2. 4 KPIs UNIFICADOS (proporção confortável Stitch Dark & Light) ────
    def _build_kpi_card(
        *,
        data_id: str,
        titulo: str,
        valor_str: str,
        subtitulo: str,
        icone: Any,
        cor_valor: str,
        cor_icone: str,
        cor_icone_bg: str,
        cor_gradiente: str,
        on_click: Callable | None = None,
    ) -> ft.Container:
        valor_widget: ft.Control = (
            skeleton_box(tk, width=136, height=26, border_radius=RADIUS_SM, is_dark=is_dark)
            if is_loading
            else ft.Text(
                valor_str,
                size=24 if not is_mobile_view else 20,
                weight=ft.FontWeight.BOLD,
                color=cor_valor,
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )
        sub_widget: ft.Control = (
            skeleton_box(tk, width=104, height=12, border_radius=RADIUS_SM, is_dark=is_dark)
            if is_loading
            else ft.Text(
                subtitulo,
                size=12,
                color=tk["on_surface_variant"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )
        return ft.Container(
            data=data_id,
            col={"xs": 12, "sm": 6, "lg": 3},
            height=118,
            bgcolor=tk["surface_container"],
            gradient=T.build_kpi_subtle_gradient(cor_gradiente, is_dark),
            border_radius=RADIUS_LG,
            border=borda(1, tk["outline"]),
            shadow=sombra,
            padding=ft.Padding.symmetric(horizontal=18, vertical=16),
            ink=(not is_loading) and callable(on_click),
            on_click=(lambda _: on_click()) if ((not is_loading) and callable(on_click)) else None,
            content=ft.Column(
                spacing=6,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=GUTTER_SM,
                        controls=[
                            ft.Text(
                                titulo,
                                size=12,
                                weight=ft.FontWeight.W_500,
                                color=tk["on_surface_variant"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            ft.Container(
                                width=32,
                                height=32,
                                border_radius=RADIUS_SM,
                                bgcolor=cor_icone_bg,
                                alignment=ft.Alignment(0, 0),
                                content=ft.Icon(icone, size=16, color=cor_icone),
                            ),
                        ],
                    ),
                    valor_widget,
                    sub_widget,
                ],
            ),
        )

    qtd_contas = len(contas_validas)
    sub_contas = f"{qtd_contas} conta ativa" if qtd_contas == 1 else f"{qtd_contas} contas ativas"
    cor_saldo_kpi = (
        tk["error"]
        if (not ocultar_valores and saldo_total_contas < -0.005)
        else (tk["primary"] if (not ocultar_valores and saldo_total_contas > 0.005) else tk["on_surface"])
    )
    cor_mov_kpi = (
        tk["error"]
        if (not ocultar_valores and movimentacao_mes < -0.005)
        else (tk["primary"] if (not ocultar_valores and movimentacao_mes > 0.005) else tk["on_surface"])
    )

    kpis_row = ft.ResponsiveRow(
        columns=12,
        spacing=GUTTER_LG,
        run_spacing=GUTTER_LG,
        controls=[
            _build_kpi_card(
                data_id="kpi_saldo_contas",
                titulo="Saldo em Contas",
                valor_str=_fmt_moeda(saldo_total_contas, ocultar_valores),
                subtitulo=sub_contas,
                icone=ft.Icons.ACCOUNT_BALANCE_OUTLINED,
                cor_valor=cor_saldo_kpi,
                cor_icone=tk["primary"],
                cor_icone_bg=tk["primary_container"],
                cor_gradiente="#10B981" if is_dark else "#059669",
                on_click=on_click_kpi_contas,
            ),
            _build_kpi_card(
                data_id="kpi_limite_disponivel",
                titulo="Limite Disponível",
                valor_str=_fmt_moeda(limite_disponivel, ocultar_valores),
                subtitulo=f"de {_fmt_moeda(limite_total, ocultar_valores)} totais",
                icone=ft.Icons.VERIFIED_USER_OUTLINED,
                cor_valor=tk["on_surface"],
                cor_icone=tk["primary"],
                cor_icone_bg=tk["primary_container"],
                cor_gradiente="#14B8A6" if is_dark else "#0D9488",
            ),
            _build_kpi_card(
                data_id="kpi_faturas_abertas",
                titulo="Faturas Abertas",
                valor_str=_fmt_moeda(faturas_abertas_total, ocultar_valores),
                subtitulo="A pagar no mês",
                icone=ft.Icons.CREDIT_CARD_OUTLINED,
                cor_valor=tk["secondary"],
                cor_icone=tk["secondary"],
                cor_icone_bg=tk["secondary_container"],
                cor_gradiente="#F59E0B" if is_dark else "#D97706",
                on_click=on_click_kpi_faturas,
            ),
            _build_kpi_card(
                data_id="kpi_movimentacao_mes",
                titulo="Movimentação do Mês",
                valor_str=_fmt_moeda(movimentacao_mes, ocultar_valores, com_sinal_pos=True),
                subtitulo="Fluxo nas contas",
                icone=ft.Icons.SWAP_VERT_ROUNDED,
                cor_valor=cor_mov_kpi,
                cor_icone=tk["pot_blue"],
                cor_icone_bg=T.cor_com_opacidade(tk["pot_blue"], 0.16),
                cor_gradiente="#3B82F6" if is_dark else "#2563EB",
                on_click=on_click_kpi_mov,
            ),
        ],
    )

    # ── 3. SEÇÃO 1 — CONTAS BANCÁRIAS (3 por página, altura natural sem corte)
    cols_contas = 1 if is_mobile_view else 3
    itens_por_pag_contas = 1 if is_mobile_view else 3

    def _build_conta_card(conta: dict) -> ft.Container:
        cid = str(conta.get("id") or "")
        nome = str(conta.get("nome") or "Conta").strip() or "Conta"
        tipo_norm = db.normalizar_tipo_conta(conta.get("tipo_conta")) if hasattr(db, "normalizar_tipo_conta") else str(conta.get("tipo_conta") or "corrente")
        tipo_lbl = LABELS_TIPOS_CONTA.get(tipo_norm, "Conta Corrente")

        saldo_atual = _safe_float(conta.get("saldo_atual", conta.get("saldo_inicial", 0.0)), 0.0)
        entradas_p = _safe_float(conta.get("entradas_periodo", 0.0), 0.0)
        saidas_p = _safe_float(conta.get("saidas_periodo", 0.0), 0.0)
        qtd_vinc = contagem_vinculados.get(cid, 0)

        card_style = get_account_card_style(conta, is_dark=is_dark)
        cor_ic = str(card_style.get("icon_color") or tk["primary"])
        cor_ic_bg = str(card_style.get("icon_bg") or tk["primary_container"])
        card_gradient = (
            ft.LinearGradient(
                begin=ft.Alignment(0, -1),
                end=ft.Alignment(0, 1),
                colors=list(card_style["gradient_colors"]),
                stops=list(card_style["gradient_stops"]),
            )
            if (not card_style.get("is_neutral") and card_style.get("gradient_colors"))
            else None
        )
        cor_saldo = (
            tk["error"]
            if (not ocultar_valores and saldo_atual < -0.005)
            else (tk["primary"] if (not ocultar_valores and saldo_atual > 0.005) else tk["on_surface"])
        )

        filtro_ativo_nesta = bool(conta_filtro_id and str(conta_filtro_id) == cid)

        if qtd_vinc == 0:
            lbl_vinc = "Sem cartões"
        elif qtd_vinc == 1:
            lbl_vinc = "1 cartão vinculado"
        else:
            lbl_vinc = f"{qtd_vinc} cartões vinculados"

        def _toggle_filtro_conta(_=None, conta_id_alvo=cid):
            if callable(on_filtrar_por_conta):
                on_filtrar_por_conta(None if filtro_ativo_nesta else conta_id_alvo)

        pilula_vinculados = ft.Container(
            data=f"conta_vinculados_{cid}",
            padding=pad(h=10, v=4),
            border_radius=RADIUS_FULL,
            bgcolor=tk["primary_container"] if filtro_ativo_nesta else tk["surface_container_high"],
            border=borda(1, tk["primary"] if filtro_ativo_nesta else tk["outline"]),
            ink=qtd_vinc > 0 and callable(on_filtrar_por_conta),
            on_click=_toggle_filtro_conta if (qtd_vinc > 0 and callable(on_filtrar_por_conta)) else None,
            tooltip=(
                "Clique para remover o filtro de cartões"
                if filtro_ativo_nesta
                else ("Filtrar cartões vinculados a esta conta" if qtd_vinc > 0 else "Nenhum cartão vinculado")
            ),
            content=ft.Row(
                spacing=5,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        ft.Icons.CREDIT_CARD_OUTLINED,
                        size=13,
                        color=tk["on_primary_container"] if filtro_ativo_nesta else tk["on_surface_variant"],
                    ),
                    ft.Text(
                        lbl_vinc,
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=tk["on_primary_container"] if filtro_ativo_nesta else tk["on_surface_variant"],
                        max_lines=1,
                    ),
                ],
            ),
        )

        menu_conta = ft.PopupMenuButton(
            icon=ft.Icons.MORE_HORIZ_ROUNDED,
            icon_color=tk["on_surface_variant"],
            icon_size=18,
            tooltip=f"Opções da conta {nome}",
            items=[
                ft.PopupMenuItem(
                    content=ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.RECEIPT_LONG_ROUNDED, size=16, color=tk["primary"]),
                            ft.Text("Ver extrato", size=13, color=tk["on_surface"]),
                        ],
                    ),
                    on_click=(lambda _, c=conta: on_click_conta_extrato(c)) if callable(on_click_conta_extrato) else None,
                ),
                ft.PopupMenuItem(
                    content=ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.EDIT_OUTLINED, size=16, color=tk["on_surface_variant"]),
                            ft.Text("Editar conta", size=13, color=tk["on_surface"]),
                        ],
                    ),
                    on_click=(lambda _, c=conta: on_editar_conta(c)) if callable(on_editar_conta) else None,
                ),
                ft.PopupMenuItem(
                    content=ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.TUNE_ROUNDED, size=16, color=tk["on_surface_variant"]),
                            ft.Text("Ajustar saldo", size=13, color=tk["on_surface"]),
                        ],
                    ),
                    on_click=(lambda _, c=conta: on_ajustar_saldo_conta(c)) if callable(on_ajustar_saldo_conta) else None,
                ),
                ft.PopupMenuItem(
                    content=ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.DELETE_OUTLINE_ROUNDED, size=16, color=tk["error"]),
                            ft.Text("Excluir / Inativar", size=13, color=tk["error"]),
                        ],
                    ),
                    on_click=(lambda _, c=conta: on_excluir_conta(c)) if callable(on_excluir_conta) else None,
                ),
            ],
        )

        link_extrato = ft.Container(
            padding=pad(h=4, v=2),
            border_radius=RADIUS_SM,
            ink=callable(on_click_conta_extrato),
            on_click=(lambda _, c=conta: on_click_conta_extrato(c)) if callable(on_click_conta_extrato) else None,
            content=ft.Text(
                "Ver extrato ›",
                size=12.5,
                weight=ft.FontWeight.W_600,
                color=tk["primary"] if is_dark else tk["on_primary_container"],
            ),
        )

        linha_fluxo = (
            f"↑ {MASCARA_PRIVACIDADE} · ↓ {MASCARA_PRIVACIDADE}"
            if ocultar_valores
            else f"↑ {formatar_moeda(entradas_p)} · ↓ {formatar_moeda(saidas_p)}"
        )

        return ft.Container(
            data=f"conta_card_{cid}",
            bgcolor=str(card_style.get("surface") or tk["surface_container"]),
            gradient=card_gradient,
            border_radius=RADIUS_LG,
            border=borda(
                1.4 if filtro_ativo_nesta else 1,
                tk["primary"] if filtro_ativo_nesta else str(card_style.get("border_color") or tk["outline"]),
            ),
            shadow=sombra,
            padding=pad(all_=18),
            content=ft.Column(
                spacing=14,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    # Topo: ícone colorido 36x36 + nome/subtipo + menu •••
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=GUTTER_SM,
                        controls=[
                            ft.Row(
                                spacing=12,
                                expand=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(
                                        data=f"conta_badge_{cid}",
                                        width=36,
                                        height=36,
                                        border_radius=10,
                                        bgcolor=cor_ic_bg,
                                        alignment=ft.Alignment(0, 0),
                                        content=ft.Icon(
                                            ft.Icons.ACCOUNT_BALANCE_OUTLINED,
                                            size=19,
                                            color=cor_ic,
                                        ),
                                    ),
                                    ft.Column(
                                        spacing=1,
                                        expand=True,
                                        controls=[
                                            ft.Text(
                                                nome,
                                                size=15,
                                                weight=ft.FontWeight.BOLD,
                                                color=tk["on_surface"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            ft.Text(
                                                tipo_lbl,
                                                size=12,
                                                color=tk["on_surface_variant"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            menu_conta,
                        ],
                    ),
                    # Meio: Saldo Atual + linha compacta entradas/saídas
                    ft.Column(
                        spacing=3,
                        controls=[
                            ft.Text(
                                "Saldo Atual",
                                size=12,
                                weight=ft.FontWeight.W_500,
                                color=tk["on_surface_variant"],
                            ),
                            ft.Text(
                                _fmt_moeda(saldo_atual, ocultar_valores),
                                size=24,
                                weight=ft.FontWeight.BOLD,
                                color=cor_saldo,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                linha_fluxo,
                                size=12,
                                color=tk["on_surface_variant"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                    ),
                    # Rodapé 100% visível: divisor 1px + pílula cartões vinculados + Ver extrato ›
                    ft.Container(
                        data=f"conta_footer_{cid}",
                        border=ft.Border(top=ft.BorderSide(1, tk["outline"])),
                        padding=pad(top=12),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=GUTTER_SM,
                            controls=[pilula_vinculados, link_extrato],
                        ),
                    ),
                ],
            ),
        )

    if is_loading:
        skeleton_contas = [
            ft.Container(
                bgcolor=tk["surface_container"],
                border_radius=RADIUS_LG,
                border=borda(1, tk["outline"]),
                padding=pad(all_=18),
                content=ft.Column(
                    spacing=14,
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        skeleton_box(tk, width=140, height=20, border_radius=RADIUS_SM, is_dark=is_dark),
                        skeleton_box(tk, width=130, height=28, border_radius=RADIUS_SM, is_dark=is_dark),
                        skeleton_box(tk, width=190, height=16, border_radius=RADIUS_SM, is_dark=is_dark),
                    ],
                ),
            )
            for _ in range(3 if not is_mobile_view else 1)
        ]
        bundle_contas = create_paginated_carousel(
            skeleton_contas,
            items_per_page=itens_por_pag_contas,
            columns_per_row=cols_contas,
            row_height=None,
            row_spacing=14.0,
            col_spacing=14.0,
            is_dark=is_dark,
            viewport_width=vw_carousel,
        )
        bundle_contas_ref = bundle_contas
        corpo_contas: ft.Control = bundle_contas.track
        nav_contas: ft.Control = bundle_contas.nav_controls
    elif not contas_validas:
        nav_contas = ft.Row(spacing=0, tight=True, visible=False, controls=[])
        corpo_contas = ft.Container(
            data="empty_contas",
            bgcolor=tk["surface_container"],
            border_radius=RADIUS_LG,
            border=borda(1, tk["outline"]),
            shadow=sombra,
            padding=pad(all_=28),
            alignment=ft.Alignment(0, 0),
            content=ft.Column(
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=10,
                controls=[
                    ft.Icon(ft.Icons.ACCOUNT_BALANCE_OUTLINED, size=40, color=tk["on_surface_variant"]),
                    ft.Text(
                        "Nenhuma conta bancária cadastrada",
                        size=15,
                        weight=ft.FontWeight.W_600,
                        color=tk["on_surface"],
                    ),
                    ft.Text(
                        "Adicione suas contas correntes, poupança ou carteira para consolidar seu saldo.",
                        size=12.5,
                        color=tk["on_surface_variant"],
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ft.Container(
                        height=38,
                        padding=pad(h=16, v=0),
                        bgcolor=btn_pri_bg,
                        border_radius=RADIUS_MD,
                        alignment=ft.Alignment(0, 0),
                        ink=callable(on_nova_conta),
                        on_click=(lambda _: on_nova_conta()) if callable(on_nova_conta) else None,
                        content=ft.Row(
                            spacing=6,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(ft.Icons.ADD_ROUNDED, size=16, color=btn_pri_fg),
                                ft.Text("Criar primeira conta", size=13, weight=ft.FontWeight.W_600, color=btn_pri_fg),
                            ],
                        ),
                    ),
                ],
            ),
        )
    else:
        cards_contas = [_build_conta_card(c) for c in contas_validas]
        bundle_contas = create_paginated_carousel(
            cards_contas,
            items_per_page=itens_por_pag_contas,
            columns_per_row=cols_contas,
            row_height=None,
            row_spacing=14.0,
            col_spacing=14.0,
            is_dark=is_dark,
            viewport_width=vw_carousel,
        )
        bundle_contas_ref = bundle_contas
        corpo_contas = bundle_contas.track
        nav_contas = bundle_contas.nav_controls

    badge_qtd_contas = ft.Container(
        padding=pad(h=10, v=3),
        border_radius=RADIUS_FULL,
        bgcolor=tk["surface_container"],
        border=borda(1, tk["outline"]),
        content=ft.Text(
            f"{qtd_contas} ativa" if qtd_contas == 1 else f"{qtd_contas} ativas",
            size=11,
            weight=ft.FontWeight.W_600,
            color=tk["on_surface_variant"],
        ),
    )

    header_contas = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=GUTTER_SM,
        controls=[
            ft.Row(
                spacing=GUTTER_SM,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.ACCOUNT_BALANCE_OUTLINED, size=20, color=tk["on_surface_variant"]),
                    ft.Text(
                        "Contas Bancárias",
                        size=16,
                        weight=ft.FontWeight.W_600,
                        color=tk["on_surface"],
                    ),
                    badge_qtd_contas,
                ],
            ),
            nav_contas,
        ],
    )

    secao_contas = ft.Column(
        data="secao_contas_bancarias",
        spacing=GUTTER_MD,
        controls=[header_contas, corpo_contas],
    )

    # ── 4. SEÇÃO 2 — CARTÕES DE CRÉDITO ──────────────────────────────────────
    aba_norm = str(aba_cartoes or "todos").strip().lower()
    if aba_norm not in ("todos", "abertas", "fechadas"):
        aba_norm = "todos"

    cartoes_filtrados = filtrar_cartoes_por_aba(
        cartoes_validos,
        faturas_validas,
        aba_norm,
        mes=m_ativo,
        ano=a_ativo,
        resumo_cartoes=resumo_cartoes,
        conta_id_filtro=conta_filtro_id,
    )

    # Melhor cartão para comprar hoje (calculado sobre todos os cartões ativos)
    melhor_cartao, melhor_info = calcular_melhor_cartao(cartoes_validos, hoje_dt) if cartoes_validos else (None, None)
    melhor_cartao_id = str(melhor_cartao.get("id") or "") if isinstance(melhor_cartao, dict) else ""

    # Ordena colocando o melhor cartão primeiro (mantendo ordem relativa dos demais)
    if melhor_cartao_id:
        cartoes_ordenados = sorted(
            cartoes_filtrados,
            key=lambda c: (0 if str(c.get("id") or "") == melhor_cartao_id else 1),
        )
    else:
        cartoes_ordenados = list(cartoes_filtrados)

    altura_card_cartao = 172.0
    cols_cartoes = 1 if is_mobile_view else 3
    itens_por_pag_cartoes = 1 if is_mobile_view else 6

    if is_loading:
        skeleton_cartoes = [
            ft.Container(
                height=altura_card_cartao,
                bgcolor=tk["surface_container"],
                border_radius=18,
                border=borda(1, tk["outline"]),
                padding=pad(h=16, v=14),
                content=ft.Column(
                    spacing=10,
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        skeleton_box(tk, width=140, height=18, border_radius=RADIUS_SM, is_dark=is_dark),
                        skeleton_box(tk, width=110, height=22, border_radius=RADIUS_SM, is_dark=is_dark),
                        skeleton_box(tk, width=200, height=10, border_radius=RADIUS_SM, is_dark=is_dark),
                    ],
                ),
            )
            for _ in range(3 if not is_mobile_view else 1)
        ]
        bundle_cartoes = create_paginated_carousel(
            skeleton_cartoes,
            items_per_page=itens_por_pag_cartoes,
            columns_per_row=cols_cartoes,
            row_height=altura_card_cartao,
            row_spacing=14.0,
            col_spacing=14.0,
            is_dark=is_dark,
            viewport_width=vw_carousel,
        )
        bundle_cartoes_ref = bundle_cartoes
        corpo_cartoes: ft.Control = bundle_cartoes.track
        nav_cartoes: ft.Control = bundle_cartoes.nav_controls
    elif not cartoes_ordenados:
        nav_cartoes = ft.Row(spacing=0, tight=True, visible=False, controls=[])
        if not cartoes_validos:
            titulo_vazio = "Nenhum cartão de crédito cadastrado"
            sub_vazio = "Cadastre seus cartões para acompanhar faturas, limites e o melhor dia de compra."
        elif conta_filtro_id and conta_filtro_id in contas_por_id:
            nome_cf = str(contas_por_id[conta_filtro_id].get("nome") or "esta conta")
            titulo_vazio = f"Nenhum cartão encontrado para {nome_cf}"
            sub_vazio = "Limpe o filtro de conta ou troque a aba para ver todos os seus cartões."
        else:
            titulo_vazio = "Nenhum cartão nesta aba"
            sub_vazio = "Altere o filtro para 'Todos' ou navegue para outro mês no topo."

        acoes_vazio: list[ft.Control] = []
        if not cartoes_validos:
            acoes_vazio.append(
                ft.Container(
                    height=38,
                    padding=pad(h=16, v=0),
                    bgcolor=btn_pri_bg,
                    border_radius=RADIUS_MD,
                    alignment=ft.Alignment(0, 0),
                    ink=callable(on_novo_cartao),
                    on_click=(lambda _: on_novo_cartao()) if callable(on_novo_cartao) else None,
                    content=ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.ADD_ROUNDED, size=16, color=btn_pri_fg),
                            ft.Text("Cadastrar primeiro cartão", size=13, weight=ft.FontWeight.W_600, color=btn_pri_fg),
                        ],
                    ),
                )
            )
        elif conta_filtro_id and callable(on_filtrar_por_conta):
            acoes_vazio.append(
                ft.Container(
                    height=36,
                    padding=pad(h=14, v=0),
                    bgcolor=tk["surface_container_high"],
                    border=borda(1, tk["outline"]),
                    border_radius=RADIUS_MD,
                    alignment=ft.Alignment(0, 0),
                    ink=True,
                    on_click=lambda _: on_filtrar_por_conta(None),
                    content=ft.Text("Limpar filtro de conta", size=12.5, weight=ft.FontWeight.W_600, color=tk["on_surface"]),
                )
            )

        corpo_cartoes = ft.Container(
            data="empty_cartoes",
            bgcolor=tk["surface_container"],
            border_radius=RADIUS_LG,
            border=borda(1, tk["outline"]),
            shadow=sombra,
            padding=pad(all_=28),
            alignment=ft.Alignment(0, 0),
            content=ft.Column(
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=10,
                controls=[
                    ft.Icon(ft.Icons.CREDIT_CARD_OFF_OUTLINED, size=40, color=tk["on_surface_variant"]),
                    ft.Text(titulo_vazio, size=15, weight=ft.FontWeight.W_600, color=tk["on_surface"]),
                    ft.Text(sub_vazio, size=12.5, color=tk["on_surface_variant"], text_align=ft.TextAlign.CENTER),
                    *acoes_vazio,
                ],
            ),
        )
    else:
        cards_fisicos: list[ft.Control] = []
        for c in cartoes_ordenados:
            cid = str(c.get("id") or "")
            fat_info = _resolver_fatura_cartao_no_mes(c, faturas_validas, resumo_cartoes, m_ativo, a_ativo)
            c_conta_id = str(c.get("conta_id") or c.get("conta_debito_id") or "")
            conta_obj = contas_por_id.get(c_conta_id)
            conta_nome = str(conta_obj.get("nome")) if isinstance(conta_obj, dict) and conta_obj.get("nome") else None

            card_ctrl = build_physical_card(
                c,
                width=None,
                height=altura_card_cartao,
                fatura_atual=fat_info["valor_total"],
                conta_nome=conta_nome,
                is_best_card=(cid != "" and cid == melhor_cartao_id),
                ocultar_valores=ocultar_valores,
                is_dark=is_dark,
                show_menu=True,
                on_click=on_click_cartao,
                on_open_fatura=on_click_cartao,
                on_edit=on_editar_cartao,
                on_delete=on_excluir_cartao,
            )
            cards_fisicos.append(card_ctrl)

        # Paginação limpa em grade 3x2 (<=3 cartões = 1 linha limpa; 7+ = página 2)
        bundle_cartoes = create_paginated_carousel(
            cards_fisicos,
            items_per_page=itens_por_pag_cartoes,
            columns_per_row=cols_cartoes,
            row_height=altura_card_cartao,
            row_spacing=14.0,
            col_spacing=14.0,
            is_dark=is_dark,
            viewport_width=vw_carousel,
        )
        bundle_cartoes_ref = bundle_cartoes
        corpo_cartoes = bundle_cartoes.track
        nav_cartoes = bundle_cartoes.nav_controls

    # Abas funcionais [Todos] | [Faturas Abertas] | [Faturas Fechadas]
    tabs_controls: list[ft.Control] = []
    for tab_key, tab_label in _ABAS_CARTOES:
        ativa = tab_key == aba_norm
        tabs_controls.append(
            ft.Container(
                data=f"tab_cartoes_{tab_key}",
                padding=pad(h=12, v=5),
                border_radius=RADIUS_FULL,
                bgcolor=btn_pri_bg if ativa else ft.Colors.TRANSPARENT,
                ink=callable(on_mudar_aba_cartoes),
                on_click=(lambda _, k=tab_key: on_mudar_aba_cartoes(k)) if callable(on_mudar_aba_cartoes) else None,
                content=ft.Text(
                    tab_label,
                    size=11.5,
                    weight=ft.FontWeight.W_600 if ativa else ft.FontWeight.W_500,
                    color=btn_pri_fg if ativa else tk["on_surface_variant"],
                    max_lines=1,
                ),
            )
        )

    tabs_pill = ft.Container(
        data="tabs_cartoes",
        padding=pad(all_=3),
        border_radius=RADIUS_FULL,
        bgcolor=tk["surface_container"],
        border=borda(1, tk["outline"]),
        content=ft.Row(
            spacing=2,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=tabs_controls,
        ),
    )

    qtd_cartoes_total = len(cartoes_validos)
    badge_qtd_cartoes = ft.Container(
        padding=pad(h=10, v=3),
        border_radius=RADIUS_FULL,
        bgcolor=tk["surface_container"],
        border=borda(1, tk["outline"]),
        content=ft.Text(
            f"{qtd_cartoes_total} cartão" if qtd_cartoes_total == 1 else f"{qtd_cartoes_total} cartões",
            size=11,
            weight=ft.FontWeight.W_600,
            color=tk["on_surface_variant"],
        ),
    )

    controles_esq_cartoes: list[ft.Control] = [
        ft.Icon(ft.Icons.CREDIT_CARD_OUTLINED, size=20, color=tk["on_surface_variant"]),
        ft.Text(
            "Cartões de Crédito",
            size=16,
            weight=ft.FontWeight.W_600,
            color=tk["on_surface"],
        ),
        badge_qtd_cartoes,
    ]
    if not is_mobile_view:
        controles_esq_cartoes.append(tabs_pill)

    if conta_filtro_id and conta_filtro_id in contas_por_id:
        nome_c_filt = str(contas_por_id[conta_filtro_id].get("nome") or "Conta")
        controles_esq_cartoes.append(
            ft.Container(
                data="chip_filtro_conta_ativo",
                padding=pad(h=10, v=4),
                border_radius=RADIUS_FULL,
                bgcolor=tk["primary_container"],
                border=borda(1, tk["primary"]),
                ink=callable(on_filtrar_por_conta),
                on_click=(lambda _: on_filtrar_por_conta(None)) if callable(on_filtrar_por_conta) else None,
                tooltip="Clique para remover filtro",
                content=ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            f"Conta: {nome_c_filt}",
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=tk["on_primary_container"],
                        ),
                        ft.Icon(ft.Icons.CLOSE_ROUNDED, size=13, color=tk["on_primary_container"]),
                    ],
                ),
            )
        )

    controles_dir_cartoes: list[ft.Control] = []
    if not is_mobile_view:
        controles_dir_cartoes.append(
            ft.Text(
                "Clique em um cartão para abrir a fatura",
                size=12,
                color=tk["on_surface_variant"],
                max_lines=1,
            )
        )
    controles_dir_cartoes.append(nav_cartoes)

    header_cartoes_top = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=GUTTER_MD,
        controls=[
            ft.Row(
                spacing=GUTTER_SM,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=controles_esq_cartoes,
            ),
            ft.Row(
                spacing=GUTTER_SM,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=controles_dir_cartoes,
            ),
        ],
    )

    # Faixa fina "Melhor cartão para comprar hoje" (1 ÚNICA LINHA HORIZONTAL — ZERO wrap=True com expand)
    controles_secao_cartoes: list[ft.Control] = [header_cartoes_top]
    if is_mobile_view:
        controles_secao_cartoes.append(tabs_pill)

    if not is_loading and isinstance(melhor_cartao, dict) and isinstance(melhor_info, dict):
        nome_melhor = str(melhor_cartao.get("nome") or "Cartão").strip() or "Cartão"
        dias_prazo = int(melhor_info.get("dias_venc", 0) or 0)
        dia_fech = int(melhor_cartao.get("dia_fechamento") or 1)
        dia_venc = int(melhor_cartao.get("dia_vencimento") or 10)

        badge_prazo = ft.Container(
            data="badge_melhor_cartao_prazo",
            padding=pad(h=10, v=3),
            border_radius=RADIUS_FULL,
            bgcolor=btn_pri_bg,
            content=ft.Text(
                f"+{dias_prazo} dias de prazo",
                size=11,
                weight=ft.FontWeight.W_600,
                color=btn_pri_fg,
                max_lines=1,
            ),
        )

        faixa_melhor_cartao = ft.Container(
            data="faixa_melhor_cartao",
            bgcolor=T.cor_com_opacidade(tk["primary_container"], 0.65) if is_dark else tk["primary_container"],
            border=borda(1, T.cor_com_opacidade(tk["primary"], 0.35)),
            border_radius=RADIUS_MD,
            padding=pad(h=GUTTER_LG, v=10),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=GUTTER_MD,
                controls=[
                    ft.Row(
                        spacing=GUTTER_SM,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.AUTO_AWESOME_ROUNDED, size=16, color=tk["primary"]),
                            ft.Text(
                                f"Melhor cartão para comprar hoje: {nome_melhor}",
                                size=13 if not is_mobile_view else 12,
                                weight=ft.FontWeight.W_600,
                                color=tk["on_surface"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            badge_prazo,
                        ],
                    ),
                    ft.Text(
                        f"Fecha dia {dia_fech:02d} · Vence dia {dia_venc:02d}",
                        size=12,
                        color=tk["on_surface_variant"],
                        max_lines=1,
                        visible=not is_mobile_view,
                    ),
                ],
            ),
        )
        controles_secao_cartoes.append(faixa_melhor_cartao)

    controles_secao_cartoes.append(corpo_cartoes)

    secao_cartoes = ft.Column(
        data="secao_cartoes_credito",
        spacing=GUTTER_MD,
        controls=controles_secao_cartoes,
    )

    root_col = ft.Column(
        data="contas_cartoes_root",
        spacing=24,
        controls=[
            cabecalho_acoes,
            kpis_row,
            secao_contas,
            secao_cartoes,
            ft.Container(height=24),
        ],
    )
    root_col._bundle_contas = bundle_contas_ref
    root_col._bundle_cartoes = bundle_cartoes_ref
    return root_col


# =============================================================================
# MODAL DE CONTA (+ NOVA CONTA / EDITAR CONTA / AJUSTAR SALDO) COM COR SUAVE
# =============================================================================
def build_conta_modal(
    page: ft.Page | None,
    *,
    conta_edicao: dict | None = None,
    modo_ajuste: bool = False,
    is_dark: bool | None = None,
    on_saved: Callable[[dict], None] | None = None,
) -> ft.AlertDialog:
    """
    Constrói o `ft.AlertDialog` de criação/edição/ajuste de saldo da Conta Bancária
    com seção "Cor do Card (tom suave)":
      - Mini-preview ao vivo do card no tema atual (Dark/Light)
      - Bolinhas clicáveis de `ACCOUNT_COLOR_PRESETS` (incluindo "Neutro (Sem cor)")
      - Campo HEX opcional com tintura suave automática
      - Auto-sugestão inteligente via `suggest_account_color(nome)` enquanto não escolhido manualmente
    """
    eh_edicao = isinstance(conta_edicao, dict) and bool(conta_edicao.get("id"))
    dados_ini = conta_edicao if isinstance(conta_edicao, dict) else {}
    tk_m = T.get_desktop_tokens(is_dark if is_dark is not None else page)
    escuro = bool(tk_m["is_dark"])
    btn_bg, btn_fg = _primary_solid_colors(tk_m)

    if modo_ajuste and eh_edicao:
        titulo_modal = f"Ajustar Saldo — {dados_ini.get('nome', 'Conta')}"
    else:
        titulo_modal = "Editar Conta" if eh_edicao else "Nova Conta"

    nome_ini = str(dados_ini.get("nome") or "") if eh_edicao else ""
    tipo_inicial = (
        db.normalizar_tipo_conta(dados_ini.get("tipo_conta"))
        if eh_edicao and hasattr(db, "normalizar_tipo_conta")
        else str(dados_ini.get("tipo_conta") or "corrente")
    )
    saldo_base = (
        _safe_float(dados_ini.get("saldo_atual", dados_ini.get("saldo_inicial", 0.0)), 0.0)
        if eh_edicao
        else 0.0
    )

    # Cor inicial: respeita "neutro" ou HEX salvo; em legado/criação tenta auto-sugestão
    cor_raw_ini = dados_ini.get("cor") if eh_edicao else None
    if isinstance(cor_raw_ini, str) and cor_raw_ini.strip().lower() == "neutro":
        cor_inicial: str | None = "neutro"
    elif normalize_hex_color(cor_raw_ini):
        cor_inicial = normalize_hex_color(cor_raw_ini)
    else:
        cor_inicial = suggest_account_color(nome_ini) or "neutro"

    cor_selecionada: list[str] = [cor_inicial]
    cor_manual: list[bool] = [eh_edicao and bool(cor_raw_ini)]

    # ── Mini-preview ao vivo do card da conta ────────────────────────────────
    preview_host = ft.Container(data="conta_modal_preview")

    def _render_preview() -> ft.Container:
        nome_prev = (txt_nome.value or "").strip() or "Minha Conta"
        tipo_prev = LABELS_TIPOS_CONTA.get(str(dd_tipo.value or "corrente"), "Conta Corrente")
        saldo_prev = parse_moeda_seguro(txt_saldo.value)
        cor_arg = cor_selecionada[0]
        st = get_account_card_style(nome_prev, cor=cor_arg, is_dark=escuro)
        grad = (
            ft.LinearGradient(
                begin=ft.Alignment(0, -1),
                end=ft.Alignment(0, 1),
                colors=list(st["gradient_colors"]),
                stops=list(st["gradient_stops"]),
            )
            if (not st.get("is_neutral") and st.get("gradient_colors"))
            else None
        )
        cor_val = (
            tk_m["error"]
            if saldo_prev < -0.005
            else (tk_m["primary"] if saldo_prev > 0.005 else tk_m["on_surface"])
        )
        return ft.Container(
            data="conta_modal_preview_card",
            bgcolor=str(st.get("surface") or tk_m["surface_container"]),
            gradient=grad,
            border_radius=RADIUS_MD,
            border=borda(1, str(st.get("border_color") or tk_m["outline"])),
            shadow=tk_m.get("card_shadow"),
            padding=pad(h=14, v=12),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=10,
                controls=[
                    ft.Row(
                        spacing=10,
                        expand=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                width=34,
                                height=34,
                                border_radius=9,
                                bgcolor=str(st.get("icon_bg") or tk_m["primary_container"]),
                                alignment=ft.Alignment(0, 0),
                                content=ft.Icon(
                                    ft.Icons.ACCOUNT_BALANCE_OUTLINED,
                                    size=18,
                                    color=str(st.get("icon_color") or tk_m["primary"]),
                                ),
                            ),
                            ft.Column(
                                spacing=1,
                                expand=True,
                                controls=[
                                    ft.Text(
                                        nome_prev,
                                        size=13.5,
                                        weight=ft.FontWeight.BOLD,
                                        color=tk_m["on_surface"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                    ft.Text(
                                        tipo_prev,
                                        size=11,
                                        color=tk_m["on_surface_variant"],
                                        max_lines=1,
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ft.Column(
                        spacing=1,
                        horizontal_alignment=ft.CrossAxisAlignment.END,
                        tight=True,
                        controls=[
                            ft.Text("Saldo Atual", size=10, color=tk_m["on_surface_variant"]),
                            ft.Text(
                                _fmt_moeda(saldo_prev, False),
                                size=15,
                                weight=ft.FontWeight.BOLD,
                                color=cor_val,
                            ),
                        ],
                    ),
                ],
            ),
        )

    def _atualizar_preview():
        preview_host.content = _render_preview()
        try:
            preview_host.update()
        except Exception:
            pass

    def _sync_bolinhas():
        sel_atual = cor_selecionada[0]
        for c_box in row_cores.controls:
            chave = str(c_box.data or "neutro")
            ativo = chave.upper() == str(sel_atual or "neutro").upper()
            c_box.border = (
                borda(2.2, tk_m["on_surface"])
                if ativo
                else borda(1, tk_m["outline"])
            )
        try:
            row_cores.update()
        except Exception:
            pass

    def _aplicar_cor(nova_cor: str, *, manual: bool = True, atualizar_hex: bool = True):
        if manual:
            cor_manual[0] = True
        if not nova_cor or str(nova_cor).strip().lower() == "neutro":
            cor_selecionada[0] = "neutro"
            if atualizar_hex:
                txt_hex.value = ""
        else:
            norm = normalize_hex_color(nova_cor)
            if norm:
                cor_selecionada[0] = norm
                if atualizar_hex:
                    txt_hex.value = norm
        if atualizar_hex:
            try:
                txt_hex.update()
            except Exception:
                pass
        _sync_bolinhas()
        _atualizar_preview()

    def _ao_digitar_nome(_=None):
        if not cor_manual[0] and not modo_ajuste:
            sug = suggest_account_color(txt_nome.value)
            if sug:
                _aplicar_cor(sug, manual=False, atualizar_hex=True)
                return
        _atualizar_preview()

    def _ao_digitar_hex(_=None):
        bruto = (txt_hex.value or "").strip()
        if not bruto:
            _aplicar_cor("neutro", manual=True, atualizar_hex=False)
            return
        norm = normalize_hex_color(bruto)
        if norm:
            _aplicar_cor(norm, manual=True, atualizar_hex=False)

    txt_nome = ft.TextField(
        data="conta_modal_nome",
        label="Nome da Conta *",
        hint_text="Ex: Santander, Nubank, Itaú, Carteira",
        value=nome_ini,
        read_only=modo_ajuste,
        on_change=_ao_digitar_nome,
        **T.campo_estilo(),
    )

    dd_tipo = ft.Dropdown(
        label="Tipo de Conta *",
        options=[ft.dropdown.Option(key=k, text=lbl) for k, lbl in TIPOS_CONTA_OPCOES],
        value=tipo_inicial,
        disabled=modo_ajuste,
        on_select=lambda _: _atualizar_preview(),
        **T.dropdown_estilo(),
    )

    txt_banco = ft.TextField(
        label="Instituição / Banco (Opcional)",
        hint_text="Ex: Itaú Unibanco, Inter",
        value=(dados_ini.get("banco") or "") if eh_edicao else "",
        read_only=modo_ajuste,
        **T.campo_estilo(),
    )

    panel_ajuste = None
    if eh_edicao:
        from views.widgets.ajuste_pote_panel import AjustePotePanel

        try:
            potes_disp_conta = db.listar_potes() or []
        except Exception:
            potes_disp_conta = []
        panel_ajuste = AjustePotePanel(
            origem="conta",
            valor_original=saldo_base,
            potes=potes_disp_conta,
            is_dark=escuro,
        )

    def _ao_digitar_saldo(_=None):
        _atualizar_preview()
        if panel_ajuste is not None:
            panel_ajuste.atualizar_valor(parse_moeda_seguro(txt_saldo.value), emitir_update=True)

    txt_saldo = ft.TextField(
        label="Saldo Atual da Conta (R$)" if eh_edicao else "Saldo Inicial (R$)",
        hint_text="0,00",
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix="R$ ",
        value=formatar_moeda_input(saldo_base),
        autofocus=modo_ajuste,
        on_change=_ao_digitar_saldo,
        helper=(
            "Alterações de saldo geram automaticamente um lançamento de Ajuste de Saldo."
            if eh_edicao
            else "Saldo inicial ao cadastrar a conta (valores negativos permitidos)."
        ),
        helper_style=ft.TextStyle(size=11, color=tk_m["on_surface_variant"]),
        **T.campo_estilo(),
    )

    txt_hex = ft.TextField(
        data="conta_modal_hex",
        label="Cor personalizada HEX (Opcional)",
        hint_text="#EF4444 (vazio = neutro)",
        value="" if cor_selecionada[0] == "neutro" else cor_selecionada[0],
        on_change=_ao_digitar_hex,
        **T.campo_estilo(),
    )

    bolinhas_cores: list[ft.Control] = []
    for preset in ACCOUNT_COLOR_PRESETS:
        p_hex = preset.get("hex")
        chave = p_hex if p_hex else "neutro"
        ativo = str(chave).upper() == str(cor_selecionada[0]).upper()
        bolinhas_cores.append(
            ft.Container(
                data=chave,
                width=28,
                height=28,
                border_radius=14,
                bgcolor=p_hex if p_hex else tk_m["surface_container_high"],
                border=borda(2.2, tk_m["on_surface"]) if ativo else borda(1, tk_m["outline"]),
                alignment=ft.Alignment(0, 0),
                tooltip=str(preset.get("nome") or "Cor"),
                ink=True,
                on_click=lambda _, ch=chave: _aplicar_cor(ch, manual=True, atualizar_hex=True),
                content=(
                    ft.Icon(ft.Icons.BLOCK_ROUNDED, size=14, color=tk_m["on_surface_variant"])
                    if p_hex is None
                    else None
                ),
            )
        )

    # Zero expand dentro de Row(wrap=True) — cada bolinha tem width=28, height=28 fixos
    row_cores = ft.Row(
        data="conta_modal_presets",
        spacing=8,
        run_spacing=8,
        wrap=True,
        controls=bolinhas_cores,
    )

    # Popula mini-preview inicial
    preview_host.content = _render_preview()

    def _fechar(_=None):
        if page is not None:
            fechar_dialogo(page, modal)

    def _salvar_conta(_):
        nome = (txt_nome.value or "").strip()
        if not nome:
            if page is not None:
                mostrar_feedback(page, "Informe o nome da conta.", "alerta")
            return

        saldo_digitado = parse_moeda_seguro(txt_saldo.value)
        banco_val = (txt_banco.value or "").strip() or None
        cor_final = cor_selecionada[0] if cor_selecionada[0] else "neutro"

        dados: dict[str, Any] = {
            "nome": nome,
            "tipo_conta": db.normalizar_tipo_conta(dd_tipo.value) if hasattr(db, "normalizar_tipo_conta") else str(dd_tipo.value or "corrente"),
            "banco": banco_val,
            "cor": cor_final,
            "icone": "account_balance",
            "ativo": True,
        }

        try:
            if eh_edicao:
                if panel_ajuste is not None:
                    panel_ajuste.atualizar_valor(saldo_digitado, emitir_update=False)
                    if panel_ajuste.exige_pote and not panel_ajuste.validar_selecao(emitir_update=True):
                        return

                res_ed = db.editar_conta_com_ajuste(
                    conta_id=str(dados_ini["id"]),
                    conta_atual=dados_ini,
                    dados_meta=dados,
                    novo_saldo=saldo_digitado,
                    pote_id=panel_ajuste.pote_selecionado_id if panel_ajuste is not None else None,
                    page=page,
                )
                if res_ed.get("criou_lancamento"):
                    diff_v = float(res_ed.get("diferenca") or 0.0)
                    sinal_s = "+" if diff_v > 0 else "-"
                    pote_nm = (res_ed.get("pote") or {}).get("nome") or "Pote"
                    msg_ok = (
                        f"Saldo atualizado · Ajuste de Saldo ({sinal_s}{formatar_moeda(abs(diff_v))}) "
                        f"vinculado a {pote_nm}"
                    )
                else:
                    msg_ok = "Conta atualizada com sucesso!"
            else:
                saldo_val = float(round(saldo_digitado, 2))
                dados["saldo_inicial"] = saldo_val
                dados["saldo_atual"] = saldo_val
                dados["saldo_previsto"] = saldo_val
                resp = db.criar_conta(dados)
                if not (resp and resp.data):
                    raise RuntimeError("O banco de dados não confirmou a criação da conta.")
                msg_ok = "Conta criada com sucesso!"

            _invalidar_caches_unificados(page)
            if page is not None:
                fechar_dialogo(page, modal)
                mostrar_feedback(page, msg_ok, "sucesso")
            if callable(on_saved):
                on_saved(dados)
        except Exception as ex:
            if page is not None:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar conta. Tente novamente."), "erro")

    campos_modal: list[ft.Control] = (
        [txt_saldo, panel_ajuste.control]
        if (modo_ajuste and panel_ajuste is not None)
        else (
            [txt_saldo]
            if modo_ajuste
            else [
                preview_host,
                txt_nome,
                dd_tipo,
                txt_banco,
                txt_saldo,
                *([panel_ajuste.control] if panel_ajuste is not None else []),
                ft.Text(
                    "Cor do Card (tom suave)",
                    color=tk_m["on_surface_variant"],
                    size=12,
                    weight=ft.FontWeight.W_600,
                ),
                row_cores,
                txt_hex,
            ]
        )
    )

    largura_modal = (
        min(440, int(page.width - 32))
        if (page is not None and getattr(page, "width", None) and float(page.width) < 500)
        else 440
    )

    modal = ft.AlertDialog(
        title=ft.Text(titulo_modal, color=tk_m["on_surface"], size=18, weight=ft.FontWeight.BOLD),
        content=ft.Container(
            width=largura_modal,
            content=ft.Column(
                spacing=12,
                tight=True,
                scroll=ft.ScrollMode.AUTO,
                controls=campos_modal,
            ),
        ),
        actions=[
            ft.TextButton(
                content=ft.Text("Cancelar", color=tk_m["on_surface_variant"]),
                on_click=_fechar,
            ),
            ft.FilledButton(
                content=ft.Text("Salvar", color=btn_fg, weight=ft.FontWeight.W_600),
                style=ft.ButtonStyle(bgcolor=btn_bg, color=btn_fg),
                on_click=_salvar_conta,
            ),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    # Expõe referências úteis para testes automatizados
    modal._txt_nome = txt_nome
    modal._txt_hex = txt_hex
    modal._txt_saldo = txt_saldo
    modal._ajuste_panel = panel_ajuste
    modal._preview_host = preview_host
    modal._cor_selecionada = cor_selecionada
    return modal


# =============================================================================
# VIEW PRINCIPAL (ROTA UNIFICADA /contas-cartoes, /contas, /cartoes)
# =============================================================================
def criar_view_contas_cartoes(
    page: ft.Page,
    match: Any = None,
    ctx: ReportContext | None = None,
    secao_foco: str | None = None,
) -> ft.View:
    mobile = is_mobile_contas_cartoes(page)
    tk_init = T.get_desktop_tokens(page)
    is_dark_atual = [bool(tk_init["is_dark"])]
    ocultar_valores = [storage.obter_modo_privacidade(page)]

    est_p = obter_estado_periodo_atual(page)
    mes_sel = [int(est_p.get("mes") or date.today().month)]
    ano_sel = [int(est_p.get("ano") or date.today().year)]
    ult_init = calendar.monthrange(ano_sel[0], mes_sel[0])[1]

    di_raw = est_p.get("data_inicio")
    df_raw = est_p.get("data_fim")
    data_ini_sel = [
        di_raw.isoformat()
        if isinstance(di_raw, date)
        else (str(di_raw)[:10] if di_raw else date(ano_sel[0], mes_sel[0], 1).isoformat())
    ]
    data_fim_sel = [
        df_raw.isoformat()
        if isinstance(df_raw, date)
        else (str(df_raw)[:10] if df_raw else date(ano_sel[0], mes_sel[0], ult_init).isoformat())
    ]

    # Lê query opcional (?aba=abertas|fechadas|todos, ?conta=<id>, ?secao=cartoes)
    query_dict = getattr(match, "query", None) if match is not None else None
    if not isinstance(query_dict, dict):
        query_dict = {}

    aba_inicial = str(query_dict.get("aba") or "todos").strip().lower()
    if aba_inicial not in ("todos", "abertas", "fechadas"):
        aba_inicial = "todos"
    aba_cartoes = [aba_inicial]
    conta_filtro_id: list[str | None] = [query_dict.get("conta") or None]

    # Estado de dados reais do Supabase
    estado_dados: dict[str, Any] = {
        "contas": [],
        "cartoes": [],
        "faturas": [],
        "resumo_contas": {},
        "resumo_cartoes": {},
        "loading": True,
    }

    host_conteudo = ft.Container(
        data="contas_cartoes_host",
        content=ft.Column(spacing=0, controls=[]),
    )

    def _safe_update():
        try:
            host_conteudo.update()
        except Exception:
            pass
        try:
            page.update()
        except Exception:
            pass

    # ── Modal de Conta (Criar / Editar / Ajustar Saldo) ──────────────────────
    def abrir_modal_conta(conta_edicao: dict | None = None, modo_ajuste: bool = False):
        modal = build_conta_modal(
            page,
            conta_edicao=conta_edicao,
            modo_ajuste=modo_ajuste,
            is_dark=is_dark_atual[0],
            on_saved=lambda _dados=None: carregar_dados(inicial=False, forcar=True),
        )
        abrir_dialogo(page, modal)

    def confirmar_exclusao_conta(conta: dict):
        tk_m = T.get_desktop_tokens(page)

        def _executar(_):
            fechar_dialogo(page, dialog)
            try:
                db.deletar_conta(conta["id"])
                _invalidar_caches_unificados(page)
                if conta_filtro_id[0] == str(conta.get("id")):
                    conta_filtro_id[0] = None
                mostrar_feedback(page, "Conta inativada com sucesso!", "sucesso")
                carregar_dados(inicial=False, forcar=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao inativar conta. Tente novamente."), "erro")

        dialog = ft.AlertDialog(
            title=ft.Text("Inativar Conta", color=tk_m["on_surface"], size=18, weight=ft.FontWeight.BOLD),
            content=ft.Text(
                f"Deseja inativar a conta '{conta.get('nome')}'? Os lançamentos históricos permanecerão seguros.",
                color=tk_m["on_surface_variant"],
                size=14,
            ),
            actions=[
                ft.TextButton(
                    content=ft.Text("Cancelar", color=tk_m["on_surface_variant"]),
                    on_click=lambda _: fechar_dialogo(page, dialog),
                ),
                ft.FilledButton(
                    content=ft.Text("Inativar", color="#FFFFFF", weight=ft.FontWeight.W_600),
                    style=ft.ButtonStyle(bgcolor=tk_m["error"], color="#FFFFFF"),
                    on_click=_executar,
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, dialog)

    def confirmar_exclusao_cartao(cartao: dict):
        tk_m = T.get_desktop_tokens(page)

        def _executar(_):
            fechar_dialogo(page, dialog)
            try:
                db.deletar_cartao(cartao["id"])
                _invalidar_caches_unificados(page)
                mostrar_feedback(page, "Cartão excluído com sucesso!", "sucesso")
                carregar_dados(inicial=False, forcar=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao excluir cartão. Tente novamente."), "erro")

        dialog = ft.AlertDialog(
            title=ft.Text("Excluir Cartão", color=tk_m["on_surface"], size=18, weight=ft.FontWeight.BOLD),
            content=ft.Text(
                f"Deseja inativar/excluir o cartão '{cartao.get('nome')}'? O histórico de faturas será preservado.",
                color=tk_m["on_surface_variant"],
                size=14,
            ),
            actions=[
                ft.TextButton(
                    content=ft.Text("Cancelar", color=tk_m["on_surface_variant"]),
                    on_click=lambda _: fechar_dialogo(page, dialog),
                ),
                ft.FilledButton(
                    content=ft.Text("Excluir", color="#FFFFFF", weight=ft.FontWeight.W_600),
                    style=ft.ButtonStyle(bgcolor=tk_m["error"], color="#FFFFFF"),
                    on_click=_executar,
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, dialog)

    def _abrir_modal_cartao_unificado(cartao_edicao: dict | None = None):
        def _ao_salvar_cartao(_dados_salvos=None):
            _invalidar_caches_unificados(page)
            carregar_dados(inicial=False, forcar=True)

        abrir_modal_cartao(
            page,
            cartao_edicao=cartao_edicao,
            contas_disponiveis=list(estado_dados["contas"]),
            is_dark=is_dark_atual[0],
            on_saved=_ao_salvar_cartao,
        )

    def _ao_salvar_lancamento_unificado():
        _invalidar_caches_unificados(page)
        carregar_dados(inicial=False, forcar=True)

    def _abrir_transferencia_conta(conta: dict):
        cid = str((conta or {}).get("id") or "").strip()
        if not cid:
            return
        from views.widgets.lancamento_sheet import abrir_lancamento, abrir_lancamento_async

        loop_check = getattr(page, "loop", None)
        eh_loop_ativo = (
            isinstance(loop_check, asyncio.AbstractEventLoop)
            and loop_check.is_running()
            and hasattr(page, "run_task")
        )
        if eh_loop_ativo:
            async def _abrir_async():
                await abrir_lancamento_async(
                    page,
                    tipo_inicial="Transferencia",
                    conta_inicial=cid,
                    conta_origem_id=cid,
                    on_saved=_ao_salvar_lancamento_unificado,
                )

            page.run_task(_abrir_async)
        else:
            abrir_lancamento(
                page,
                tipo_inicial="Transferencia",
                conta_inicial=cid,
                conta_origem_id=cid,
                on_saved=_ao_salvar_lancamento_unificado,
            )

    def _abrir_despesa_cartao(cartao: dict):
        kid = str((cartao or {}).get("id") or "").strip()
        if not kid:
            return
        from views.widgets.lancamento_sheet import abrir_lancamento, abrir_lancamento_async

        loop_check = getattr(page, "loop", None)
        eh_loop_ativo = (
            isinstance(loop_check, asyncio.AbstractEventLoop)
            and loop_check.is_running()
            and hasattr(page, "run_task")
        )
        if eh_loop_ativo:
            async def _abrir_async():
                await abrir_lancamento_async(
                    page,
                    tipo_inicial="Despesa",
                    cartao_inicial=kid,
                    on_saved=_ao_salvar_lancamento_unificado,
                )

            page.run_task(_abrir_async)
        else:
            abrir_lancamento(
                page,
                tipo_inicial="Despesa",
                cartao_inicial=kid,
                on_saved=_ao_salvar_lancamento_unificado,
            )

    # ── Renderização reativa ─────────────────────────────────────────────────
    def _sincronizar_viewport_carrosseis() -> None:
        novo_vw = calcular_viewport_width(page, mobile)
        root_atual = getattr(host_conteudo, "content", None)
        if root_atual is None:
            return
        for attr in ("_bundle_contas", "_bundle_cartoes"):
            bundle = getattr(root_atual, attr, None)
            fn = getattr(bundle, "set_viewport_width", None)
            if callable(fn):
                try:
                    fn(novo_vw)
                except Exception:
                    pass

    def renderizar():
        host_conteudo.content = build_contas_cartoes_content(
            contas=estado_dados["contas"],
            cartoes=estado_dados["cartoes"],
            faturas=estado_dados["faturas"],
            resumo_contas=estado_dados["resumo_contas"],
            resumo_cartoes=estado_dados["resumo_cartoes"],
            aba_cartoes=aba_cartoes[0],
            conta_filtro_id=conta_filtro_id[0],
            mes=mes_sel[0],
            ano=ano_sel[0],
            is_dark=is_dark_atual[0],
            is_mobile_view=mobile,
            ocultar_valores=ocultar_valores[0],
            is_loading=bool(estado_dados["loading"]),
            viewport_width=calcular_viewport_width(page, mobile),
            bottom_padding=16.0 if mobile else 96.0,
            on_nova_conta=lambda: abrir_modal_conta(None, modo_ajuste=False),
            on_novo_cartao=lambda: _abrir_modal_cartao_unificado(None),
            on_click_conta_extrato=lambda c: ir_conta(page, str(c.get("id") or "")) if c.get("id") else None,
            on_transferir_conta=_abrir_transferencia_conta,
            on_editar_conta=lambda c: abrir_modal_conta(c, modo_ajuste=False),
            on_ajustar_saldo_conta=lambda c: abrir_modal_conta(c, modo_ajuste=True),
            on_excluir_conta=confirmar_exclusao_conta,
            on_filtrar_por_conta=_ao_filtrar_por_conta,
            on_mudar_aba_cartoes=_ao_mudar_aba_cartoes,
            on_click_cartao=lambda c: ir_cartao(page, str(c.get("id") or "")) if c.get("id") else None,
            on_lancar_despesa_cartao=_abrir_despesa_cartao,
            on_editar_cartao=_abrir_modal_cartao_unificado,
            on_excluir_cartao=confirmar_exclusao_cartao,
            on_click_kpi_contas=lambda: ir_relatorio_lancamentos(page, origem="contas"),
            on_click_kpi_faturas=lambda: _ao_mudar_aba_cartoes("abertas"),
            on_click_kpi_mov=lambda: ir_relatorio_lancamentos(page, origem="contas"),
        )

    def _ao_filtrar_por_conta(novo_cid: str | None):
        conta_filtro_id[0] = novo_cid
        renderizar()
        _safe_update()

    def _ao_mudar_aba_cartoes(nova_aba: str):
        aba_cartoes[0] = nova_aba
        renderizar()
        _safe_update()

    # ── Carregamento de dados reais (async + sync fallback) ──────────────────
    def _aplicar_pacotes(pacote_contas: dict, c_lista: list, f_lista: list, res_cart: dict):
        pac_c = pacote_contas if isinstance(pacote_contas, dict) else {}
        estado_dados["resumo_contas"] = pac_c
        estado_dados["contas"] = list(pac_c.get("contas") or [])
        estado_dados["cartoes"] = list(c_lista or [])
        estado_dados["faturas"] = list(f_lista or [])
        estado_dados["resumo_cartoes"] = res_cart if isinstance(res_cart, dict) else {}
        estado_dados["loading"] = False
        renderizar()

    def carregar_dados(
        d_ini: str | None = None,
        d_fim: str | None = None,
        m: int | None = None,
        a: int | None = None,
        inicial: bool = False,
        forcar: bool = False,
    ):
        if d_ini:
            data_ini_sel[0] = d_ini
        if d_fim:
            data_fim_sel[0] = d_fim
        if m is not None:
            mes_sel[0] = int(m)
        if a is not None:
            ano_sel[0] = int(a)

        mes_atual = mes_sel[0]
        ano_atual = ano_sel[0]
        di = data_ini_sel[0]
        df = data_fim_sel[0]

        loop_check = getattr(page, "loop", None)
        eh_loop_ativo = (
            isinstance(loop_check, asyncio.AbstractEventLoop)
            and loop_check.is_running()
            and hasattr(page, "run_task")
        )

        if eh_loop_ativo:
            if not inicial:
                estado_dados["loading"] = True
                renderizar()
                _safe_update()

            _tok_nav = nav_guard.capturar(page)

            async def _carregar_async():
                try:
                    try:
                        await asyncio.wait_for(
                            asyncio.to_thread(db.renovar_sessao_se_necessario, auth_flow.REFRESH_MARGEM_SEGUNDOS),
                            timeout=10,
                        )
                    except Exception:
                        pass

                    res = await asyncio.gather(
                        asyncio.to_thread(db.obter_lista_contas_resumo, di, df),
                        asyncio.to_thread(db.listar_cartoes, forcar),
                        asyncio.to_thread(db.listar_faturas, None, None, mes_atual, ano_atual),
                        asyncio.to_thread(db.obter_resumo_cartoes, mes_atual, ano_atual),
                        return_exceptions=True,
                    )
                    if not nav_guard.vigente(page, _tok_nav):
                        return

                    pac_c = res[0] if not isinstance(res[0], Exception) else {}
                    c_l = res[1] if not isinstance(res[1], Exception) else []
                    f_l = res[2] if not isinstance(res[2], Exception) else []
                    r_c = res[3] if not isinstance(res[3], Exception) else {}
                    _aplicar_pacotes(pac_c, c_l, f_l, r_c)
                except Exception as ex:
                    if not nav_guard.vigente(page, _tok_nav):
                        return
                    estado_dados["loading"] = False
                    renderizar()
                    if not inicial:
                        mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao carregar Contas & Cartões. Tente novamente."), "erro")
                finally:
                    if nav_guard.vigente(page, _tok_nav):
                        _safe_update()

            page.run_task(_carregar_async)
            return

        # Caminho síncrono (testes ou execução sem loop ativo)
        try:
            pac_c = db.obter_lista_contas_resumo(di, df) or {}
        except Exception:
            pac_c = {}
        try:
            c_l = db.listar_cartoes(forcar_atualizacao=forcar) or []
        except Exception:
            c_l = []
        try:
            f_l = db.listar_faturas(mes=mes_atual, ano=ano_atual) or []
        except Exception:
            f_l = []
        try:
            r_c = db.obter_resumo_cartoes(mes_atual, ano_atual) or {}
        except Exception:
            r_c = {}
        _aplicar_pacotes(pac_c, c_l, f_l, r_c)
        if not inicial:
            _safe_update()

    def _on_periodo(d_ini: str, d_fim: str, m: int, a: int):
        carregar_dados(d_ini=d_ini, d_fim=d_fim, m=m, a=a, inicial=False, forcar=False)

    def _on_mes_ano(m: int, a: int):
        est = obter_estado_periodo_atual(page)
        carregar_dados(
            d_ini=est["data_inicio"].isoformat(),
            d_fim=est["data_fim"].isoformat(),
            m=m,
            a=a,
            inicial=False,
            forcar=False,
        )

    def _on_perfil_change(_novo_membro_id=None):
        _invalidar_caches_unificados(page)
        conta_filtro_id[0] = None
        carregar_dados(inicial=False, forcar=True)

    def _on_privacy_change(novo_oculto: bool = False):
        ocultar_valores[0] = bool(novo_oculto)
        renderizar()
        _safe_update()

    # Renderiza estado inicial (loading skeleton) e dispara carga real
    renderizar()
    carregar_dados(inicial=True, forcar=False)

    def _on_pull_refresh_contas_cartoes():
        _invalidar_caches_unificados(page)
        carregar_dados(inicial=False, forcar=True)

    view = criar_shell(
        page,
        rota_ativa=ROTA_CONTAS_CARTOES,
        rota_view=getattr(match, "rota_completa", None) or ROTA_CONTAS_CARTOES,
        titulo="Contas & Cartões",
        conteudo=host_conteudo,
        on_mes_ano_change=_on_mes_ano,
        on_periodo_change=_on_periodo,
        on_perfil_change=_on_perfil_change,
        on_privacy_change=_on_privacy_change,
        on_lancamento_saved=_ao_salvar_lancamento_unificado,
        on_refresh=_on_pull_refresh_contas_cartoes,
    )

    # Sincroniza viewport_width dos carrosseis e alternancia Mobile (<1024) <-> Desktop (>=1024)
    _tok_view = nav_guard.capturar(page)
    _prev_on_resize = getattr(page, "on_resize", None)

    def _on_resize_contas_cartoes(e=None):
        if callable(_prev_on_resize):
            try:
                _prev_on_resize(e)
            except Exception:
                pass
        if nav_guard.vigente(page, _tok_view):
            if is_mobile_contas_cartoes(page) != mobile:
                fn_reb = getattr(page, "_reconstruir_rota", None)
                if callable(fn_reb):
                    try:
                        fn_reb(forcar_rebuild=True)
                        return
                    except Exception:
                        pass
            _sincronizar_viewport_carrosseis()

    try:
        page.on_resize = _on_resize_contas_cartoes
    except Exception:
        pass

    view._dembase_refresh = lambda: carregar_dados(inicial=False, forcar=True)
    view._sincronizar_viewport_carrosseis = _sincronizar_viewport_carrosseis
    return view
