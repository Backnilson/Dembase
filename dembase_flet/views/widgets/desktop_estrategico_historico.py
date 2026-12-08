"""
=============================================================================
DemBase v3 — views/widgets/desktop_estrategico_historico.py (Flet 1.0.1)
Faixa 4, Faixa 5 e Rodapé Discreto do Dashboard Desktop:
  1. Faixa 4 (7/12 + 5/12):
     - Card "Seus 6 Potes" (grade interna 2 colunas x 3 linhas limpa)
     - Card "Transações Recentes" (até 5 lançamentos mais recentes)
  2. Faixa 5 (12/12):
     - Card "Histórico Financeiro" com seletor [3M] | [6M] | [1A] e gráfico
       de barras verticais agrupadas com alturas finitas sanitizadas + tooltips
  3. Rodapé Discreto:
     - `build_desktop_footer(on_gerenciar_click, tokens)` ("Gerenciar tela inicial")
=============================================================================
"""
from __future__ import annotations

import math
from typing import Any, Callable

import flet as ft

from core.constants import formatar_moeda
from core.theme import (
    GUTTER_LG,
    GUTTER_MD,
    GUTTER_SM,
    GUTTER_XL,
    RADIUS_FULL,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    borda,
    pad,
)
from core.theme_tokens import (
    cor_categoria_adaptativa,
    cor_pote_adaptativa,
    nome_pote_padrao,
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


# =============================================================================
# 1. FAIXA 4 (ESQUERDA 7/12) — SEUS 6 POTES
# =============================================================================
def _status_curto_pote(
    pote: dict[str, Any],
    gasto: float,
    limite: float,
    privacy_hidden: bool,
    is_dark: bool,
    tk: dict[str, str],
) -> tuple[str, str]:
    """
    Calcula o status curto à direita do rodapé do pote, preservando os valores
    reais de gasto e contagem de transações.
    """
    cor_ok = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    cor_muted = tk["TEXT_MUTED"]

    status_custom = str(pote.get("status_curto") or "").strip()
    if status_custom:
        return status_custom, cor_ok if status_custom.lower() == "quitado" else cor_muted

    pos = int(pote.get("posicao") or 0)
    qtd = max(0, int(pote.get("qtd_transacoes", 0) or 0))
    diff = round(limite - gasto, 2)

    if limite <= 0.005 and gasto <= 0.005:
        return "sem movimento", cor_muted

    if diff < -0.005:
        return f"excedido {_fmt(abs(diff), privacy_hidden)}", tk["ERROR"]

    if abs(diff) <= 0.005 and limite > 0.005:
        if pos == 1:
            return "quitado", cor_ok
        if qtd > 0:
            return f"{qtd} lançamento" if qtd == 1 else f"{qtd} lançamentos", cor_muted
        return "quitado", cor_ok

    if pos == 4:
        return f"livres {_fmt(diff, privacy_hidden)}", cor_ok
    if pos == 6:
        return f"faltam {_fmt(diff, privacy_hidden)}", cor_muted
    return f"sobram {_fmt(diff, privacy_hidden)}", cor_muted


def build_seis_potes_card(
    *,
    potes: list[dict[str, Any]] | None = None,
    mes_label: str = "este mês",
    privacy_hidden: bool = False,
    is_dark: bool = True,
    tokens: dict[str, Any] | None = None,
    on_ajustar_metas: Callable | None = None,
    on_pote_click: Callable[[dict[str, Any]], Any] | None = None,
    col: dict[str, int] | None = None,
) -> ft.Container:
    """
    Card 'Seus 6 Potes' com grade interna limpa 2 colunas x 3 linhas.
    Preserva fielmente `gasto`, `previsto` e `qtd_transacoes` do motor dos 6 Potes.
    """
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    cor_link = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    lista = [p for p in (potes or []) if isinstance(p, dict)]

    celulas: list[ft.Control] = []
    for idx, pote in enumerate(lista[:6]):
        pos = int(pote.get("posicao") or (idx + 1))
        nome = str(pote.get("nome") or nome_pote_padrao(pos)).strip()
        gasto = max(0.0, _num(pote.get("gasto", 0.0)))
        limite = max(0.0, _num(pote.get("previsto", pote.get("limite", 0.0))))
        pct_meta = max(0.0, _num(pote.get("percentual", pote.get("pct_meta", 0.0))))

        if limite > 0.005:
            pct_usado = round((gasto / limite) * 100.0, 1)
        elif gasto > 0.005:
            pct_usado = 100.0
        else:
            pct_usado = 0.0

        cor_pote = cor_pote_adaptativa(
            posicao=pos,
            nome=nome,
            cor_salva=pote.get("cor"),
            is_dark=is_dark,
        )
        txt_status, cor_status = _status_curto_pote(
            pote, gasto, limite, privacy_hidden, is_dark, tk
        )

        celulas.append(
            ft.Container(
                col={"xs": 12, "sm": 6},
                border_radius=RADIUS_SM,
                padding=pad(v=2),
                ink=callable(on_pote_click),
                on_click=(lambda e, p=pote: _invocar(on_pote_click, p)) if callable(on_pote_click) else None,
                content=ft.Column(
                    spacing=6,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=GUTTER_SM,
                            controls=[
                                ft.Row(
                                    spacing=8,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    expand=True,
                                    controls=[
                                        ft.Container(
                                            width=10,
                                            height=10,
                                            border_radius=RADIUS_FULL,
                                            bgcolor=cor_pote,
                                        ),
                                        ft.Text(
                                            nome,
                                            size=13,
                                            weight=ft.FontWeight.W_600,
                                            color=tk["TEXT_PRIMARY"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                        ft.Text(
                                            f"{pct_meta:.0f}%",
                                            size=12,
                                            color=tk["TEXT_MUTED"],
                                        ),
                                    ],
                                ),
                                ft.Text(
                                    f"{pct_usado:.0f}%",
                                    size=13,
                                    weight=ft.FontWeight.BOLD,
                                    color=tk["ERROR"] if pct_usado > 100.5 else tk["TEXT_PRIMARY"],
                                ),
                            ],
                        ),
                        ft.Container(
                            height=8,
                            border_radius=RADIUS_FULL,
                            bgcolor=tk["SURFACE_ALT"],
                            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                            content=ft.ProgressBar(
                                value=_clamp01(pct_usado / 100.0),
                                color=tk["ERROR"] if pct_usado > 100.5 else cor_pote,
                                bgcolor=tk["SURFACE_ALT"],
                                bar_height=8,
                                border_radius=RADIUS_FULL,
                            ),
                        ),
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=GUTTER_SM,
                            controls=[
                                ft.Text(
                                    f"{_fmt(gasto, privacy_hidden)} de {_fmt(limite, privacy_hidden)}",
                                    size=12,
                                    color=tk["TEXT_MUTED"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    expand=True,
                                ),
                                ft.Text(
                                    txt_status,
                                    size=12,
                                    color=cor_status,
                                    max_lines=1,
                                ),
                            ],
                        ),
                    ],
                ),
            )
        )

    corpo_grade: ft.Control
    if not celulas:
        corpo_grade = ft.Container(
            padding=pad(v=24),
            alignment=ft.Alignment(0, 0),
            content=ft.Text(
                "Configure seus 6 Potes para acompanhar suas metas mensais.",
                size=12,
                color=tk["TEXT_MUTED"],
                text_align=ft.TextAlign.CENTER,
            ),
        )
    else:
        corpo_grade = ft.ResponsiveRow(
            columns=12,
            spacing=GUTTER_XL,
            run_spacing=GUTTER_LG,
            controls=celulas,
        )

    link_metas = ft.Container(
        ink=callable(on_ajustar_metas),
        border_radius=RADIUS_SM,
        padding=pad(h=4, v=2),
        on_click=(lambda e: _invocar(on_ajustar_metas, e)) if callable(on_ajustar_metas) else None,
        content=ft.Text(
            "Ajustar metas ›",
            size=12,
            weight=ft.FontWeight.W_500,
            color=cor_link,
        ),
    )

    return ft.Container(
        col=col or {"xs": 12, "lg": 7},
        bgcolor=tk["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tk["BORDER"]),
        shadow=_sombra_card(is_dark),
        padding=pad(all_=GUTTER_LG),
        content=ft.Column(
            spacing=GUTTER_LG,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=GUTTER_SM,
                    controls=[
                        ft.Row(
                            spacing=GUTTER_MD,
                            vertical_alignment=ft.CrossAxisAlignment.END,
                            expand=True,
                            controls=[
                                ft.Text(
                                    "Seus 6 Potes",
                                    size=15,
                                    weight=ft.FontWeight.W_600,
                                    color=tk["TEXT_PRIMARY"],
                                ),
                                ft.Text(
                                    f"quanto cada pote usou da meta de {str(mes_label or 'este mês').lower()}",
                                    size=12,
                                    color=tk["TEXT_MUTED"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    expand=True,
                                ),
                            ],
                        ),
                        link_metas,
                    ],
                ),
                corpo_grade,
            ],
        ),
    )


# =============================================================================
# 2. FAIXA 4 (DIREITA 5/12) — TRANSAÇÕES RECENTES
# =============================================================================
def _formatar_data_curta(data_raw: Any) -> str:
    s = str(data_raw or "").strip()
    if not s:
        return ""
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}/{s[5:7]}"
    return s[:5]


