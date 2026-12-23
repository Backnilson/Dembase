"""
=============================================================================
DemBase v3 — views/widgets/configuracoes_mobile.py  (Flet 1.0.1)
Tela dedicada `Configurações` Mobile (`width < 1024px`, Dark & Light Mode):
  - Top Bar limpa com logo oficial do DemBase (`icons/icon-192.png`), título
    `Configurações`, botões circulares Olhinho / Tema / Sininho com badge e
    subtítulo discreto.
  - Faixa horizontal de 4 abas em pílulas (`ScrollMode.HIDDEN`, `no_wrap=True`):
      1. `Metas (6 Potes)` (Motor Dinâmico real 100% conectado ao Supabase)
      2. `Categorias`      (delegado a `configuracoes_mobile_tabs`)
      3. `Aparência`       (delegado a `configuracoes_mobile_tabs`)
      4. `Conta`           (delegado a `configuracoes_mobile_tabs`)
  - ZERO abas de `DemBoxes` ou `Destinos`.
  - Blindagem Flet 1.0.1 Anti-Gray-Box:
      * ZERO `expand` em filhos de `wrap=True` ou ancestrais roláveis.
      * ZERO `expand=0` ou `float`.
      * ZERO `Container(alignment=...)` sem `width` explícito em chips/badges.
      * ZERO `None` em `controls=[...]`.
      * `height` finito e positivo em `Row` horizontal rolável.
      * Degradê 100% opaco via `core.theme.build_kpi_subtle_gradient`.
      * Tratamento seguro para `Receita Base == 0` e saldos negativos/zerados.
=============================================================================
"""
from __future__ import annotations

from decimal import Decimal
import math
from typing import Any, Callable

import flet as ft
import flet.canvas as cv

from core import configuracoes_engine as E
from core import potes as P
from core import storage
from core import theme as T
from core.constants import formatar_moeda
from core.nav import ir_notificacoes
from core.theme import abrir_dialogo, borda, fechar_dialogo, mostrar_feedback, pad
from services import potes_service as svc
from views.widgets.configuracoes_ui import obter_paleta_config
from core import security as _sec

MASCARA_PRIVACIDADE_MOBILE = "R$ •••"

# Cores oficiais dos 6 potes no layout Mobile Stitch (Dark & Light)
_CORES_POTES_MOBILE: dict[int, str] = {
    1: "#3B82F6",  # Contas Fixas (azul)
    2: "#EC4899",  # Dia a Dia (rosa)
    3: "#A855F7",  # Metas (roxo)
    4: "#F97316",  # Prazeres (laranja)
    5: "#F59E0B",  # Evolução (âmbar)
    6: "#10B981",  # Liberdade (verde esmeralda)
}

_ABAS_MOBILE: tuple[dict[str, Any], ...] = (
    {
        "id": "metas",
        "label": "Metas (6 Potes)",
        "ico_off": ft.Icons.DONUT_LARGE_OUTLINED,
        "ico_on": ft.Icons.DONUT_LARGE_ROUNDED,
    },
    {
        "id": "categorias",
        "label": "Categorias",
        "ico_off": ft.Icons.ACCOUNT_TREE_OUTLINED,
        "ico_on": ft.Icons.ACCOUNT_TREE_ROUNDED,
    },
    {
        "id": "aparencia",
        "label": "Aparência",
        "ico_off": ft.Icons.PALETTE_OUTLINED,
        "ico_on": ft.Icons.PALETTE_ROUNDED,
    },
    {
        "id": "conta",
        "label": "Conta",
        "ico_off": ft.Icons.MANAGE_ACCOUNTS_OUTLINED,
        "ico_on": ft.Icons.MANAGE_ACCOUNTS_ROUNDED,
    },
)


def _safe_float(valor: Any, fallback: float = 0.0) -> float:
    try:
        v = float(valor)
        return v if math.isfinite(v) else fallback
    except (TypeError, ValueError):
        return fallback


def _fmt_moeda_priv(valor: float, privacy_hidden: bool = False) -> str:
    if privacy_hidden:
        return MASCARA_PRIVACIDADE_MOBILE
    return formatar_moeda(_safe_float(valor, 0.0))


def _fmt_moeda_inteira_priv(valor: float, privacy_hidden: bool = False) -> str:
    if privacy_hidden:
        return MASCARA_PRIVACIDADE_MOBILE
    v = _safe_float(valor, 0.0)
    sinal = "-" if v < -0.5 else ""
    inteiro = int(round(abs(v)))
    milhar = f"{inteiro:,}".replace(",", ".")
    return f"{sinal}R$ {milhar}"


def _fmt_rs_input(val: float) -> str:
    v = max(0.0, _safe_float(val, 0.0))
    return f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _fmt_mes_curto_espaco(ano: int, mes: int) -> str:
    m = max(1, min(12, int(mes)))
    return f"{E._MESES_CURTOS_PT[m - 1]} {int(ano)}"


def _safe_update(page: ft.Page) -> None:
    try:
        page.update()
    except Exception:
        pass


# =============================================================================
# PALETA MOBILE DARK & LIGHT MODE (COMPATÍVEL COM `obter_paleta_config`)
# =============================================================================
def obter_paleta_config_mobile(page_or_dark: ft.Page | bool | str | None = None) -> dict[str, Any]:
    """
    Constrói a paleta Mobile Stitch (Dark & Light) preservando 100% das chaves
    de `obter_paleta_config(page)` para compatibilidade com as abas secundárias.
    """
    base = dict(obter_paleta_config(page_or_dark))
    is_dark = bool(base["is_dark"])

    if is_dark:
        base.update({
            "is_dark": True,
            "canvas": "#0B0F17",
            "card": "#141B26",
            "card_high": "#1C2534",
            "subcard": "#0B0F17",
            "input_bg": "#0B0F17",
            "border": "#222D3D",
            "border_strong": "#2E3B4E",
            "text": "#F3F4F6",
            "text_sec": "#CBD5E1",
            "muted": "#9CA3AF",
            "primary": "#10B981",
            "primary_accent": "#10B981",
            "on_primary": "#052E1E",
            "nav_active_bg": "#0E2923",
            "nav_active_border": T.cor_com_opacidade("#10B981", 0.35),
            "nav_active_fg": "#34D399",
            "cyan": "#22D3EE",
            "liberdade_fg": "#34D399",
            "liberdade_val_fg": "#F3F4F6",
            "prazeres_fg": "#FBBF24",
            "prazeres_val_fg": "#F3F4F6",
            "amber": "#F59E0B",
            "topbar_bg": "#0B0F17",
            "topbar_btn_bg": "#141B26",
            "bar_track": "#1C2534",
            "donut_track": "#1C2534",
            "shadow": None,
        })
        return base

    base.update({
        "is_dark": False,
        "canvas": "#F4F6F9",
        "card": "#FFFFFF",
        "card_high": "#F1F5F9",
        "subcard": "#F8FAFC",
        "input_bg": "#F8FAFC",
        "border": "#E5E7EB",
        "border_strong": "#CBD5E1",
        "text": "#0F172A",
        "text_sec": "#475569",
        "muted": "#475569",
        "primary": "#047857",
        "primary_accent": "#059669",
        "on_primary": "#FFFFFF",
        "nav_active_bg": "#ECFDF5",
        "nav_active_border": "#A7F3D0",
        "nav_active_fg": "#047857",
        "cyan": "#0284C7",
        "liberdade_fg": "#047857",
        "liberdade_val_fg": "#047857",
        "prazeres_fg": "#D97706",
        "prazeres_val_fg": "#D97706",
        "amber": "#D97706",
        "topbar_bg": "#FFFFFF",
        "topbar_btn_bg": "#F8FAFC",
        "bar_track": "#E2E8F0",
        "donut_track": "#E2E8F0",
        "shadow": T.card_shadow(False),
    })
    return base


# =============================================================================
# TOP BAR LIMPA MOBILE (LOGO OFICIAL DEMBASE + OLHINHO / TEMA / SININHO)
# =============================================================================
def _extrair_sininho_do_shell(topbar_original: ft.Control | None) -> ft.Stack | None:
    """Localiza o `ft.Stack` do sininho criado pelo `shell_view` para manter o badge sincronizado."""
    if topbar_original is None:
        return None

    pilha: list[ft.Control] = [topbar_original]
    while pilha:
        atual = pilha.pop()
        if isinstance(atual, ft.Stack):
            for filho in (atual.controls or []):
                if getattr(filho, "data", None) == "topbar_btn_sininho":
                    return atual
        conteudo = getattr(atual, "content", None)
        if isinstance(conteudo, ft.Control):
            pilha.append(conteudo)
        for filho in (getattr(atual, "controls", None) or []):
            if isinstance(filho, ft.Control):
                pilha.append(filho)
    return None


