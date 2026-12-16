"""
=============================================================================
DemBase v3 — views/widgets/home_mobile_cards.py (Flet 1.0.1)
Componentes isolados e reutilizáveis da Nova Home Mobile (Modo Essencial),
fiéis aos protótipos do Stitch (Dark + Light).
=============================================================================
"""
from __future__ import annotations

from typing import Any, Callable
import flet as ft

from core import theme as T
from core.theme import (
    pad,
    borda,
    RADIUS_SM,
    RADIUS_MD,
    RADIUS_LG,
    RADIUS_FULL,
    GUTTER_XS,
    GUTTER_SM,
    GUTTER_MD,
    GUTTER_LG,
)
from core.constants import formatar_moeda
from views.widgets.livre_gastar_modal import (
    construir_subtitulo_livre_gastar,
    formatar_moeda_livre,
)


def mascarar_valor(valor_formatado: str, oculto: bool, curto: bool = False) -> str:
    """
    Mascara valores monetários quando o modo privacidade (olhinho) está ativo,
    sem jamais alterar os dados numéricos reais subjacentes.
    """
    if not oculto:
        return valor_formatado
    return "R$ •••" if curto else "R$ •••••"


def _barra_progresso(pct: float, cor: str, trilho: str, altura: int = 4) -> ft.Container:
    """Barra de progresso horizontal fina compatível com Flet 1.0.1."""
    frac = max(0.0, min(1.0, float(pct or 0.0) / 100.0))
    return ft.Container(
        height=altura,
        border_radius=RADIUS_FULL,
        bgcolor=trilho,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.ProgressBar(
            value=frac,
            color=cor,
            bgcolor=trilho,
            bar_height=altura,
            border_radius=RADIUS_FULL,
        ),
    )


def _skeleton_linha(tokens: dict, largura: int | None = None, altura: int = 12) -> ft.Container:
    return ft.Container(
        width=largura,
        height=altura,
        border_radius=RADIUS_SM,
        bgcolor=tokens["SURFACE_ALT"],
    )


def _formatar_moeda_compacta(valor: float) -> str:
    """Formata moeda sem centavos para mini-cards e ranking (ex: R$ 7.206), fiel ao Stitch."""
    v = float(valor or 0.0)
    sinal = "-" if v < 0 else ""
    inteiro = int(round(abs(v)))
    return f"{sinal}R$ {inteiro:,}".replace(",", ".")


def calcular_percentual_pote(pote: dict[str, Any]) -> float:
    """
    Calcula o percentual real usado/alocado de um pote a partir do payload do motor
    dos 6 Potes (`gasto`, `previsto`, `percentual_usado`).
    Nunca retorna 0% quando há gasto real no período.
    """
    if not isinstance(pote, dict):
        return 0.0
    gasto = float(pote.get("gasto", 0.0) or 0.0)
    previsto = float(pote.get("previsto", 0.0) or 0.0)
    pct_raw = pote.get("percentual_usado")

    if previsto > 0.005:
        return round((gasto / previsto) * 100.0, 1)
    if gasto > 0.005:
        return 100.0
    if pct_raw is not None:
        return round(float(pct_raw or 0.0), 1)
    return 0.0


def extrair_lista_categorias(raw: Any) -> list[dict[str, Any]]:
    """
    Normaliza o payload de categorias vindo da RPC `get_dashboard_periodo`
    (`{"total": X, "categorias": [...]}`) ou lista direta (`[...]`).
    """
    if isinstance(raw, dict):
        itens = raw.get("categorias") or raw.get("itens") or raw.get("items") or []
    elif isinstance(raw, list):
        itens = raw
    else:
        return []
    return [c for c in itens if isinstance(c, dict)]


