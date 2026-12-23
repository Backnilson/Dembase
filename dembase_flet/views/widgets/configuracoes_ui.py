"""
=============================================================================
DemBase v3 — views/widgets/configuracoes_ui.py  (Flet 1.0.1)
Componentes visuais modulares da tela `Configurações` (Fase 3):
  - Paleta Dark & Light Mode fiel ao Design System aprovado nas Fases 1 e 2
  - Sub-menu vertical (~220px) + Card fixo `Resumo` (ou chips no topo em telas estreitas)
  - Seção 1: `Metas (6 Potes)` (Motor Dinâmico, Donut, Espelho em tempo real)
  - Seção 2: `Categorias` (Busca ao vivo, contador, grid 2 colunas, modais)
  - Seção 3: `Aparência & Início` (Tema system/dark/light + Widgets da Home)
  - Seção 4: `Conta & Sistema` (Perfil + Modo Demo com trava de segurança)
=============================================================================
"""
from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any, Callable

import flet as ft

try:
    import flet_charts as fch
except ImportError:
    class _MockPieChart(ft.Container):
        def __init__(self, *args, **kwargs):
            super().__init__(
                width=116,
                height=116,
                alignment=ft.Alignment(0, 0),
                content=ft.Icon(ft.Icons.PIE_CHART_ROUNDED, size=48, color="#10B981"),
            )
            self.sections = []

    class _MockSection:
        def __init__(self, *args, **kwargs):
            pass

    class _MockFch:
        PieChart = _MockPieChart
        PieChartSection = _MockSection

    fch = _MockFch()

from core import configuracoes_engine as E
from core import potes as P
from core import security as _sec
from core import storage
from core import theme as T
from core import theme_tokens as TT
from core.constants import formatar_moeda
from core.router import ROTA_AUTH, navegar
from core.theme import abrir_dialogo, borda, fechar_dialogo, mostrar_feedback, pad
from services import demo_generator as demo_gen
from services import potes_service as svc
from services import supabase_client as db

MASCARA_PRIVACIDADE = "R$ •••••"


def _fmt_moeda_priv(valor: float, privacy_hidden: bool = False) -> str:
    if privacy_hidden:
        return MASCARA_PRIVACIDADE
    return formatar_moeda(float(valor or 0.0))


def _fmt_rs_input(val: float) -> str:
    return f"{max(0.0, float(val or 0.0)):.2f}".replace(".", ",")


def _safe_update(page: ft.Page) -> None:
    try:
        page.update()
    except Exception:
        pass


# =============================================================================
# PALETA DARK & LIGHT MODE (SEÇÃO 6 DO SDD)
# =============================================================================
def obter_paleta_config(page_or_dark: ft.Page | bool | str | None = None) -> dict[str, Any]:
    if isinstance(page_or_dark, bool):
        is_dark = page_or_dark
    elif isinstance(page_or_dark, str):
        is_dark = page_or_dark.strip().lower() != "light"
    else:
        is_dark = T.obter_tema_sessao(page_or_dark) != "light"

    if is_dark:
        return {
            "is_dark": True,
            "canvas": "#0B0F17",
            "card": "#131C26",
            "subcard": "#1C2534",
            "input_bg": "#0F1621",
            "border": "#1E293B",
            "border_strong": "#2E3B4E",
            "text": "#F3F4F6",
            "text_sec": "#CBD5E1",
            "muted": "#9CA3AF",
            "primary": "#10B981",
            "on_primary": "#052E1E",
            "nav_active_bg": "#0E2923",
            "nav_active_border": T.cor_com_opacidade("#10B981", 0.30),
            "nav_active_fg": "#34D399",
            "cyan": "#06B6D4",
            "amber": "#F59E0B",
            "demo_border": T.cor_com_opacidade("#F59E0B", 0.40),
            "demo_badge_bg": "#2A1F0D",
            "demo_badge_fg": "#FBBF24",
            "shield_bg": T.cor_com_opacidade("#10B981", 0.10),
            "shield_border": T.cor_com_opacidade("#10B981", 0.30),
            "shield_fg": "#34D399",
            "error": "#EF4444",
            "error_fg": "#F87171",
            "shadow": None,
        }
    return {
        "is_dark": False,
        "canvas": "#F4F6F9",
        "card": "#FFFFFF",
        "subcard": "#F8FAFC",
        "input_bg": "#FFFFFF",
        "border": "#E2E8F0",
        "border_strong": "#CBD5E1",
        "text": "#0F172A",
        "text_sec": "#475569",
        "muted": "#64748B",
        "primary": "#059669",
        "on_primary": "#FFFFFF",
        "nav_active_bg": "#ECFDF5",
        "nav_active_border": "#A7F3D0",
        "nav_active_fg": "#047857",
        "cyan": "#0891B2",
        "amber": "#D97706",
        "demo_border": "#FDE68A",
        "demo_badge_bg": "#FFFBEB",
        "demo_badge_fg": "#B45309",
        "shield_bg": "#ECFDF5",
        "shield_border": "#A7F3D0",
        "shield_fg": "#065F46",
        "error": "#DC2626",
        "error_fg": "#B91C1C",
        "shadow": T.card_shadow(False),
    }


def _card_principal(pal: dict[str, Any], content: ft.Control, *, padding_val: int = 18, border_color: str | None = None, data: str | None = None) -> ft.Container:
    return ft.Container(
        data=data,
        padding=pad(all_=padding_val),
        bgcolor=pal["card"],
        border_radius=14,
        border=borda(1, border_color or pal["border"]),
        shadow=pal["shadow"],
        content=content,
    )


def _pill(texto: str, bg: str, fg: str, *, border_color: str | None = None, data: str | None = None, size: float = 11) -> ft.Container:
    return ft.Container(
        data=data,
        padding=pad(h=9, v=3),
        bgcolor=bg,
        border_radius=999,
        border=borda(1, border_color) if border_color else None,
        content=ft.Text(texto, size=size, color=fg, weight=ft.FontWeight.W_600, max_lines=1),
    )


# =============================================================================
# SUB-MENU VERTICAL (~220px) + CARD RESUMO
# =============================================================================
_ICONES_SECAO: dict[str, tuple[Any, Any]] = {
    "metas": (ft.Icons.DONUT_LARGE_OUTLINED, ft.Icons.DONUT_LARGE_ROUNDED),
    "categorias": (ft.Icons.ACCOUNT_TREE_OUTLINED, ft.Icons.ACCOUNT_TREE_ROUNDED),
    "aparencia": (ft.Icons.PALETTE_OUTLINED, ft.Icons.PALETTE_ROUNDED),
    "conta": (ft.Icons.MANAGE_ACCOUNTS_OUTLINED, ft.Icons.MANAGE_ACCOUNTS_ROUNDED),
}