def construir_topbar_config_mobile(
    page: ft.Page,
    pal: dict[str, Any],
    *,
    on_privacy_change: Callable[[bool], None] | None = None,
    topbar_shell_original: ft.Control | None = None,
) -> ft.Container:
    """
    Cabeçalho limpo de `Configurações` Mobile:
      - Esquerda: Logo oficial do DemBase (`icons/icon-192.png`) + título `Configurações`
      - Direita: Botões circulares (32x32) Olhinho (privacidade), Tema (Sol/Lua) e Sininho com badge
      - Linha 2: Subtítulo discreto
    """
    is_dark = bool(pal["is_dark"])
    priv_init = bool(storage.obter_modo_privacidade(page))

    icon_priv = ft.Icon(
        ft.Icons.VISIBILITY_OFF_OUTLINED if priv_init else ft.Icons.VISIBILITY_OUTLINED,
        color=pal["primary_accent"] if priv_init else pal["muted"],
        size=18,
    )

    def _atualizar_icone_priv() -> None:
        oculto = bool(storage.obter_modo_privacidade(page))
        icon_priv.icon = (
            ft.Icons.VISIBILITY_OFF_OUTLINED if oculto else ft.Icons.VISIBILITY_OUTLINED
        )
        icon_priv.color = pal["primary_accent"] if oculto else pal["muted"]
        btn_priv.tooltip = "Exibir valores" if oculto else "Ocultar valores"
        try:
            btn_priv.update()
        except Exception:
            _safe_update(page)

    page._shell_atualizar_privacidade = _atualizar_icone_priv

    def _ao_clicar_priv(_=None) -> None:
        novo_oculto = bool(storage.alternar_modo_privacidade(page))
        _atualizar_icone_priv()
        if callable(on_privacy_change):
            on_privacy_change(novo_oculto)

    btn_priv = ft.Container(
        data="mobile_btn_privacidade",
        width=32,
        height=32,
        border_radius=16,
        bgcolor=pal["topbar_btn_bg"],
        border=borda(1, pal["border"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Exibir valores" if priv_init else "Ocultar valores",
        on_click=_ao_clicar_priv,
        content=icon_priv,
    )

    async def _ao_clicar_tema(_=None) -> None:
        await T.alternar_tema_sessao(page)

    btn_tema = ft.Container(
        data="mobile_btn_tema",
        width=32,
        height=32,
        border_radius=16,
        bgcolor=pal["topbar_btn_bg"],
        border=borda(1, pal["border"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Alternar para tema claro" if is_dark else "Alternar para tema escuro",
        on_click=_ao_clicar_tema,
        content=ft.Icon(
            ft.Icons.LIGHT_MODE_OUTLINED if is_dark else ft.Icons.DARK_MODE_OUTLINED,
            color=pal["muted"],
            size=18,
        ),
    )

    btn_sininho = _extrair_sininho_do_shell(topbar_shell_original)
    if btn_sininho is not None:
        btn_sininho.width = 32
        btn_sininho.height = 32
        btn_sininho.clip_behavior = ft.ClipBehavior.NONE
        for filho in (btn_sininho.controls or []):
            if getattr(filho, "data", None) == "topbar_btn_sininho" and isinstance(filho, ft.Container):
                filho.width = 32
                filho.height = 32
                filho.border_radius = 16
                filho.bgcolor = pal["topbar_btn_bg"]
                filho.border = borda(1, pal["border"])
                if isinstance(filho.content, ft.Icon):
                    filho.content.size = 18
                    if filho.content.icon == ft.Icons.NOTIFICATIONS_NONE_ROUNDED:
                        filho.content.color = pal["muted"]
    else:
        btn_sininho = ft.Stack(
            width=32,
            height=32,
            clip_behavior=ft.ClipBehavior.NONE,
            controls=[
                ft.Container(
                    data="topbar_btn_sininho",
                    width=32,
                    height=32,
                    border_radius=16,
                    bgcolor=pal["topbar_btn_bg"],
                    border=borda(1, pal["border"]),
                    alignment=ft.Alignment(0, 0),
                    ink=True,
                    tooltip="Central de Notificações",
                    on_click=lambda _: ir_notificacoes(page),
                    content=ft.Icon(
                        ft.Icons.NOTIFICATIONS_NONE_ROUNDED,
                        color=pal["muted"],
                        size=18,
                    ),
                ),
            ],
        )

    logo_dembase = ft.Container(
        data="mobile_topbar_logo",
        width=32,
        height=32,
        border_radius=10,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        alignment=ft.Alignment(0, 0),
        content=ft.Image(
            src="icons/icon-192.png",
            width=32,
            height=32,
            fit=ft.BoxFit.CONTAIN,
            border_radius=10,
        ),
    )

    linha_topo = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Row(
                spacing=10,
                expand=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    logo_dembase,
                    ft.Text(
                        "Configurações",
                        data="mobile_topbar_title",
                        size=16,
                        weight=ft.FontWeight.W_700,
                        color=pal["text"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
            ft.Row(
                spacing=6,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[btn_priv, btn_tema, btn_sininho],
            ),
        ],
    )

    subtitulo = ft.Text(
        "Ajuste seus 6 potes, categorias, aparência e conta em um só lugar",
        data="mobile_topbar_subtitle",
        size=12,
        color=pal["muted"],
        max_lines=2,
    )

    return ft.Container(
        data="topbar_mobile",
        bgcolor=pal["topbar_bg"],
        border=ft.Border(bottom=ft.BorderSide(1, pal["border"])),
        padding=pad(left=16, right=16, top=12, bottom=10),
        content=ft.Column(
            spacing=6,
            tight=True,
            controls=[linha_topo, subtitulo],
        ),
    )


# =============================================================================
# HELPERS VISUAIS ANTI-GRAY-BOX
# =============================================================================
def _badge_pill(
    texto: str,
    bg: str,
    fg: str,
    *,
    border_color: str | None = None,
    data: str | None = None,
    size: float = 11,
) -> ft.Container:
    """Chip/badge sem `alignment` (evita esticamento no Flutter quando sem `width` explícito)."""
    return ft.Container(
        data=data,
        padding=pad(h=9, v=3),
        bgcolor=bg,
        border_radius=999,
        border=borda(1, border_color) if border_color else None,
        content=ft.Text(
            texto,
            size=size,
            color=fg,
            weight=ft.FontWeight.W_600,
            max_lines=1,
            no_wrap=True,
        ),
    )


def _input_moeda_compacto(
    pal: dict[str, Any],
    *,
    data: str,
    value: str = "0,00",
    width: float = 132,
    visible: bool = True,
    on_change=None,
) -> ft.TextField:
    return ft.TextField(
        data=data,
        value=value,
        width=width,
        visible=visible,
        prefix=ft.Text("R$ ", size=11.5, color=pal["muted"], weight=ft.FontWeight.W_600),
        text_align=ft.TextAlign.RIGHT,
        keyboard_type=ft.KeyboardType.NUMBER,
        border_color=pal["border"],
        focused_border_color=pal["primary_accent"],
        border_radius=10,
        filled=True,
        fill_color=pal["input_bg"],
        cursor_color=pal["primary_accent"],
        text_size=13.5,
        color=pal["text"],
        content_padding=pad(h=10, v=7),
        on_change=on_change,
    )


def _construir_shapes_donut(
    por_pos: dict[int, dict],
    receita_base: float,
    cor_trilha: str,
    tamanho: float = 104.0,
    espessura: float = 12.0,
) -> list:
    """Constrói os arcos vetoriais do Donut com segurança total para `receita_base == 0`."""
    margem = espessura / 2.0 + 4.0
    diametro = max(16.0, tamanho - (margem * 2.0))

    shapes: list = [
        cv.Arc(
            x=margem,
            y=margem,
            width=diametro,
            height=diametro,
            start_angle=0.0,
            sweep_angle=2.0 * math.pi,
            use_center=False,
            paint=ft.Paint(
                color=cor_trilha,
                style=ft.PaintingStyle.STROKE,
                stroke_width=espessura,
            ),
        )
    ]

    if receita_base <= 0.0:
        return shapes

    ordem = (1, 2, 4, 3, 6, 5)
    fatias: list[tuple[int, float]] = []
    for pos in ordem:
        pct = max(0.0, _safe_float(por_pos.get(pos, {}).get("percentual"), 0.0))
        if pct > 0.005:
            fatias.append((pos, pct))

    total_pct = sum(p for _, p in fatias)
    if total_pct <= 0.0:
        return shapes

    angulo = -math.pi / 2.0
    gap = 0.025 if len(fatias) > 1 else 0.0
    for pos, pct in fatias:
        sweep = (pct / total_pct) * (2.0 * math.pi)
        sweep_vis = max(0.02, sweep - gap) if sweep > gap else sweep
        shapes.append(
            cv.Arc(
                x=margem,
                y=margem,
                width=diametro,
                height=diametro,
                start_angle=angulo,
                sweep_angle=sweep_vis,
                use_center=False,
                paint=ft.Paint(
                    color=_CORES_POTES_MOBILE.get(pos, "#10B981"),
                    style=ft.PaintingStyle.STROKE,
                    stroke_width=espessura,
                    stroke_cap=ft.StrokeCap.BUTT,
                ),
            )
        )
        angulo += sweep

    return shapes


# =============================================================================
# ABA 1: METAS (6 POTES) — MOTOR DINÂMICO MOBILE
# =============================================================================
def construir_aba_metas_mobile(
    page: ft.Page,
    pal: dict[str, Any],
    state: E.ConfiguracoesState,
    *,
    potes_iniciais: list[P.Pote] | None = None,
    contexto_inicial: dict | None = None,
    renda_referencia_inicial: Decimal | float = Decimal("0"),
    on_snapshot_change: Callable[[dict], None] | None = None,
    privacy_hidden: bool = False,
) -> dict[str, Any]:
    """
    Aba `Metas (6 Potes)` Mobile completa (100% Motor Dinâmico Real):
      A. Faixa de Controle (`< Dez 2026 >` + `Simular receita` + input condicional)
      B. Card Hero `Resumo · <Mês/Ano>` (`build_kpi_subtle_gradient` 100% opaco + barra 6 cores)
      C. Card único `Modos Inteligentes (4 Potes)` com divisores `1px`
      D. Card `Divisão da Sobra` (slider degradê verde→âmbar + 6 presets + Liberdade/Prazeres)
      E. Card `Distribuição Resultante` (Donut + legenda 6 potes + modal `Espelho do Dashboard`)
      F. Botões finais `↺ Restaurar Auto` + `✓ Salvar Metas`
    """
    is_dark = bool(pal["is_dark"])
    piso_fixos = storage.obter_piso_custos_fixos(page, 1150.0)
    priv_ref = [bool(privacy_hidden)]
    _syncing = [False]

    potes_ref: list[list[P.Pote]] = [list(potes_iniciais or P.potes_de_registros([]))]
    ctx_ref: list[dict] = [
        dict(
            contexto_inicial
            or {
                "renda": 0.0,
                "gastos": {},
                "gastos_mes_anterior": {},
                "media_3m_dia_a_dia": 0.0,
                "qtd": {},
                "eh_mes_fechado": False,
            }
        )
    ]
    renda_ref_base: list[Decimal] = [Decimal(str(renda_referencia_inicial or 0))]
    ultimo_snap: list[dict] = [{}]

    # ── A. Faixa de Controle do Motor ────────────────────────────────────────
    txt_mes_label = ft.Text(
        _fmt_mes_curto_espaco(*state.mes_metas),
        data="config_metas_mes_label",
        size=12,
        weight=ft.FontWeight.W_600,
        color=pal["text"],
        max_lines=1,
        no_wrap=True,
    )
    sw_simular = ft.Switch(
        data="config_sw_simular_receita",
        value=bool(state.simular_receita),
        scale=0.75,
        active_color=pal["primary_accent"],
    )
    tf_receita_sim = _input_moeda_compacto(
        pal,
        data="config_input_receita_simulada",
        value=_fmt_rs_input(float(state.receita_simulada or 0.0)),
        width=136,
        visible=True,
    )
    box_simular_input = ft.Container(
        data="config_mobile_simular_box",
        visible=bool(state.simular_receita),
        padding=pad(h=12, v=8),
        bgcolor=pal["card"],
        border_radius=14,
        border=borda(1, pal["nav_active_border"]),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Column(
                    spacing=1,
                    expand=True,
                    controls=[
                        ft.Text(
                            "Receita simulada",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=pal["text"],
                            max_lines=1,
                        ),
                        ft.Text(
                            "Recalcula os 6 potes em tempo real",
                            size=10.5,
                            color=pal["muted"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ],
                ),
                tf_receita_sim,
            ],
        ),
    )

    # ── B. Card Hero `Resumo · <Mês/Ano>` ────────────────────────────────────
    txt_hero_titulo = ft.Text(
        f"Resumo · {E.formatar_mes_curto_ano_pt(*state.mes_metas)}",
        data="config_mobile_hero_titulo",
        size=14,
        weight=ft.FontWeight.W_700,
        color=pal["text"],
        max_lines=1,
        no_wrap=True,
    )
    txt_hero_badge = ft.Text(
        "✦ Motor Ativo",
        size=11,
        weight=ft.FontWeight.W_600,
        color=pal["nav_active_fg"],
        max_lines=1,
        no_wrap=True,
    )
    pill_hero_badge = ft.Container(
        data="config_mobile_hero_badge",
        padding=pad(h=9, v=3),
        bgcolor=pal["nav_active_bg"],
        border_radius=999,
        border=borda(1, pal["nav_active_border"]),
        content=txt_hero_badge,
    )
    txt_hero_receita = ft.Text(
        "R$ 0,00",
        data="config_mobile_hero_receita",
        size=13.5,
        weight=ft.FontWeight.W_700,
        color=pal["text"],
        max_lines=1,
        no_wrap=True,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    txt_hero_comp_pct = ft.Text(
        "0%",
        data="config_mobile_hero_comp_pct",
        size=13.5,
        weight=ft.FontWeight.W_700,
        color=pal["text"],
        max_lines=1,
        no_wrap=True,
    )
    txt_hero_comp_brl = ft.Text(
        "R$ 0",
        data="config_mobile_hero_comp_brl",
        size=11,
        color=pal["muted"],
        max_lines=1,
        no_wrap=True,
    )
    txt_hero_caixa = ft.Text(
        "R$ 0,00",
        data="config_mobile_hero_caixa",
        size=13.5,
        weight=ft.FontWeight.W_700,
        color=pal["cyan"],
        max_lines=1,
        no_wrap=True,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    row_hero_bar = ft.Row(spacing=2, controls=[])
    barra_hero = ft.Container(
        data="config_mobile_hero_bar",
        height=10,
        border_radius=999,
        bgcolor=pal["bar_track"],
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=row_hero_bar,
    )

    card_hero = ft.Container(
        data="config_mobile_hero_resumo",
        bgcolor=pal["card"],
        gradient=T.build_kpi_subtle_gradient("#10B981" if is_dark else "#059669", is_dark),
        border_radius=18,
        border=borda(1, pal["border"]),
        padding=pad(all_=14),
        shadow=pal["shadow"],
        content=ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[txt_hero_titulo, pill_hero_badge],
                ),
                ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                    controls=[
                        ft.Container(
                            expand=1,
                            content=ft.Column(
                                spacing=2,
                                tight=True,
                                controls=[
                                    ft.Text(
                                        "Receita Base",
                                        size=11,
                                        weight=ft.FontWeight.W_600,
                                        color=pal["muted"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                    txt_hero_receita,
                                ],
                            ),
                        ),
                        ft.Container(
                            expand=1,
                            content=ft.Column(
                                spacing=2,
                                tight=True,
                                controls=[
                                    ft.Text(
                                        "Compromissos",
                                        size=11,
                                        weight=ft.FontWeight.W_600,
                                        color=pal["muted"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                    txt_hero_comp_pct,
                                    txt_hero_comp_brl,
                                ],
                            ),
                        ),
                        ft.Container(
                            expand=1,
                            content=ft.Column(
                                spacing=2,
                                tight=True,
                                controls=[
                                    ft.Text(
                                        "Caixa Livre",
                                        size=11,
                                        weight=ft.FontWeight.W_600,
                                        color=pal["muted"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                    txt_hero_caixa,
                                ],
                            ),
                        ),
                    ],
                ),
                barra_hero,
            ],
        ),
    )

    # ── C. Modos Inteligentes (4 Potes) ──────────────────────────────────────
    potes_ctrls: dict[int, dict[str, Any]] = {}
    for pos in (1, 2, 3, 5):
        txt_val = ft.Text(
            "R$ 0,00",
            data=f"config_mobile_pote_val_{pos}",
            size=14.5,
            weight=ft.FontWeight.W_700,
            color=pal["text"],
            max_lines=1,
            no_wrap=True,
        )
        txt_pct = ft.Text(
            "0%",
            data=f"config_mobile_pote_pct_{pos}",
            size=12,
            weight=ft.FontWeight.W_600,
            color=pal["muted"],
            max_lines=1,
            no_wrap=True,
        )
        txt_sub = ft.Text(
            "",
            data=f"config_mobile_pote_sub_{pos}",
            size=11.5,
            color=pal["muted"],
            max_lines=2,
        )
        info: dict[str, Any] = {
            "txt_val": txt_val,
            "txt_pct": txt_pct,
            "txt_sub": txt_sub,
        }

        if pos in (1, 3, 5):
            eh_auto_ini = E.POSICAO_PARA_NOME_AUTO[pos] not in state.potes_manuais
            sw_auto = ft.Switch(
                data=f"config_sw_auto_{pos}",
                value=eh_auto_ini,
                scale=0.72,
                active_color=pal["primary_accent"],
            )
            lbl_auto = ft.Text(
                "Auto" if eh_auto_ini else "Manual",
                size=11,
                weight=ft.FontWeight.W_600,
                color=pal["nav_active_fg"] if eh_auto_ini else pal["amber"],
                max_lines=1,
                no_wrap=True,
            )
            pill_auto = ft.Container(
                data=f"config_mobile_pill_auto_{pos}",
                padding=pad(left=9, right=3, top=1, bottom=1),
                bgcolor=pal["nav_active_bg"] if eh_auto_ini else pal["subcard"],
                border_radius=999,
                border=borda(1, pal["nav_active_border"] if eh_auto_ini else pal["border"]),
                content=ft.Row(
                    spacing=2,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[lbl_auto, sw_auto],
                ),
            )
            tf_man = _input_moeda_compacto(
                pal,
                data=f"config_input_pote_{pos}",
                value="0,00",
                width=132,
                visible=not eh_auto_ini,
            )
            info.update({
                "sw_auto": sw_auto,
                "lbl_auto": lbl_auto,
                "pill_auto": pill_auto,
                "tf_man": tf_man,
            })
        else:
            tf_dia = _input_moeda_compacto(
                pal,
                data="config_input_dia_a_dia",
                value="0,00",
                width=136,
                visible=True,
            )
            txt_mes_ant = ft.Text(
                "↺ Usar mês anterior",
                size=11,
                weight=ft.FontWeight.W_600,
                color=pal["text_sec"],
                max_lines=1,
                no_wrap=True,
            )
            btn_mes_ant = ft.Container(
                data="config_btn_usar_mes_anterior",
                padding=pad(h=10, v=5),
                bgcolor=pal["subcard"],
                border_radius=999,
                border=borda(1, pal["border"]),
                ink=True,
                content=txt_mes_ant,
            )
            info.update({
                "tf_dia": tf_dia,
                "txt_mes_ant": txt_mes_ant,
                "btn_mes_ant": btn_mes_ant,
            })

        potes_ctrls[pos] = info

    # ── D. Card `Divisão da Sobra` (Liberdade & Prazeres) ────────────────────
    txt_sobra_sub = ft.Text(
        "Caixa Livre: R$ 0,00",
        data="config_mobile_sobra_caixa_sub",
        size=12,
        color=pal["muted"],
        max_lines=1,
        no_wrap=True,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    txt_badge_divisao = ft.Text(
        "50% Guardar / 50% Prazeres",
        size=10.5,
        weight=ft.FontWeight.W_600,
        color=pal["nav_active_fg"],
        max_lines=1,
        no_wrap=True,
    )
    pill_divisao = ft.Container(
        data="config_badge_divisao_sobra",
        padding=pad(h=9, v=4),
        bgcolor=pal["nav_active_bg"],
        border_radius=999,
        border=borda(1, pal["nav_active_border"]),
        content=txt_badge_divisao,
    )

    slider_guardar = ft.Slider(
        data="config_slider_guardar",
        min=0,
        max=100,
        divisions=100,
        value=max(0.0, min(100.0, _safe_float(state.pct_investimento, 50.0))),
        active_color=ft.Colors.TRANSPARENT,
        inactive_color=ft.Colors.TRANSPARENT,
        thumb_color="#F3F4F6" if is_dark else pal["primary"],
        overlay_color=T.cor_com_opacidade(pal["primary_accent"], 0.16),
    )
    slider_com_degrade = ft.Stack(
        height=36,
        controls=[
            ft.Container(
                data="config_mobile_slider_track",
                left=12,
                right=12,
                top=15,
                height=6,
                border_radius=999,
                gradient=ft.LinearGradient(
                    begin=ft.Alignment.CENTER_LEFT,
                    end=ft.Alignment.CENTER_RIGHT,
                    colors=["#10B981", "#F59E0B"],
                ),
            ),
            ft.Container(
                left=0,
                right=0,
                top=0,
                bottom=0,
                content=slider_guardar,
            ),
        ],
    )

    row_presets = ft.Row(spacing=5, controls=[])

    txt_lib_pct = ft.Text("0%", size=11, weight=ft.FontWeight.W_600, color=pal["muted"], max_lines=1, no_wrap=True)
    txt_lib_val = ft.Text(
        "R$ 0,00",
        data="config_mobile_liberdade_val",
        size=14,
        weight=ft.FontWeight.W_700,
        color=pal["liberdade_val_fg"],
        max_lines=1,
        no_wrap=True,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    txt_lib_sub = ft.Text(
        "",
        data="config_mobile_liberdade_sub",
        size=10.5,
        color=pal["liberdade_fg"],
        max_lines=2,
    )

    txt_praz_pct = ft.Text("0%", size=11, weight=ft.FontWeight.W_600, color=pal["muted"], max_lines=1, no_wrap=True)
    txt_praz_val = ft.Text(
        "R$ 0,00",
        data="config_mobile_prazeres_val",
        size=14,
        weight=ft.FontWeight.W_700,
        color=pal["prazeres_val_fg"],
        max_lines=1,
        no_wrap=True,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    txt_praz_sub = ft.Text(
        "",
        data="config_mobile_prazeres_sub",
        size=10.5,
        color=pal["prazeres_fg"],
        max_lines=2,
    )

    # ── E. Card `Distribuição Resultante` + Donut + Modal Espelho ────────────
    donut_canvas = cv.Canvas(
        width=104,
        height=104,
        shapes=[],
    )
    txt_donut_pct = ft.Text(
        "100%",
        data="config_mobile_donut_pct",
        size=14,
        weight=ft.FontWeight.W_700,
        color=pal["text"],
        max_lines=1,
        no_wrap=True,
    )
    txt_donut_sub = ft.Text(
        "Receita",
        size=10.5,
        color=pal["muted"],
        max_lines=1,
        no_wrap=True,
    )
    col_legenda = ft.Column(spacing=5, expand=True, controls=[])

    # ── Modal `Espelho do Dashboard` ─────────────────────────────────────────
    def _abrir_modal_espelho(_=None) -> None:
        snap = ultimo_snap[0]
        if not snap:
            return
        priv = priv_ref[0]
        por_pos = snap["por_pos"]
        cl = snap["caixa_livre_detalhes"]
        ano, mes = state.mes_metas

        def _linha_esp(rotulo: str, valor_str: str, cor_val: str, sub: str = "") -> ft.Control:
            controles_esq: list[ft.Control] = [
                ft.Text(rotulo, size=12.5, weight=ft.FontWeight.W_600, color=pal["text"], max_lines=1),
            ]
            if sub:
                controles_esq.append(
                    ft.Text(sub, size=11, color=pal["muted"], max_lines=2),
                )
            return ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.START,
                spacing=8,
                controls=[
                    ft.Column(spacing=1, expand=True, controls=controles_esq),
                    ft.Text(
                        valor_str,
                        size=13,
                        weight=ft.FontWeight.W_700,
                        color=cor_val,
                        max_lines=1,
                        no_wrap=True,
                    ),
                ],
            )

        cor_caixa_esp = pal["error_fg"] if _safe_float(snap["caixa_livre"]) < -0.005 else pal["cyan"]
        corpo_modal = ft.Column(
            spacing=10,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            E.formatar_mes_ano_pt(ano, mes),
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=pal["muted"],
                            no_wrap=True,
                        ),
                        _badge_pill(
                            "Tempo real",
                            pal["nav_active_bg"],
                            pal["nav_active_fg"],
                            border_color=pal["nav_active_border"],
                        ),
                    ],
                ),
                ft.Container(height=1, bgcolor=pal["border"]),
                _linha_esp(
                    "Receita do mês",
                    _fmt_moeda_priv(snap["receita_base"], priv),
                    pal["nav_active_fg"],
                ),
                ft.Container(height=1, bgcolor=pal["border"]),
                _linha_esp(
                    "Compromissos (4 potes)",
                    _fmt_moeda_priv(snap["compromissos_total"], priv),
                    pal["text"],
                    sub=f"Retido em colchão: {_fmt_moeda_priv(snap['retido_colchao'], priv)}",
                ),
                ft.Container(height=1, bgcolor=pal["border"]),
                _linha_esp(
                    "Sobra do mês (Caixa Livre)",
                    _fmt_moeda_priv(snap["caixa_livre"], priv),
                    cor_caixa_esp,
                    sub=f"{int(round(snap['pct_guardar']))}% Guardar / {int(round(snap['pct_prazeres']))}% Prazeres",
                ),
                ft.Container(height=1, bgcolor=pal["border"]),
                _linha_esp(
                    por_pos[6]["nome"],
                    _fmt_moeda_priv(cl["liberdade_teto"], priv),
                    pal["liberdade_fg"],
                    sub=(
                        f"Guardado {_fmt_moeda_priv(cl['liberdade_gasto'], priv)} · "
                        f"Falta {_fmt_moeda_priv(cl['liberdade_restante_projetado'], priv)}"
                    ),
                ),
                ft.Container(height=1, bgcolor=pal["border"]),
                _linha_esp(
                    por_pos[4]["nome"],
                    _fmt_moeda_priv(cl["prazeres_teto"], priv),
                    pal["prazeres_fg"],
                    sub=(
                        f"Gasto {_fmt_moeda_priv(cl['prazeres_gasto'], priv)} · "
                        f"Livre {_fmt_moeda_priv(cl['prazeres_restante_projetado'], priv)}"
                    ),
                ),
            ],
        )

        dlg: ft.AlertDialog | None = None

        def _fechar(_=None) -> None:
            fechar_dialogo(page, dlg)

        dlg = ft.AlertDialog(
            data="config_mobile_modal_espelho",
            modal=True,
            bgcolor=pal["card"],
            shape=ft.RoundedRectangleBorder(radius=18),
            title=ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.SYNC_ALT_ROUNDED, size=18, color=pal["primary_accent"]),
                    ft.Text(
                        "Espelho do Dashboard",
                        size=15,
                        weight=ft.FontWeight.W_700,
                        color=pal["text"],
                        max_lines=1,
                    ),
                ],
            ),
            content=ft.Container(width=320, content=corpo_modal),
            actions=[
                ft.TextButton(
                    data="config_mobile_modal_espelho_fechar",
                    content=ft.Text("Fechar", color=pal["primary_accent"], weight=ft.FontWeight.W_600),
                    on_click=_fechar,
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, dlg)

    # ── Helpers de atualização reativa ───────────────────────────────────────
    def _construir_presets() -> None:
        controles: list[ft.Control] = []
        for v in E.PRESETS_PCT_GUARDAR:
            vi = int(v)
            ativo = abs(_safe_float(state.pct_investimento, 50.0) - v) < 0.5
            controles.append(
                ft.Container(
                    data=f"config_preset_{vi}",
                    expand=1,
                    padding=pad(h=2, v=6),
                    bgcolor=pal["primary"] if ativo else pal["subcard"],
                    border_radius=999,
                    border=borda(1, pal["primary"] if ativo else pal["border"]),
                    ink=True,
                    on_click=lambda _, val=v: _ao_definir_pct_guardar(val, sync_slider=True),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.CENTER,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                f"{vi}%",
                                size=10.5,
                                weight=ft.FontWeight.W_700 if ativo else ft.FontWeight.W_600,
                                color=pal["on_primary"] if ativo else pal["muted"],
                                max_lines=1,
                                no_wrap=True,
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ],
                    ),
                )
            )
        row_presets.controls = controles

    def _atualizar_tela(montado: bool = True) -> None:
        snap = E.recalcular_metas_snapshot(
            state,
            potes_ref[0],
            ctx_ref[0],
            piso_custos_fixos=piso_fixos,
            renda_referencia=renda_ref_base[0],
        )
        ultimo_snap[0] = snap
        por_pos = snap["por_pos"]
        cl = snap["caixa_livre_detalhes"]
        ano, mes = state.mes_metas
        priv = priv_ref[0]
        receita_base = max(0.0, _safe_float(snap.get("receita_base"), 0.0))
        caixa_livre = _safe_float(snap.get("caixa_livre"), 0.0)
        comp_total = _safe_float(snap.get("compromissos_total"), 0.0)
        comp_pct = _safe_float(snap.get("compromissos_pct"), 0.0)

        # Controle superior
        txt_mes_label.value = _fmt_mes_curto_espaco(ano, mes)
        box_simular_input.visible = bool(state.simular_receita)

        # Card Hero Resumo
        txt_hero_titulo.value = f"Resumo · {E.formatar_mes_curto_ano_pt(ano, mes)}"
        if state.simular_receita:
            txt_hero_badge.value = "✦ Simulação"
        elif snap.get("eh_mes_fechado"):
            txt_hero_badge.value = "✦ Histórico"
        else:
            txt_hero_badge.value = "✦ Motor Ativo"

        txt_hero_receita.value = _fmt_moeda_priv(receita_base, priv)
        txt_hero_comp_pct.value = E.formatar_percentual_br(comp_pct, casas_max=1)
        txt_hero_comp_brl.value = _fmt_moeda_inteira_priv(comp_total, priv)
        txt_hero_caixa.value = _fmt_moeda_priv(caixa_livre, priv)
        txt_hero_caixa.color = pal["error_fg"] if caixa_livre < -0.005 else pal["cyan"]

        # Barra segmentada horizontal (6 potes somando 100%, ZERO expand=0, seguro p/ receita==0)
        segs: list[ft.Control] = []
        if receita_base > 0.0:
            for pos in (1, 2, 3, 5, 6, 4):
                pct_val = max(0.0, _safe_float(por_pos[pos].get("percentual"), 0.0))
                peso = int(round(pct_val * 100.0))
                if peso >= 1:
                    segs.append(
                        ft.Container(
                            data=f"config_mobile_hero_seg_{pos}",
                            expand=peso,
                            height=10,
                            bgcolor=_CORES_POTES_MOBILE.get(pos, "#10B981"),
                        )
                    )
        row_hero_bar.controls = segs

        # 4 Potes de Compromissos
        for pos in (1, 2, 3, 5):
            p = por_pos[pos]
            ctrl = potes_ctrls[pos]
            previsto = _safe_float(p.get("previsto"), 0.0)
            pct_p = max(0.0, _safe_float(p.get("percentual"), 0.0))
            g = _safe_float(p.get("gasto"), 0.0)
            rest = _safe_float(p.get("restante"), 0.0)

            ctrl["txt_val"].value = _fmt_moeda_priv(previsto, priv)
            ctrl["txt_pct"].value = E.formatar_percentual_br(pct_p)

            if pos in (1, 3, 5):
                eh_auto = E.POSICAO_PARA_NOME_AUTO[pos] not in state.potes_manuais
                ctrl["lbl_auto"].value = "Auto" if eh_auto else "Manual"
                ctrl["lbl_auto"].color = pal["nav_active_fg"] if eh_auto else pal["amber"]
                ctrl["pill_auto"].bgcolor = pal["nav_active_bg"] if eh_auto else pal["subcard"]
                ctrl["pill_auto"].border = borda(
                    1,
                    pal["nav_active_border"] if eh_auto else pal["border"],
                )
                ctrl["txt_val"].visible = eh_auto
                ctrl["tf_man"].visible = not eh_auto

                if eh_auto:
                    if pos == 1:
                        retido_fix = max(0.0, rest)
                        ctrl["txt_sub"].value = f"Retido em colchão: {_fmt_moeda_priv(retido_fix, priv)}"
                    elif pos == 3:
                        ctrl["txt_sub"].value = "Vinculado aos DemBoxes ativos"
                    else:
                        ctrl["txt_sub"].value = "Educação, livros e carreira"
                else:
                    ctrl["txt_sub"].value = (
                        f"Gasto {_fmt_moeda_priv(g, priv)} · {_fmt_moeda_priv(rest, priv)} retido"
                    )
            else:
                g_ant = _safe_float(p.get("gasto_mes_anterior"), 0.0)
                if rest >= -0.005:
                    sinal = f"+{_fmt_moeda_priv(rest, priv)} retido"
                else:
                    sinal = f"{_fmt_moeda_priv(abs(rest), priv)} acima"
                ctrl["txt_sub"].value = f"Gasto {_fmt_moeda_priv(g, priv)} · {sinal}"
                ctrl["btn_mes_ant"].visible = g_ant > 0.005
                if g_ant > 0.005:
                    ctrl["txt_mes_ant"].value = f"↺ Usar mês anterior ({_fmt_moeda_priv(g_ant, priv)})"

        # Card Divisão da Sobra
        txt_sobra_sub.value = f"Caixa Livre: {_fmt_moeda_priv(caixa_livre, priv)}"
        txt_badge_divisao.value = (
            f"{int(round(_safe_float(snap['pct_guardar'], 50.0)))}% Guardar / "
            f"{int(round(_safe_float(snap['pct_prazeres'], 50.0)))}% Prazeres"
        )
        _construir_presets()

        lib = snap["liberdade"]
        praz = snap["prazeres"]
        txt_lib_val.value = _fmt_moeda_priv(lib["previsto"], priv)
        txt_lib_pct.value = E.formatar_percentual_br(lib["percentual"])
        txt_lib_sub.value = (
            f"Guardado {_fmt_moeda_priv(cl['liberdade_gasto'], priv)} · "
            f"Falta {_fmt_moeda_priv(cl['liberdade_restante_projetado'], priv)}"
        )

        txt_praz_val.value = _fmt_moeda_priv(praz["previsto"], priv)
        txt_praz_pct.value = E.formatar_percentual_br(praz["percentual"])
        praz_rest = _safe_float(cl.get("prazeres_restante_projetado"), 0.0)
        praz_rest_str = (
            f"+{_fmt_moeda_priv(praz_rest, priv)} livre"
            if praz_rest >= -0.005
            else f"{_fmt_moeda_priv(abs(praz_rest), priv)} acima"
        )
        txt_praz_sub.value = f"Gasto {_fmt_moeda_priv(cl['prazeres_gasto'], priv)} · {praz_rest_str}"

        # Card Distribuição Resultante (Donut + Legenda)
        soma_pct = _safe_float(snap.get("soma_percentuais"), 0.0) if receita_base > 0.0 else 0.0
        donut_canvas.shapes = _construir_shapes_donut(
            por_pos,
            receita_base,
            pal["donut_track"],
            tamanho=104.0,
            espessura=12.0,
        )
        txt_donut_pct.value = (
            E.formatar_percentual_br(soma_pct, casas_max=0) if receita_base > 0.0 else "0%"
        )

        ordem_legenda = (1, 2, 4, 3, 6, 5)
        col_legenda.controls = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=6,
                controls=[
                    ft.Row(
                        spacing=6,
                        expand=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                width=8,
                                height=8,
                                border_radius=4,
                                bgcolor=_CORES_POTES_MOBILE.get(pos, "#10B981"),
                            ),
                            ft.Text(
                                por_pos[pos]["nome"],
                                size=11.5,
                                color=pal["muted"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                        ],
                    ),
                    ft.Text(
                        E.formatar_percentual_br(por_pos[pos]["percentual"], casas_max=1),
                        size=11.5,
                        weight=ft.FontWeight.W_600,
                        color=pal["text"],
                        max_lines=1,
                        no_wrap=True,
                    ),
                ],
            )
            for pos in ordem_legenda
        ]

        if callable(on_snapshot_change):
            on_snapshot_change(snap)
        if montado:
            _safe_update(page)

    # ── Handlers do Motor Dinâmico ───────────────────────────────────────────
    def _ao_definir_pct_guardar(val: float, sync_slider: bool = True) -> None:
        E.definir_pct_guardar(state, val)
        if sync_slider:
            _syncing[0] = True
            try:
                slider_guardar.value = state.pct_investimento
            finally:
                _syncing[0] = False
        _atualizar_tela(montado=True)

    def _on_slider_change(e) -> None:
        if _syncing[0]:
            return
        _ao_definir_pct_guardar(round(_safe_float(e.control.value, 0.0), 0), sync_slider=False)

    slider_guardar.on_change = _on_slider_change

    def _ao_alternar_auto(pos: int, auto_on: bool) -> None:
        if _syncing[0]:
            return
        g_real = _safe_float(ctx_ref[0].get("gastos", {}).get(pos, 0.0), 0.0)
        E.alternar_pote_auto(state, pos, auto_on, gasto_real=g_real)
        if not auto_on:
            _syncing[0] = True
            try:
                potes_ctrls[pos]["tf_man"].value = _fmt_rs_input(
                    state.valores_manuais_potes.get(pos, g_real)
                )
            finally:
                _syncing[0] = False
        _atualizar_tela(montado=True)

    for pos_auto in (1, 3, 5):
        potes_ctrls[pos_auto]["sw_auto"].on_change = (
            lambda e, p=pos_auto: _ao_alternar_auto(p, bool(e.control.value))
        )
        potes_ctrls[pos_auto]["tf_man"].on_change = lambda e, p=pos_auto: (
            None
            if _syncing[0]
            else (
                E.definir_valor_manual_pote(state, p, E.parse_valor_moeda_br(e.control.value)),
                _atualizar_tela(montado=True),
            )
        )

    potes_ctrls[2]["tf_dia"].on_change = lambda e: (
        None
        if _syncing[0]
        else (
            E.definir_dia_a_dia_manual(state, E.parse_valor_moeda_br(e.control.value)),
            _atualizar_tela(montado=True),
        )
    )

    def _ao_usar_mes_anterior(_=None) -> None:
        g_ant2 = _safe_float(ctx_ref[0].get("gastos_mes_anterior", {}).get(2, 0.0), 0.0)
        val_ant = E.usar_mes_anterior_dia_a_dia(state, g_ant2)
        _syncing[0] = True
        try:
            potes_ctrls[2]["tf_dia"].value = _fmt_rs_input(val_ant)
        finally:
            _syncing[0] = False
        _atualizar_tela(montado=True)

    potes_ctrls[2]["btn_mes_ant"].on_click = _ao_usar_mes_anterior

    def _ao_alternar_simulacao(e) -> None:
        ativo = bool(e.control.value)
        real_fb = _safe_float(
            ultimo_snap[0].get("receita_real") or ultimo_snap[0].get("receita_base") or 0.0,
            0.0,
        )
        E.alternar_simulacao_receita(state, ativo, receita_real_fallback=real_fb)
        if ativo:
            _syncing[0] = True
            try:
                tf_receita_sim.value = _fmt_rs_input(float(state.receita_simulada or real_fb))
            finally:
                _syncing[0] = False
        _atualizar_tela(montado=True)

    sw_simular.on_change = _ao_alternar_simulacao
    tf_receita_sim.on_change = lambda e: (
        None
        if _syncing[0]
        else (
            E.definir_receita_simulada(state, e.control.value),
            _atualizar_tela(montado=True),
        )
    )

    def _carregar_mes(ano: int, mes: int) -> None:
        di, df, _ = E.obter_intervalo_mes_pt(ano, mes)
        try:
            novos_potes, _ = svc.carregar_potes_com_meta_mes(mes=mes, ano=ano)
            novo_ctx = svc.carregar_contexto_mes(di, df, piso_fixos) or {}
            potes_ref[0] = novos_potes
            ctx_ref[0] = novo_ctx

            cfg_ctx = (
                novo_ctx.get("config_dinamica")
                if isinstance(novo_ctx.get("config_dinamica"), dict)
                else {}
            )
            pct_inv = storage.obter_percentual_sobra_investimento(page, 50.0, mes=mes, ano=ano)
            if cfg_ctx and "pct_investimento" in cfg_ctx and (
                cfg_ctx.get("personalizado_no_mes") or pct_inv == 50.0
            ):
                pct_inv = float(cfg_ctx.get("pct_investimento", pct_inv))
            else:
                pdb, pers = svc.obter_pct_investimento_db(mes, ano)
                if pdb is not None and (pers or pct_inv == 50.0):
                    pct_inv = float(pdb)

            dia_man = storage.obter_dia_a_dia_teto_manual(page, mes, ano)
            if dia_man is None and cfg_ctx.get("dia_a_dia_teto_manual") is not None:
                dia_man = float(cfg_ctx["dia_a_dia_teto_manual"])

            modos = storage.obter_modos_potes_mes(page, mes, ano)
            if not modos and isinstance(cfg_ctx.get("modos_potes"), dict) and cfg_ctx["modos_potes"]:
                modos = dict(cfg_ctx["modos_potes"])

            E.sincronizar_estado_dinamico_mes(
                state,
                pct_investimento=pct_inv,
                dia_a_dia_teto_manual=dia_man,
                modos_potes=modos,
            )

            _syncing[0] = True
            try:
                for p_auto in (1, 3, 5):
                    eh_man = E.POSICAO_PARA_NOME_AUTO[p_auto] in state.potes_manuais
                    potes_ctrls[p_auto]["sw_auto"].value = not eh_man
                    g_r = _safe_float(novo_ctx.get("gastos", {}).get(p_auto, 0.0), 0.0)
                    potes_ctrls[p_auto]["tf_man"].value = _fmt_rs_input(
                        state.valores_manuais_potes.get(p_auto, g_r)
                    )
                g_ant2 = _safe_float(novo_ctx.get("gastos_mes_anterior", {}).get(2, 0.0), 0.0)
                val_dia = (
                    state.dia_a_dia_teto_manual
                    if state.dia_a_dia_teto_manual is not None
                    else (
                        g_ant2
                        if g_ant2 > 0
                        else _safe_float(novo_ctx.get("media_3m_dia_a_dia"), 0.0)
                    )
                )
                potes_ctrls[2]["tf_dia"].value = _fmt_rs_input(val_dia)
                slider_guardar.value = state.pct_investimento
            finally:
                _syncing[0] = False

            _atualizar_tela(montado=True)
        except Exception as ex:
            mostrar_feedback(
                page,
                _sec.mensagem_erro_amigavel(ex, fallback="Erro ao carregar metas de {E.formatar_mes_ano_pt(ano, mes)}. Tente novamente."),
                "erro",
            )

    def _mudar_mes(delta: int) -> None:
        ano, mes = E.avancar_mes_metas(state, delta)
        _carregar_mes(ano, mes)

    def _restaurar_auto(_=None) -> None:
        E.restaurar_modo_auto_padrao(state)
        g_ant2 = _safe_float(ctx_ref[0].get("gastos_mes_anterior", {}).get(2, 0.0), 0.0)
        _syncing[0] = True
        try:
            for p_auto in (1, 3, 5):
                potes_ctrls[p_auto]["sw_auto"].value = True
            potes_ctrls[2]["tf_dia"].value = _fmt_rs_input(g_ant2)
            slider_guardar.value = state.pct_investimento
        finally:
            _syncing[0] = False
        _atualizar_tela(montado=True)
        mostrar_feedback(page, "Modo Auto Padrão restaurado.", "sucesso")

    def _salvar_metas(_=None) -> None:
        ano, mes = state.mes_metas
        rot = E.formatar_mes_ano_pt(ano, mes)
        snap = ultimo_snap[0]
        modos_potes = E.construir_modos_potes(state, ctx_ref[0].get("gastos"))
        try:
            storage.salvar_percentual_sobra_investimento_sync(
                page, state.pct_investimento, mes=mes, ano=ano
            )
            storage.salvar_dia_a_dia_teto_manual_sync(
                page, state.dia_a_dia_teto_manual, mes=mes, ano=ano
            )
            storage.salvar_modos_potes_mes_sync(page, modos_potes, mes=mes, ano=ano)

            svc.salvar_config_dinamica_db(
                mes,
                ano,
                pct_investimento=state.pct_investimento,
                dia_a_dia_teto_manual=state.dia_a_dia_teto_manual,
                limpar_dia_a_dia_manual=(state.dia_a_dia_teto_manual is None),
                modos_potes=modos_potes,
            )

            por_pos = snap["por_pos"]
            pcts = snap["percentuais_salvar"]
            itens_salvar = [
                {
                    "id": por_pos[pos]["id"],
                    "nome": por_pos[pos]["nome"],
                    "percentual": pcts[pos - 1],
                }
                for pos in range(1, 7)
            ]
            svc.salvar_configuracao(itens_salvar, mes=mes, ano=ano)
            try:
                from services.dashboard_service import invalidate_dashboard_cache
                invalidate_dashboard_cache(page)
            except Exception:
                pass
            mostrar_feedback(page, f"Metas de {rot} salvas e sincronizadas!", "sucesso")
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar metas. Tente novamente."), "erro")

    # Inicializa valores nos inputs
    _syncing[0] = True
    try:
        for p_auto in (1, 3, 5):
            g_r = _safe_float(ctx_ref[0].get("gastos", {}).get(p_auto, 0.0), 0.0)
            potes_ctrls[p_auto]["tf_man"].value = _fmt_rs_input(
                state.valores_manuais_potes.get(p_auto, g_r)
            )
        g_ant2_ini = _safe_float(ctx_ref[0].get("gastos_mes_anterior", {}).get(2, 0.0), 0.0)
        val_dia_ini = (
            state.dia_a_dia_teto_manual
            if state.dia_a_dia_teto_manual is not None
            else (
                g_ant2_ini
                if g_ant2_ini > 0
                else _safe_float(ctx_ref[0].get("media_3m_dia_a_dia"), 0.0)
            )
        )
        potes_ctrls[2]["tf_dia"].value = _fmt_rs_input(val_dia_ini)
    finally:
        _syncing[0] = False

    # ── Montagem Visual da Aba Metas (6 Potes) ───────────────────────────────
    faixa_controle = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Container(
                data="config_mobile_seletor_mes",
                padding=pad(h=6, v=4),
                bgcolor=pal["card"] if is_dark else pal["subcard"],
                border_radius=999,
                border=borda(1, pal["border"]),
                content=ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            data="config_metas_mes_ant",
                            width=24,
                            height=24,
                            border_radius=12,
                            alignment=ft.Alignment(0, 0),
                            ink=True,
                            tooltip="Mês anterior",
                            on_click=lambda _: _mudar_mes(-1),
                            content=ft.Icon(
                                ft.Icons.CHEVRON_LEFT_ROUNDED,
                                size=16,
                                color=pal["muted"],
                            ),
                        ),
                        ft.Container(padding=pad(h=4, v=0), content=txt_mes_label),
                        ft.Container(
                            data="config_metas_mes_prox",
                            width=24,
                            height=24,
                            border_radius=12,
                            alignment=ft.Alignment(0, 0),
                            ink=True,
                            tooltip="Próximo mês",
                            on_click=lambda _: _mudar_mes(1),
                            content=ft.Icon(
                                ft.Icons.CHEVRON_RIGHT_ROUNDED,
                                size=16,
                                color=pal["muted"],
                            ),
                        ),
                    ],
                ),
            ),
            ft.Container(
                data="config_mobile_pill_simular",
                padding=pad(left=10, right=4, top=2, bottom=2),
                bgcolor=pal["card"],
                border_radius=999,
                border=borda(1, pal["border"]),
                content=ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            "Simular receita",
                            size=11.5,
                            weight=ft.FontWeight.W_600,
                            color=pal["muted"],
                            max_lines=1,
                            no_wrap=True,
                        ),
                        sw_simular,
                    ],
                ),
            ),
        ],
    )

    def _bloco_pote_auto(pos: int, nome: str) -> ft.Container:
        c = potes_ctrls[pos]
        cor = _CORES_POTES_MOBILE.get(pos, "#3B82F6")
        return ft.Container(
            data=f"config_mobile_pote_{pos}",
            padding=pad(all_=14),
            content=ft.Column(
                spacing=6,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Row(
                                spacing=8,
                                expand=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(width=10, height=10, border_radius=5, bgcolor=cor),
                                    ft.Text(
                                        nome,
                                        size=13,
                                        weight=ft.FontWeight.W_600,
                                        color=pal["text"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                ],
                            ),
                            c["pill_auto"],
                        ],
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Row(
                                spacing=0,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[c["txt_val"], c["tf_man"]],
                            ),
                            c["txt_pct"],
                        ],
                    ),
                    c["txt_sub"],
                ],
            ),
        )

    def _bloco_pote_dia_a_dia() -> ft.Container:
        c = potes_ctrls[2]
        cor = _CORES_POTES_MOBILE[2]
        return ft.Container(
            data="config_mobile_pote_2",
            padding=pad(all_=14),
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Row(
                                spacing=8,
                                expand=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(width=10, height=10, border_radius=5, bgcolor=cor),
                                    ft.Text(
                                        "Dia a Dia",
                                        size=13,
                                        weight=ft.FontWeight.W_600,
                                        color=pal["text"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                ],
                            ),
                            _badge_pill(
                                "Colchão",
                                pal["nav_active_bg"],
                                pal["nav_active_fg"],
                                border_color=pal["nav_active_border"],
                                data="config_mobile_badge_colchao",
                            ),
                        ],
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[c["tf_dia"], c["txt_pct"]],
                    ),
                    c["txt_sub"],
                    ft.Row(controls=[c["btn_mes_ant"]]),
                ],
            ),
        )

    secao_4_potes = ft.Column(
        spacing=8,
        controls=[
            ft.Column(
                spacing=2,
                controls=[
                    ft.Text(
                        "Modos Inteligentes (4 Potes)",
                        size=14.5,
                        weight=ft.FontWeight.W_700,
                        color=pal["text"],
                    ),
                    ft.Text(
                        "Fixos, Metas e Evolução se ajustam sozinhos",
                        size=12,
                        color=pal["muted"],
                    ),
                ],
            ),
            ft.Container(
                data="config_mobile_card_4_potes",
                bgcolor=pal["card"],
                border_radius=18,
                border=borda(1, pal["border"]),
                shadow=pal["shadow"],
                clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                content=ft.Column(
                    spacing=0,
                    controls=[
                        _bloco_pote_auto(1, "Contas Fixas"),
                        ft.Container(height=1, bgcolor=pal["border"]),
                        _bloco_pote_dia_a_dia(),
                        ft.Container(height=1, bgcolor=pal["border"]),
                        _bloco_pote_auto(3, "Metas"),
                        ft.Container(height=1, bgcolor=pal["border"]),
                        _bloco_pote_auto(5, "Evolução"),
                    ],
                ),
            ),
        ],
    )

    card_divisao_sobra = ft.Container(
        data="config_mobile_card_sobra",
        bgcolor=pal["card"],
        border_radius=18,
        border=borda(1, pal["border"]),
        padding=pad(all_=14),
        shadow=pal["shadow"],
        content=ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                    spacing=8,
                    controls=[
                        ft.Column(
                            spacing=2,
                            expand=True,
                            controls=[
                                ft.Text(
                                    "Divisão da Sobra",
                                    size=14.5,
                                    weight=ft.FontWeight.W_700,
                                    color=pal["text"],
                                    max_lines=1,
                                ),
                                txt_sobra_sub,
                            ],
                        ),
                        pill_divisao,
                    ],
                ),
                slider_com_degrade,
                row_presets,
                ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                    controls=[
                        ft.Container(
                            data="config_mobile_card_liberdade",
                            expand=1,
                            padding=pad(all_=10),
                            bgcolor=pal["subcard"],
                            border_radius=12,
                            border=borda(1, pal["border"]),
                            content=ft.Column(
                                spacing=4,
                                controls=[
                                    ft.Row(
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                        spacing=4,
                                        controls=[
                                            ft.Row(
                                                spacing=5,
                                                expand=True,
                                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                                controls=[
                                                    ft.Container(
                                                        width=8,
                                                        height=8,
                                                        border_radius=4,
                                                        bgcolor=_CORES_POTES_MOBILE[6],
                                                    ),
                                                    ft.Text(
                                                        "Liberdade",
                                                        size=11.5,
                                                        weight=ft.FontWeight.W_600,
                                                        color=pal["text"],
                                                        max_lines=1,
                                                        overflow=ft.TextOverflow.ELLIPSIS,
                                                        expand=True,
                                                    ),
                                                ],
                                            ),
                                            txt_lib_pct,
                                        ],
                                    ),
                                    txt_lib_val,
                                    txt_lib_sub,
                                ],
                            ),
                        ),
                        ft.Container(
                            data="config_mobile_card_prazeres",
                            expand=1,
                            padding=pad(all_=10),
                            bgcolor=pal["subcard"],
                            border_radius=12,
                            border=borda(1, pal["border"]),
                            content=ft.Column(
                                spacing=4,
                                controls=[
                                    ft.Row(
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                        spacing=4,
                                        controls=[
                                            ft.Row(
                                                spacing=5,
                                                expand=True,
                                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                                controls=[
                                                    ft.Container(
                                                        width=8,
                                                        height=8,
                                                        border_radius=4,
                                                        bgcolor=_CORES_POTES_MOBILE[4],
                                                    ),
                                                    ft.Text(
                                                        "Prazeres",
                                                        size=11.5,
                                                        weight=ft.FontWeight.W_600,
                                                        color=pal["text"],
                                                        max_lines=1,
                                                        overflow=ft.TextOverflow.ELLIPSIS,
                                                        expand=True,
                                                    ),
                                                ],
                                            ),
                                            txt_praz_pct,
                                        ],
                                    ),
                                    txt_praz_val,
                                    txt_praz_sub,
                                ],
                            ),
                        ),
                    ],
                ),
            ],
        ),
    )

    btn_link_espelho = ft.Container(
        data="config_mobile_btn_espelho",
        padding=pad(h=4, v=2),
        border_radius=8,
        ink=True,
        on_click=_abrir_modal_espelho,
        content=ft.Row(
            spacing=2,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    "Espelho do Dashboard",
                    size=11.5,
                    weight=ft.FontWeight.W_600,
                    color=pal["primary"],
                    max_lines=1,
                    no_wrap=True,
                ),
                ft.Icon(
                    ft.Icons.CHEVRON_RIGHT_ROUNDED,
                    size=16,
                    color=pal["primary"],
                ),
            ],
        ),
    )

    card_distribuicao = ft.Container(
        data="config_mobile_card_distribuicao",
        bgcolor=pal["card"],
        border_radius=18,
        border=borda(1, pal["border"]),
        padding=pad(all_=14),
        shadow=pal["shadow"],
        content=ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Text(
                            "Distribuição Resultante",
                            size=14.5,
                            weight=ft.FontWeight.W_700,
                            color=pal["text"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        btn_link_espelho,
                    ],
                ),
                ft.Row(
                    spacing=14,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            width=104,
                            height=104,
                            content=ft.Stack(
                                width=104,
                                height=104,
                                alignment=ft.Alignment(0, 0),
                                controls=[
                                    donut_canvas,
                                    ft.Column(
                                        alignment=ft.MainAxisAlignment.CENTER,
                                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                                        spacing=0,
                                        tight=True,
                                        controls=[txt_donut_pct, txt_donut_sub],
                                    ),
                                ],
                            ),
                        ),
                        col_legenda,
                    ],
                ),
            ],
        ),
    )

    btn_restaurar = ft.Container(
        data="config_btn_restaurar_auto",
        expand=1,
        height=44,
        bgcolor=pal["card"],
        border_radius=12,
        border=borda(1, pal["border"]),
        ink=True,
        on_click=_restaurar_auto,
        content=ft.Row(
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=6,
            controls=[
                ft.Icon(ft.Icons.RESTART_ALT_ROUNDED, size=16, color=pal["text_sec"]),
                ft.Text(
                    "Restaurar Auto",
                    size=12.5,
                    weight=ft.FontWeight.W_600,
                    color=pal["text_sec"],
                    max_lines=1,
                    no_wrap=True,
                ),
            ],
        ),
    )

    btn_salvar = ft.Container(
        data="config_btn_salvar_metas",
        expand=1,
        height=44,
        bgcolor=pal["primary"],
        border_radius=12,
        ink=True,
        on_click=_salvar_metas,
        content=ft.Row(
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=6,
            controls=[
                ft.Icon(ft.Icons.CHECK_ROUNDED, size=17, color=pal["on_primary"]),
                ft.Text(
                    "Salvar Metas",
                    size=12.5,
                    weight=ft.FontWeight.W_700,
                    color=pal["on_primary"],
                    max_lines=1,
                    no_wrap=True,
                ),
            ],
        ),
    )

    linha_acoes = ft.Row(
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[btn_restaurar, btn_salvar],
    )

    _atualizar_tela(montado=False)

    def _set_privacy(novo_oculto: bool) -> None:
        priv_ref[0] = bool(novo_oculto)
        _atualizar_tela(montado=True)

    return {
        "control": ft.Column(
            spacing=14,
            controls=[
                faixa_controle,
                box_simular_input,
                card_hero,
                secao_4_potes,
                card_divisao_sobra,
                card_distribuicao,
                linha_acoes,
            ],
        ),
        "get_snapshot": lambda: ultimo_snap[0],
        "set_privacy": _set_privacy,
        "recarregar_mes": lambda: _carregar_mes(state.mes_metas[0], state.mes_metas[1]),
        "abrir_espelho": _abrir_modal_espelho,
    }