def build_transacoes_recentes_card(
    *,
    transacoes: list[dict[str, Any]] | None = None,
    max_itens: int = 5,
    privacy_hidden: bool = False,
    is_dark: bool = True,
    tokens: dict[str, Any] | None = None,
    on_ver_todas: Callable | None = None,
    on_transacao_click: Callable[[dict[str, Any]], Any] | None = None,
    col: dict[str, int] | None = None,
) -> ft.Container:
    """
    Card 'Transações Recentes' com até 5 lançamentos mais recentes, bolinha da
    categoria, data + conta/cartão e valor sinalizado (+R$ / -R$).
    """
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    cor_link = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    cor_entrada = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    itens = [t for t in (transacoes or []) if isinstance(t, dict)][: max(1, int(max_itens or 5))]

    linhas: list[ft.Control] = []
    if not itens:
        linhas.append(
            ft.Container(
                padding=pad(v=24, h=8),
                alignment=ft.Alignment(0, 0),
                content=ft.Text(
                    "Nenhuma transação registrada neste período.",
                    size=12,
                    color=tk["TEXT_MUTED"],
                    text_align=ft.TextAlign.CENTER,
                ),
            )
        )
    else:
        for idx, tx in enumerate(itens):
            if idx > 0:
                linhas.append(ft.Divider(height=1, thickness=1, color=tk["BORDER"]))

            titulo = str(tx.get("descricao") or tx.get("titulo") or tx.get("categoria_nome") or "Lançamento").strip()
            data_curta = _formatar_data_curta(tx.get("data_label") or tx.get("data"))
            origem = str(tx.get("conta_nome") or tx.get("cartao_nome") or tx.get("forma_movimentacao") or "").strip()
            subtitulo = " · ".join([p for p in (data_curta, origem) if p]) or "Lançamento"

            tipo = str(tx.get("tipo") or "Despesa").strip().lower()
            subtipo = str(tx.get("subtipo") or "").strip().lower()
            valor_abs = abs(_num(tx.get("valor", 0.0)))

            if tipo == "receita":
                sinal = "+"
                cor_val = cor_entrada
            elif "invest" in tipo or "invest" in subtipo or "transfer" in tipo or "aporte" in subtipo:
                sinal = "-"
                cor_val = tk["TEXT_PRIMARY"]
            else:
                sinal = "-"
                cor_val = tk["ERROR"]

            cat_nome = str(tx.get("categoria_nome") or tx.get("categoria") or titulo)
            cor_dot = cor_categoria_adaptativa(cat_nome, tx.get("categoria_cor") or tx.get("cor"), is_dark=is_dark)
            txt_valor = MASCARA_PRIVACIDADE if privacy_hidden else f"{sinal}{formatar_moeda(valor_abs)}"

            linhas.append(
                ft.Container(
                    padding=pad(v=10),
                    border_radius=RADIUS_SM,
                    ink=callable(on_transacao_click),
                    on_click=(lambda e, t=tx: _invocar(on_transacao_click, t)) if callable(on_transacao_click) else None,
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
                                        width=10,
                                        height=10,
                                        border_radius=RADIUS_FULL,
                                        bgcolor=cor_dot,
                                    ),
                                    ft.Column(
                                        spacing=2,
                                        expand=True,
                                        controls=[
                                            ft.Text(
                                                titulo,
                                                size=13,
                                                weight=ft.FontWeight.W_600,
                                                color=tk["TEXT_PRIMARY"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            ft.Text(
                                                subtitulo,
                                                size=12,
                                                color=tk["TEXT_MUTED"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Text(
                                txt_valor,
                                size=13,
                                weight=ft.FontWeight.W_600,
                                color=cor_val,
                                max_lines=1,
                            ),
                        ],
                    ),
                )
            )

    link_ver_todas = ft.Container(
        ink=callable(on_ver_todas),
        border_radius=RADIUS_SM,
        padding=pad(h=4, v=2),
        on_click=(lambda e: _invocar(on_ver_todas, e)) if callable(on_ver_todas) else None,
        content=ft.Text(
            "Ver todas ›",
            size=12,
            weight=ft.FontWeight.W_500,
            color=cor_link,
        ),
    )

    return ft.Container(
        col=col or {"xs": 12, "lg": 5},
        bgcolor=tk["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tk["BORDER"]),
        shadow=_sombra_card(is_dark),
        padding=pad(all_=GUTTER_LG),
        content=ft.Column(
            spacing=GUTTER_MD,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=GUTTER_SM,
                    controls=[
                        ft.Text(
                            "Transações Recentes",
                            size=15,
                            weight=ft.FontWeight.W_600,
                            color=tk["TEXT_PRIMARY"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            expand=True,
                        ),
                        link_ver_todas,
                    ],
                ),
                ft.Column(spacing=0, controls=linhas),
            ],
        ),
    )


def build_desktop_estrategico_row(
    *,
    potes_card: ft.Control,
    transacoes_card: ft.Control,
) -> ft.ResponsiveRow:
    """Agrupa Seus 6 Potes (7/12) e Transações Recentes (5/12) na Faixa 4."""
    return ft.ResponsiveRow(
        columns=12,
        spacing=GUTTER_LG,
        run_spacing=GUTTER_LG,
        controls=[potes_card, transacoes_card],
    )


# =============================================================================
# 3. FAIXA 5 (12/12) — HISTÓRICO FINANCEIRO ([3M] | [6M] | [1A])
# =============================================================================
_PERIODOS_QTD = {"3M": 3, "6M": 6, "1A": 12}


def build_historico_financeiro_card(
    *,
    historico_meses: list[dict[str, Any]] | None = None,
    historico_por_periodo: dict[str, list[dict[str, Any]]] | None = None,
    periodo_inicial: str = "6M",
    max_bar_height: int = 128,
    privacy_hidden: bool = False,
    is_dark: bool = True,
    tokens: dict[str, Any] | None = None,
    on_periodo_change: Callable[[str], Any] | None = None,
) -> ft.Container:
    """
    Card 'Histórico Financeiro' (12/12) com seletor segmentado [3M] | [6M] | [1A]
    e gráfico de barras verticais agrupadas (Entrada / Saída) com alturas finitas
    sanitizadas e tooltips por mês.
    Expõe: `.periodo_ativo`, `.meses_visiveis`, `.set_periodo(periodo)`.
    """
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    base_meses = [m for m in (historico_meses or []) if isinstance(m, dict)]
    por_periodo = historico_por_periodo if isinstance(historico_por_periodo, dict) else {}
    max_h = max(40, int(max_bar_height or 128))

    p_init = str(periodo_inicial or "6M").upper()
    if p_init not in _PERIODOS_QTD:
        p_init = "6M"
    estado = {"periodo": p_init}

    btns: dict[str, ft.Container] = {
        chave: ft.Container(border_radius=RADIUS_FULL, padding=pad(h=12, v=4), ink=True)
        for chave in ("3M", "6M", "1A")
    }
    chart_host = ft.Container(
        height=max_h + 44,
        border=ft.Border.only(bottom=ft.BorderSide(1, tk["BORDER"])),
        padding=pad(top=12, bottom=8),
    )

    card = ft.Container(
        bgcolor=tk["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tk["BORDER"]),
        shadow=_sombra_card(is_dark),
        padding=pad(all_=GUTTER_LG),
    )

    def _obter_meses(periodo: str) -> list[dict[str, Any]]:
        if periodo in por_periodo and isinstance(por_periodo[periodo], list):
            return [m for m in por_periodo[periodo] if isinstance(m, dict)]
        qtd = _PERIODOS_QTD.get(periodo, 6)
        return base_meses[-qtd:] if base_meses else []

    def _altura_barra(val: float, max_val: float) -> int:
        if max_val <= 0.005 or val <= 0.005:
            return 4
        return max(4, min(max_h, int(round((val / max_val) * max_h))))

    def _render_periodo(notificar: bool = False) -> None:
        periodo = estado["periodo"]
        for chave, btn in btns.items():
            ativo = chave == periodo
            btn.bgcolor = tk["PRIMARY"] if ativo else ft.Colors.TRANSPARENT
            btn.content = ft.Text(
                chave,
                size=11,
                weight=ft.FontWeight.W_600,
                color=tk["ON_PRIMARY"] if ativo else tk["TEXT_MUTED"],
            )

        meses = _obter_meses(periodo)
        if not meses:
            chart_host.content = ft.Container(
                alignment=ft.Alignment(0, 0),
                content=ft.Text(
                    "Sem histórico mensal disponível para o período selecionado.",
                    size=12,
                    color=tk["TEXT_MUTED"],
                ),
            )
        else:
            valores_pico = [
                max(
                    0.0,
                    _num(m.get("entradas", m.get("receitas", 0.0))),
                    _num(m.get("saidas", m.get("despesas", 0.0))),
                )
                for m in meses
            ]
            max_val = max(valores_pico) if valores_pico else 0.0
            largura_barra = 12 if len(meses) >= 10 else 16

            colunas: list[ft.Control] = []
            for idx, m in enumerate(meses):
                rotulo = str(m.get("label") or m.get("mes") or f"M{idx + 1}")
                ent = max(0.0, _num(m.get("entradas", m.get("receitas", 0.0))))
                sai = max(0.0, _num(m.get("saidas", m.get("despesas", 0.0))))
                saldo = ent - sai

                h_ent = _altura_barra(ent, max_val)
                h_sai = _altura_barra(sai, max_val)

                tip = (
                    f"{rotulo}\n"
                    f"Entrada: {_fmt(ent, privacy_hidden)}\n"
                    f"Saída: {_fmt(sai, privacy_hidden)}\n"
                    f"Saldo: {_fmt(saldo, privacy_hidden)}"
                )
                eh_ultimo = idx == len(meses) - 1

                colunas.append(
                    ft.Container(
                        expand=1,
                        tooltip=tip,
                        alignment=ft.Alignment(0, 1),
                        content=ft.Column(
                            spacing=8,
                            alignment=ft.MainAxisAlignment.END,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Row(
                                    spacing=4,
                                    tight=True,
                                    vertical_alignment=ft.CrossAxisAlignment.END,
                                    controls=[
                                        ft.Container(
                                            width=largura_barra,
                                            height=h_ent,
                                            bgcolor=tk["PRIMARY"] if ent > 0.005 else tk["SURFACE_ALT"],
                                            border_radius=ft.BorderRadius.only(top_left=4, top_right=4),
                                            tooltip=tip,
                                        ),
                                        ft.Container(
                                            width=largura_barra,
                                            height=h_sai,
                                            bgcolor=tk["ERROR"] if sai > 0.005 else tk["SURFACE_ALT"],
                                            border_radius=ft.BorderRadius.only(top_left=4, top_right=4),
                                            tooltip=tip,
                                        ),
                                    ],
                                ),
                                ft.Text(
                                    rotulo,
                                    size=11,
                                    weight=ft.FontWeight.W_600 if eh_ultimo else ft.FontWeight.W_500,
                                    color=tk["TEXT_PRIMARY"] if eh_ultimo else tk["TEXT_MUTED"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    )
                )

            chart_host.content = ft.Row(
                spacing=GUTTER_SM,
                vertical_alignment=ft.CrossAxisAlignment.END,
                controls=colunas,
            )

        card.periodo_ativo = periodo
        card.meses_visiveis = meses
        if notificar:
            _invocar(on_periodo_change, periodo)
        _safe_update(card)

    def set_periodo(novo: str) -> None:
        chave = str(novo or "6M").upper()
        if chave not in _PERIODOS_QTD:
            chave = "6M"
        estado["periodo"] = chave
        _render_periodo(notificar=True)

    for chave, btn in btns.items():
        btn.on_click = lambda e, c=chave: set_periodo(c)

    seletor = ft.Container(
        bgcolor=tk["SURFACE_ALT"],
        border_radius=RADIUS_FULL,
        border=borda(1, tk["BORDER"]),
        padding=pad(all_=2),
        content=ft.Row(spacing=2, tight=True, controls=[btns["3M"], btns["6M"], btns["1A"]]),
    )

    legenda = ft.Row(
        alignment=ft.MainAxisAlignment.CENTER,
        spacing=GUTTER_LG,
        controls=[
            ft.Row(
                spacing=6,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(width=10, height=10, border_radius=3, bgcolor=tk["PRIMARY"]),
                    ft.Text("Entrada", size=12, weight=ft.FontWeight.W_500, color=tk["TEXT_MUTED"]),
                ],
            ),
            ft.Row(
                spacing=6,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(width=10, height=10, border_radius=3, bgcolor=tk["ERROR"]),
                    ft.Text("Saída", size=12, weight=ft.FontWeight.W_500, color=tk["TEXT_MUTED"]),
                ],
            ),
        ],
    )

    card.content = ft.Column(
        spacing=GUTTER_LG,
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=GUTTER_SM,
                controls=[
                    ft.Column(
                        spacing=2,
                        expand=True,
                        controls=[
                            ft.Text(
                                "Histórico Financeiro",
                                size=15,
                                weight=ft.FontWeight.W_600,
                                color=tk["TEXT_PRIMARY"],
                            ),
                            ft.Text(
                                "Comparativo mensal de entradas e saídas",
                                size=12,
                                color=tk["TEXT_MUTED"],
                            ),
                        ],
                    ),
                    seletor,
                ],
            ),
            chart_host,
            legenda,
        ],
    )

    card.set_periodo = set_periodo
    _render_periodo(notificar=False)
    return card


# =============================================================================
# 4. RODAPÉ DISCRETO — GERENCIAR TELA INICIAL
# =============================================================================
def build_desktop_footer(
    on_gerenciar_click: Callable | None = None,
    tokens: dict[str, Any] | None = None,
    *,
    is_dark: bool = True,
) -> ft.Container:
    """Rodapé discreto centralizado com botão 'Gerenciar tela inicial'."""
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    return ft.Container(
        padding=pad(v=GUTTER_SM),
        alignment=ft.Alignment(0, 0),
        content=ft.Container(
            bgcolor=tk["SURFACE"],
            border_radius=RADIUS_MD,
            border=borda(1, tk["BORDER"]),
            padding=pad(h=16, v=8),
            ink=True,
            on_click=(lambda e: _invocar(on_gerenciar_click, e)) if callable(on_gerenciar_click) else None,
            content=ft.Row(
                spacing=8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.TUNE, size=16, color=tk["TEXT_MUTED"]),
                    ft.Text(
                        "Gerenciar tela inicial",
                        size=12,
                        weight=ft.FontWeight.W_500,
                        color=tk["TEXT_MUTED"],
                    ),
                ],
            ),
        ),
    )
