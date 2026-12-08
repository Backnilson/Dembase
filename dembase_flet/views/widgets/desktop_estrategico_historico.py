"""
=============================================================================
DemBase v3 — views/widgets/desktop_estrategico_historico.py (Flet 1.0.1)
Cards Estratégicos, Transações Recentes, Histórico Financeiro e Rodapé Desktop:
  1. Card "Seus 6 Potes" (Faixa 4 esquerda 7/12 — grade 2x3 nivelada)
  2. Card "Transações Recentes" (Faixa 2 esquerda — com suporte a lista rolável
     de altura finita anti-Gray-Box)
  3. Card "Histórico Financeiro" (Faixa 5 12/12 — seletor [3M] | [6M] | [1A],
     hover vivo com tooltip + barra de inspeção colorida, clique com cursor
     pointer gravando `relatorio_filtro_inicial` e navegando para Relatórios)
  4. Rodapé Discreto: `build_desktop_footer(on_gerenciar_click, tokens)`
=============================================================================
"""
from __future__ import annotations

import math
import re
from typing import Any, Callable

import flet as ft

from core.constants import formatar_moeda, session_set
from core.loading import skeleton_box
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
    is_loading: bool = False,
    tokens: dict[str, Any] | None = None,
    on_ajustar_metas: Callable | None = None,
    on_pote_click: Callable[[dict[str, Any]], Any] | None = None,
    col: dict[str, int] | None = None,
    height: int | None = None,
    mostrar_rodape: bool = True,
) -> ft.Container:
    """
    Card 'Seus 6 Potes' com grade interna limpa 2 colunas x 3 linhas.
    Preserva fielmente `gasto`, `previsto` e `qtd_transacoes` do motor dos 6 Potes.
    Suporta `height` finito explícito para nivelamento exato com a coluna direita
    na Faixa 4 (Meta: Guardar + Caixa Livre / Prazeres).
    """
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    cor_link = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    lista = [p for p in (potes or []) if isinstance(p, dict)]
    altura_card = (
        max(240, int(height))
        if isinstance(height, (int, float)) and not isinstance(height, bool) and math.isfinite(height) and height > 0
        else None
    )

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
                padding=pad(v=4),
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
    if is_loading:
        celulas_sk = [
            ft.Container(
                col={"xs": 12, "sm": 6},
                border_radius=RADIUS_SM,
                padding=pad(v=4),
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
                                        skeleton_box(tk, width=10, height=10, border_radius=RADIUS_FULL, is_dark=is_dark),
                                        skeleton_box(tk, width=96, height=13, border_radius=RADIUS_SM, is_dark=is_dark),
                                    ],
                                ),
                                skeleton_box(tk, width=32, height=13, border_radius=RADIUS_SM, is_dark=is_dark),
                            ],
                        ),
                        skeleton_box(tk, height=8, border_radius=RADIUS_FULL, is_dark=is_dark),
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=GUTTER_SM,
                            controls=[
                                skeleton_box(tk, width=110, height=11, border_radius=RADIUS_SM, is_dark=is_dark),
                                skeleton_box(tk, width=68, height=11, border_radius=RADIUS_SM, is_dark=is_dark),
                            ],
                        ),
                    ],
                ),
            )
            for _ in range(6)
        ]
        corpo_grade = ft.ResponsiveRow(
            columns=12,
            spacing=GUTTER_XL,
            run_spacing=18,
            controls=celulas_sk,
        )
    elif not celulas:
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
            run_spacing=18,
            controls=celulas,
        )

    base_mes = round(sum(max(0.0, _num(p.get("previsto", p.get("limite", 0.0)))) for p in lista[:6]), 2)
    total_comprometido = round(sum(max(0.0, _num(p.get("gasto", 0.0))) for p in lista[:6]), 2)
    pct_comprometido = (total_comprometido / base_mes * 100.0) if base_mes > 0.005 else 0.0
    cor_comp = (
        tk["ERROR"]
        if pct_comprometido > 100.5
        else (tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"])
        if base_mes > 0.005
        else tk["TEXT_MUTED"]
    )

    rodape_potes = ft.Column(
        spacing=10,
        controls=[
            ft.Divider(height=1, thickness=1, color=tk["BORDER"]),
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=GUTTER_SM,
                controls=(
                    [
                        skeleton_box(tk, width=128, height=12, border_radius=RADIUS_SM, is_dark=is_dark),
                        skeleton_box(tk, width=148, height=12, border_radius=RADIUS_SM, is_dark=is_dark),
                    ]
                    if is_loading
                    else [
                        ft.Text(
                            f"Base do mês: {_fmt(base_mes, privacy_hidden)}",
                            size=12,
                            weight=ft.FontWeight.W_500,
                            color=tk["TEXT_MUTED"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        ft.Text(
                            f"Comprometido: {_fmt(total_comprometido, privacy_hidden)} ({pct_comprometido:.0f}%)",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=cor_comp,
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ]
                ),
            ),
        ],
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

    cabecalho_e_grade = ft.Column(
        spacing=18,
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
    )

    controles_card: list[ft.Control] = [cabecalho_e_grade]
    if mostrar_rodape:
        controles_card.append(rodape_potes)

    return ft.Container(
        col=col or {"xs": 12, "lg": 7},
        height=altura_card,
        bgcolor=tk["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tk["BORDER"]),
        shadow=_sombra_card(is_dark),
        padding=pad(h=GUTTER_LG, v=20),
        content=ft.Column(
            spacing=16,
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN if altura_card else ft.MainAxisAlignment.START,
            controls=controles_card,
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
    is_loading: bool = False,
    tokens: dict[str, Any] | None = None,
    on_ver_todas: Callable | None = None,
    on_transacao_click: Callable[[dict[str, Any]], Any] | None = None,
    col: dict[str, int] | None = None,
    list_height: int | None = None,
    height: int | None = None,
) -> ft.Container:
    """
    Card 'Transações Recentes' com lançamentos mais recentes, bolinha da
    categoria, data + conta/cartão e valor sinalizado (+R$ / -R$).
    Quando `list_height` é informado, usa container/coluna com altura finita
    e `scroll=ft.ScrollMode.AUTO` (100% Anti-Gray-Box).
    """
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    cor_link = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    cor_entrada = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    itens = [t for t in (transacoes or []) if isinstance(t, dict)][: max(1, int(max_itens or 5))]
    h_lista = (
        max(80, int(list_height))
        if isinstance(list_height, (int, float)) and not isinstance(list_height, bool) and math.isfinite(list_height) and list_height > 0
        else None
    )
    h_card = (
        max(160, int(height))
        if isinstance(height, (int, float)) and not isinstance(height, bool) and math.isfinite(height) and height > 0
        else None
    )

    linhas: list[ft.Control] = []
    if is_loading:
        for idx_sk in range(max(1, min(5, int(max_itens or 5)))):
            if idx_sk > 0:
                linhas.append(ft.Divider(height=1, thickness=1, color=tk["BORDER"]))
            linhas.append(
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
                                    skeleton_box(tk, width=10, height=10, border_radius=RADIUS_FULL, is_dark=is_dark),
                                    ft.Column(
                                        spacing=6,
                                        expand=True,
                                        controls=[
                                            skeleton_box(tk, width=132, height=12, border_radius=RADIUS_SM, is_dark=is_dark),
                                            skeleton_box(tk, width=92, height=10, border_radius=RADIUS_SM, is_dark=is_dark),
                                        ],
                                    ),
                                ],
                            ),
                            skeleton_box(tk, width=68, height=13, border_radius=RADIUS_SM, is_dark=is_dark),
                        ],
                    ),
                )
            )
    elif not itens:
        linhas.append(
            ft.Container(
                padding=pad(v=24, h=8),
                alignment=ft.Alignment(0, 0),
                content=ft.Text(
                    "Nenhuma movimentação realizada ainda neste período.",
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
            origem = str(
                tx.get("conta_nome")
                or tx.get("cartao_nome")
                or tx.get("conta_ou_cartao")
                or tx.get("forma_movimentacao")
                or ""
            ).strip()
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

    lista_ctrl: ft.Control
    if h_lista is not None:
        lista_ctrl = ft.Container(
            height=h_lista,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
            content=ft.Column(
                spacing=0,
                height=h_lista,
                scroll=ft.ScrollMode.AUTO,
                controls=linhas,
            ),
        )
    else:
        lista_ctrl = ft.Column(spacing=0, controls=linhas)

    return ft.Container(
        col=col or {"xs": 12, "lg": 5},
        height=h_card,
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
                lista_ctrl,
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

_MESES_ABREV_MAP = {
    "jan": 1,
    "fev": 2,
    "mar": 3,
    "abr": 4,
    "mai": 5,
    "jun": 6,
    "jul": 7,
    "ago": 8,
    "set": 9,
    "out": 10,
    "nov": 11,
    "dez": 12,
}


def _is_hover_enter(e: Any) -> bool:
    data = getattr(e, "data", None)
    if isinstance(data, bool):
        return data
    return str(data or "").strip().lower() == "true"


def _extrair_mes_ano_historico(item: dict[str, Any], rotulo: str) -> tuple[int | None, int | None]:
    """Extrai `(mes, ano)` de um item do histórico mensal com fallback pelo rótulo."""
    mes_val: int | None = None
    ano_val: int | None = None

    raw_mes = item.get("mes")
    if isinstance(raw_mes, (int, float)) and not isinstance(raw_mes, bool):
        m_int = int(raw_mes)
        if 1 <= m_int <= 12:
            mes_val = m_int
    elif isinstance(raw_mes, str) and raw_mes.strip().isdigit():
        m_int = int(raw_mes.strip())
        if 1 <= m_int <= 12:
            mes_val = m_int

    raw_ano = item.get("ano")
    if isinstance(raw_ano, (int, float)) and not isinstance(raw_ano, bool):
        a_int = int(raw_ano)
        if 0 < a_int < 100:
            a_int += 2000
        if 1900 <= a_int <= 2200:
            ano_val = a_int
    elif isinstance(raw_ano, str) and raw_ano.strip().isdigit():
        a_int = int(raw_ano.strip())
        if 0 < a_int < 100:
            a_int += 2000
        if 1900 <= a_int <= 2200:
            ano_val = a_int

    if mes_val is None or ano_val is None:
        s = str(rotulo or item.get("label") or "").strip().lower()
        m_slash = re.match(r"^([a-zç]{3,}|\d{1,2})\s*/\s*(\d{2,4})$", s)
        if m_slash:
            parte_m, parte_a = m_slash.group(1), m_slash.group(2)
            if mes_val is None:
                if parte_m.isdigit():
                    mi = int(parte_m)
                    if 1 <= mi <= 12:
                        mes_val = mi
                else:
                    mes_val = _MESES_ABREV_MAP.get(parte_m[:3])
            if ano_val is None:
                ai = int(parte_a)
                ano_val = ai + 2000 if ai < 100 else ai
        else:
            m_iso = re.match(r"^(\d{4})-(\d{1,2})", s)
            if m_iso:
                if ano_val is None:
                    ano_val = int(m_iso.group(1))
                if mes_val is None:
                    mi = int(m_iso.group(2))
                    if 1 <= mi <= 12:
                        mes_val = mi

    return mes_val, ano_val


def _abrir_relatorios_mes_historico(
    page: ft.Page | None,
    *,
    mes: int | None,
    ano: int | None,
    label: str | None = None,
) -> dict[str, Any] | None:
    """
    Grava `relatorio_filtro_inicial` em `page.session` seguindo o contrato oficial
    de `views.relatorios_view` e navega imediatamente para `/relatorios`.
    """
    if page is None or mes is None or ano is None:
        return None
    try:
        from views.relatorios_view import abrir_relatorios_com_filtro

        return abrir_relatorios_com_filtro(page, mes=int(mes), ano=int(ano), label=label)
    except Exception:
        payload: dict[str, Any] = {"mes": int(mes), "ano": int(ano)}
        if label:
            payload["label"] = str(label).strip()
        session_set(page, "relatorio_filtro_inicial", payload)
        try:
            from core.nav import navegar

            navegar(page, "/relatorios")
        except Exception:
            if hasattr(page, "navigate"):
                page.navigate("/relatorios")
        return payload


def build_historico_financeiro_card(
    *,
    historico_meses: list[dict[str, Any]] | None = None,
    historico_por_periodo: dict[str, list[dict[str, Any]]] | None = None,
    periodo_inicial: str = "6M",
    max_bar_height: int = 128,
    privacy_hidden: bool = False,
    is_dark: bool = True,
    is_loading: bool = False,
    tokens: dict[str, Any] | None = None,
    page: ft.Page | None = None,
    on_periodo_change: Callable[[str], Any] | None = None,
    on_mes_click: Callable[[dict[str, Any]], Any] | None = None,
) -> ft.Container:
    """
    Card 'Histórico Financeiro' (12/12) com seletor segmentado [3M] | [6M] | [1A],
    gráfico de barras verticais agrupadas (Entrada / Saída) com alturas finitas
    sanitizadas, hover vivo (realce + tooltip + badge dinâmico com Saldo verde/coral)
    e clique drill-down gravando `relatorio_filtro_inicial` e abrindo Relatórios.
    Expõe: `.periodo_ativo`, `.meses_visiveis`, `.set_periodo(periodo)`,
    `.mes_em_foco`, `.colunas_meses`.
    """
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    base_meses = [m for m in (historico_meses or []) if isinstance(m, dict)]
    por_periodo = historico_por_periodo if isinstance(historico_por_periodo, dict) else {}
    max_h = max(40, int(max_bar_height or 128))
    cor_positivo = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    cor_negativo = tk["ERROR"]
    cor_hover_bg = ft.Colors.with_opacity(0.08 if is_dark else 0.07, tk["PRIMARY"])
    cor_hover_borda = ft.Colors.with_opacity(0.32 if is_dark else 0.28, tk["PRIMARY"])

    p_init = str(periodo_inicial or "6M").upper()
    if p_init not in _PERIODOS_QTD:
        p_init = "6M"
    estado: dict[str, Any] = {"periodo": p_init, "hover": None}

    btns: dict[str, ft.Container] = {
        chave: ft.Container(border_radius=RADIUS_FULL, padding=pad(h=12, v=4), ink=True)
        for chave in ("3M", "6M", "1A")
    }

    # Faixa fixa de inspeção dinâmica (altura finita: zero salto de layout)
    dica_padrao_ctrl = ft.Text(
        "Passe o mouse sobre um mês para detalhar · Clique para abrir em Relatórios",
        size=11,
        color=tk["TEXT_MUTED"],
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    hover_info_host = ft.Container(
        height=28,
        border_radius=RADIUS_SM,
        bgcolor=tk["SURFACE_ALT"],
        border=borda(1, tk["BORDER"]),
        padding=pad(h=10, v=4),
        alignment=ft.Alignment(-1, 0),
        content=dica_padrao_ctrl,
    )

    chart_host = ft.Container(
        height=max_h + 52,
        border=ft.Border.only(bottom=ft.BorderSide(1, tk["BORDER"])),
        padding=pad(top=10, bottom=8),
    )

    card = ft.Container(
        bgcolor=tk["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tk["BORDER"]),
        shadow=_sombra_card(is_dark),
        padding=pad(all_=GUTTER_LG),
    )

    def _atualizar_barra_hover(info: dict[str, Any] | None) -> None:
        estado["hover"] = info
        card.mes_em_foco = info
        if not info:
            hover_info_host.bgcolor = tk["SURFACE_ALT"]
            hover_info_host.border = borda(1, tk["BORDER"])
            hover_info_host.content = dica_padrao_ctrl
        else:
            ent = _num(info.get("entradas", 0.0))
            sai = _num(info.get("saidas", 0.0))
            saldo = _num(info.get("saldo", ent - sai))
            sinal_saldo = "+" if saldo > 0.005 else ""
            cor_saldo = cor_negativo if saldo < -0.005 else cor_positivo
            txt_saldo = MASCARA_PRIVACIDADE if privacy_hidden else f"{sinal_saldo}{_fmt(saldo, False)}"

            hover_info_host.bgcolor = cor_hover_bg
            hover_info_host.border = borda(1, cor_hover_borda)
            hover_info_host.content = ft.Row(
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Row(
                        spacing=10,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        expand=True,
                        controls=[
                            ft.Text(
                                str(info.get("label") or ""),
                                size=12,
                                weight=ft.FontWeight.W_700,
                                color=tk["TEXT_PRIMARY"],
                                max_lines=1,
                            ),
                            ft.Text(
                                f"Entradas: {_fmt(ent, privacy_hidden)}",
                                size=11,
                                weight=ft.FontWeight.W_500,
                                color=cor_positivo,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                f"Saídas: {_fmt(sai, privacy_hidden)}",
                                size=11,
                                weight=ft.FontWeight.W_500,
                                color=cor_negativo,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                f"Saldo: {txt_saldo}",
                                size=11,
                                weight=ft.FontWeight.W_700,
                                color=cor_saldo,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                    ),
                    ft.Text(
                        "Abrir em Relatórios ›",
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=cor_positivo,
                        max_lines=1,
                    ),
                ],
            )
        _safe_update(hover_info_host)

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
        colunas_ref: list[ft.Control] = []
        estado["hover"] = None
        card.mes_em_foco = None

        if is_loading:
            hover_info_host.visible = False
            alturas_sk = [(72, 48), (88, 60), (64, 54), (96, 52), (76, 66), (84, 46)]
            colunas_sk: list[ft.Control] = []
            for h_a, h_b in alturas_sk:
                h1 = max(12, min(max_h, int(round(max_h * (h_a / 128.0)))))
                h2 = max(12, min(max_h, int(round(max_h * (h_b / 128.0)))))
                colunas_sk.append(
                    ft.Container(
                        expand=1,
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
                                        skeleton_box(tk, width=16, height=h1, border_radius=4, is_dark=is_dark),
                                        skeleton_box(tk, width=16, height=h2, border_radius=4, is_dark=is_dark),
                                    ],
                                ),
                                skeleton_box(tk, width=28, height=10, border_radius=4, is_dark=is_dark),
                            ],
                        ),
                    )
                )
            chart_host.content = ft.Row(
                spacing=GUTTER_SM,
                vertical_alignment=ft.CrossAxisAlignment.END,
                controls=colunas_sk,
            )
        elif not meses:
            hover_info_host.visible = False
            chart_host.content = ft.Container(
                alignment=ft.Alignment(0, 0),
                content=ft.Text(
                    "Sem histórico mensal disponível para o período selecionado.",
                    size=12,
                    color=tk["TEXT_MUTED"],
                ),
            )
        else:
            hover_info_host.visible = True
            hover_info_host.bgcolor = tk["SURFACE_ALT"]
            hover_info_host.border = borda(1, tk["BORDER"])
            hover_info_host.content = dica_padrao_ctrl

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
                saldo = round(ent - sai, 2)
                mes_num, ano_num = _extrair_mes_ano_historico(m, rotulo)

                h_ent = _altura_barra(ent, max_val)
                h_sai = _altura_barra(sai, max_val)

                sinal_saldo = "+" if saldo > 0.005 else ""
                txt_saldo_tip = MASCARA_PRIVACIDADE if privacy_hidden else f"{sinal_saldo}{_fmt(saldo, False)}"
                tip = (
                    f"{rotulo}\n"
                    f"Entradas: {_fmt(ent, privacy_hidden)}\n"
                    f"Saídas: {_fmt(sai, privacy_hidden)}\n"
                    f"Saldo: {txt_saldo_tip}"
                )
                eh_ultimo = idx == len(meses) - 1

                info_mes = {
                    "mes": mes_num,
                    "ano": ano_num,
                    "label": rotulo,
                    "entradas": ent,
                    "saidas": sai,
                    "saldo": saldo,
                }

                txt_rotulo = ft.Text(
                    rotulo,
                    size=11,
                    weight=ft.FontWeight.W_600 if eh_ultimo else ft.FontWeight.W_500,
                    color=tk["TEXT_PRIMARY"] if eh_ultimo else tk["TEXT_MUTED"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                )

                barra_ent = ft.Container(
                    width=largura_barra,
                    height=h_ent,
                    bgcolor=tk["PRIMARY"] if ent > 0.005 else tk["SURFACE_ALT"],
                    border_radius=ft.BorderRadius.only(top_left=4, top_right=4),
                    tooltip=tip,
                )
                barra_sai = ft.Container(
                    width=largura_barra,
                    height=h_sai,
                    bgcolor=tk["ERROR"] if sai > 0.005 else tk["SURFACE_ALT"],
                    border_radius=ft.BorderRadius.only(top_left=4, top_right=4),
                    tooltip=tip,
                )

                col_data_id = (
                    f"historico_mes_{ano_num}_{mes_num:02d}"
                    if mes_num is not None and ano_num is not None
                    else f"historico_mes_idx_{idx}"
                )

                col_container = ft.Container(
                    expand=1,
                    data=col_data_id,
                    tooltip=tip,
                    border_radius=RADIUS_SM,
                    padding=pad(h=4, v=4),
                    bgcolor=ft.Colors.TRANSPARENT,
                    border=borda(1, ft.Colors.TRANSPARENT),
                    ink=True,
                    alignment=ft.Alignment(0, 1),
                    content=ft.GestureDetector(
                        mouse_cursor=ft.MouseCursor.CLICK,
                        content=ft.Column(
                            spacing=6,
                            alignment=ft.MainAxisAlignment.END,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Row(
                                    spacing=4,
                                    tight=True,
                                    vertical_alignment=ft.CrossAxisAlignment.END,
                                    controls=[barra_ent, barra_sai],
                                ),
                                txt_rotulo,
                            ],
                        ),
                    ),
                )

                def _make_hover(
                    container_ref: ft.Container = col_container,
                    lbl_ref: ft.Text = txt_rotulo,
                    ultimo_flag: bool = eh_ultimo,
                    payload_ref: dict[str, Any] = info_mes,
                ) -> Callable[[Any], None]:
                    def _on_hover(e: Any) -> None:
                        ativo_h = _is_hover_enter(e)
                        if ativo_h:
                            container_ref.bgcolor = cor_hover_bg
                            container_ref.border = borda(1, cor_hover_borda)
                            lbl_ref.weight = ft.FontWeight.W_700
                            lbl_ref.color = tk["TEXT_PRIMARY"]
                            _atualizar_barra_hover(payload_ref)
                        else:
                            container_ref.bgcolor = ft.Colors.TRANSPARENT
                            container_ref.border = borda(1, ft.Colors.TRANSPARENT)
                            lbl_ref.weight = ft.FontWeight.W_600 if ultimo_flag else ft.FontWeight.W_500
                            lbl_ref.color = tk["TEXT_PRIMARY"] if ultimo_flag else tk["TEXT_MUTED"]
                            if estado.get("hover") is payload_ref:
                                _atualizar_barra_hover(None)
                        _safe_update(container_ref)

                    return _on_hover

                def _make_click(payload_ref: dict[str, Any] = info_mes) -> Callable[[Any], None]:
                    def _on_click(e: Any) -> None:
                        if callable(on_mes_click):
                            _invocar(on_mes_click, dict(payload_ref))
                            return
                        page_alvo = page or getattr(e, "page", None)
                        _abrir_relatorios_mes_historico(
                            page_alvo,
                            mes=payload_ref.get("mes"),
                            ano=payload_ref.get("ano"),
                            label=payload_ref.get("label"),
                        )

                    return _on_click

                col_container.on_hover = _make_hover()
                col_container.on_click = _make_click()
                colunas.append(col_container)
                colunas_ref.append(col_container)

            chart_host.content = ft.Row(
                spacing=GUTTER_SM,
                vertical_alignment=ft.CrossAxisAlignment.END,
                controls=colunas,
            )

        card.periodo_ativo = periodo
        card.meses_visiveis = meses
        card.colunas_meses = colunas_ref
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
        spacing=GUTTER_MD,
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
            hover_info_host,
            chart_host,
            legenda,
        ],
    )

    card.set_periodo = set_periodo
    card.hover_info_host = hover_info_host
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
