"""
=============================================================================
DemBase v3 — views/widgets/desktop_operacional_cards.py (Flet 1.0.1)
Coluna Esquerda da Faixa 2 do Dashboard Desktop (5/12):
  1. Card Superior "Faturas & Contas Próximas" com pílula [Próximas] | [Abertas]
     filtrando realmente as listas recebidas + lista dividida + estado vazio.
  2. Card Inferior "Carrossel Clicável de Mini-Dashboards" com 3 slides reais:
     - Slide 0: Meta: Guardar (Liberdade) + "Separar agora"
     - Slide 1: Caixa Livre / Prazeres + "Ver detalhes"
     - Slide 2: Pendências & Alertas + "Revisar faturas"
=============================================================================
"""
from __future__ import annotations

import math
from typing import Any, Callable

import flet as ft

from core.constants import formatar_moeda
from core.loading import skeleton_box
from core.theme import (
    GUTTER_LG,
    GUTTER_MD,
    GUTTER_SM,
    GUTTER_XS,
    RADIUS_FULL,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    borda,
    pad,
)
from views.widgets.desktop_kpi_strip import (
    MASCARA_PRIVACIDADE,
    resolver_tokens_desktop,
)


def _num(valor: Any) -> float:
    try:
        v = float(valor or 0.0)
        return v if math.isfinite(v) else 0.0
    except Exception:
        return 0.0


def _clamp01(valor: Any) -> float:
    return max(0.0, min(1.0, _num(valor)))


def _fmt(valor: Any, privacy_hidden: bool) -> str:
    if privacy_hidden:
        return MASCARA_PRIVACIDADE
    v = _num(valor)
    if v < -0.005:
        return f"-{formatar_moeda(abs(v))}"
    return formatar_moeda(v)


def _sombra_card(is_dark: bool) -> ft.BoxShadow | None:
    if is_dark:
        return None
    return ft.BoxShadow(
        spread_radius=0,
        blur_radius=4,
        color=ft.Colors.with_opacity(0.05, "#0F172A"),
        offset=ft.Offset(0, 1),
    )


def _safe_update(ctrl: ft.Control) -> None:
    try:
        ctrl.update()
    except Exception:
        pass


def _invocar(cb: Callable | None, *args: Any) -> None:
    if not callable(cb):
        return
    try:
        cb(*args)
    except TypeError:
        cb()


def _barra_progresso(frac: float, cor: str, trilho: str, altura: int = 8) -> ft.Container:
    h = max(2, int(altura))
    return ft.Container(
        height=h,
        border_radius=RADIUS_FULL,
        bgcolor=trilho,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.ProgressBar(
            value=_clamp01(frac),
            color=cor,
            bgcolor=trilho,
            bar_height=h,
            border_radius=RADIUS_FULL,
        ),
    )