# =============================================================================
# 1. CARD HERO — LIVRE PARA GASTAR + FAIXA DE 3 MINI-CARDS
# =============================================================================
def construir_card_hero_e_resumo(ctx: dict[str, Any], tokens: dict[str, Any]) -> ft.Column:
    """
    Constrói o Card Hero ('Livre para gastar') com botão olhinho, selo clicável
    '• Modo Essencial', linha de proteção e os 3 mini-cards (Entradas, Saídas, Faturas).
    """
    oculto = bool(ctx.get("privacidade_oculta", False))
    carregando = bool(ctx.get("carregando", False))
    livre_raw = ctx.get("livre_real_hoje")
    if livre_raw is None:
        livre_raw = ctx.get("livre_gastar", 0.0)
    livre = float(livre_raw or 0.0)
    entradas = float(ctx.get("receitas", 0.0) or 0.0)
    saidas = float(ctx.get("despesas", 0.0) or 0.0)
    faturas = float(ctx.get("faturas", 0.0) or 0.0)
    nome_modo = str(ctx.get("nome_modo_home") or "Modo Essencial")

    on_toggle_priv = ctx.get("on_toggle_privacidade")
    on_open_manager = ctx.get("on_open_manager")
    on_tap_protegido = ctx.get("on_tap_protegido")
    on_tap_livre = ctx.get("on_tap_livre") or on_tap_protegido
    on_tap_entradas = ctx.get("on_tap_entradas")
    on_tap_saidas = ctx.get("on_tap_saidas")
    on_tap_faturas = ctx.get("on_tap_faturas")

    txt_hero_valor = (
        "Carregando..."
        if carregando
        else mascarar_valor(formatar_moeda_livre(livre, privacy_hidden=False), oculto, curto=False)
    )

    subtitulo_livre, subtitulo_negativo = construir_subtitulo_livre_gastar(
        livre_projetado_mes=ctx.get("livre_projetado_mes"),
        subtitulo_prefixo=ctx.get("subtitulo_prefixo"),
        livre_gastar_detalhe=ctx.get("livre_gastar_detalhe"),
        protegido_texto=ctx.get("protegido_texto"),
        privacy_hidden=oculto,
        competencia_tipo=ctx.get("competencia_tipo"),
        competencia_abrev=ctx.get("competencia_abrev"),
        fallback_legado="Protegido · contas fixas e meta já reservadas ›",
    )
    is_dark_m = bool(tokens.get("IS_DARK", True))
    cor_verde_sub = tokens["PRIMARY"] if is_dark_m else tokens.get("ON_PRIMARY_CONTAINER", tokens["PRIMARY"])
    cor_sub_livre = tokens["ERROR"] if subtitulo_negativo else cor_verde_sub

    btn_olho = ft.Container(
        width=28,
        height=28,
        border_radius=RADIUS_FULL,
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Ocultar ou exibir valores",
        on_click=on_toggle_priv,
        content=ft.Icon(
            ft.Icons.VISIBILITY_OFF_OUTLINED if oculto else ft.Icons.VISIBILITY_OUTLINED,
            size=16,
            color=tokens["TEXT_MUTED"],
        ),
    )

    selo_modo = ft.Container(
        bgcolor=tokens["PRIMARY_CONTAINER"],
        border_radius=RADIUS_FULL,
        padding=pad(h=10, v=3),
        ink=True,
        tooltip="Gerenciar tela inicial",
        on_click=on_open_manager,
        content=ft.Row(
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    width=6,
                    height=6,
                    border_radius=RADIUS_FULL,
                    bgcolor=tokens["PRIMARY"],
                ),
                ft.Text(
                    nome_modo,
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=tokens["ON_PRIMARY_CONTAINER"],
                ),
            ],
        ),
    )

    linha_protegido = ft.Container(
        ink=(not carregando) and callable(on_tap_livre),
        border_radius=RADIUS_SM,
        padding=pad(top=2),
        on_click=on_tap_livre if (not carregando and callable(on_tap_livre)) else None,
        content=ft.Row(
            spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(
                    ft.Icons.VERIFIED_USER_OUTLINED,
                    size=15,
                    color=tokens["PRIMARY"] if carregando else cor_sub_livre,
                ),
                ft.Text(
                    "Carregando resumo do período..." if carregando else subtitulo_livre,
                    size=12,
                    color=tokens["TEXT_MUTED"] if carregando else cor_sub_livre,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    expand=True,
                ),
            ],
        ),
    )

    card_hero = ft.Container(
        data="mobile_card_hero_livre_gastar",
        bgcolor=tokens["SURFACE"],
        gradient=T.build_kpi_subtle_gradient("#10B981" if is_dark_m else "#059669", is_dark_m),
        border_radius=RADIUS_LG,
        border=borda(1, T.cor_com_opacidade(tokens["PRIMARY"], 0.40)),
        padding=pad(all_=GUTTER_LG),
        ink=(not carregando) and callable(on_tap_livre),
        on_click=on_tap_livre if (not carregando and callable(on_tap_livre)) else None,
        content=ft.Column(
            spacing=GUTTER_SM,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            "Livre para gastar",
                            size=12,
                            weight=ft.FontWeight.W_500,
                            color=tokens["TEXT_MUTED"],
                        ),
                        ft.Row(
                            spacing=GUTTER_SM,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[btn_olho, selo_modo],
                        ),
                    ],
                ),
                ft.Text(
                    txt_hero_valor,
                    size=26 if carregando else 32,
                    weight=ft.FontWeight.BOLD,
                    color=(
                        tokens["TEXT_MUTED"]
                        if carregando
                        else (tokens["ERROR"] if (not oculto and livre < -0.005) else tokens["TEXT_PRIMARY"])
                    ),
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
                linha_protegido,
            ],
        ),
    )

    def _mini_card(
        titulo: str,
        valor: float,
        cor_valor: str,
        cor_gradiente: str,
        on_click=None,
    ) -> ft.Container:
        val_txt = (
            "—"
            if carregando
            else mascarar_valor(_formatar_moeda_compacta(valor), oculto, curto=True)
        )
        return ft.Container(
            expand=1,
            bgcolor=tokens["SURFACE"],
            gradient=T.build_kpi_subtle_gradient(cor_gradiente, is_dark_m),
            border_radius=RADIUS_LG,
            border=borda(1, tokens["BORDER"]),
            padding=pad(all_=GUTTER_MD),
            ink=True,
            on_click=on_click,
            content=ft.Column(
                spacing=4,
                controls=[
                    ft.Text(
                        titulo,
                        size=12,
                        weight=ft.FontWeight.W_500,
                        color=tokens["TEXT_MUTED"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        val_txt,
                        size=15,
                        weight=ft.FontWeight.W_700,
                        color=tokens["TEXT_MUTED"] if carregando else cor_valor,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

    faixa_mini = ft.Row(
        spacing=GUTTER_SM,
        controls=[
            _mini_card(
                "Entradas",
                entradas,
                tokens["PRIMARY"],
                "#10B981" if is_dark_m else "#059669",
                on_click=on_tap_entradas,
            ),
            _mini_card(
                "Saídas",
                saidas,
                tokens["ERROR"],
                "#EF4444" if is_dark_m else "#DC2626",
                on_click=on_tap_saidas,
            ),
            _mini_card(
                "Faturas",
                faturas,
                tokens["SECONDARY"],
                "#F59E0B" if is_dark_m else "#D97706",
                on_click=on_tap_faturas,
            ),
        ],
    )

    return ft.Column(
        spacing=GUTTER_MD,
        controls=[card_hero, faixa_mini],
    )


# =============================================================================
# 2. CARD FATURAS & CONTAS PRÓXIMAS
# =============================================================================
def construir_card_faturas_contas(ctx: dict[str, Any], tokens: dict[str, Any]) -> ft.Container:
    """Exibe os 2 próximos vencimentos reais (faturas ou contas fixas) com estado vazio elegante."""
    oculto = bool(ctx.get("privacidade_oculta", False))
    carregando = bool(ctx.get("carregando", False))
    itens = list(ctx.get("proximos_vencimentos") or [])[:2]
    on_ver_tudo = ctx.get("on_ver_faturas_contas")

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Text(
                "Faturas & Contas Próximas",
                size=16,
                weight=ft.FontWeight.W_600,
                color=tokens["TEXT_PRIMARY"],
            ),
            ft.Container(
                ink=True,
                border_radius=RADIUS_SM,
                padding=pad(h=4, v=2),
                on_click=on_ver_tudo,
                content=ft.Text(
                    "Ver tudo ›",
                    size=12,
                    weight=ft.FontWeight.W_500,
                    color=tokens["PRIMARY"],
                ),
            ),
        ],
    )

    if carregando:
        corpo: list[ft.Control] = [
            _skeleton_linha(tokens, altura=38),
            _skeleton_linha(tokens, altura=38),
        ]
    elif not itens:
        corpo = [
            ft.Container(
                padding=pad(h=12, v=14),
                border_radius=RADIUS_MD,
                bgcolor=tokens["SURFACE_ALT"],
                content=ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(
                            ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED,
                            size=20,
                            color=tokens["PRIMARY"],
                        ),
                        ft.Text(
                            "Tudo em dia! Nenhuma fatura ou conta próxima.",
                            size=12.5,
                            color=tokens["TEXT_MUTED"],
                            expand=True,
                        ),
                    ],
                ),
            )
        ]
    else:
        corpo = []
        for idx, item in enumerate(itens):
            eh_fatura = str(item.get("tipo") or "").lower() == "fatura"
            titulo = str(item.get("titulo") or "Conta")
            prazo = str(item.get("prazo") or "")
            valor_fmt = mascarar_valor(formatar_moeda(float(item.get("valor", 0) or 0)), oculto, curto=False)

            icone_box = ft.Container(
                width=36,
                height=36,
                border_radius=RADIUS_MD,
                bgcolor=tokens["SECONDARY_CONTAINER"] if eh_fatura else tokens["SURFACE_ALT"],
                alignment=ft.Alignment(0, 0),
                content=ft.Icon(
                    ft.Icons.CREDIT_CARD_ROUNDED if eh_fatura else ft.Icons.HOME_OUTLINED,
                    size=18,
                    color=tokens["ON_SECONDARY_CONTAINER"] if eh_fatura else tokens["TEXT_MUTED"],
                ),
            )

            valor_ctrl: ft.Control
            if eh_fatura:
                valor_ctrl = ft.Container(
                    bgcolor=tokens["SECONDARY_CONTAINER"],
                    border_radius=RADIUS_FULL,
                    padding=pad(h=10, v=4),
                    content=ft.Text(
                        valor_fmt,
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=tokens["ON_SECONDARY_CONTAINER"],
                    ),
                )
            else:
                valor_ctrl = ft.Text(
                    valor_fmt,
                    size=14,
                    weight=ft.FontWeight.W_600,
                    color=tokens["TEXT_PRIMARY"],
                )

            linha = ft.Container(
                padding=pad(top=0 if idx == 0 else 8, bottom=0 if idx == len(itens) - 1 else 8),
                ink=True,
                on_click=item.get("on_click") or on_ver_tudo,
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=GUTTER_MD,
                    controls=[
                        ft.Row(
                            spacing=GUTTER_MD,
                            expand=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                icone_box,
                                ft.Column(
                                    spacing=1,
                                    expand=True,
                                    controls=[
                                        ft.Text(
                                            titulo,
                                            size=14,
                                            weight=ft.FontWeight.W_600,
                                            color=tokens["TEXT_PRIMARY"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                        ft.Text(
                                            prazo,
                                            size=12,
                                            color=tokens["TEXT_MUTED"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        valor_ctrl,
                    ],
                ),
            )
            corpo.append(linha)
            if idx < len(itens) - 1:
                corpo.append(ft.Divider(height=1, color=tokens["BORDER"]))

    return ft.Container(
        bgcolor=tokens["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tokens["BORDER"]),
        padding=pad(all_=GUTTER_LG),
        content=ft.Column(
            spacing=GUTTER_MD,
            controls=[cabecalho, ft.Column(spacing=0, controls=corpo)],
        ),
    )


# =============================================================================
# 3. CARD SEUS 6 POTES (GRADE COMPACTA 2x3)
# =============================================================================
_CORES_POTES_PADRAO = [
    "POT_BLUE",    # 1. Contas Fixas
    "POT_GREEN",   # 2. Dia a Dia
    "POT_PURPLE",  # 3. Prazeres
    "POT_GREEN",   # 4. Metas
    "POT_CYAN",    # 5. Liberdade
    "POT_AMBER",   # 6. Evolução
]

# Ordem e paleta oficial dos 6 Potes no Stitch (grade 2x3):
# Linha 1: Contas Fixas (1) | Dia a Dia (2)
# Linha 2: Prazeres (4)     | Metas (3)
# Linha 3: Liberdade (6)    | Evolução (5)
_ORDEM_STITCH_POR_POSICAO = {1: 0, 2: 1, 4: 2, 3: 3, 6: 4, 5: 5}
_COR_STITCH_POR_POSICAO = {
    1: "POT_BLUE",
    2: "POT_GREEN",
    4: "POT_PURPLE",
    3: "POT_GREEN",
    6: "POT_CYAN",
    5: "POT_AMBER",
}


def _ordenar_potes_stitch(potes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ordena os 6 potes na disposição exata 2×3 do Stitch quando `posicao` está presente."""
    if not potes:
        return []
    tem_posicao = any(isinstance(p, dict) and p.get("posicao") is not None for p in potes)
    if not tem_posicao:
        return list(potes)[:6]
    return sorted(
        [p for p in potes if isinstance(p, dict)],
        key=lambda p: _ORDEM_STITCH_POR_POSICAO.get(int(p.get("posicao") or 99), int(p.get("posicao") or 99)),
    )[:6]


def construir_card_seis_potes(ctx: dict[str, Any], tokens: dict[str, Any]) -> ft.Container:
    """Grade compacta 2 colunas x 3 linhas com os 6 Potes reais do usuário."""
    carregando = bool(ctx.get("carregando", False))
    potes = _ordenar_potes_stitch(list(ctx.get("potes") or []))
    on_ver_detalhes = ctx.get("on_ver_potes")
    on_tap_pote = ctx.get("on_tap_pote")
    trilho = tokens["BG"] if tokens.get("IS_DARK", True) else tokens["BORDER"]

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Text(
                "Seus 6 Potes",
                size=16,
                weight=ft.FontWeight.W_600,
                color=tokens["TEXT_PRIMARY"],
            ),
            ft.Container(
                ink=True,
                border_radius=RADIUS_SM,
                padding=pad(h=4, v=2),
                on_click=on_ver_detalhes,
                content=ft.Text(
                    "Ver detalhes ›",
                    size=12,
                    weight=ft.FontWeight.W_500,
                    color=tokens["PRIMARY"],
                ),
            ),
        ],
    )

    if carregando:
        linhas_grade = [
            ft.Row(
                spacing=GUTTER_SM,
                controls=[
                    ft.Container(expand=1, content=_skeleton_linha(tokens, altura=44)),
                    ft.Container(expand=1, content=_skeleton_linha(tokens, altura=44)),
                ],
            )
            for _ in range(3)
        ]
    elif not potes:
        linhas_grade = [
            ft.Container(
                padding=pad(all_=12),
                border_radius=RADIUS_MD,
                bgcolor=tokens["SURFACE_ALT"],
                content=ft.Text(
                    "Nenhum pote configurado para este período.",
                    size=12,
                    color=tokens["TEXT_MUTED"],
                ),
            )
        ]
    else:
        def _celula_pote(pote: dict[str, Any], idx: int) -> ft.Container:
            nome = str(pote.get("nome_curto") or pote.get("nome") or f"Pote {idx + 1}")
            pct = calcular_percentual_pote(pote)
            excedido = (pct > 100.0) or bool(pote.get("excedido"))
            pos_raw = pote.get("posicao")
            try:
                pos_int = int(pos_raw) if pos_raw is not None else None
            except (TypeError, ValueError):
                pos_int = None
            cor_token = (
                _COR_STITCH_POR_POSICAO.get(pos_int, _CORES_POTES_PADRAO[idx % len(_CORES_POTES_PADRAO)])
                if pos_int is not None
                else _CORES_POTES_PADRAO[idx % len(_CORES_POTES_PADRAO)]
            )
            cor_barra = tokens["ERROR"] if excedido else tokens.get(cor_token, tokens["PRIMARY"])
            pote_id = pote.get("id")
            if callable(on_tap_pote) and pote_id and not str(pote_id).startswith("pote-padrao-"):
                handler_celula = lambda _, pid=str(pote_id): on_tap_pote(pid)
            else:
                handler_celula = on_ver_detalhes
            return ft.Container(
                expand=1,
                bgcolor=tokens["SURFACE_ALT"],
                border_radius=RADIUS_MD,
                padding=pad(h=GUTTER_MD, v=8),
                ink=True,
                on_click=handler_celula,
                content=ft.Column(
                    spacing=6,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=4,
                            controls=[
                                ft.Text(
                                    nome,
                                    size=12,
                                    weight=ft.FontWeight.W_500,
                                    color=tokens["TEXT_PRIMARY"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    expand=True,
                                ),
                                ft.Text(
                                    f"{int(round(pct))}%",
                                    size=11,
                                    weight=ft.FontWeight.W_600,
                                    color=tokens["ERROR"] if excedido else tokens["TEXT_MUTED"],
                                ),
                            ],
                        ),
                        _barra_progresso(pct, cor_barra, trilho, altura=4),
                    ],
                ),
            )

        linhas_grade = []
        for i in range(0, len(potes), 2):
            par = [_celula_pote(potes[i], i)]
            if i + 1 < len(potes):
                par.append(_celula_pote(potes[i + 1], i + 1))
            else:
                par.append(ft.Container(expand=1))
            linhas_grade.append(ft.Row(spacing=GUTTER_SM, controls=par))

    return ft.Container(
        bgcolor=tokens["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tokens["BORDER"]),
        padding=pad(all_=GUTTER_LG),
        content=ft.Column(
            spacing=GUTTER_MD,
            controls=[cabecalho, ft.Column(spacing=GUTTER_SM, controls=linhas_grade)],
        ),
    )


# =============================================================================
# 4. CARD CATEGORIAS DO MÊS (DESPESAS | RECEITAS)
# =============================================================================
def construir_card_categorias_mes(ctx: dict[str, Any], tokens: dict[str, Any]) -> ft.Container:
    """Top 3 categorias reais do mês com alternância Despesas | Receitas."""
    oculto = bool(ctx.get("privacidade_oculta", False))
    carregando = bool(ctx.get("carregando", False))
    aba = str(ctx.get("categorias_aba") or "despesas").lower()
    if aba not in ("despesas", "receitas"):
        aba = "despesas"

    on_change_aba = ctx.get("on_change_categorias_aba")
    on_ver_relatorios = ctx.get("on_ver_relatorios")
    on_tap_categoria = ctx.get("on_tap_categoria")

    def _valor_cat(c: dict[str, Any]) -> float:
        raw_v = c.get("total")
        if raw_v is None:
            raw_v = c.get("valor", 0)
        return float(raw_v or 0.0)

    lista_raw = extrair_lista_categorias(
        ctx.get("despesas_por_categoria")
        if aba == "despesas"
        else ctx.get("receitas_por_categoria")
    )
    top3 = sorted(
        [c for c in lista_raw if _valor_cat(c) > 0.005],
        key=_valor_cat,
        reverse=True,
    )[:3]

    def _btn_seg(label: str, valor_aba: str) -> ft.Container:
        ativo = aba == valor_aba
        return ft.Container(
            bgcolor=tokens["PRIMARY"] if ativo else ft.Colors.TRANSPARENT,
            border_radius=RADIUS_FULL,
            padding=pad(h=10, v=4),
            ink=True,
            on_click=(lambda _, v=valor_aba: on_change_aba(v)) if callable(on_change_aba) else None,
            content=ft.Text(
                label,
                size=11,
                weight=ft.FontWeight.W_600,
                color="#FFFFFF" if ativo else tokens["TEXT_MUTED"],
            ),
        )

    seletor_seg = ft.Container(
        bgcolor=tokens["SURFACE_ALT"],
        border_radius=RADIUS_FULL,
        border=borda(1, tokens["BORDER"]),
        padding=pad(all_=2),
        content=ft.Row(
            spacing=2,
            tight=True,
            controls=[
                _btn_seg("Despesas", "despesas"),
                _btn_seg("Receitas", "receitas"),
            ],
        ),
    )

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Text(
                "Categorias do Mês",
                size=16,
                weight=ft.FontWeight.W_600,
                color=tokens["TEXT_PRIMARY"],
            ),
            seletor_seg,
        ],
    )

    cores_desp = [tokens["ERROR"], tokens["SECONDARY"], tokens["PRIMARY"]]

    if carregando:
        linhas_cat: list[ft.Control] = [_skeleton_linha(tokens, altura=28) for _ in range(3)]
    elif not top3:
        linhas_cat = [
            ft.Container(
                padding=pad(all_=12),
                border_radius=RADIUS_MD,
                bgcolor=tokens["SURFACE_ALT"],
                content=ft.Text(
                    f"Sem {'despesas' if aba == 'despesas' else 'receitas'} categorizadas neste período.",
                    size=12,
                    color=tokens["TEXT_MUTED"],
                ),
            )
        ]
    else:
        max_val = max(_valor_cat(c) for c in top3) or 1.0
        linhas_cat = []
        for idx, cat in enumerate(top3):
            nome = str(cat.get("categoria") or cat.get("nome") or cat.get("categoria_nome") or "Outros")
            val = _valor_cat(cat)
            pct = max(8.0, min(100.0, (val / max_val) * 100.0))
            cor_b = cores_desp[idx % len(cores_desp)] if aba == "despesas" else tokens["PRIMARY"]
            cor_txt_val = tokens["TEXT_PRIMARY"] if aba == "despesas" else tokens["PRIMARY"]
            val_fmt = mascarar_valor(_formatar_moeda_compacta(val), oculto, curto=True)
            click_cat = (
                (lambda _, c_obj=dict(cat), a_val=aba: on_tap_categoria(c_obj, a_val))
                if callable(on_tap_categoria)
                else on_ver_relatorios
            )
            linhas_cat.append(
                ft.Container(
                    border_radius=RADIUS_SM,
                    ink=True,
                    on_click=click_cat,
                    content=ft.Column(
                        spacing=6,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(
                                        nome,
                                        size=14,
                                        color=tokens["TEXT_PRIMARY"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                        expand=True,
                                    ),
                                    ft.Text(
                                        val_fmt,
                                        size=14,
                                        weight=ft.FontWeight.W_600,
                                        color=cor_txt_val,
                                    ),
                                ],
                            ),
                            _barra_progresso(pct, cor_b, tokens["SURFACE_ALT"], altura=6),
                        ],
                    ),
                )
            )

    rodape = ft.Row(
        alignment=ft.MainAxisAlignment.END,
        controls=[
            ft.Container(
                ink=True,
                border_radius=RADIUS_SM,
                padding=pad(h=4, v=2),
                on_click=on_ver_relatorios,
                content=ft.Text(
                    "Ver relatórios ›",
                    size=12,
                    weight=ft.FontWeight.W_500,
                    color=tokens["PRIMARY"],
                ),
            )
        ],
    )

    return ft.Container(
        bgcolor=tokens["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tokens["BORDER"]),
        padding=pad(all_=GUTTER_LG),
        content=ft.Column(
            spacing=GUTTER_MD,
            controls=[
                cabecalho,
                ft.Column(spacing=GUTTER_MD, controls=linhas_cat),
                rodape,
            ],
        ),
    )


# =============================================================================
# 5. CARD DE FOCO DINÂMICO (META: GUARDAR <-> DEMBOXES / INVESTIMENTOS <-> DÍVIDAS)
# =============================================================================
def obter_focos_disponiveis(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Retorna a lista de focos ativos disponíveis para o usuário alternar no Card de Foco.
    """
    meta_pct = int(round(float(ctx.get("meta_guardar_pct", 20) or 20)))
    meta_guardado = float(ctx.get("meta_guardar_atual", 0.0) or 0.0)
    meta_alvo = float(ctx.get("meta_guardar_alvo", 0.0) or 0.0)
    demboxes_total = float(ctx.get("demboxes_total", 0.0) or 0.0)
    demboxes_meta = float(ctx.get("demboxes_meta", 0.0) or 0.0)
    dividas_total = float(ctx.get("dividas_total", 0.0) or 0.0)

    focos = [
        {
            "id": "meta_guardar",
            "titulo": f"Meta: Guardar {meta_pct}%",
            "atual": meta_guardado,
            "alvo": meta_alvo,
            "cta": "Separar agora",
            "on_action": ctx.get("on_acao_meta_guardar"),
        },
        {
            "id": "demboxes",
            "titulo": "DemBoxes / Investimentos",
            "atual": demboxes_total,
            "alvo": demboxes_meta if demboxes_meta > 0 else max(demboxes_total, 1.0),
            "cta": "Ver DemBoxes",
            "on_action": ctx.get("on_acao_demboxes"),
        },
    ]
    if dividas_total > 0:
        focos.append(
            {
                "id": "dividas",
                "titulo": "Plano de Dívidas",
                "atual": float(ctx.get("dividas_pago", 0.0) or 0.0),
                "alvo": dividas_total,
                "cta": "Ver plano de dívidas",
                "on_action": ctx.get("on_acao_dividas"),
            }
        )
    return focos


def construir_card_foco_dinamico(ctx: dict[str, Any], tokens: dict[str, Any]) -> ft.Container:
    """Card de foco dinâmico com alternância (dots + ‹ ›) sem sair da Home."""
    oculto = bool(ctx.get("privacidade_oculta", False))
    carregando = bool(ctx.get("carregando", False))
    focos = obter_focos_disponiveis(ctx)
    idx_ativo = int(ctx.get("foco_indice", 0) or 0) % len(focos)
    foco = focos[idx_ativo]
    on_toggle_foco = ctx.get("on_toggle_foco")

    dots = [
        ft.Container(
            width=6,
            height=6,
            border_radius=RADIUS_FULL,
            bgcolor=tokens["PRIMARY"] if i == idx_ativo else tokens["OUTLINE_VARIANT"],
        )
        for i in range(len(focos))
    ]

    btn_alternar = ft.Container(
        bgcolor=tokens["SURFACE_ALT"],
        border_radius=RADIUS_SM,
        padding=pad(h=8, v=4),
        ink=True,
        tooltip="Alternar foco",
        on_click=on_toggle_foco,
        content=ft.Text(
            "‹ ›",
            size=11,
            weight=ft.FontWeight.W_600,
            color=tokens["TEXT_MUTED"],
        ),
    )

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Text(
                foco["titulo"],
                size=16,
                weight=ft.FontWeight.W_600,
                color=tokens["TEXT_PRIMARY"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
                expand=True,
            ),
            ft.Row(
                spacing=8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Row(spacing=4, tight=True, controls=dots),
                    btn_alternar,
                ],
            ),
        ],
    )

    atual = float(foco["atual"] or 0.0)
    alvo = float(foco["alvo"] or 0.0)
    pct = min(100.0, (atual / alvo * 100.0)) if alvo > 0 else 0.0

    if carregando:
        corpo_foco: list[ft.Control] = [
            _skeleton_linha(tokens, altura=8),
            _skeleton_linha(tokens, largura=200, altura=14),
        ]
    elif foco["id"] == "meta_guardar":
        atual_fmt = mascarar_valor(formatar_moeda(atual), oculto, curto=False)
        alvo_fmt = mascarar_valor(formatar_moeda(alvo), oculto, curto=False)
        resumo = f"{atual_fmt} guardados de {alvo_fmt} no mês"
        corpo_foco = [
            _barra_progresso(pct, tokens["PRIMARY"], tokens["SURFACE_ALT"], altura=8),
            ft.Text(resumo, size=14, color=tokens["TEXT_MUTED"]),
        ]
    elif foco["id"] == "demboxes":
        atual_fmt = mascarar_valor(formatar_moeda(atual), oculto, curto=False)
        dem_meta = float(ctx.get("demboxes_meta", 0.0) or 0.0)
        pct_dem = min(100.0, (atual / dem_meta * 100.0)) if dem_meta > 0.005 else (100.0 if atual > 0.005 else 0.0)
        corpo_foco = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text("Saldo acumulado", size=14, color=tokens["TEXT_MUTED"]),
                    ft.Text(atual_fmt, size=16, weight=ft.FontWeight.W_600, color=tokens["PRIMARY"]),
                ],
            ),
            _barra_progresso(pct_dem, tokens["PRIMARY"], tokens["SURFACE_ALT"], altura=8),
        ]
    else:
        atual_fmt = mascarar_valor(formatar_moeda(atual), oculto, curto=False)
        alvo_fmt = mascarar_valor(formatar_moeda(alvo), oculto, curto=False)
        corpo_foco = [
            _barra_progresso(pct, tokens["SECONDARY"], tokens["SURFACE_ALT"], altura=8),
            ft.Text(f"{atual_fmt} quitados de {alvo_fmt}", size=14, color=tokens["TEXT_MUTED"]),
        ]

    btn_cta = ft.FilledButton(
        content=ft.Text(
            foco["cta"],
            size=14,
            weight=ft.FontWeight.W_600,
            color=tokens["ON_PRIMARY"],
        ),
        expand=True,
        on_click=foco.get("on_action"),
        style=ft.ButtonStyle(
            bgcolor=tokens["PRIMARY"],
            overlay_color=tokens["PRIMARY_DARK"],
            shape=ft.RoundedRectangleBorder(radius=RADIUS_MD),
            padding=pad(h=16, v=12),
        ),
    )

    return ft.Container(
        bgcolor=tokens["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tokens["BORDER"]),
        padding=pad(all_=GUTTER_LG),
        content=ft.Column(
            spacing=GUTTER_MD,
            controls=[
                cabecalho,
                ft.Column(spacing=8, controls=corpo_foco),
                ft.Row(controls=[btn_cta]),
            ],
        ),
    )


# =============================================================================
# 6. RODAPÉ DISCRETO — GERENCIAR TELA INICIAL
# =============================================================================
def construir_rodape_gerenciar_home(
    on_open_manager: Callable | None,
    tokens: dict[str, Any],
) -> ft.Container:
    """Link/botão discreto ao final da rolagem da Home para abrir o gerenciador de cards."""
    return ft.Container(
        alignment=ft.Alignment(0, 0),
        padding=pad(top=4, bottom=24),
        content=ft.Container(
            border_radius=RADIUS_FULL,
            padding=pad(h=14, v=8),
            ink=True,
            on_click=on_open_manager,
            content=ft.Row(
                spacing=6,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.TUNE_ROUNDED, size=15, color=tokens["TEXT_MUTED"]),
                    ft.Text(
                        "Gerenciar tela inicial",
                        size=12.5,
                        weight=ft.FontWeight.W_500,
                        color=tokens["TEXT_MUTED"],
                    ),
                ],
            ),
        ),
    )