# =============================================================================
# CONTAINER RAIZ MOBILE (4 ABAS HORIZONTAIS + CORPO DA ABA ATIVA)
# =============================================================================
def construir_configuracoes_mobile(
    page: ft.Page,
    state: E.ConfiguracoesState,
    *,
    potes_iniciais: list[P.Pote] | None = None,
    contexto_inicial: dict | None = None,
    renda_referencia_inicial: Decimal | float = Decimal("0"),
    privacy_hidden: bool = False,
    on_secao_change: Callable[[str], None] | None = None,
    on_snapshot_change: Callable[[dict], None] | None = None,
) -> dict[str, Any]:
    """
    Constrói o corpo completo de `Configurações` Mobile (`width < 1024px`):
      - Barra horizontal de 4 pílulas (`ScrollMode.HIDDEN`, `height=40`, `no_wrap=True`)
      - Painel reativo da aba selecionada (`metas` | `categorias` | `aparencia` | `conta`)
    """
    pal = obter_paleta_config_mobile(page)
    priv_ref = [bool(privacy_hidden)]
    metas_ctrl_ref: list[dict[str, Any] | None] = [None]
    area_aba = ft.Column(spacing=14, controls=[])
    tab_refs: dict[str, dict[str, Any]] = {}

    def _estilo_tab(sid: str, ativo: bool) -> None:
        ref = tab_refs[sid]
        ref["container"].bgcolor = pal["primary"] if ativo else pal["card"]
        ref["container"].border = (
            borda(1, pal["primary"]) if ativo else borda(1, pal["border"])
        )
        ref["icon"].icon = ref["ico_on"] if ativo else ref["ico_off"]
        ref["icon"].color = pal["on_primary"] if ativo else pal["muted"]
        ref["label"].color = pal["on_primary"] if ativo else pal["muted"]
        ref["label"].weight = ft.FontWeight.W_700 if ativo else ft.FontWeight.W_600

    def _renderizar_aba(montado: bool = True) -> None:
        area_aba.controls.clear()
        sec = E.resolver_secao_config(state.secao_ativa)
        state.secao_ativa = sec

        for sid in tab_refs:
            _estilo_tab(sid, sid == sec)

        if sec == "metas":
            m_ctrl = construir_aba_metas_mobile(
                page,
                pal,
                state,
                potes_iniciais=potes_iniciais,
                contexto_inicial=contexto_inicial,
                renda_referencia_inicial=renda_referencia_inicial,
                on_snapshot_change=on_snapshot_change,
                privacy_hidden=priv_ref[0],
            )
            metas_ctrl_ref[0] = m_ctrl
            area_aba.controls.append(m_ctrl["control"])
        else:
            from views.widgets.configuracoes_mobile_tabs import (
                construir_aba_aparencia_mobile,
                construir_aba_categorias_mobile,
                construir_aba_conta_mobile,
            )

            metas_ctrl_ref[0] = None
            if sec == "categorias":
                area_aba.controls.append(construir_aba_categorias_mobile(page, pal, state))
            elif sec == "aparencia":
                area_aba.controls.append(construir_aba_aparencia_mobile(page, pal))
            else:
                area_aba.controls.append(construir_aba_conta_mobile(page, pal))

        if montado:
            _safe_update(page)

    def _trocar_aba(nova_secao: str) -> None:
        sec_norm = E.resolver_secao_config(nova_secao)
        if state.secao_ativa == sec_norm and area_aba.controls:
            return
        state.secao_ativa = sec_norm
        if callable(on_secao_change):
            on_secao_change(sec_norm)
        _renderizar_aba(montado=True)

    # Barra horizontal das 4 pílulas (height finito, ScrollMode.HIDDEN, SEM alignment sem width)
    tabs_controls: list[ft.Control] = []
    for item in _ABAS_MOBILE:
        sid = item["id"]
        ativo = sid == E.resolver_secao_config(state.secao_ativa)
        ico = ft.Icon(
            item["ico_on"] if ativo else item["ico_off"],
            size=15,
            color=pal["on_primary"] if ativo else pal["muted"],
        )
        lbl = ft.Text(
            item["label"],
            size=12,
            weight=ft.FontWeight.W_700 if ativo else ft.FontWeight.W_600,
            color=pal["on_primary"] if ativo else pal["muted"],
            max_lines=1,
            no_wrap=True,
        )
        chip = ft.Container(
            data=f"config_nav_{sid}",
            padding=pad(h=12, v=8),
            bgcolor=pal["primary"] if ativo else pal["card"],
            border_radius=999,
            border=borda(1, pal["primary"] if ativo else pal["border"]),
            ink=True,
            on_click=lambda _, s=sid: _trocar_aba(s),
            content=ft.Row(
                spacing=6,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[ico, lbl],
            ),
        )
        tab_refs[sid] = {
            "container": chip,
            "icon": ico,
            "label": lbl,
            "ico_off": item["ico_off"],
            "ico_on": item["ico_on"],
        }
        tabs_controls.append(chip)

    faixa_abas = ft.Row(
        data="config_mobile_tabs_row",
        height=40,
        spacing=8,
        scroll=ft.ScrollMode.HIDDEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=tabs_controls,
    )

    _renderizar_aba(montado=False)

    def _set_privacy(novo_oculto: bool) -> None:
        priv_ref[0] = bool(novo_oculto)
        if metas_ctrl_ref[0]:
            metas_ctrl_ref[0]["set_privacy"](priv_ref[0])
        else:
            _safe_update(page)

    def _recarregar_mes() -> None:
        if metas_ctrl_ref[0]:
            metas_ctrl_ref[0]["recarregar_mes"]()
        else:
            _renderizar_aba(montado=True)

    return {
        "control": ft.Column(
            data="config_mobile_root",
            spacing=14,
            controls=[
                faixa_abas,
                area_aba,
            ],
        ),
        "pal": pal,
        "trocar_aba": _trocar_aba,
        "set_privacy": _set_privacy,
        "recarregar_mes": _recarregar_mes,
        "get_metas_controller": lambda: metas_ctrl_ref[0],
    }