# =============================================================================
# 1. CARD SUPERIOR — FATURAS & CONTAS PRÓXIMAS
# =============================================================================
def build_faturas_contas_card(
    *,
    itens_proximas: list[dict[str, Any]] | None = None,
    itens_abertas: list[dict[str, Any]] | None = None,
    aba_inicial: str = "proximas",
    max_itens: int = 4,
    privacy_hidden: bool = False,
    is_dark: bool = True,
    is_loading: bool = False,
    tokens: dict[str, Any] | None = None,
    on_ver_tudo: Callable | None = None,
    on_item_click: Callable[[dict[str, Any]], Any] | None = None,
    on_tab_change: Callable[[str], Any] | None = None,
) -> ft.Container:
    """
    Card 'Faturas & Contas Próximas' com abas interativas [Próximas] | [Abertas].
    Expõe no controle retornado: `.aba_ativa`, `.itens_visiveis`, `.set_aba(aba)`.
    """
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    lista_prox = [x for x in (itens_proximas or []) if isinstance(x, dict)]
    lista_aber = [x for x in (itens_abertas or []) if isinstance(x, dict)]
    limite = max(1, int(max_itens or 4))

    cor_link = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    estado = {"aba": "abertas" if str(aba_inicial).lower() == "abertas" else "proximas"}

    lista_col = ft.Column(spacing=0, controls=[])
    btn_prox = ft.Container(
        border_radius=RADIUS_FULL,
        padding=pad(h=12, v=4),
        ink=True,
    )
    btn_aber = ft.Container(
        border_radius=RADIUS_FULL,
        padding=pad(h=12, v=4),
        ink=True,
    )

    def _construir_item(item: dict[str, Any]) -> ft.Container:
        nome = str(item.get("nome") or item.get("titulo") or item.get("cartao") or "Conta / Fatura").strip()
        venc = str(item.get("vencimento_label") or item.get("vencimento") or item.get("subtitulo") or "").strip()
        if venc and not venc.lower().startswith(("vence", "venceu", "em ", "dia ")):
            venc = f"Vence {venc}"
        valor = _num(item.get("valor", item.get("total", 0.0)))
        urgente = bool(item.get("urgente", False)) or bool(item.get("vencida", False))
        tipo_item = str(item.get("tipo") or "fatura").lower()
        icone = ft.Icons.RECEIPT_LONG_OUTLINED if tipo_item in ("conta", "boleto", "fixa") else ft.Icons.CREDIT_CARD_OUTLINED

        bg_ic = tk["SECONDARY_CONTAINER"] if (urgente or tipo_item == "fatura") else tk["SURFACE_ALT"]
        cor_ic = tk["ON_SECONDARY_CONTAINER"] if (urgente or tipo_item == "fatura") else tk["TEXT_MUTED"]
        if item.get("vencida"):
            bg_ic = tk["ERROR_CONTAINER"]
            cor_ic = tk["ON_ERROR_CONTAINER"]

        return ft.Container(
            padding=pad(v=10),
            ink=callable(on_item_click),
            border_radius=RADIUS_SM,
            on_click=(lambda e, it=item: _invocar(on_item_click, it)) if callable(on_item_click) else None,
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=GUTTER_SM,
                controls=[
                    ft.Row(
                        spacing=GUTTER_MD,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        expand=True,
                        controls=[
                            ft.Container(
                                width=32,
                                height=32,
                                border_radius=RADIUS_SM,
                                bgcolor=bg_ic,
                                alignment=ft.Alignment(0, 0),
                                content=ft.Icon(icone, size=16, color=cor_ic),
                            ),
                            ft.Column(
                                spacing=2,
                                expand=True,
                                controls=[
                                    ft.Text(
                                        nome,
                                        size=13,
                                        weight=ft.FontWeight.W_600,
                                        color=tk["TEXT_PRIMARY"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                    ft.Text(
                                        venc or "Sem vencimento",
                                        size=12,
                                        color=tk["ERROR"] if item.get("vencida") else tk["TEXT_MUTED"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ft.Text(
                        _fmt(valor, privacy_hidden),
                        size=13,
                        weight=ft.FontWeight.W_600,
                        color=tk["TEXT_PRIMARY"],
                        max_lines=1,
                    ),
                ],
            ),
        )

    def _construir_vazio(aba: str) -> ft.Container:
        msg = (
            "Nenhuma fatura ou conta próxima do vencimento."
            if aba == "proximas"
            else "Nenhuma fatura aberta neste período."
        )
        return ft.Container(
            padding=pad(v=20, h=8),
            alignment=ft.Alignment(0, 0),
            content=ft.Column(
                spacing=6,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED, size=24, color=tk["PRIMARY"]),
                    ft.Text(
                        msg,
                        size=12,
                        color=tk["TEXT_MUTED"],
                        text_align=ft.TextAlign.CENTER,
                    ),
                ],
            ),
        )

    card = ft.Container(
        data="desktop_faturas_contas_card",
        bgcolor=tk["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tk["BORDER"]),
        shadow=_sombra_card(is_dark),
        padding=pad(all_=GUTTER_LG),
    )

    def _render_aba(notificar: bool = False) -> None:
        aba = estado["aba"]
        ativo_prox = aba == "proximas"
        btn_prox.bgcolor = tk["PRIMARY"] if ativo_prox else ft.Colors.TRANSPARENT
        btn_prox.content = ft.Text(
            "Próximas",
            size=11,
            weight=ft.FontWeight.W_600,
            color=tk["ON_PRIMARY"] if ativo_prox else tk["TEXT_MUTED"],
        )
        btn_aber.bgcolor = tk["PRIMARY"] if not ativo_prox else ft.Colors.TRANSPARENT
        btn_aber.content = ft.Text(
            "Abertas",
            size=11,
            weight=ft.FontWeight.W_600,
            color=tk["ON_PRIMARY"] if not ativo_prox else tk["TEXT_MUTED"],
        )

        itens = (lista_prox if ativo_prox else lista_aber)[:limite]
        controles: list[ft.Control] = []
        if is_loading:
            for idx_sk in range(3):
                if idx_sk > 0:
                    controles.append(ft.Divider(height=1, thickness=1, color=tk["BORDER"]))
                controles.append(
                    ft.Container(
                        padding=pad(v=10),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=GUTTER_SM,
                            controls=[
                                ft.Row(
                                    spacing=GUTTER_MD,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    expand=True,
                                    controls=[
                                        skeleton_box(tk, width=32, height=32, border_radius=RADIUS_SM, is_dark=is_dark),
                                        ft.Column(
                                            spacing=6,
                                            expand=True,
                                            controls=[
                                                skeleton_box(tk, width=120, height=12, border_radius=RADIUS_SM, is_dark=is_dark),
                                                skeleton_box(tk, width=84, height=10, border_radius=RADIUS_SM, is_dark=is_dark),
                                            ],
                                        ),
                                    ],
                                ),
                                skeleton_box(tk, width=68, height=14, border_radius=RADIUS_SM, is_dark=is_dark),
                            ],
                        ),
                    )
                )
        elif not itens:
            controles.append(_construir_vazio(aba))
        else:
            for idx, it in enumerate(itens):
                if idx > 0:
                    controles.append(ft.Divider(height=1, thickness=1, color=tk["BORDER"]))
                controles.append(_construir_item(it))

        lista_col.controls = controles
        card.aba_ativa = aba
        card.itens_visiveis = itens
        if notificar:
            _invocar(on_tab_change, aba)
        _safe_update(card)

    def set_aba(nova_aba: str) -> None:
        chave = "abertas" if str(nova_aba).lower() == "abertas" else "proximas"
        estado["aba"] = chave
        _render_aba(notificar=True)

    btn_prox.on_click = lambda e: set_aba("proximas")
    btn_aber.on_click = lambda e: set_aba("abertas")

    pilula_abas = ft.Container(
        bgcolor=tk["SURFACE_ALT"],
        border_radius=RADIUS_FULL,
        border=borda(1, tk["BORDER"]),
        padding=pad(all_=2),
        content=ft.Row(
            spacing=2,
            tight=True,
            controls=[btn_prox, btn_aber],
        ),
    )

    link_ver_tudo = ft.Container(
        ink=callable(on_ver_tudo),
        border_radius=RADIUS_SM,
        padding=pad(h=4, v=2),
        on_click=(lambda e: _invocar(on_ver_tudo, e)) if callable(on_ver_tudo) else None,
        content=ft.Text(
            "Ver tudo ›",
            size=12,
            weight=ft.FontWeight.W_500,
            color=cor_link,
        ),
    )

    card.content = ft.Column(
        spacing=GUTTER_MD,
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=GUTTER_SM,
                controls=[
                    ft.Text(
                        "Faturas & Contas Próximas",
                        size=15,
                        weight=ft.FontWeight.W_600,
                        color=tk["TEXT_PRIMARY"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                    link_ver_tudo,
                ],
            ),
            ft.Row(controls=[pilula_abas]),
            lista_col,
        ],
    )

    card.set_aba = set_aba
    _render_aba(notificar=False)
    return card


# =============================================================================
# 2. CARD INTERMEDIÁRIO — CARROSSEL CLICÁVEL DE MINI-DASHBOARDS (2 SLIDES)
# =============================================================================
_SLIDE_TITLES = [
    "Meta: Guardar (Liberdade)",
    "Pendências & Alertas",
]


def build_mini_dashboards_carousel(
    *,
    # Slide 0: Meta Guardar (Liberdade)
    guardado_valor: float = 0.0,
    meta_guardar_valor: float = 0.0,
    on_separar_agora: Callable | None = None,
    # Parâmetros legados mantidos por compatibilidade (Caixa Livre agora é card fixo)
    caixa_livre_valor: float = 0.0,
    caixa_livre_teto: float = 0.0,
    travar_pelo_pior_dia: bool = False,
    sugestao_guardar_pct: float | None = None,
    on_ver_detalhes_caixa: Callable | None = None,
    # Slide 1: Pendências & Alertas
    pendencias_qtd: int = 0,
    pendencias_valor: float = 0.0,
    pendencias_resumo: str | None = None,
    pendencias_progresso: float | None = None,
    on_revisar_faturas: Callable | None = None,
    # Estado e aparência
    slide_inicial: int = 0,
    privacy_hidden: bool = False,
    is_dark: bool = True,
    is_loading: bool = False,
    tokens: dict[str, Any] | None = None,
    height: int | None = None,
    on_slide_change: Callable[[int], Any] | None = None,
) -> ft.Container:
    """
    Card 'Carrossel Clicável de Mini-Dashboards' com 2 slides reais e controles
    de navegação `<`, `>` e 2 bolinhas indicadoras (`• •`):
      - Slide 0: Meta: Guardar (Liberdade) + "Separar agora"
      - Slide 1: Pendências & Alertas + "Revisar faturas"
    Expõe no controle retornado: `.slide_index`, `.slide_title`, `.set_slide(idx)`,
    `.next_slide()`, `.prev_slide()`.
    """
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    cor_alerta_texto = tk["SECONDARY"] if is_dark else tk["ON_SECONDARY_CONTAINER"]

    v_guardado = _num(guardado_valor)
    v_meta = max(0.0, _num(meta_guardar_valor))
    pct_meta = (v_guardado / v_meta * 100.0) if v_meta > 0.005 else (100.0 if v_guardado > 0.005 else 0.0)
    faltam_meta = max(0.0, v_meta - v_guardado)

    n_pend = max(0, int(pendencias_qtd or 0))
    v_pend = max(0.0, _num(pendencias_valor))
    if pendencias_resumo:
        txt_pend_resumo = str(pendencias_resumo)
    elif n_pend == 0:
        txt_pend_resumo = "Nenhuma pendência nos próximos 15 dias"
    elif n_pend == 1:
        txt_pend_resumo = "1 fatura vence nos próximos 15 dias"
    else:
        txt_pend_resumo = f"{n_pend} faturas vencem nos próximos 15 dias"

    frac_pend = (
        _clamp01(pendencias_progresso)
        if pendencias_progresso is not None
        else (_clamp01(min(1.0, n_pend / 3.0)) if n_pend > 0 else 0.0)
    )

    def _btn_primario(rotulo: str, on_click: Callable | None) -> ft.Container:
        return ft.Container(
            height=40,
            border_radius=RADIUS_MD,
            bgcolor=tk["PRIMARY"],
            alignment=ft.Alignment(0, 0),
            ink=True,
            on_click=(lambda e: _invocar(on_click, e)) if callable(on_click) else None,
            content=ft.Text(
                rotulo,
                size=14,
                weight=ft.FontWeight.W_600,
                color=tk["ON_PRIMARY"],
            ),
        )

    # Slide 0 — Meta: Guardar (Liberdade)
    if v_meta <= 0.005 and v_guardado <= 0.005:
        sub_meta = "Defina sua meta mensal de Liberdade para acompanhar"
    elif faltam_meta <= 0.005:
        sub_meta = "Meta do mês atingida!"
    else:
        sub_meta = f"Faltam {_fmt(faltam_meta, privacy_hidden)} para bater a meta do mês"

    slide_0 = ft.Column(
        spacing=GUTTER_MD,
        controls=[
            ft.Column(
                spacing=GUTTER_SM,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=GUTTER_SM,
                        controls=[
                            ft.Row(
                                spacing=6,
                                vertical_alignment=ft.CrossAxisAlignment.END,
                                expand=True,
                                controls=[
                                    ft.Text(
                                        _fmt(v_guardado, privacy_hidden),
                                        size=26,
                                        weight=ft.FontWeight.BOLD,
                                        color=tk["TEXT_PRIMARY"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                    ft.Text(
                                        f"de {_fmt(v_meta, privacy_hidden)} guardados",
                                        size=12,
                                        color=tk["TEXT_MUTED"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                        expand=True,
                                    ),
                                ],
                            ),
                            ft.Container(
                                bgcolor=tk["PRIMARY_CONTAINER"],
                                border_radius=RADIUS_FULL,
                                padding=pad(h=10, v=3),
                                content=ft.Text(
                                    f"{pct_meta:.0f}%",
                                    size=11,
                                    weight=ft.FontWeight.W_600,
                                    color=tk["ON_PRIMARY_CONTAINER"],
                                ),
                            ),
                        ],
                    ),
                    _barra_progresso(pct_meta / 100.0, tk["PRIMARY"], tk["SURFACE_ALT"], altura=8),
                    ft.Text(
                        sub_meta,
                        size=12,
                        color=tk["TEXT_MUTED"],
                        max_lines=2,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
            _btn_primario("Separar agora", on_separar_agora),
        ],
    )

    # Slide 1 — Pendências & Alertas
    slide_1 = ft.Column(
        spacing=GUTTER_MD,
        controls=[
            ft.Column(
                spacing=GUTTER_SM,
                controls=[
                    _barra_progresso(frac_pend, tk["SECONDARY"], tk["SURFACE_ALT"], altura=8),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=GUTTER_SM,
                        controls=[
                            ft.Text(
                                txt_pend_resumo,
                                size=13,
                                color=tk["TEXT_MUTED"],
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            ft.Text(
                                _fmt(v_pend, privacy_hidden),
                                size=13,
                                weight=ft.FontWeight.W_600,
                                color=cor_alerta_texto,
                            ),
                        ],
                    ),
                ],
            ),
            _btn_primario("Revisar faturas", on_revisar_faturas),
        ],
    )

    if is_loading:
        slide_skeleton = ft.Column(
            spacing=GUTTER_MD,
            controls=[
                ft.Column(
                    spacing=GUTTER_SM,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=GUTTER_SM,
                            controls=[
                                skeleton_box(tk, width=148, height=24, border_radius=RADIUS_SM, is_dark=is_dark),
                                skeleton_box(tk, width=44, height=20, border_radius=RADIUS_FULL, is_dark=is_dark),
                            ],
                        ),
                        skeleton_box(tk, height=8, border_radius=RADIUS_FULL, is_dark=is_dark),
                        skeleton_box(tk, width=180, height=12, border_radius=RADIUS_SM, is_dark=is_dark),
                    ],
                ),
                skeleton_box(tk, height=40, border_radius=RADIUS_MD, is_dark=is_dark),
            ],
        )
        slides = [slide_skeleton, slide_skeleton]
    else:
        slides = [slide_0, slide_1]
    total_slides = len(slides)
    estado = {"idx": int(slide_inicial or 0) % total_slides}

    titulo_txt = ft.Text(
        _SLIDE_TITLES[estado["idx"]],
        size=15,
        weight=ft.FontWeight.W_600,
        color=tk["TEXT_PRIMARY"],
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
        expand=True,
    )

    dots = [
        ft.Container(
            width=6,
            height=6,
            border_radius=RADIUS_FULL,
            bgcolor=tk["PRIMARY"] if i == estado["idx"] else tk["OUTLINE_VARIANT"],
        )
        for i in range(total_slides)
    ]

    corpo_host = ft.Container(content=slides[estado["idx"]])
    altura_segura = int(height) if (isinstance(height, (int, float)) and math.isfinite(height) and height > 0) else None

    card = ft.Container(
        data="desktop_mini_dashboards_carousel",
        height=altura_segura,
        bgcolor=tk["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tk["BORDER"]),
        shadow=_sombra_card(is_dark),
        padding=pad(all_=GUTTER_LG),
    )

    def _aplicar_slide(idx: int, notificar: bool = True) -> None:
        novo = int(idx) % total_slides
        estado["idx"] = novo
        titulo_txt.value = _SLIDE_TITLES[novo]
        for i, dot in enumerate(dots):
            dot.bgcolor = tk["PRIMARY"] if i == novo else tk["OUTLINE_VARIANT"]
        corpo_host.content = slides[novo]
        card.slide_index = novo
        card.slide_title = _SLIDE_TITLES[novo]
        if notificar:
            _invocar(on_slide_change, novo)
        _safe_update(card)

    def set_slide(idx: int) -> None:
        _aplicar_slide(idx, notificar=True)

    def next_slide(e: Any = None) -> None:
        _aplicar_slide(estado["idx"] + 1, notificar=True)

    def prev_slide(e: Any = None) -> None:
        _aplicar_slide(estado["idx"] - 1, notificar=True)

    def _btn_nav(icone: Any, tooltip: str, handler: Callable) -> ft.Container:
        return ft.Container(
            width=28,
            height=28,
            border_radius=RADIUS_FULL,
            bgcolor=tk["SURFACE_ALT"],
            border=borda(1, tk["BORDER"]),
            alignment=ft.Alignment(0, 0),
            ink=True,
            tooltip=tooltip,
            on_click=handler,
            content=ft.Icon(icone, size=16, color=tk["TEXT_MUTED"]),
        )

    card.content = ft.Column(
        spacing=GUTTER_MD,
        alignment=(
            ft.MainAxisAlignment.SPACE_BETWEEN
            if altura_segura is not None
            else ft.MainAxisAlignment.START
        ),
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=GUTTER_SM,
                controls=[
                    titulo_txt,
                    ft.Row(
                        spacing=8,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Row(spacing=4, tight=True, controls=dots),
                            _btn_nav(ft.Icons.CHEVRON_LEFT_ROUNDED, "Slide anterior", prev_slide),
                            _btn_nav(ft.Icons.CHEVRON_RIGHT_ROUNDED, "Próximo slide", next_slide),
                        ],
                    ),
                ],
            ),
            corpo_host,
        ],
    )

    card.slide_index = estado["idx"]
    card.slide_title = _SLIDE_TITLES[estado["idx"]]
    card.set_slide = set_slide
    card.next_slide = next_slide
    card.prev_slide = prev_slide
    return card


# =============================================================================
# 3. CARD FIXO INFERIOR — CAIXA LIVRE / PRAZERES
# =============================================================================
def build_caixa_livre_prazeres_card(
    *,
    caixa_livre_valor: float = 0.0,
    caixa_livre_teto: float = 0.0,
    ja_gasto_valor: float = 0.0,
    travar_pelo_pior_dia: bool = False,
    privacy_hidden: bool = False,
    is_dark: bool = True,
    is_loading: bool = False,
    tokens: dict[str, Any] | None = None,
    height: int | None = None,
    on_ver_detalhes: Callable | None = None,
) -> ft.Container:
    """
    Card fixo 'Caixa Livre / Prazeres' exibido na coluna direita (5/12) da Faixa 4,
    nivelado com Seus 6 Potes.
    """
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    cor_link = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    altura_segura = int(height) if (isinstance(height, (int, float)) and math.isfinite(height) and height > 0) else None

    v_livre = _num(caixa_livre_valor)
    v_teto = max(0.0, _num(caixa_livre_teto))
    v_gasto = max(0.0, _num(ja_gasto_valor))
    if v_teto > 0.005:
        pct_disp = max(0.0, min(100.0, (max(0.0, v_livre) / v_teto) * 100.0))
    else:
        pct_disp = 100.0 if v_livre > 0.005 else 0.0

    eh_negativo_visivel = (not privacy_hidden) and (v_livre < -0.005)
    cor_barra = tk["ERROR"] if eh_negativo_visivel else tk["PRIMARY"]
    cor_valor = tk["ERROR"] if eh_negativo_visivel else tk["TEXT_PRIMARY"]
    badge_bg = tk["ERROR_CONTAINER"] if eh_negativo_visivel else tk["PRIMARY_CONTAINER"]
    badge_fg = tk["ON_ERROR_CONTAINER"] if eh_negativo_visivel else tk["ON_PRIMARY_CONTAINER"]
    if privacy_hidden:
        badge_txt = "•••"
    elif eh_negativo_visivel:
        badge_txt = "Em déficit"
    else:
        badge_txt = f"{pct_disp:.0f}% disponível"

    trava_txt = "Travar pelo Pior Dia: ativo" if travar_pelo_pior_dia else "Travar pelo Pior Dia: livre"

    link_detalhes = ft.Container(
        ink=callable(on_ver_detalhes),
        border_radius=RADIUS_SM,
        padding=pad(h=4, v=2),
        on_click=(lambda e: _invocar(on_ver_detalhes, e)) if callable(on_ver_detalhes) else None,
        content=ft.Text(
            "Ver detalhes ›",
            size=12,
            weight=ft.FontWeight.W_600,
            color=cor_link,
        ),
    )

    if is_loading:
        return ft.Container(
            data="desktop_caixa_livre_prazeres_card",
            height=altura_segura,
            bgcolor=tk["SURFACE"],
            border_radius=RADIUS_LG,
            border=borda(1, tk["BORDER"]),
            shadow=_sombra_card(is_dark),
            padding=pad(all_=GUTTER_LG),
            content=ft.Column(
                spacing=GUTTER_MD,
                alignment=(
                    ft.MainAxisAlignment.SPACE_BETWEEN
                    if altura_segura is not None
                    else ft.MainAxisAlignment.START
                ),
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=GUTTER_SM,
                        controls=[
                            ft.Text(
                                "Caixa Livre / Prazeres",
                                size=15,
                                weight=ft.FontWeight.W_600,
                                color=tk["TEXT_PRIMARY"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            skeleton_box(tk, width=78, height=20, border_radius=RADIUS_FULL, is_dark=is_dark),
                        ],
                    ),
                    skeleton_box(tk, width=170, height=24, border_radius=RADIUS_SM, is_dark=is_dark),
                    skeleton_box(tk, height=8, border_radius=RADIUS_FULL, is_dark=is_dark),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=GUTTER_SM,
                        controls=[
                            skeleton_box(tk, width=150, height=12, border_radius=RADIUS_SM, is_dark=is_dark),
                            link_detalhes,
                        ],
                    ),
                ],
            ),
        )

    return ft.Container(
        data="desktop_caixa_livre_prazeres_card",
        height=altura_segura,
        bgcolor=tk["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tk["BORDER"]),
        shadow=_sombra_card(is_dark),
        padding=pad(all_=GUTTER_LG),
        content=ft.Column(
            spacing=GUTTER_MD,
            alignment=(
                ft.MainAxisAlignment.SPACE_BETWEEN
                if altura_segura is not None
                else ft.MainAxisAlignment.START
            ),
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=GUTTER_SM,
                    controls=[
                        ft.Text(
                            "Caixa Livre / Prazeres",
                            size=15,
                            weight=ft.FontWeight.W_600,
                            color=tk["TEXT_PRIMARY"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            expand=True,
                        ),
                        ft.Container(
                            bgcolor=badge_bg,
                            border_radius=RADIUS_FULL,
                            padding=pad(h=10, v=3),
                            content=ft.Text(
                                badge_txt,
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=badge_fg,
                            ),
                        ),
                    ],
                ),
                ft.Row(
                    spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.END,
                    controls=[
                        ft.Text(
                            f"{_fmt(v_livre, privacy_hidden)} livres",
                            size=22,
                            weight=ft.FontWeight.BOLD,
                            color=cor_valor,
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        ft.Text(
                            f"de {_fmt(v_teto, privacy_hidden)}",
                            size=12,
                            color=tk["TEXT_MUTED"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            expand=True,
                        ),
                    ],
                ),
                _barra_progresso(pct_disp / 100.0, cor_barra, tk["SURFACE_ALT"], altura=8),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=GUTTER_SM,
                    controls=[
                        ft.Text(
                            f"Já gasto: {_fmt(v_gasto, privacy_hidden)} · {trava_txt}",
                            size=11.5,
                            color=tk["TEXT_MUTED"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            expand=True,
                        ),
                        link_detalhes,
                    ],
                ),
            ],
        ),
    )


# =============================================================================
# 4. COLUNA OPERACIONAL FAIXA 2 (5/12) E COLUNA CONTROLE FAIXA 4 (5/12)
# =============================================================================
def build_desktop_operacional_column(
    *,
    faturas_card: ft.Control,
    transacoes_card: ft.Control | None = None,
    carousel_card: ft.Control | None = None,
    caixa_livre_card: ft.Control | None = None,
    col: dict[str, int] | None = None,
) -> ft.Column:
    """
    Empilha os cards operacionais na coluna esquerda (5/12) da Faixa 2:
    Faturas & Contas Próximas no topo + Transações Recentes roláveis abaixo.
    """
    if transacoes_card is not None:
        controles = [c for c in (faturas_card, transacoes_card) if c is not None]
    else:
        controles = [c for c in (faturas_card, carousel_card, caixa_livre_card) if c is not None]
    return ft.Column(
        data="desktop_faixa2_operacional_col",
        col=col or {"xs": 12, "lg": 5},
        spacing=GUTTER_LG,
        controls=controles,
    )


def build_desktop_controle_estrategico_column(
    *,
    carousel_card: ft.Control | None = None,
    caixa_livre_card: ft.Control | None = None,
    col: dict[str, int] | None = None,
) -> ft.Column:
    """
    Empilha Meta: Guardar (Liberdade) (carrossel 2 slides) + Caixa Livre / Prazeres
    na coluna direita (5/12) da Faixa 4, nivelada com Seus 6 Potes.
    """
    controles = [c for c in (carousel_card, caixa_livre_card) if c is not None]
    return ft.Column(
        data="desktop_faixa4_controle_col",
        col=col or {"xs": 12, "lg": 5},
        spacing=GUTTER_LG,
        controls=controles,
    )