def construir_rail_config(
    pal: dict[str, Any],
    secao_ativa: str,
    on_select_secao: Callable[[str], None],
    *,
    compacto: bool = False,
    recolhido: bool = False,
    on_toggle_recolhido: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """
    Constrói o sub-menu vertical retrátil (4 itens) + card `Resumo` (Desktop 220px expandido /
    58px recolhido em rail de ícones), ou faixa horizontal rolável de chips em telas estreitas.
    """
    W_EXPANDIDO = 220
    W_RECOLHIDO = 58
    recolhido_ref = [bool(recolhido) and not compacto]
    botoes_refs: dict[str, dict[str, Any]] = {}

    for item in E.SECOES_MENU:
        sid = item["id"]
        ativo = (sid == secao_ativa)
        ico_off, ico_on = _ICONES_SECAO[sid]
        ico_ctrl = ft.Icon(
            ico_on if ativo else ico_off,
            size=18,
            color=pal["nav_active_fg"] if ativo else pal["muted"],
        )
        txt_titulo = ft.Text(
            item["titulo"],
            size=13,
            weight=ft.FontWeight.W_600,
            color=pal["nav_active_fg"] if ativo else pal["text"],
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
        txt_sub = ft.Text(
            item["subtitulo"],
            size=11,
            color=pal["nav_active_fg"] if ativo else pal["muted"],
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
        col_textos = ft.Column(
            spacing=1,
            expand=True,
            visible=not recolhido_ref[0],
            controls=[txt_titulo, txt_sub],
        )
        if compacto:
            btn = ft.Container(
                data=f"config_nav_{sid}",
                padding=pad(h=12, v=8),
                bgcolor=pal["nav_active_bg"] if ativo else pal["card"],
                border=borda(1, pal["nav_active_border"] if ativo else pal["border"]),
                border_radius=999,
                ink=True,
                on_click=lambda _, s=sid: on_select_secao(s),
                content=ft.Row(spacing=6, tight=True, controls=[ico_ctrl, txt_titulo]),
            )
            row_item = None
        else:
            row_item = ft.Row(
                spacing=10,
                alignment=ft.MainAxisAlignment.CENTER if recolhido_ref[0] else ft.MainAxisAlignment.START,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[ico_ctrl, col_textos],
            )
            btn = ft.Container(
                data=f"config_nav_{sid}",
                padding=pad(h=8 if recolhido_ref[0] else 12, v=10),
                bgcolor=pal["nav_active_bg"] if ativo else "transparent",
                border=borda(1, pal["nav_active_border"] if ativo else "transparent"),
                border_radius=10,
                ink=True,
                tooltip=f"{item['titulo']} — {item['subtitulo']}" if recolhido_ref[0] else None,
                on_click=lambda _, s=sid: on_select_secao(s),
                content=row_item,
            )
        botoes_refs[sid] = {
            "container": btn,
            "row": row_item,
            "col_textos": col_textos,
            "icon": ico_ctrl,
            "titulo": txt_titulo,
            "sub": txt_sub,
            "ico_off": ico_off,
            "ico_on": ico_on,
            "tooltip_full": f"{item['titulo']} — {item['subtitulo']}",
        }

    # Card Resumo (versão completa + versão ícone compacto quando recolhido)
    txt_resumo_titulo = ft.Text("Resumo · --/----", size=12, weight=ft.FontWeight.W_600, color=pal["muted"])
    txt_resumo_badge = ft.Text("Motor Ativo", size=10.5, weight=ft.FontWeight.W_600, color=pal["nav_active_fg"])
    pill_resumo_badge = ft.Container(
        padding=pad(h=8, v=2),
        bgcolor=pal["nav_active_bg"],
        border_radius=999,
        content=txt_resumo_badge,
    )
    txt_resumo_receita = ft.Text("R$ 0,00", size=12, weight=ft.FontWeight.W_600, color=pal["text"], max_lines=1)
    txt_resumo_comp = ft.Text("0%", size=12, weight=ft.FontWeight.W_600, color=pal["text"], max_lines=1)
    txt_resumo_caixa = ft.Text("R$ 0,00", size=12, weight=ft.FontWeight.BOLD, color=pal["cyan"], max_lines=1)

    conteudo_resumo_expandido = ft.Column(
        spacing=10,
        visible=not recolhido_ref[0],
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[txt_resumo_titulo, pill_resumo_badge],
            ),
            ft.Column(
                spacing=6,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Receita base", size=11.5, color=pal["muted"]),
                            txt_resumo_receita,
                        ],
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Compromissos", size=11.5, color=pal["muted"]),
                            txt_resumo_comp,
                        ],
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Caixa Livre", size=11.5, color=pal["muted"]),
                            txt_resumo_caixa,
                        ],
                    ),
                ],
            ),
        ],
    )
    conteudo_resumo_recolhido = ft.Container(
        visible=recolhido_ref[0],
        alignment=ft.Alignment(0, 0),
        padding=pad(v=2),
        content=ft.Icon(ft.Icons.INSIGHTS_ROUNDED, size=19, color=pal["nav_active_fg"]),
    )

    card_resumo = ft.Container(
        data="config_card_resumo",
        padding=pad(all_=10 if recolhido_ref[0] else 14),
        bgcolor=pal["card"],
        border_radius=14,
        border=borda(1, pal["border"]),
        shadow=pal["shadow"],
        ink=True,
        tooltip="Ir para Metas (6 Potes)",
        on_click=lambda _: on_select_secao("metas"),
        content=ft.Column(
            spacing=0,
            controls=[conteudo_resumo_expandido, conteudo_resumo_recolhido],
        ),
    )

    icon_toggle = ft.Icon(
        ft.Icons.CHEVRON_RIGHT_ROUNDED if recolhido_ref[0] else ft.Icons.CHEVRON_LEFT_ROUNDED,
        size=18,
        color=pal["muted"],
    )
    txt_header_rail = ft.Text(
        "Seções",
        size=11,
        weight=ft.FontWeight.W_600,
        color=pal["muted"],
        visible=not recolhido_ref[0],
    )
    btn_toggle_rail = ft.Container(
        data="config_rail_toggle",
        width=28,
        height=28,
        border_radius=8,
        bgcolor=pal["subcard"],
        border=borda(1, pal["border"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Expandir menu interno" if recolhido_ref[0] else "Recolher menu interno",
        on_click=lambda _: on_toggle_recolhido() if callable(on_toggle_recolhido) else None,
        content=icon_toggle,
    )
    row_header_rail = ft.Row(
        alignment=ft.MainAxisAlignment.CENTER if recolhido_ref[0] else ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[txt_header_rail, btn_toggle_rail],
    )

    if compacto:
        root: ft.Control = ft.Column(
            spacing=10,
            controls=[
                ft.Row(
                    spacing=8,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[botoes_refs[i["id"]]["container"] for i in E.SECOES_MENU],
                ),
                card_resumo,
            ],
        )
        root_wrapper = None
    else:
        card_nav = _card_principal(
            pal,
            ft.Column(
                spacing=6,
                controls=[
                    row_header_rail,
                    ft.Divider(height=1, color=pal["border"]),
                    *[botoes_refs[i["id"]]["container"] for i in E.SECOES_MENU],
                ],
            ),
            padding_val=8 if recolhido_ref[0] else 10,
            data="config_rail_nav",
        )
        root_wrapper = ft.Container(
            data="config_rail_wrapper",
            width=W_RECOLHIDO if recolhido_ref[0] else W_EXPANDIDO,
            animate=ft.Animation(180, ft.AnimationCurve.DECELERATE),
            content=ft.Column(spacing=12, controls=[card_nav, card_resumo]),
        )
        root = root_wrapper

    def atualizar_secao_ativa(nova_secao: str) -> None:
        for sid, ref in botoes_refs.items():
            ativo = (sid == nova_secao)
            ref["container"].bgcolor = pal["nav_active_bg"] if ativo else (pal["card"] if compacto else "transparent")
            ref["container"].border = borda(1, pal["nav_active_border"] if ativo else (pal["border"] if compacto else "transparent"))
            ref["icon"].icon = ref["ico_on"] if ativo else ref["ico_off"]
            ref["icon"].color = pal["nav_active_fg"] if ativo else pal["muted"]
            ref["titulo"].color = pal["nav_active_fg"] if ativo else pal["text"]
            ref["sub"].color = pal["nav_active_fg"] if ativo else pal["muted"]

    def definir_recolhido(novo_recolhido: bool) -> None:
        if compacto or root_wrapper is None:
            return
        rec = bool(novo_recolhido)
        recolhido_ref[0] = rec
        root_wrapper.width = W_RECOLHIDO if rec else W_EXPANDIDO
        card_nav.padding = pad(all_=8 if rec else 10)
        txt_header_rail.visible = not rec
        row_header_rail.alignment = ft.MainAxisAlignment.CENTER if rec else ft.MainAxisAlignment.SPACE_BETWEEN
        icon_toggle.icon = ft.Icons.CHEVRON_RIGHT_ROUNDED if rec else ft.Icons.CHEVRON_LEFT_ROUNDED
        btn_toggle_rail.tooltip = "Expandir menu interno" if rec else "Recolher menu interno"

        for ref in botoes_refs.values():
            ref["col_textos"].visible = not rec
            if ref["row"] is not None:
                ref["row"].alignment = ft.MainAxisAlignment.CENTER if rec else ft.MainAxisAlignment.START
            ref["container"].padding = pad(h=8 if rec else 12, v=10)
            ref["container"].tooltip = ref["tooltip_full"] if rec else None

        conteudo_resumo_expandido.visible = not rec
        conteudo_resumo_recolhido.visible = rec
        card_resumo.padding = pad(all_=10 if rec else 14)

    def atualizar_resumo(snapshot: dict | None, privacy_hidden: bool = False) -> None:
        if not snapshot:
            return
        res = snapshot.get("resumo_rail") or {}
        tit = str(res.get("titulo") or "Resumo")
        rec_txt = _fmt_moeda_priv(float(res.get("receita_base") or 0.0), privacy_hidden)
        comp_txt = E.formatar_percentual_br(float(res.get("compromissos_pct") or 0.0), casas_max=1)
        caixa_txt = _fmt_moeda_priv(float(res.get("caixa_livre") or 0.0), privacy_hidden)

        txt_resumo_titulo.value = tit
        txt_resumo_badge.value = str(res.get("badge") or "Motor Ativo")
        txt_resumo_receita.value = rec_txt
        txt_resumo_comp.value = comp_txt
        txt_resumo_caixa.value = caixa_txt
        card_resumo.tooltip = f"{tit} · Receita {rec_txt} · Compromissos {comp_txt} · Caixa Livre {caixa_txt}"

    return {
        "control": root,
        "atualizar_secao_ativa": atualizar_secao_ativa,
        "atualizar_resumo": atualizar_resumo,
        "definir_recolhido": definir_recolhido,
    }


# =============================================================================
# SEÇÃO 1: METAS (6 POTES)
# =============================================================================
def construir_secao_metas(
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
    Constrói a seção `Metas (6 Potes)` completa com:
      - Banner superior (`Metas Dinâmicas do Mês`, seletor `< Mês / Ano >`, `Simular receita`)
      - Coluna Esquerda (~60%): `Modos Inteligentes por Pote` (grid 2x2), `Divisão da Sobra do Mês` (slider + presets 0%..100% + Liberdade/Prazeres), botão `Salvar Metas`
      - Coluna Direita (~40%): `Distribuição Resultante` (Donut + legenda com cores reais + `Restaurar Modo Auto Padrão`) e `Espelho do Dashboard` (`Tempo real`)
    """
    is_dark = bool(pal["is_dark"])
    piso_fixos = storage.obter_piso_custos_fixos(page, 1150.0)
    priv_ref = [bool(privacy_hidden)]
    _syncing = [False]

    potes_ref: list[list[P.Pote]] = [list(potes_iniciais or P.potes_de_registros([]))]
    ctx_ref: list[dict] = [dict(contexto_inicial or {"renda": 0.0, "gastos": {}, "gastos_mes_anterior": {}, "media_3m_dia_a_dia": 0.0, "qtd": {}, "eh_mes_fechado": False})]
    renda_ref_base: list[Decimal] = [Decimal(str(renda_referencia_inicial or 0))]
    ultimo_snap: list[dict] = [{}]

    # Controles do Banner Superior
    txt_banner_sub = ft.Text("", size=12, color=pal["muted"])
    txt_banner_badge = ft.Text("Motor Dinâmico", size=11, weight=ft.FontWeight.W_600, color=pal["nav_active_fg"])
    pill_banner_badge = ft.Container(
        padding=pad(h=9, v=3),
        bgcolor=pal["nav_active_bg"],
        border_radius=999,
        content=txt_banner_badge,
    )
    txt_mes_label = ft.Text("", size=13, weight=ft.FontWeight.W_600, color=pal["text"])
    txt_receita_real_val = ft.Text("R$ 0,00", size=13, weight=ft.FontWeight.BOLD, color=pal["nav_active_fg"])
    tf_receita_sim = ft.TextField(
        data="config_input_receita_simulada",
        value="0,00",
        width=128,
        visible=state.simular_receita,
        prefix=ft.Text("R$ ", size=11, color=pal["muted"]),
        text_align=ft.TextAlign.RIGHT,
        keyboard_type=ft.KeyboardType.NUMBER,
        **T.campo_estilo(content_padding=pad(h=8, v=6)),
    )
    box_receita_real = ft.Container(
        padding=pad(h=12, v=7),
        bgcolor=pal["subcard"],
        border_radius=10,
        border=borda(1, pal["border"]),
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text("Receita Real:", size=12, color=pal["muted"]),
                txt_receita_real_val,
                tf_receita_sim,
            ],
        ),
    )
    sw_simular = ft.Switch(
        data="config_sw_simular_receita",
        label="Simular receita",
        value=state.simular_receita,
        active_color=pal["primary"],
    )

    # Controles dos 4 potes de compromisso (pos 1, 2, 3, 5)
    potes_ctrls: dict[int, dict[str, Any]] = {}
    for pos in (1, 2, 3, 5):
        txt_val = ft.Text("R$ 0,00", size=19, weight=ft.FontWeight.BOLD, color=pal["text"], max_lines=1)
        txt_pct = ft.Text("0%", size=12, weight=ft.FontWeight.W_600, color=pal["muted"], max_lines=1)
        txt_sub = ft.Text("", size=11.5, color=pal["muted"], max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
        info: dict[str, Any] = {"txt_val": txt_val, "txt_pct": txt_pct, "txt_sub": txt_sub}

        if pos in (1, 3, 5):
            sw_auto = ft.Switch(
                data=f"config_sw_auto_{pos}",
                value=(E.POSICAO_PARA_NOME_AUTO[pos] not in state.potes_manuais),
                scale=0.82,
                active_color=pal["primary"],
            )
            lbl_auto = ft.Text("Auto", size=11, weight=ft.FontWeight.W_600, color=pal["nav_active_fg"])
            tf_man = ft.TextField(
                data=f"config_input_pote_{pos}",
                value="0,00",
                width=116,
                visible=(E.POSICAO_PARA_NOME_AUTO[pos] in state.potes_manuais),
                prefix=ft.Text("R$ ", size=11, color=pal["muted"]),
                text_align=ft.TextAlign.RIGHT,
                keyboard_type=ft.KeyboardType.NUMBER,
                **T.campo_estilo(content_padding=pad(h=8, v=6)),
            )
            info.update({"sw_auto": sw_auto, "lbl_auto": lbl_auto, "tf_man": tf_man})
        else:
            tf_dia = ft.TextField(
                data="config_input_dia_a_dia",
                value="0,00",
                width=118,
                prefix=ft.Text("R$ ", size=11, color=pal["muted"]),
                text_align=ft.TextAlign.RIGHT,
                keyboard_type=ft.KeyboardType.NUMBER,
                **T.campo_estilo(content_padding=pad(h=8, v=6)),
            )
            btn_mes_ant = ft.Container(
                data="config_btn_usar_mes_anterior",
                padding=pad(h=10, v=6),
                bgcolor=pal["card"],
                border_radius=999,
                border=borda(1, pal["border_strong"]),
                ink=True,
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.CENTER,
                    spacing=5,
                    controls=[
                        ft.Icon(ft.Icons.HISTORY_ROUNDED, size=14, color=pal["muted"]),
                        ft.Text("Usar mês anterior", size=11, weight=ft.FontWeight.W_600, color=pal["text_sec"], max_lines=1),
                    ],
                ),
            )
            info.update({"tf_dia": tf_dia, "btn_mes_ant": btn_mes_ant})
        potes_ctrls[pos] = info

    # Controles Divisão da Sobra (Slider + Presets + Liberdade/Prazeres)
    txt_sobra_titulo = ft.Text("Divisão da Sobra do Mês", size=13.5, weight=ft.FontWeight.BOLD, color=pal["text"])
    txt_badge_divisao = ft.Text("50% Guardar / 50% Prazeres", size=11.5, weight=ft.FontWeight.W_600, color=pal["nav_active_fg"])
    pill_divisao = ft.Container(
        data="config_badge_divisao_sobra",
        padding=pad(h=10, v=4),
        bgcolor=pal["nav_active_bg"],
        border_radius=999,
        content=txt_badge_divisao,
    )
    slider_guardar = ft.Slider(
        data="config_slider_guardar",
        min=0,
        max=100,
        divisions=100,
        value=state.pct_investimento,
        active_color=pal["primary"],
        inactive_color=T.cor_com_opacidade(pal["amber"], 0.35),
        thumb_color=pal["primary"],
    )
    # IMPORTANTE: NÃO usar wrap=True com filhos expand=True (causa RenderBox error / bloco cinza no Flutter)
    row_presets = ft.Row(spacing=6)
    preset_btns: dict[int, ft.Container] = {}

    txt_lib_val = ft.Text("R$ 0,00", size=15, weight=ft.FontWeight.BOLD, color=pal["text"], max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    txt_lib_pct = ft.Text("0%", size=12, weight=ft.FontWeight.W_600, color=pal["muted"], max_lines=1)
    txt_lib_sub = ft.Text("", size=11, color=pal["nav_active_fg"], max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)

    txt_praz_val = ft.Text("R$ 0,00", size=15, weight=ft.FontWeight.BOLD, color=pal["text"], max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    txt_praz_pct = ft.Text("0%", size=12, weight=ft.FontWeight.W_600, color=pal["amber"], max_lines=1)
    txt_praz_sub = ft.Text("", size=11, color=pal["muted"], max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)

    btn_salvar = ft.FilledButton(
        data="config_btn_salvar_metas",
        content=ft.Row(
            alignment=ft.MainAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Icon(ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED, size=18, color=pal["on_primary"]),
                ft.Text("Salvar Metas", size=13.5, weight=ft.FontWeight.W_600, color=pal["on_primary"]),
            ],
        ),
        style=ft.ButtonStyle(
            bgcolor=pal["primary"],
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=pad(v=14),
        ),
    )

    # Coluna Direita: Donut + Espelho do Dashboard
    donut = fch.PieChart(
        sections=[],
        sections_space=2,
        center_space_radius=34,
        start_degree_offset=-90,
        animation=ft.Animation(200, ft.AnimationCurve.EASE_OUT),
    )
    txt_donut_pct = ft.Text("100%", size=14, weight=ft.FontWeight.BOLD, color=pal["text"])
    txt_donut_sub = ft.Text("Receita", size=10, color=pal["muted"])
    col_legenda = ft.Column(spacing=6, expand=True)
    col_espelho = ft.Column(spacing=10)

    def _cor_pote(pos: int, nome: str = "", cor_salva: str | None = None) -> str:
        return TT.cor_pote_adaptativa(pos, nome, cor_salva, is_dark=is_dark)

    def _construir_presets() -> None:
        controles = []
        for v in E.PRESETS_PCT_GUARDAR:
            vi = int(v)
            ativo = abs(state.pct_investimento - v) < 0.5
            c = ft.Container(
                data=f"config_preset_{vi}",
                expand=True,
                padding=pad(h=6, v=6),
                bgcolor=pal["primary"] if ativo else pal["card"],
                border_radius=999,
                border=borda(1, pal["primary"] if ativo else pal["border"]),
                alignment=ft.Alignment(0, 0),
                ink=True,
                on_click=lambda _, val=v: _ao_definir_pct_guardar(val, sync_slider=True),
                content=ft.Text(
                    f"{vi}%",
                    size=11,
                    weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_500,
                    color=pal["on_primary"] if ativo else pal["muted"],
                    max_lines=1,
                ),
            )
            preset_btns[vi] = c
            controles.append(c)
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
        _, _, intervalo_txt = E.obter_intervalo_mes_pt(ano, mes)
        rot_mes = E.formatar_mes_ano_pt(ano, mes)
        priv = priv_ref[0]

        txt_mes_label.value = rot_mes
        txt_banner_badge.value = "Histórico fechado" if snap["eh_mes_fechado"] else "Motor Dinâmico"
        txt_banner_sub.value = (
            f"Simulando receita manualmente ({intervalo_txt})."
            if state.simular_receita
            else f"Fixos, Metas e Evolução se ajustam sozinhos pela receita real ({intervalo_txt})."
        )
        txt_receita_real_val.visible = not state.simular_receita
        txt_receita_real_val.value = _fmt_moeda_priv(snap["receita_base"], priv)
        tf_receita_sim.visible = state.simular_receita

        # 4 Potes de Compromisso
        for pos in (1, 2, 3, 5):
            p = por_pos[pos]
            ctrl = potes_ctrls[pos]
            ctrl["txt_val"].value = _fmt_moeda_priv(p["previsto"], priv)
            ctrl["txt_pct"].value = E.formatar_percentual_br(p["percentual"])
            g = float(p["gasto"])
            rest = float(p["restante"])
            if pos in (1, 3, 5):
                eh_auto = E.POSICAO_PARA_NOME_AUTO[pos] not in state.potes_manuais
                ctrl["lbl_auto"].value = "Auto" if eh_auto else "Manual"
                ctrl["lbl_auto"].color = pal["nav_active_fg"] if eh_auto else pal["amber"]
                ctrl["txt_val"].visible = eh_auto
                ctrl["tf_man"].visible = not eh_auto
                if eh_auto:
                    if pos == 1:
                        ctrl["txt_sub"].value = f"Retido em colchão: {_fmt_moeda_priv(0.0, priv)}"
                    elif pos == 3:
                        ctrl["txt_sub"].value = "Vinculado aos DemBoxes ativos"
                    else:
                        ctrl["txt_sub"].value = "Educação, livros e carreira"
                else:
                    ctrl["txt_sub"].value = f"Gasto {_fmt_moeda_priv(g, priv)} · {_fmt_moeda_priv(rest, priv)} retido"
            else:
                g_ant = float(p.get("gasto_mes_anterior") or 0.0)
                sinal = f"+{_fmt_moeda_priv(rest, priv)} retido" if rest >= -0.005 else f"{_fmt_moeda_priv(abs(rest), priv)} acima"
                ctrl["txt_sub"].value = f"Gasto {_fmt_moeda_priv(g, priv)} · {sinal}"
                ctrl["btn_mes_ant"].visible = g_ant > 0.005
                if g_ant > 0.005:
                    ctrl["btn_mes_ant"].content.controls[1].value = f"Usar mês anterior ({_fmt_moeda_priv(g_ant, priv)})"

        # Divisão da Sobra
        txt_sobra_titulo.value = f"Divisão da Sobra do Mês (Caixa Livre: {_fmt_moeda_priv(snap['caixa_livre'], priv)})"
        txt_badge_divisao.value = f"{int(round(snap['pct_guardar']))}% Guardar / {int(round(snap['pct_prazeres']))}% Prazeres"
        _construir_presets()

        lib = snap["liberdade"]
        praz = snap["prazeres"]
        txt_lib_val.value = _fmt_moeda_priv(lib["previsto"], priv)
        txt_lib_pct.value = E.formatar_percentual_br(lib["percentual"])
        txt_lib_sub.value = f"Guardado {_fmt_moeda_priv(cl['liberdade_gasto'], priv)} · Falta {_fmt_moeda_priv(cl['liberdade_restante_projetado'], priv)}"

        txt_praz_val.value = _fmt_moeda_priv(praz["previsto"], priv)
        txt_praz_pct.value = E.formatar_percentual_br(praz["percentual"])
        txt_praz_sub.value = f"Gasto {_fmt_moeda_priv(cl['prazeres_gasto'], priv)} · +{_fmt_moeda_priv(cl['prazeres_restante_projetado'], priv)} livre"

        btn_salvar.content.controls[1].value = f"Salvar Metas de {rot_mes}"

        # Donut + Legenda (cores reais dos 6 potes)
        soma_pct = snap["soma_percentuais"]
        donut.sections = [
            fch.PieChartSection(
                value=max(0.01, float(por_pos[pos]["percentual"])) if soma_pct > 0 else 1,
                color=_cor_pote(pos, por_pos[pos]["nome"], por_pos[pos].get("cor")),
                radius=18,
                title="",
            )
            for pos in range(1, 7)
        ]
        txt_donut_pct.value = E.formatar_percentual_br(soma_pct, casas_max=0)
        ordem_legenda = (1, 2, 4, 3, 6, 5)
        col_legenda.controls = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Row(
                        spacing=6,
                        expand=True,
                        controls=[
                            ft.Container(
                                width=8,
                                height=8,
                                border_radius=4,
                                bgcolor=_cor_pote(pos, por_pos[pos]["nome"], por_pos[pos].get("cor")),
                            ),
                            ft.Text(
                                por_pos[pos]["nome"],
                                size=11.5,
                                color=pal["text"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                        ],
                    ),
                    ft.Text(
                        E.formatar_percentual_br(por_pos[pos]["percentual"], casas_max=1),
                        size=11.5,
                        color=pal["muted"],
                        max_lines=1,
                    ),
                ],
            )
            for pos in ordem_legenda
        ]

        # Espelho do Dashboard
        def _linha_esp(rotulo: str, valor_str: str, cor_val: str, sub: str = "") -> ft.Control:
            return ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.START,
                controls=[
                    ft.Column(
                        spacing=1,
                        expand=True,
                        controls=[
                            ft.Text(rotulo, size=12.5, color=pal["text"], weight=ft.FontWeight.W_500),
                            *([ft.Text(sub, size=11, color=pal["muted"])] if sub else []),
                        ],
                    ),
                    ft.Text(valor_str, size=13, weight=ft.FontWeight.BOLD, color=cor_val, max_lines=1),
                ],
            )

        col_espelho.controls = [
            _linha_esp("Receita do mês", _fmt_moeda_priv(snap["receita_base"], priv), pal["nav_active_fg"]),
            ft.Divider(height=1, color=pal["border"]),
            _linha_esp(
                "Compromissos (4 potes)",
                _fmt_moeda_priv(snap["compromissos_total"], priv),
                pal["text"],
                sub=f"Retido em colchão: {_fmt_moeda_priv(snap['retido_colchao'], priv)}",
            ),
            ft.Divider(height=1, color=pal["border"]),
            _linha_esp(
                "Sobra do Mês (Caixa Livre)",
                _fmt_moeda_priv(snap["caixa_livre"], priv),
                pal["cyan"],
                sub=f"{int(round(snap['pct_guardar']))}% Guardar / {int(round(snap['pct_prazeres']))}% Prazeres",
            ),
            ft.Divider(height=1, color=pal["border"]),
            _linha_esp(
                por_pos[6]["nome"],
                _fmt_moeda_priv(cl["liberdade_teto"], priv),
                pal["nav_active_fg"],
                sub=f"Guardado {_fmt_moeda_priv(cl['liberdade_gasto'], priv)} · Falta {_fmt_moeda_priv(cl['liberdade_restante_projetado'], priv)}",
            ),
            ft.Divider(height=1, color=pal["border"]),
            _linha_esp(
                por_pos[4]["nome"],
                _fmt_moeda_priv(cl["prazeres_teto"], priv),
                pal["amber"],
                sub=f"Gasto {_fmt_moeda_priv(cl['prazeres_gasto'], priv)} · Livre {_fmt_moeda_priv(cl['prazeres_restante_projetado'], priv)}",
            ),
        ]

        if callable(on_snapshot_change):
            on_snapshot_change(snap)
        if montado:
            _safe_update(page)

    # Handlers
    def _ao_definir_pct_guardar(val: float, sync_slider: bool = True) -> None:
        E.definir_pct_guardar(state, val)
        if sync_slider:
            _syncing[0] = True
            try:
                slider_guardar.value = state.pct_investimento
            finally:
                _syncing[0] = False
        _atualizar_tela()

    def _on_slider_change(e) -> None:
        if _syncing[0]:
            return
        _ao_definir_pct_guardar(round(float(e.control.value or 0.0), 0), sync_slider=False)

    slider_guardar.on_change = _on_slider_change

    def _ao_alternar_auto(pos: int, auto_on: bool) -> None:
        if _syncing[0]:
            return
        g_real = float(ctx_ref[0].get("gastos", {}).get(pos, 0.0) or 0.0)
        E.alternar_pote_auto(state, pos, auto_on, gasto_real=g_real)
        if not auto_on:
            _syncing[0] = True
            try:
                potes_ctrls[pos]["tf_man"].value = _fmt_rs_input(state.valores_manuais_potes.get(pos, g_real))
            finally:
                _syncing[0] = False
        _atualizar_tela()

    for pos_auto in (1, 3, 5):
        potes_ctrls[pos_auto]["sw_auto"].on_change = lambda e, p=pos_auto: _ao_alternar_auto(p, bool(e.control.value))
        potes_ctrls[pos_auto]["tf_man"].on_change = lambda e, p=pos_auto: (
            E.definir_valor_manual_pote(state, p, E.parse_valor_moeda_br(e.control.value)),
            _atualizar_tela(),
        )

    potes_ctrls[2]["tf_dia"].on_change = lambda e: (
        None if _syncing[0] else (E.definir_dia_a_dia_manual(state, E.parse_valor_moeda_br(e.control.value)), _atualizar_tela())
    )

    def _ao_usar_mes_anterior(_=None) -> None:
        g_ant2 = float(ctx_ref[0].get("gastos_mes_anterior", {}).get(2, 0.0) or 0.0)
        val_ant = E.usar_mes_anterior_dia_a_dia(state, g_ant2)
        _syncing[0] = True
        try:
            potes_ctrls[2]["tf_dia"].value = _fmt_rs_input(val_ant)
        finally:
            _syncing[0] = False
        _atualizar_tela()

    potes_ctrls[2]["btn_mes_ant"].on_click = _ao_usar_mes_anterior

    def _ao_alternar_simulacao(e) -> None:
        ativo = bool(e.control.value)
        real_fb = float(ultimo_snap[0].get("receita_real") or ultimo_snap[0].get("receita_base") or 0.0)
        E.alternar_simulacao_receita(state, ativo, receita_real_fallback=real_fb)
        if ativo:
            _syncing[0] = True
            try:
                tf_receita_sim.value = _fmt_rs_input(float(state.receita_simulada or real_fb))
            finally:
                _syncing[0] = False
        _atualizar_tela()

    sw_simular.on_change = _ao_alternar_simulacao
    tf_receita_sim.on_change = lambda e: (
        None if _syncing[0] else (E.definir_receita_simulada(state, e.control.value), _atualizar_tela())
    )

    def _carregar_mes(ano: int, mes: int) -> None:
        di, df, _ = E.obter_intervalo_mes_pt(ano, mes)
        try:
            novos_potes, _ = svc.carregar_potes_com_meta_mes(mes=mes, ano=ano)
            novo_ctx = svc.carregar_contexto_mes(di, df, piso_fixos)
            potes_ref[0] = novos_potes
            ctx_ref[0] = novo_ctx

            cfg_ctx = novo_ctx.get("config_dinamica") if isinstance(novo_ctx.get("config_dinamica"), dict) else {}
            pct_inv = storage.obter_percentual_sobra_investimento(page, 50.0, mes=mes, ano=ano)
            if cfg_ctx and "pct_investimento" in cfg_ctx and (cfg_ctx.get("personalizado_no_mes") or pct_inv == 50.0):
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
                    g_r = float(novo_ctx.get("gastos", {}).get(p_auto, 0.0) or 0.0)
                    potes_ctrls[p_auto]["tf_man"].value = _fmt_rs_input(state.valores_manuais_potes.get(p_auto, g_r))
                g_ant2 = float(novo_ctx.get("gastos_mes_anterior", {}).get(2, 0.0) or 0.0)
                val_dia = state.dia_a_dia_teto_manual if state.dia_a_dia_teto_manual is not None else (g_ant2 if g_ant2 > 0 else float(novo_ctx.get("media_3m_dia_a_dia") or 0.0))
                potes_ctrls[2]["tf_dia"].value = _fmt_rs_input(val_dia)
                slider_guardar.value = state.pct_investimento
            finally:
                _syncing[0] = False

            _atualizar_tela(montado=True)
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao carregar metas de {E.formatar_mes_ano_pt(ano, mes)}. Tente novamente."), "erro")

    def _mudar_mes(delta: int) -> None:
        ano, mes = E.avancar_mes_metas(state, delta)
        _carregar_mes(ano, mes)

    def _restaurar_auto(_=None) -> None:
        E.restaurar_modo_auto_padrao(state)
        g_ant2 = float(ctx_ref[0].get("gastos_mes_anterior", {}).get(2, 0.0) or 0.0)
        _syncing[0] = True
        try:
            for p_auto in (1, 3, 5):
                potes_ctrls[p_auto]["sw_auto"].value = True
            potes_ctrls[2]["tf_dia"].value = _fmt_rs_input(g_ant2)
            slider_guardar.value = state.pct_investimento
        finally:
            _syncing[0] = False
        _atualizar_tela()
        mostrar_feedback(page, "Modo Auto Padrão restaurado.", "sucesso")

    def _salvar_metas(_=None) -> None:
        ano, mes = state.mes_metas
        rot = E.formatar_mes_ano_pt(ano, mes)
        snap = ultimo_snap[0]
        modos_potes = E.construir_modos_potes(state, ctx_ref[0].get("gastos"))
        try:
            storage.salvar_percentual_sobra_investimento_sync(page, state.pct_investimento, mes=mes, ano=ano)
            storage.salvar_dia_a_dia_teto_manual_sync(page, state.dia_a_dia_teto_manual, mes=mes, ano=ano)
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

    btn_salvar.on_click = _salvar_metas

    # Inicializa campos com o estado atual
    _syncing[0] = True
    try:
        for p_auto in (1, 3, 5):
            g_r = float(ctx_ref[0].get("gastos", {}).get(p_auto, 0.0) or 0.0)
            potes_ctrls[p_auto]["tf_man"].value = _fmt_rs_input(state.valores_manuais_potes.get(p_auto, g_r))
        g_ant2_ini = float(ctx_ref[0].get("gastos_mes_anterior", {}).get(2, 0.0) or 0.0)
        val_dia_ini = state.dia_a_dia_teto_manual if state.dia_a_dia_teto_manual is not None else (g_ant2_ini if g_ant2_ini > 0 else float(ctx_ref[0].get("media_3m_dia_a_dia") or 0.0))
        potes_ctrls[2]["tf_dia"].value = _fmt_rs_input(val_dia_ini)
    finally:
        _syncing[0] = False

    # Montagem Visual: Banner Superior
    banner_metas = _card_principal(
        pal,
        ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            wrap=True,
            spacing=12,
            controls=[
                ft.Row(
                    spacing=12,
                    controls=[
                        ft.Container(
                            width=40,
                            height=40,
                            bgcolor=pal["nav_active_bg"],
                            border_radius=10,
                            alignment=ft.Alignment(0, 0),
                            content=ft.Icon(ft.Icons.AUTO_AWESOME_ROUNDED, size=20, color=pal["nav_active_fg"]),
                        ),
                        ft.Column(
                            spacing=2,
                            controls=[
                                ft.Row(spacing=8, controls=[
                                    ft.Text("Metas Dinâmicas do Mês", size=15, weight=ft.FontWeight.BOLD, color=pal["text"]),
                                    pill_banner_badge,
                                ]),
                                txt_banner_sub,
                            ],
                        ),
                    ],
                ),
                ft.Row(
                    spacing=10,
                    wrap=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            padding=pad(h=6, v=2),
                            bgcolor=pal["subcard"],
                            border_radius=10,
                            border=borda(1, pal["border"]),
                            content=ft.Row(
                                spacing=2,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.IconButton(
                                        data="config_metas_mes_ant",
                                        icon=ft.Icons.CHEVRON_LEFT_ROUNDED,
                                        icon_size=18,
                                        icon_color=pal["muted"],
                                        on_click=lambda _: _mudar_mes(-1),
                                    ),
                                    ft.Container(data="config_metas_mes_label", padding=pad(h=6, v=2), content=txt_mes_label),
                                    ft.IconButton(
                                        data="config_metas_mes_prox",
                                        icon=ft.Icons.CHEVRON_RIGHT_ROUNDED,
                                        icon_size=18,
                                        icon_color=pal["muted"],
                                        on_click=lambda _: _mudar_mes(1),
                                    ),
                                ],
                            ),
                        ),
                        box_receita_real,
                        sw_simular,
                    ],
                ),
            ],
        ),
        padding_val=16,
    )

    def _subcard_pote_auto(pos: int, nome_padrao: str) -> ft.Container:
        c = potes_ctrls[pos]
        cor = _cor_pote(pos, nome_padrao)
        return ft.Container(
            col={"xs": 12, "sm": 6},
            padding=pad(all_=14),
            bgcolor=pal["subcard"],
            border_radius=12,
            border=borda(1, pal["border"]),
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Row(spacing=8, controls=[
                                ft.Container(width=10, height=10, border_radius=5, bgcolor=cor),
                                ft.Text(nome_padrao, size=13.5, weight=ft.FontWeight.W_600, color=pal["text"]),
                            ]),
                            ft.Row(spacing=4, tight=True, controls=[c["lbl_auto"], c["sw_auto"]]),
                        ],
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[c["txt_val"], c["tf_man"], c["txt_pct"]],
                    ),
                    c["txt_sub"],
                ],
            ),
        )

    def _subcard_dia_a_dia() -> ft.Container:
        c = potes_ctrls[2]
        cor = _cor_pote(2, "Dia a Dia")
        return ft.Container(
            col={"xs": 12, "sm": 6},
            padding=pad(all_=14),
            bgcolor=pal["subcard"],
            border_radius=12,
            border=borda(1, pal["border"]),
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Row(spacing=8, controls=[
                                ft.Container(width=10, height=10, border_radius=5, bgcolor=cor),
                                ft.Text("Dia a Dia", size=13.5, weight=ft.FontWeight.W_600, color=pal["text"]),
                            ]),
                            _pill("Colchão", pal["nav_active_bg"], pal["nav_active_fg"]),
                        ],
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[c["tf_dia"], c["txt_pct"]],
                    ),
                    c["txt_sub"],
                    c["btn_mes_ant"],
                ],
            ),
        )

    bloco_sobra = ft.Container(
        padding=pad(all_=14),
        bgcolor=pal["subcard"],
        border_radius=12,
        border=borda(1, pal["border"]),
        content=ft.Column(
            spacing=10,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Column(spacing=1, expand=True, controls=[
                            txt_sobra_titulo,
                            ft.Text("Ajuste quanto vai para Liberdade Financeira vs. Prazeres", size=11.5, color=pal["muted"]),
                        ]),
                        pill_divisao,
                    ],
                ),
                slider_guardar,
                row_presets,
                ft.ResponsiveRow(
                    spacing=10,
                    run_spacing=10,
                    controls=[
                        ft.Container(
                            col={"xs": 12, "sm": 6},
                            padding=pad(all_=12),
                            bgcolor=pal["card"],
                            border_radius=10,
                            border=borda(1, pal["border"]),
                            content=ft.Column(
                                spacing=4,
                                controls=[
                                    ft.Row(
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        controls=[
                                            ft.Row(spacing=6, controls=[
                                                ft.Container(width=9, height=9, border_radius=5, bgcolor=_cor_pote(6, "Liberdade")),
                                                ft.Text("Liberdade", size=13, weight=ft.FontWeight.W_600, color=pal["text"]),
                                            ]),
                                            txt_lib_pct,
                                        ],
                                    ),
                                    txt_lib_val,
                                    txt_lib_sub,
                                ],
                            ),
                        ),
                        ft.Container(
                            col={"xs": 12, "sm": 6},
                            padding=pad(all_=12),
                            bgcolor=pal["card"],
                            border_radius=10,
                            border=borda(1, pal["border"]),
                            content=ft.Column(
                                spacing=4,
                                controls=[
                                    ft.Row(
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        controls=[
                                            ft.Row(spacing=6, controls=[
                                                ft.Container(width=9, height=9, border_radius=5, bgcolor=_cor_pote(4, "Prazeres")),
                                                ft.Text("Prazeres", size=13, weight=ft.FontWeight.W_600, color=pal["text"]),
                                            ]),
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

    col_esquerda = _card_principal(
        pal,
        ft.Column(
            spacing=14,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text("Modos Inteligentes por Pote", size=15, weight=ft.FontWeight.BOLD, color=pal["text"]),
                        ft.Text("Edite Dia a Dia ou o % Guardar", size=11.5, color=pal["muted"]),
                    ],
                ),
                ft.ResponsiveRow(
                    spacing=10,
                    run_spacing=10,
                    controls=[
                        _subcard_pote_auto(1, "Contas Fixas"),
                        _subcard_dia_a_dia(),
                        _subcard_pote_auto(3, "Metas"),
                        _subcard_pote_auto(5, "Evolução"),
                    ],
                ),
                bloco_sobra,
                ft.Row(controls=[ft.Container(expand=True, content=btn_salvar)]),
            ],
        ),
        padding_val=16,
    )

    card_donut = _card_principal(
        pal,
        ft.Column(
            spacing=14,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text("Distribuição Resultante", size=15, weight=ft.FontWeight.BOLD, color=pal["text"]),
                        ft.Text("6 Potes · 100%", size=11.5, color=pal["muted"]),
                    ],
                ),
                ft.Row(
                    spacing=16,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            width=116,
                            height=116,
                            content=ft.Stack(
                                alignment=ft.Alignment(0, 0),
                                controls=[
                                    donut,
                                    ft.Column(
                                        alignment=ft.MainAxisAlignment.CENTER,
                                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                                        spacing=0,
                                        controls=[txt_donut_pct, txt_donut_sub],
                                    ),
                                ],
                            ),
                        ),
                        col_legenda,
                    ],
                ),
                ft.OutlinedButton(
                    data="config_btn_restaurar_auto",
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.CENTER,
                        spacing=6,
                        controls=[
                            ft.Icon(ft.Icons.RESTART_ALT_ROUNDED, size=16, color=pal["text_sec"]),
                            ft.Text("Restaurar Modo Auto Padrão", size=12.5, weight=ft.FontWeight.W_600, color=pal["text_sec"]),
                        ],
                    ),
                    style=ft.ButtonStyle(
                        side=ft.BorderSide(1, pal["border"]),
                        shape=ft.RoundedRectangleBorder(radius=10),
                        padding=pad(v=11),
                    ),
                    on_click=_restaurar_auto,
                ),
            ],
        ),
        padding_val=16,
    )

    card_espelho = _card_principal(
        pal,
        ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Row(spacing=8, controls=[
                            ft.Icon(ft.Icons.SYNC_ALT_ROUNDED, size=17, color=pal["primary"]),
                            ft.Text("Espelho do Dashboard", size=15, weight=ft.FontWeight.BOLD, color=pal["text"]),
                        ]),
                        _pill("Tempo real", pal["nav_active_bg"], pal["nav_active_fg"]),
                    ],
                ),
                col_espelho,
            ],
        ),
        padding_val=16,
        border_color=pal["nav_active_border"],
    )

    largura = getattr(page, "width", None) or 1280
    if float(largura) < 1040:
        split_workspace: ft.Control = ft.Column(spacing=14, controls=[col_esquerda, card_donut, card_espelho])
    else:
        split_workspace = ft.Row(
            spacing=14,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=[
                ft.Container(expand=7, content=col_esquerda),
                ft.Container(expand=5, content=ft.Column(spacing=14, controls=[card_donut, card_espelho])),
            ],
        )

    _atualizar_tela(montado=False)

    def _set_privacy(novo_oculto: bool) -> None:
        priv_ref[0] = bool(novo_oculto)
        _atualizar_tela(montado=True)

    return {
        "control": ft.Column(spacing=14, controls=[banner_metas, split_workspace]),
        "get_snapshot": lambda: ultimo_snap[0],
        "set_privacy": _set_privacy,
        "recarregar_mes": lambda: _carregar_mes(state.mes_metas[0], state.mes_metas[1]),
    }


# =============================================================================
# SEÇÃO 2: CATEGORIAS & SUBCATEGORIAS
# =============================================================================
def construir_secao_categorias(
    page: ft.Page,
    pal: dict[str, Any],
    state: E.ConfiguracoesState,
) -> ft.Control:
    from views.categorias_view import CATEGORIAS_PADRAO

    is_dark = bool(pal["is_dark"])
    categorias_cache: list[list[dict]] = [[]]
    subcategorias_cache: list[list[dict]] = [[]]
    mapa_ancora_cat: dict[str, dict] = {}
    mapa_ancora_sub: dict[str, dict] = {}

    txt_busca = ft.TextField(
        data="config_input_busca_categoria",
        value=state.busca_categoria,
        hint_text="Buscar categoria ou subcategoria...",
        prefix_icon=ft.Icons.SEARCH_ROUNDED,
        **T.campo_estilo(content_padding=pad(h=12, v=10)),
    )
    txt_contador = ft.Text("0 categorias · 0 subcategorias", size=12, weight=ft.FontWeight.W_600, color=pal["text_sec"], max_lines=1)
    badge_contador = ft.Container(
        data="config_badge_contador_categorias",
        padding=pad(h=12, v=9),
        bgcolor=pal["subcard"],
        border_radius=10,
        border=borda(1, pal["border"]),
        content=txt_contador,
    )
    area_grid = ft.Column(spacing=14)

    def _carregar_do_banco() -> None:
        try:
            categorias_cache[0] = db.listar_categorias() or []
            subcategorias_cache[0] = db.listar_subcategorias() or []
            mapa_ancora_cat.clear()
            mapa_ancora_sub.clear()
            try:
                from services.trabalho_service import listar_perfis_trabalho
                for pt in (listar_perfis_trabalho(apenas_ativos=True) or []):
                    c_anc = str(pt.get("categoria_ancora_id") or "")
                    s_anc = str(pt.get("subcategoria_ancora_id") or "")
                    if s_anc:
                        mapa_ancora_sub[s_anc] = pt
                    elif c_anc:
                        mapa_ancora_cat[c_anc] = pt
            except Exception:
                pass
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao listar categorias. Tente novamente."), "erro")

    def _renderizar_grid(montado: bool = True) -> None:
        res = E.filtrar_categorias_e_subcategorias(
            categorias_cache[0],
            subcategorias_cache[0],
            state.busca_categoria,
        )
        txt_contador.value = res["badge_texto"]
        area_grid.controls.clear()

        if not categorias_cache[0]:
            area_grid.controls.append(
                _card_principal(
                    pal,
                    ft.Column(
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=10,
                        controls=[
                            ft.Icon(ft.Icons.CATEGORY_OUTLINED, size=44, color=pal["muted"]),
                            ft.Text("Nenhuma categoria cadastrada", size=15, weight=ft.FontWeight.BOLD, color=pal["text"]),
                            ft.Text("Comece criando uma categoria ou carregue o pacote padrão.", size=12, color=pal["muted"]),
                            ft.Row(
                                alignment=ft.MainAxisAlignment.CENTER,
                                spacing=10,
                                controls=[
                                    ft.OutlinedButton(content=ft.Text("Carregar Padrão"), on_click=_carregar_padrao),
                                    ft.FilledButton(
                                        content=ft.Text("+ Nova Categoria"),
                                        style=ft.ButtonStyle(bgcolor=pal["primary"], color=pal["on_primary"]),
                                        on_click=lambda _: _abrir_modal_categoria(),
                                    ),
                                ],
                            ),
                        ],
                    ),
                    padding_val=28,
                )
            )
            if montado:
                _safe_update(page)
            return

        if not res["itens"]:
            area_grid.controls.append(
                _card_principal(
                    pal,
                    ft.Column(
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.SEARCH_OFF_ROUNDED, size=40, color=pal["muted"]),
                            ft.Text("Nenhum resultado encontrado", size=14.5, weight=ft.FontWeight.BOLD, color=pal["text"]),
                            ft.Text(f"Não encontramos categorias ou subcategorias para '{state.busca_categoria}'.", size=12, color=pal["muted"]),
                            ft.TextButton(
                                content=ft.Text("Limpar busca", color=pal["primary"]),
                                on_click=lambda _: _limpar_busca(),
                            ),
                        ],
                    ),
                    padding_val=28,
                )
            )
            if montado:
                _safe_update(page)
            return

        cards_grid: list[ft.Control] = []
        tem_busca = bool((state.busca_categoria or "").strip())
        largura_vp = float(getattr(page, "width", None) or 1280)
        unidades_linha = 62 if largura_vp >= 1200 else 50
        for entry in res["itens"]:
            cat = entry["categoria"]
            subs = entry["subcategorias"]
            cat_id = str(cat.get("id") or "")
            cat_nome = str(cat.get("nome") or "Sem Nome")
            cat_cor = TT.cor_categoria_adaptativa(cat_nome, cat.get("cor"), is_dark=is_dark)

            expandida = cat_id in state.categorias_expandidas
            subs_visiveis, qtd_ocultas = E.particionar_subcategorias_visiveis(
                subs,
                expandida=expandida,
                tem_busca=tem_busca,
                max_unidades_linha=unidades_linha,
            )
            precisa_paginar = (len(subs_visiveis) < len(subs)) or (
                (not tem_busca) and expandida and (
                    E.particionar_subcategorias_visiveis(
                        subs, expandida=False, tem_busca=False, max_unidades_linha=unidades_linha
                    )[1] > 0
                )
            )

            def _toggle_expandir_cat(cid=cat_id):
                E.alternar_categoria_expandida(state, cid)
                _renderizar_grid(montado=True)

            chips_subs = ft.Row(wrap=True, spacing=6, run_spacing=6)
            if subs_visiveis:
                for sub in subs_visiveis:
                    sub_id = str(sub.get("id") or "")
                    sub_nome = str(sub.get("nome") or "")
                    btn_edit_sub = ft.Container(
                        width=20,
                        height=20,
                        border_radius=4,
                        alignment=ft.Alignment(0, 0),
                        ink=True,
                        tooltip="Editar subcategoria",
                        on_click=lambda _, sid=sub_id, sn=sub_nome, cid=cat_id, cn=cat_nome: _abrir_modal_subcategoria(cid, cn, sid, sn),
                        content=ft.Icon(ft.Icons.EDIT_ROUNDED, size=12, color=pal["muted"]),
                    )
                    btn_del_sub = ft.Container(
                        width=20,
                        height=20,
                        border_radius=4,
                        alignment=ft.Alignment(0, 0),
                        ink=True,
                        tooltip="Remover subcategoria",
                        on_click=lambda _, sid=sub_id, sn=sub_nome: _confirmar_exclusao_sub(sid, sn),
                        content=ft.Icon(ft.Icons.CLOSE_ROUNDED, size=12, color=pal["error_fg"]),
                    )
                    chips_subs.controls.append(
                        ft.Container(
                            padding=pad(h=8, v=4),
                            bgcolor=pal["subcard"],
                            border_radius=8,
                            border=borda(1, pal["border"]),
                            content=ft.Row(
                                spacing=4,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(f"↳ {sub_nome}", size=11.5, color=pal["text"], max_lines=1),
                                    btn_edit_sub,
                                    btn_del_sub,
                                ],
                            ),
                        )
                    )
                if qtd_ocultas > 0:
                    chips_subs.controls.append(
                        ft.Container(
                            data=f"config_cat_ver_mais_{cat_id}",
                            padding=pad(h=9, v=4),
                            bgcolor=pal["nav_active_bg"],
                            border_radius=8,
                            border=borda(1, pal["nav_active_border"]),
                            ink=True,
                            on_click=lambda _, cid=cat_id: _toggle_expandir_cat(cid),
                            content=ft.Text(
                                f"+{qtd_ocultas} ver mais",
                                size=11.5,
                                weight=ft.FontWeight.W_600,
                                color=pal["nav_active_fg"],
                            ),
                        )
                    )
                elif (not tem_busca) and expandida and precisa_paginar:
                    chips_subs.controls.append(
                        ft.Container(
                            data=f"config_cat_ver_menos_{cat_id}",
                            padding=pad(h=9, v=4),
                            bgcolor=pal["subcard"],
                            border_radius=8,
                            border=borda(1, pal["border_strong"]),
                            ink=True,
                            on_click=lambda _, cid=cat_id: _toggle_expandir_cat(cid),
                            content=ft.Text(
                                "Ver menos",
                                size=11.5,
                                weight=ft.FontWeight.W_600,
                                color=pal["text_sec"],
                            ),
                        )
                    )
            else:
                chips_subs.controls.append(
                    ft.Text("Nenhuma subcategoria vinculada.", size=11.5, color=pal["muted"], italic=True)
                )

            pt_cat = mapa_ancora_cat.get(cat_id)
            badges_titulo = [
                _pill("Universal", pal["nav_active_bg"], pal["nav_active_fg"], size=10.5)
            ]
            if pt_cat:
                cor_pt = TT.cor_trabalho_adaptativa(pt_cat.get("tipo"), pt_cat.get("cor"), is_dark=is_dark)
                bg_pt, fg_pt = TT.estilo_badge_adaptativo(cor_pt, is_dark=is_dark, solido=False)
                badges_titulo.append(_pill(f"💼 {pt_cat.get('nome') or 'Trabalho'}", bg_pt, fg_pt, size=10))

            btn_add_sub_hdr = ft.Container(
                padding=pad(h=8, v=4),
                border_radius=6,
                ink=True,
                tooltip="Adicionar subcategoria",
                on_click=lambda _, cid=cat_id, cn=cat_nome: _abrir_modal_subcategoria(cid, cn),
                content=ft.Text("+ Sub", size=12, weight=ft.FontWeight.W_600, color=pal["nav_active_fg"]),
            )
            btn_edit_cat_hdr = ft.Container(
                width=28,
                height=28,
                border_radius=6,
                alignment=ft.Alignment(0, 0),
                ink=True,
                tooltip="Editar categoria",
                on_click=lambda _, cid=cat_id, cn=cat_nome: _abrir_modal_categoria(cid, cn),
                content=ft.Icon(ft.Icons.EDIT_OUTLINED, size=16, color=pal["muted"]),
            )
            btn_del_cat_hdr = ft.Container(
                width=28,
                height=28,
                border_radius=6,
                alignment=ft.Alignment(0, 0),
                ink=True,
                tooltip="Excluir categoria",
                on_click=lambda _, cid=cat_id, cn=cat_nome: _confirmar_exclusao_cat(cid, cn),
                content=ft.Icon(ft.Icons.DELETE_OUTLINE_ROUNDED, size=16, color=pal["error_fg"]),
            )

            altura_padrao = None if (expandida or tem_busca or largura_vp < 900) else 136
            card_cat = ft.Container(
                data=f"config_cat_card_{cat_id}",
                height=altura_padrao,
                padding=pad(h=14, v=12),
                bgcolor=pal["card"],
                border_radius=14,
                border=borda(1, pal["border"]),
                shadow=pal["shadow"],
                content=ft.Column(
                    spacing=10,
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
                                        ft.Container(width=10, height=10, border_radius=5, bgcolor=cat_cor),
                                        ft.Text(cat_nome, size=13.5, weight=ft.FontWeight.BOLD, color=pal["text"], max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                                        *badges_titulo,
                                    ],
                                ),
                                ft.Row(
                                    spacing=2,
                                    tight=True,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[btn_add_sub_hdr, btn_edit_cat_hdr, btn_del_cat_hdr],
                                ),
                            ],
                        ),
                        chips_subs,
                    ],
                ),
            )
            cards_grid.append(card_cat)

        if largura_vp < 900 or len(cards_grid) <= 1:
            area_grid.controls.append(ft.Column(spacing=12, controls=cards_grid))
        else:
            linhas_grade: list[ft.Control] = []
            for idx in range(0, len(cards_grid), 2):
                par = cards_grid[idx:idx + 2]
                celulas: list[ft.Control] = [ft.Container(expand=True, content=par[0])]
                if len(par) == 2:
                    celulas.append(ft.Container(expand=True, content=par[1]))
                else:
                    celulas.append(ft.Container(expand=True))
                linhas_grade.append(
                    ft.Row(
                        spacing=14,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                        controls=celulas,
                    )
                )
            area_grid.controls.append(ft.Column(spacing=14, controls=linhas_grade))
        if montado:
            _safe_update(page)

    def _limpar_busca() -> None:
        state.busca_categoria = ""
        txt_busca.value = ""
        _renderizar_grid(montado=True)

    def _carregar_padrao(_=None) -> None:
        inseridos = 0
        for c in CATEGORIAS_PADRAO:
            try:
                db.criar_categoria(c)
                inseridos += 1
            except Exception:
                pass
        mostrar_feedback(page, f"{inseridos} categorias padrão carregadas!", "sucesso")
        _carregar_do_banco()
        _renderizar_grid(montado=True)

    def _confirmar_exclusao_cat(cat_id: str, cat_nome: str) -> None:
        def _executar(_):
            try:
                db.deletar_categoria(cat_id)
                fechar_dialogo(page, dlg)
                mostrar_feedback(page, f"Categoria '{cat_nome}' inativada!", "sucesso")
                _carregar_do_banco()
                _renderizar_grid(montado=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao excluir categoria. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Text("Excluir Categoria?", size=17, weight=ft.FontWeight.BOLD, color=pal["text"]),
            content=ft.Text(f"Deseja inativar a categoria '{cat_nome}'? Lançamentos existentes permanecem protegidos.", size=13, color=pal["text_sec"]),
            actions=[
                ft.TextButton(content=ft.Text("Cancelar", color=pal["muted"]), on_click=lambda _: fechar_dialogo(page, dlg)),
                ft.FilledButton(content=ft.Text("Excluir"), style=ft.ButtonStyle(bgcolor=pal["error"], color="#FFFFFF"), on_click=_executar),
            ],
        )
        abrir_dialogo(page, dlg)

    def _confirmar_exclusao_sub(sub_id: str, sub_nome: str) -> None:
        def _executar(_):
            try:
                db.deletar_subcategoria(sub_id)
                fechar_dialogo(page, dlg)
                mostrar_feedback(page, f"Subcategoria '{sub_nome}' removida!", "sucesso")
                _carregar_do_banco()
                _renderizar_grid(montado=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao remover subcategoria. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Text("Remover Subcategoria?", size=17, weight=ft.FontWeight.BOLD, color=pal["text"]),
            content=ft.Text(f"Deseja remover '{sub_nome}'?", size=13, color=pal["text_sec"]),
            actions=[
                ft.TextButton(content=ft.Text("Cancelar", color=pal["muted"]), on_click=lambda _: fechar_dialogo(page, dlg)),
                ft.FilledButton(content=ft.Text("Remover"), style=ft.ButtonStyle(bgcolor=pal["error"], color="#FFFFFF"), on_click=_executar),
            ],
        )
        abrir_dialogo(page, dlg)

    def _abrir_modal_categoria(cat_id_edicao: str | None = None, nome_atual: str = "") -> None:
        txt_nome = ft.TextField(
            label="Nome da Categoria *",
            value=nome_atual,
            hint_text="Ex: Alimentação, Moradia, Investimentos",
            autofocus=True,
            **T.campo_estilo(),
        )

        def _salvar(_):
            nome = (txt_nome.value or "").strip()
            if not nome:
                mostrar_feedback(page, "Informe o nome da categoria.", "alerta")
                return
            try:
                if cat_id_edicao:
                    db.atualizar_categoria(cat_id_edicao, {"nome": nome})
                    msg = "Categoria atualizada com sucesso!"
                else:
                    db.criar_categoria({"nome": nome, "tipo": "ambos", "cor": pal["primary"], "icone": "category"})
                    msg = "Categoria criada com sucesso!"
                fechar_dialogo(page, dlg)
                mostrar_feedback(page, msg, "sucesso")
                _carregar_do_banco()
                _renderizar_grid(montado=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Text("Editar Categoria" if cat_id_edicao else "Nova Categoria", size=17, weight=ft.FontWeight.BOLD, color=pal["text"]),
            content=ft.Column(spacing=10, tight=True, controls=[txt_nome]),
            actions=[
                ft.TextButton(content=ft.Text("Cancelar", color=pal["muted"]), on_click=lambda _: fechar_dialogo(page, dlg)),
                ft.FilledButton(content=ft.Text("Salvar"), style=ft.ButtonStyle(bgcolor=pal["primary"], color=pal["on_primary"]), on_click=_salvar),
            ],
        )
        abrir_dialogo(page, dlg)

    def _abrir_modal_subcategoria(categoria_id: str, categoria_nome: str, sub_id_edicao: str | None = None, nome_atual: str = "") -> None:
        txt_nome = ft.TextField(
            label="Nome da Subcategoria *",
            value=nome_atual,
            hint_text="Ex: Supermercado, Combustível",
            autofocus=True,
            **T.campo_estilo(),
        )

        def _salvar(_):
            nome = (txt_nome.value or "").strip()
            if not nome:
                mostrar_feedback(page, "Informe o nome da subcategoria.", "alerta")
                return
            try:
                if sub_id_edicao:
                    db.atualizar_subcategoria(sub_id_edicao, {"nome": nome})
                    msg = "Subcategoria atualizada com sucesso!"
                else:
                    db.criar_subcategoria(categoria_id=categoria_id, nome=nome)
                    msg = f"Subcategoria vinculada a '{categoria_nome}'!"
                fechar_dialogo(page, dlg)
                mostrar_feedback(page, msg, "sucesso")
                _carregar_do_banco()
                _renderizar_grid(montado=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Text("Editar Subcategoria" if sub_id_edicao else "Nova Subcategoria", size=17, weight=ft.FontWeight.BOLD, color=pal["text"]),
            content=ft.Column(spacing=10, tight=True, controls=[
                ft.Text(f"Categoria pai: {categoria_nome}", size=12, color=pal["primary"], weight=ft.FontWeight.W_600),
                txt_nome,
            ]),
            actions=[
                ft.TextButton(content=ft.Text("Cancelar", color=pal["muted"]), on_click=lambda _: fechar_dialogo(page, dlg)),
                ft.FilledButton(content=ft.Text("Salvar"), style=ft.ButtonStyle(bgcolor=pal["primary"], color=pal["on_primary"]), on_click=_salvar),
            ],
        )
        abrir_dialogo(page, dlg)

    _busca_seq_cfg = [0]
    _busca_task_cfg = [None]

    def _on_busca_cat_desktop(e):
        import asyncio as _aio
        state.busca_categoria = str(e.control.value or "") if (e and e.control) else ""
        _busca_seq_cfg[0] += 1
        seq = _busca_seq_cfg[0]
        ant = _busca_task_cfg[0]
        if ant is not None and hasattr(ant, "cancel"):
            try:
                ant.cancel()
            except Exception:
                pass

        async def _debounced(seq_esp: int):
            try:
                await _aio.sleep(0.25)
            except _aio.CancelledError:
                return
            if _busca_seq_cfg[0] != seq_esp:
                return
            _renderizar_grid(montado=True)

        try:
            loop = _aio.get_running_loop()
            _busca_task_cfg[0] = loop.create_task(_debounced(seq))
        except RuntimeError:
            _renderizar_grid(montado=True)

    txt_busca.on_change = _on_busca_cat_desktop

    largura_hdr = getattr(page, "width", None) or 1280
    acoes_cat_row = ft.Row(
        spacing=8,
        tight=True,
        controls=[
            ft.OutlinedButton(
                data="config_btn_carregar_padrao",
                content=ft.Row(spacing=6, tight=True, controls=[
                    ft.Icon(ft.Icons.RESTART_ALT_ROUNDED, size=16, color=pal["text_sec"]),
                    ft.Text("Carregar Padrão", size=12.5, color=pal["text"]),
                ]),
                style=ft.ButtonStyle(side=ft.BorderSide(1, pal["border"]), shape=ft.RoundedRectangleBorder(radius=10)),
                on_click=_carregar_padrao,
            ),
            ft.FilledButton(
                data="config_btn_nova_categoria",
                content=ft.Row(spacing=6, tight=True, controls=[
                    ft.Icon(ft.Icons.ADD_ROUNDED, size=16, color=pal["on_primary"]),
                    ft.Text("Nova Categoria", size=12.5, weight=ft.FontWeight.W_600, color=pal["on_primary"]),
                ]),
                style=ft.ButtonStyle(bgcolor=pal["primary"], shape=ft.RoundedRectangleBorder(radius=10)),
                on_click=lambda _: _abrir_modal_categoria(),
            ),
        ],
    )
    bloco_titulo_cat = ft.Column(
        spacing=2,
        expand=(float(largura_hdr) >= 640),
        controls=[
            ft.Text("Categorias & Subcategorias", size=15.5, weight=ft.FontWeight.BOLD, color=pal["text"], max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text("Gerencie sua árvore de classificação para filtros e relatórios", size=12, color=pal["muted"], max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
        ],
    )
    topo_header_cat: ft.Control = (
        ft.Column(spacing=10, controls=[bloco_titulo_cat, acoes_cat_row])
        if float(largura_hdr) < 640
        else ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=12,
            controls=[bloco_titulo_cat, acoes_cat_row],
        )
    )

    card_header = _card_principal(
        pal,
        ft.Column(
            spacing=14,
            controls=[
                topo_header_cat,
                ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(expand=True, content=txt_busca),
                        badge_contador,
                    ],
                ),
            ],
        ),
        padding_val=16,
    )

    _carregar_do_banco()
    _renderizar_grid(montado=False)

    return ft.Column(spacing=14, controls=[card_header, area_grid])


# =============================================================================
# SEÇÃO 3: APARÊNCIA & INÍCIO
# =============================================================================
def construir_secao_aparencia(
    page: ft.Page,
    pal: dict[str, Any],
) -> ft.Control:
    from views.widgets.dashboard_charts import DASHBOARD_CHARTS_CATALOG, GRAFICOS_PADRAO_IDS

    pref_atual = storage.obter_preferencia_tema_memoria(page) or "dark"
    badge_tema = _pill(
        E.obter_badge_tema_ativo(pref_atual),
        pal["nav_active_bg"],
        pal["nav_active_fg"],
        data="config_badge_tema_ativo",
    )

    _icones_tema = {
        "system": ft.Icons.BRIGHTNESS_AUTO_ROUNDED,
        "dark": ft.Icons.DARK_MODE_ROUNDED,
        "light": ft.Icons.LIGHT_MODE_ROUNDED,
    }

    cards_tema = []
    for op in E.TEMAS_OPCOES:
        chave = op["chave"]
        ativo = (pref_atual == chave)

        async def _selecionar(_, c=chave, tit=op["titulo"]):
            await storage.salvar_preferencia_tema(page, c)
            T.aplicar_tema_app(page, c)
            mostrar_feedback(page, f"Tema configurado para: {tit}!", "sucesso")

        cards_tema.append(
            ft.Container(
                col={"xs": 12, "md": 4},
                data=f"config_tema_{chave}",
                padding=pad(all_=16),
                bgcolor=pal["nav_active_bg"] if ativo else pal["subcard"],
                border_radius=12,
                border=borda(1.5 if ativo else 1, pal["primary"] if ativo else pal["border"]),
                ink=True,
                on_click=_selecionar,
                content=ft.Column(
                    spacing=12,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Container(
                                    width=36,
                                    height=36,
                                    border_radius=8,
                                    bgcolor=pal["card"],
                                    alignment=ft.Alignment(0, 0),
                                    content=ft.Icon(
                                        _icones_tema[chave],
                                        size=18,
                                        color=pal["nav_active_fg"] if ativo else pal["muted"],
                                    ),
                                ),
                                ft.Icon(
                                    ft.Icons.CHECK_CIRCLE_ROUNDED if ativo else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
                                    size=20,
                                    color=pal["primary"] if ativo else pal["border_strong"],
                                ),
                            ],
                        ),
                        ft.Column(
                            spacing=2,
                            controls=[
                                ft.Text(op["titulo"], size=13.5, weight=ft.FontWeight.BOLD, color=pal["text"]),
                                ft.Text(
                                    op["subtitulo"],
                                    size=11.5,
                                    color=pal["nav_active_fg"] if ativo else pal["muted"],
                                ),
                            ],
                        ),
                    ],
                ),
            )
        )

    card_tema = _card_principal(
        pal,
        ft.Column(
            spacing=16,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=10,
                    controls=[
                        ft.Row(spacing=12, controls=[
                            ft.Container(
                                width=40,
                                height=40,
                                bgcolor=pal["nav_active_bg"],
                                border_radius=10,
                                alignment=ft.Alignment(0, 0),
                                content=ft.Icon(ft.Icons.PALETTE_OUTLINED, size=20, color=pal["nav_active_fg"]),
                            ),
                            ft.Column(spacing=2, controls=[
                                ft.Text("Aparência & Tema", size=15.5, weight=ft.FontWeight.BOLD, color=pal["text"]),
                                ft.Text("Escolha como o DemBase deve se apresentar", size=12, color=pal["muted"]),
                            ]),
                        ]),
                        badge_tema,
                    ],
                ),
                ft.ResponsiveRow(spacing=12, run_spacing=12, controls=cards_tema),
            ],
        ),
        padding_val=18,
    )

    # Card Inferior: Widgets da Tela Inicial
    ativos = set(storage.obter_graficos_dashboard_memoria(page, GRAFICOS_PADRAO_IDS))
    _, _, txt_badge_w_ini = E.contar_widgets_ativos(DASHBOARD_CHARTS_CATALOG, ativos)
    txt_badge_widgets = ft.Text(txt_badge_w_ini, size=11.5, weight=ft.FontWeight.W_600, color=pal["text_sec"])
    pill_widgets = ft.Container(
        data="config_badge_widgets_ativos",
        padding=pad(h=10, v=4),
        bgcolor=pal["subcard"],
        border_radius=999,
        border=borda(1, pal["border"]),
        content=txt_badge_widgets,
    )

    switches: dict[str, ft.Switch] = {}

    def _ao_alternar_widget(e, cid_alvo: str) -> None:
        selecionados = [item["id"] for item in DASHBOARD_CHARTS_CATALOG if switches[item["id"]].value]
        if not selecionados:
            switches[cid_alvo].value = True
            _safe_update(page)
            mostrar_feedback(page, "Mantenha ao menos 1 widget ativo na Tela Inicial.", "alerta")
            return
        storage.salvar_graficos_dashboard_sync(page, selecionados)
        try:
            from services.dashboard_service import invalidate_dashboard_cache
            invalidate_dashboard_cache(page)
        except Exception:
            pass
        _, _, novo_txt = E.contar_widgets_ativos(DASHBOARD_CHARTS_CATALOG, selecionados)
        txt_badge_widgets.value = novo_txt
        _safe_update(page)
        mostrar_feedback(page, "Widgets da Tela Inicial atualizados!", "sucesso")

    cards_widgets = []
    for item in DASHBOARD_CHARTS_CATALOG:
        cid = item["id"]
        sw = ft.Switch(
            data=f"config_sw_widget_{cid}",
            value=(cid in ativos),
            active_color=pal["primary"],
            on_change=lambda e, c=cid: _ao_alternar_widget(e, c),
        )
        switches[cid] = sw
        cards_widgets.append(
            ft.Container(
                col={"xs": 12, "md": 6},
                padding=pad(h=14, v=12),
                bgcolor=pal["subcard"],
                border_radius=12,
                border=borda(1, pal["border"]),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Row(
                            spacing=12,
                            expand=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Container(
                                    width=36,
                                    height=36,
                                    bgcolor=T.cor_com_opacidade(item["cor"], 0.14),
                                    border_radius=8,
                                    alignment=ft.Alignment(0, 0),
                                    content=ft.Icon(item["icone"], color=item["cor"], size=18),
                                ),
                                ft.Column(
                                    spacing=1,
                                    expand=True,
                                    controls=[
                                        ft.Text(item["titulo"].strip(), size=13.5, weight=ft.FontWeight.W_600, color=pal["text"], max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                                        ft.Text(item["subtitulo"], size=11.5, color=pal["muted"], max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
                                    ],
                                ),
                            ],
                        ),
                        sw,
                    ],
                ),
            )
        )

    card_widgets = _card_principal(
        pal,
        ft.Column(
            spacing=16,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=10,
                    controls=[
                        ft.Row(spacing=12, controls=[
                            ft.Container(
                                width=40,
                                height=40,
                                bgcolor=pal["nav_active_bg"],
                                border_radius=10,
                                alignment=ft.Alignment(0, 0),
                                content=ft.Icon(ft.Icons.DASHBOARD_CUSTOMIZE_ROUNDED, size=20, color=pal["nav_active_fg"]),
                            ),
                            ft.Column(spacing=2, controls=[
                                ft.Text("Widgets da Tela Inicial", size=15.5, weight=ft.FontWeight.BOLD, color=pal["text"]),
                                ft.Text("Escolha quais blocos aparecem no seu Início", size=12, color=pal["muted"]),
                            ]),
                        ]),
                        pill_widgets,
                    ],
                ),
                ft.ResponsiveRow(spacing=12, run_spacing=12, controls=cards_widgets),
            ],
        ),
        padding_val=18,
    )

    return ft.Column(spacing=16, controls=[card_tema, card_widgets])


# =============================================================================
# SEÇÃO 4: CONTA & SISTEMA
# =============================================================================
def construir_secao_conta(
    page: ft.Page,
    pal: dict[str, Any],
) -> ft.Control:
    user = db.usuario_atual()
    user_id = getattr(user, "id", None) if user else None
    email_str = getattr(user, "email", None) or "E-mail não informado"

    perfil_db: dict = {}
    try:
        perfil_db = db.ler_perfil() or {}
    except Exception:
        pass

    nome_atual = str(perfil_db.get("nome") or "")
    if not nome_atual and user and hasattr(user, "user_metadata") and isinstance(user.user_metadata, dict):
        nome_atual = str(user.user_metadata.get("full_name") or "")

    txt_avatar = ft.Text(
        nome_atual[0].upper() if nome_atual else "U",
        size=18,
        weight=ft.FontWeight.BOLD,
        color=pal["on_primary"],
    )
    txt_nome_header = ft.Text(nome_atual or "Usuário DemBase", size=15, weight=ft.FontWeight.BOLD, color=pal["text"])
    txt_email_header = ft.Text(email_str, size=12, color=pal["muted"])

    tf_nome = ft.TextField(
        data="config_input_nome",
        label="Nome Completo",
        value=nome_atual,
        **T.campo_estilo(),
    )
    tf_email = ft.TextField(
        data="config_input_email",
        label="E-mail de Acesso",
        value=email_str,
        read_only=True,
        disabled=True,
        **T.campo_estilo(),
    )

    def _salvar_perfil(_=None) -> None:
        nome_novo = (tf_nome.value or "").strip()
        if not nome_novo:
            mostrar_feedback(page, "Informe o nome.", "alerta")
            return
        try:
            db.atualizar_perfil({"nome": nome_novo})
            txt_nome_header.value = nome_novo
            txt_avatar.value = nome_novo[0].upper()
            _safe_update(page)
            mostrar_feedback(page, "Perfil atualizado com sucesso!", "sucesso")
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao atualizar perfil. Tente novamente."), "erro")

    async def _sair_app(_=None) -> None:
        from core import auth_flow
        await auth_flow.realizar_logout_completo(page)

    card_perfil = _card_principal(
        pal,
        ft.Column(
            spacing=16,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Row(spacing=12, controls=[
                            ft.CircleAvatar(radius=24, bgcolor=pal["primary"], content=txt_avatar),
                            ft.Column(spacing=1, controls=[txt_nome_header, txt_email_header]),
                        ]),
                        _pill("Conta Ativa", pal["nav_active_bg"], pal["nav_active_fg"]),
                    ],
                ),
                ft.Divider(height=1, color=pal["border"]),
                ft.ResponsiveRow(
                    spacing=14,
                    run_spacing=12,
                    controls=[
                        ft.Container(col={"xs": 12, "md": 6}, content=tf_nome),
                        ft.Container(col={"xs": 12, "md": 6}, content=tf_email),
                    ],
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=10,
                    controls=[
                        ft.OutlinedButton(
                            data="config_btn_logout",
                            content=ft.Row(spacing=6, tight=True, controls=[
                                ft.Icon(ft.Icons.LOGOUT_ROUNDED, size=16, color=pal["error_fg"]),
                                ft.Text("Desconectar Conta", size=12.5, color=pal["error_fg"]),
                            ]),
                            style=ft.ButtonStyle(side=ft.BorderSide(1, T.cor_com_opacidade(pal["error"], 0.50)), shape=ft.RoundedRectangleBorder(radius=10)),
                            on_click=_sair_app,
                        ),
                        ft.FilledButton(
                            data="config_btn_salvar_perfil",
                            content=ft.Row(spacing=6, tight=True, controls=[
                                ft.Icon(ft.Icons.CHECK_ROUNDED, size=16, color=pal["on_primary"]),
                                ft.Text("Salvar Perfil", size=13, weight=ft.FontWeight.W_600, color=pal["on_primary"]),
                            ]),
                            style=ft.ButtonStyle(bgcolor=pal["primary"], shape=ft.RoundedRectangleBorder(radius=10)),
                            on_click=_salvar_perfil,
                        ),
                    ],
                ),
            ],
        ),
        padding_val=18,
    )

    # Card Inferior: Modo Demo / Vitrine
    txt_status_demo = ft.Text("", size=12, color=pal["muted"])
    spinner_demo = ft.ProgressRing(width=18, height=18, stroke_width=2, color=pal["primary"], visible=False)
    permitido_demo, motivo_demo = E.verificar_permissao_modo_demo(user_id, email_str)

    async def _executar_geracao() -> None:
        spinner_demo.visible = True
        txt_status_demo.value = "Gerando 15 meses de dados demo..."
        _safe_update(page)
        try:
            await asyncio.to_thread(demo_gen.gerar_perfil_vitrine, user_id, None)
            txt_status_demo.value = "Perfil Vitrine gerado com sucesso!"
            mostrar_feedback(page, "Base de demonstração gerada com sucesso!", "sucesso")
        except Exception as ex:
            msg_seg = _sec.mensagem_erro_amigavel(ex, fallback="Não foi possível gerar os dados de demonstração.")
            txt_status_demo.value = msg_seg
            mostrar_feedback(page, msg_seg, "erro")
        finally:
            spinner_demo.visible = False
            _safe_update(page)

    async def _executar_reset() -> None:
        spinner_demo.visible = True
        txt_status_demo.value = "Limpando registros do perfil demo..."
        _safe_update(page)
        try:
            await asyncio.to_thread(demo_gen.resetar_perfil_vitrine, user_id, None)
            txt_status_demo.value = "Perfil demo resetado com sucesso!"
            mostrar_feedback(page, "Perfil demo limpo com sucesso!", "sucesso")
        except Exception as ex:
            msg_seg = _sec.mensagem_erro_amigavel(ex, fallback="Não foi possível resetar o perfil demo.")
            txt_status_demo.value = msg_seg
            mostrar_feedback(page, msg_seg, "erro")
        finally:
            spinner_demo.visible = False
            _safe_update(page)

    def _confirmar_geracao(_=None) -> None:
        ok, msg = E.verificar_permissao_modo_demo(user_id, email_str)
        if not ok:
            mostrar_feedback(page, msg, "erro")
            return
        dlg = ft.AlertDialog(
            title=ft.Text("Gerar Perfil Vitrine?", size=17, weight=ft.FontWeight.BOLD, color=pal["text"]),
            content=ft.Text("Popula 15 meses de histórico realista exclusivamente na conta de testes (teste@dembase.com).", size=13, color=pal["text_sec"]),
            actions=[
                ft.TextButton(content=ft.Text("Cancelar", color=pal["muted"]), on_click=lambda _: fechar_dialogo(page, dlg)),
                ft.FilledButton(
                    content=ft.Text("Confirmar e Gerar"),
                    style=ft.ButtonStyle(bgcolor=pal["primary"], color=pal["on_primary"]),
                    on_click=lambda _: (fechar_dialogo(page, dlg), page.run_task(_executar_geracao)),
                ),
            ],
        )
        abrir_dialogo(page, dlg)

    def _confirmar_reset(_=None) -> None:
        ok, msg = E.verificar_permissao_modo_demo(user_id, email_str)
        if not ok:
            mostrar_feedback(page, msg, "erro")
            return
        dlg = ft.AlertDialog(
            title=ft.Text("Resetar Perfil Demo?", size=17, weight=ft.FontWeight.BOLD, color=pal["text"]),
            content=ft.Text("Limpa lançamentos, contas e cartões apenas da conta de testes (teste@dembase.com).", size=13, color=pal["text_sec"]),
            actions=[
                ft.TextButton(content=ft.Text("Cancelar", color=pal["muted"]), on_click=lambda _: fechar_dialogo(page, dlg)),
                ft.FilledButton(
                    content=ft.Text("Confirmar Limpeza"),
                    style=ft.ButtonStyle(bgcolor=pal["error"], color="#FFFFFF"),
                    on_click=lambda _: (fechar_dialogo(page, dlg), page.run_task(_executar_reset)),
                ),
            ],
        )
        abrir_dialogo(page, dlg)

    def _chip_recurso(icone, titulo: str, cor_ico: str) -> ft.Container:
        return ft.Container(
            col={"xs": 6, "md": 3},
            padding=pad(h=12, v=10),
            bgcolor=pal["subcard"],
            border_radius=10,
            border=borda(1, pal["border"]),
            content=ft.Row(spacing=8, controls=[
                ft.Icon(icone, size=16, color=cor_ico),
                ft.Text(titulo, size=12, weight=ft.FontWeight.W_600, color=pal["text"], max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ]),
        )

    card_demo = _card_principal(
        pal,
        ft.Column(
            spacing=16,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=8,
                    controls=[
                        ft.Row(spacing=10, controls=[
                            ft.Container(
                                width=38,
                                height=38,
                                bgcolor=pal["demo_badge_bg"],
                                border_radius=10,
                                alignment=ft.Alignment(0, 0),
                                content=ft.Icon(ft.Icons.AUTO_FIX_HIGH_ROUNDED, size=20, color=pal["demo_badge_fg"]),
                            ),
                            ft.Text("Modo Demo / Vitrine", size=15.5, weight=ft.FontWeight.BOLD, color=pal["text"]),
                            _pill("15 Meses Narrativos", pal["nav_active_bg"], pal["nav_active_fg"]),
                        ]),
                        _pill("Ambiente Isolado", pal["demo_badge_bg"], pal["demo_badge_fg"]),
                    ],
                ),
                ft.Container(
                    padding=pad(h=14, v=12),
                    bgcolor=pal["shield_bg"],
                    border_radius=10,
                    border=borda(1, pal["shield_border"]),
                    content=ft.Row(
                        spacing=10,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                        controls=[
                            ft.Icon(ft.Icons.VERIFIED_USER_OUTLINED, size=18, color=pal["shield_fg"]),
                            ft.Text(
                                "Isolamento Absoluto de Dados — Esta rotina atua exclusivamente na conta de testes (teste@dembase.com). Seus dados reais ficam 100% protegidos.",
                                size=12.5,
                                color=pal["text"],
                                expand=True,
                            ),
                        ],
                    ),
                ),
                ft.ResponsiveRow(
                    spacing=10,
                    run_spacing=10,
                    controls=[
                        _chip_recurso(ft.Icons.GROUP_OUTLINED, "Multi-Perfis", "#3B82F6"),
                        _chip_recurso(ft.Icons.SHOW_CHART_ROUNDED, "Curva Narrativa", pal["primary"]),
                        _chip_recurso(ft.Icons.CREDIT_CARD_ROUNDED, "Cartões & Parcelas", "#A855F7"),
                        _chip_recurso(ft.Icons.SAVINGS_OUTLINED, "Investimentos", pal["cyan"]),
                    ],
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=10,
                    controls=[
                        ft.Row(
                            spacing=10,
                            wrap=True,
                            controls=[
                                ft.FilledButton(
                                    data="config_btn_demo_gerar",
                                    content=ft.Row(spacing=6, tight=True, controls=[
                                        ft.Icon(ft.Icons.BOLT_ROUNDED, size=16, color=pal["on_primary"]),
                                        ft.Text("Gerar Dados de Demonstração (15 Meses)", size=12.5, weight=ft.FontWeight.W_600, color=pal["on_primary"]),
                                    ]),
                                    style=ft.ButtonStyle(bgcolor=pal["primary"], shape=ft.RoundedRectangleBorder(radius=10)),
                                    on_click=_confirmar_geracao,
                                ),
                                ft.OutlinedButton(
                                    data="config_btn_demo_resetar",
                                    content=ft.Row(spacing=6, tight=True, controls=[
                                        ft.Icon(ft.Icons.DELETE_SWEEP_OUTLINED, size=16, color=pal["error_fg"]),
                                        ft.Text("Resetar Perfil Demo", size=12.5, color=pal["error_fg"]),
                                    ]),
                                    style=ft.ButtonStyle(side=ft.BorderSide(1, T.cor_com_opacidade(pal["error"], 0.50)), shape=ft.RoundedRectangleBorder(radius=10)),
                                    on_click=_confirmar_reset,
                                ),
                            ],
                        ),
                        ft.Row(
                            spacing=8,
                            controls=[
                                spinner_demo,
                                txt_status_demo if permitido_demo else ft.Text(
                                    "Bloqueado fora da conta de testes",
                                    size=11.5,
                                    color=pal["muted"],
                                    tooltip=motivo_demo,
                                ),
                            ],
                        ),
                    ],
                ),
            ],
        ),
        padding_val=18,
        border_color=pal["demo_border"],
    )

    card_demo.visible = bool(permitido_demo)
    return ft.Column(spacing=16, controls=[card_perfil, card_demo])
