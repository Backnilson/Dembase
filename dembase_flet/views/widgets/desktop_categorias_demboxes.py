"""
=============================================================================
DemBase v3 — views/widgets/desktop_categorias_demboxes.py (Flet 1.0.1)
Faixa 3 do Dashboard Desktop (6/12 + 6/12):
  1. Card "Categorias do Mês":
     - Pílula segmentada interativa [Despesas] | [Receitas]
     - Donut Chart 100% nativo via flet.canvas.Canvas (Arc + Circle em Stack)
     - Top 5 categorias clicáveis com barra horizontal clamped [0.0, 1.0]
  2. Card "Meus DemBoxes":
     - Paginação clicável ‹ › de 3 em 3 + link "Gerenciar ›"
     - Faixa resumo 3 métricas (Guardado, Consumido, Compromissos)
     - Até 3 sub-cards com badge canônica do Pote (NUNCA "6 Potes"/"Pote Vinculado"),
       saldo negativo real preservado, barra clamped e botões + Abastecer / − Gastar
=============================================================================
"""
from __future__ import annotations

import math
from typing import Any, Callable

import flet as ft
import flet.canvas as cv

from core import theme as T
from core.constants import formatar_moeda
from core.loading import skeleton_box
from core.theme import (
    GUTTER_LG,
    GUTTER_MD,
    GUTTER_SM,
    RADIUS_FULL,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    borda,
    pad,
)
from core.periodo import obter_estado_periodo_atual
from core.theme_tokens import (
    cor_pote_adaptativa,
    nome_pote_padrao,
)
from views.relatorios_view import (
    abrir_relatorios_com_filtro,
    salvar_filtro_inicial_relatorio,
)
from views.widgets.desktop_kpi_strip import (
    MASCARA_PRIVACIDADE,
    resolver_tokens_desktop,
)

_ROTULOS_POTE_PROIBIDOS = {"6 potes", "pote vinculado", "pote", "sem pote"}

# Paleta oficial ordenada e de alto contraste (Dark e Light Mode) para Categorias do Mês:
# Azul (Moradia), Rosa/Magenta (Transporte), Âmbar/Laranja (Lazer & Viagens),
# Índigo (Educação & Carreira), Verde Esmeralda (Alimentação), Roxo, Ciano.
PALETA_CATEGORIAS_MES: tuple[str, ...] = (
    "#3B82F6",  # Azul
    "#EC4899",  # Rosa / Magenta
    "#F59E0B",  # Âmbar / Laranja
    "#6366F1",  # Índigo
    "#10B981",  # Verde Esmeralda
    "#A855F7",  # Roxo
    "#06B6D4",  # Ciano
)


def cor_categoria_mes(indice: int) -> str:
    """Retorna a cor oficial da paleta ordenada de Categorias do Mês."""
    return PALETA_CATEGORIAS_MES[max(0, int(indice)) % len(PALETA_CATEGORIAS_MES)]


def _extrair_local_xy(e: Any) -> tuple[float, float] | None:
    """Extrai coordenadas locais (x, y) de eventos de GestureDetector no Flet 1.0.1."""
    if e is None:
        return None
    pos = getattr(e, "local_position", None)
    if pos is not None:
        x = getattr(pos, "x", None)
        y = getattr(pos, "y", None)
        if x is not None and y is not None:
            return float(x), float(y)
    lx = getattr(e, "local_x", None)
    ly = getattr(e, "local_y", None)
    if lx is not None and ly is not None:
        return float(lx), float(ly)
    return None


def _eh_hover_ativo(e: Any) -> bool:
    """Normaliza o payload de on_hover do Flet 1.0.1 ('true'/True vs 'false'/False)."""
    if e is None:
        return False
    val = getattr(e, "data", e)
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() == "true"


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


def _normalizar_categorias(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, dict):
        itens = raw.get("categorias") or raw.get("itens") or raw.get("items") or []
    elif isinstance(raw, list):
        itens = raw
    else:
        itens = []
    out: list[dict[str, Any]] = []
    for item in itens:
        if not isinstance(item, dict):
            continue
        val = max(0.0, _num(item.get("total", item.get("valor", 0.0))))
        if val <= 0.0001:
            continue
        copia = dict(item)
        copia["_valor_norm"] = val
        out.append(copia)
    out.sort(key=lambda x: x["_valor_norm"], reverse=True)
    for idx, copia in enumerate(out):
        copia["_cor_resolvida"] = cor_categoria_mes(idx)
    return out


def _construir_donut_canvas(
    itens: list[dict[str, Any]],
    total: float,
    privacy_hidden: bool,
    is_dark: bool,
    tk: dict[str, str],
    tamanho: int = 176,
    espessura: int = 16,
    is_loading: bool = False,
    hover_idx: int | None = None,
    on_slice_hover: Callable[[int | None], Any] | None = None,
    on_slice_click: Callable[[int], Any] | None = None,
) -> ft.Control:
    """
    Constrói o Donut Chart 100% nativo em Flet 1.0.1 via `flet.canvas.Canvas`.
    Trata `total <= 0` desenhando apenas o anel neutro de fundo.
    Suporta destaque dinâmico por índice (`hover_idx`), atualização em tempo real
    do texto central e hit-test polar para hover/clique direto nas fatias.
    """
    dim = max(80, int(tamanho))
    stroke = max(6, int(espessura))
    cor_anel_fundo = tk["SURFACE_ALT"] if is_dark else tk["BORDER"]
    centro = dim / 2.0
    raio = (dim - stroke) / 2.0

    shapes: list[cv.Shape] = [
        cv.Circle(
            x=centro,
            y=centro,
            radius=raio,
            paint=ft.Paint(
                color=cor_anel_fundo,
                style=ft.PaintingStyle.STROKE,
                stroke_width=stroke,
            ),
        )
    ]

    fatias_meta: list[tuple[float, float, int]] = []
    cat_foco: dict[str, Any] | None = None
    cor_foco: str = tk["PRIMARY"]
    val_foco: float = 0.0
    pct_foco: float = 0.0

    if (not is_loading) and total > 0.005 and itens:
        angulo_atual = -math.pi / 2.0
        ang_rel_atual = 0.0
        for idx, item in enumerate(itens):
            val = max(0.0, _num(item.get("_valor_norm", item.get("total", item.get("valor", 0.0)))))
            if val <= 0.0001:
                continue
            frac = max(0.0, min(1.0, val / total))
            sweep = frac * 2.0 * math.pi
            if sweep <= 0.0001:
                continue
            cor_base = str(item.get("_cor_resolvida") or cor_categoria_mes(idx))
            em_foco = hover_idx is not None and hover_idx == idx
            if em_foco:
                cat_foco = item
                cor_foco = cor_base
                val_foco = val
                pct_foco = (val / total * 100.0) if total > 0.005 else 0.0
            cor_arc = (
                cor_base
                if (hover_idx is None or em_foco)
                else T.cor_com_opacidade(cor_base, 0.25 if is_dark else 0.28)
            )
            espessura_arc = (stroke + 3) if em_foco else stroke
            shapes.append(
                cv.Arc(
                    x=stroke / 2.0,
                    y=stroke / 2.0,
                    width=dim - stroke,
                    height=dim - stroke,
                    start_angle=angulo_atual,
                    sweep_angle=sweep,
                    use_center=False,
                    paint=ft.Paint(
                        color=cor_arc,
                        style=ft.PaintingStyle.STROKE,
                        stroke_width=espessura_arc,
                    ),
                )
            )
            fatias_meta.append((ang_rel_atual, ang_rel_atual + sweep, idx))
            angulo_atual += sweep
            ang_rel_atual += sweep

    canvas_ctrl = cv.Canvas(width=dim, height=dim, shapes=shapes)

    if is_loading:
        centro_controls: list[ft.Control] = [
            skeleton_box(tk, width=82, height=18, border_radius=RADIUS_SM, is_dark=is_dark),
            ft.Text(
                "Carregando...",
                size=11,
                color=tk["TEXT_MUTED"],
                max_lines=1,
                text_align=ft.TextAlign.CENTER,
            ),
        ]
    elif cat_foco is not None:
        nome_foco = str(cat_foco.get("nome") or cat_foco.get("categoria") or "Outros")
        pct_foco_txt = f"{pct_foco:.1f}%".replace(".", ",")
        centro_controls = [
            ft.Text(
                nome_foco,
                size=11,
                weight=ft.FontWeight.W_600,
                color=cor_foco,
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
                text_align=ft.TextAlign.CENTER,
            ),
            ft.Text(
                _fmt(val_foco, privacy_hidden),
                size=15,
                weight=ft.FontWeight.BOLD,
                color=tk["TEXT_PRIMARY"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
                text_align=ft.TextAlign.CENTER,
            ),
            ft.Text(
                pct_foco_txt,
                size=11,
                weight=ft.FontWeight.W_600,
                color=tk["TEXT_MUTED"],
                max_lines=1,
                text_align=ft.TextAlign.CENTER,
            ),
        ]
    else:
        centro_controls = [
            ft.Text(
                _fmt(total, privacy_hidden),
                size=17,
                weight=ft.FontWeight.BOLD,
                color=tk["TEXT_PRIMARY"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
                text_align=ft.TextAlign.CENTER,
            ),
            ft.Text(
                "total no mês",
                size=11,
                color=tk["TEXT_MUTED"],
                max_lines=1,
                text_align=ft.TextAlign.CENTER,
            ),
        ]

    centro_texto = ft.Container(
        width=dim,
        height=dim,
        alignment=ft.Alignment(0, 0),
        padding=pad(h=stroke + 6),
        content=ft.Column(
            spacing=2,
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            controls=centro_controls,
        ),
    )
    stack_donut = ft.Stack(width=dim, height=dim, controls=[canvas_ctrl, centro_texto])

    if is_loading or not fatias_meta or (not callable(on_slice_hover) and not callable(on_slice_click)):
        return stack_donut

    raio_min = max(0.0, raio - stroke / 2.0 - 4.0)
    raio_max = raio + stroke / 2.0 + 4.0

    def _hit_slice(e: Any) -> int | None:
        xy = _extrair_local_xy(e)
        if xy is None:
            return None
        dx = xy[0] - centro
        dy = xy[1] - centro
        dist = math.hypot(dx, dy)
        if dist < raio_min or dist > raio_max:
            return None
        ang = (math.atan2(dy, dx) + math.pi / 2.0) % (2.0 * math.pi)
        for ini_a, fim_a, idx_f in fatias_meta:
            if ini_a <= ang <= fim_a:
                return idx_f
        return None

    def _on_donut_hover(e: Any) -> None:
        if callable(on_slice_hover):
            alvo = _hit_slice(e)
            if alvo != hover_idx:
                on_slice_hover(alvo)

    def _on_donut_exit(_e: Any) -> None:
        if callable(on_slice_hover) and hover_idx is not None:
            on_slice_hover(None)

    def _on_donut_tap(e: Any) -> None:
        if callable(on_slice_click):
            alvo = _hit_slice(e)
            if alvo is not None:
                on_slice_click(alvo)

    return ft.GestureDetector(
        mouse_cursor=ft.MouseCursor.CLICK,
        on_hover=_on_donut_hover,
        on_exit=_on_donut_exit,
        on_tap_up=_on_donut_tap,
        content=stack_donut,
    )


# =============================================================================
# 1. CARD ESQUERDO — CATEGORIAS DO MÊS (DONUT + TOP 5)
# =============================================================================
def build_categorias_mes_card(
    *,
    categorias_despesas: Any = None,
    categorias_receitas: Any = None,
    total_despesas: float | None = None,
    total_receitas: float | None = None,
    modo_inicial: str = "despesas",
    top_n: int = 5,
    privacy_hidden: bool = False,
    is_dark: bool = True,
    is_loading: bool = False,
    tokens: dict[str, Any] | None = None,
    on_categoria_click: Callable | None = None,
    on_modo_change: Callable[[str], Any] | None = None,
    col: dict[str, int] | None = None,
    page: ft.Page | None = None,
    mes: int | None = None,
    ano: int | None = None,
) -> ft.Container:
    """
    Card 'Categorias do Mês' com alternância real [Despesas] | [Receitas],
    paleta nivelada de alto contraste (sincronizada entre Donut, legenda e barra),
    Gráfico Vivo (hover interativo atualizando o centro do Donut em tempo real)
    e drill-down clicável gravando `relatorio_filtro_inicial` em `page.session`.
    Expõe no controle retornado: `.modo_ativo`, `.total_ativo`,
    `.categorias_visiveis`, `.cores_categorias`, `.categoria_em_foco`,
    `.set_modo(modo)`, `.set_hover_categoria(idx)`.
    """
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    desp_norm = _normalizar_categorias(categorias_despesas)
    rec_norm = _normalizar_categorias(categorias_receitas)
    limite = max(1, int(top_n or 5))

    estado: dict[str, Any] = {
        "modo": "receitas" if str(modo_inicial).lower() == "receitas" else "despesas",
        "hover_idx": None,
        "itens_todos": [],
        "total_efetivo": 0.0,
    }

    btn_desp = ft.Container(border_radius=RADIUS_FULL, padding=pad(h=12, v=4), ink=True)
    btn_rec = ft.Container(border_radius=RADIUS_FULL, padding=pad(h=12, v=4), ink=True)
    donut_host = ft.Container(alignment=ft.Alignment(0, 0), padding=pad(v=4))
    lista_col = ft.Column(spacing=GUTTER_SM, controls=[])
    linhas_containers: list[tuple[ft.Container, str]] = []

    card = ft.Container(
        col=col or {"xs": 12, "lg": 6},
        bgcolor=tk["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tk["BORDER"]),
        shadow=_sombra_card(is_dark),
        padding=pad(all_=GUTTER_LG),
    )

    def _resolver_pagina(e: Any = None) -> ft.Page | None:
        if page is not None:
            return page
        if e is not None:
            pg_e = getattr(e, "page", None)
            if pg_e is not None:
                return pg_e
            ctrl_e = getattr(e, "control", None)
            if ctrl_e is not None and getattr(ctrl_e, "page", None) is not None:
                return ctrl_e.page
        return getattr(card, "page", None)

    def _disparar_click_categoria(cat: dict[str, Any], e: Any = None) -> None:
        modo_at = estado["modo"]
        tipo_norm = "receita" if modo_at == "receitas" else "despesa"
        cat_nome = str(cat.get("nome") or cat.get("categoria") or "Outros")
        cat_id = cat.get("categoria_id") or cat.get("id")
        pg = _resolver_pagina(e)

        mes_eff = mes
        ano_eff = ano
        if (mes_eff is None or ano_eff is None) and pg is not None:
            try:
                est_p = obter_estado_periodo_atual(pg)
                mes_eff = mes_eff if mes_eff is not None else est_p.get("mes")
                ano_eff = ano_eff if ano_eff is not None else est_p.get("ano")
            except Exception:
                pass

        if pg is not None:
            salvar_filtro_inicial_relatorio(
                pg,
                tipo=tipo_norm,
                categoria=cat_nome,
                categoria_id=str(cat_id) if cat_id else None,
                mes=mes_eff,
                ano=ano_eff,
            )

        if callable(on_categoria_click):
            try:
                on_categoria_click(cat, modo_at)
            except TypeError:
                _invocar(on_categoria_click, cat)
        elif pg is not None:
            abrir_relatorios_com_filtro(
                pg,
                tipo=tipo_norm,
                categoria=cat_nome,
                categoria_id=str(cat_id) if cat_id else None,
                mes=mes_eff,
                ano=ano_eff,
            )

    def _atualizar_visual_hover() -> None:
        h_idx = estado["hover_idx"]
        itens_todos = estado["itens_todos"]
        total_efetivo = estado["total_efetivo"]

        for idx_l, (linha_ctrl, cor_l) in enumerate(linhas_containers):
            ativo = h_idx is not None and idx_l == h_idx
            linha_ctrl.bgcolor = (
                T.cor_com_opacidade(cor_l, 0.13 if is_dark else 0.09)
                if ativo
                else ft.Colors.TRANSPARENT
            )
            linha_ctrl.border = (
                borda(1, T.cor_com_opacidade(cor_l, 0.35))
                if ativo
                else borda(1, ft.Colors.TRANSPARENT)
            )

        donut_host.content = _construir_donut_canvas(
            itens=itens_todos,
            total=total_efetivo,
            privacy_hidden=privacy_hidden,
            is_dark=is_dark,
            tk=tk,
            is_loading=is_loading,
            hover_idx=h_idx,
            on_slice_hover=set_hover_categoria,
            on_slice_click=lambda idx_s: (
                _disparar_click_categoria(itens_todos[idx_s])
                if 0 <= idx_s < len(itens_todos)
                else None
            ),
        )
        card.categoria_em_foco = (
            itens_todos[h_idx]
            if (h_idx is not None and 0 <= h_idx < len(itens_todos))
            else None
        )
        _safe_update(card)

    def set_hover_categoria(idx: int | None) -> None:
        itens_todos = estado["itens_todos"]
        novo = idx if (idx is not None and 0 <= int(idx) < len(itens_todos)) else None
        if novo == estado["hover_idx"]:
            return
        estado["hover_idx"] = novo
        _atualizar_visual_hover()

    def _render_modo(notificar: bool = False) -> None:
        modo = estado["modo"]
        eh_desp = modo == "despesas"
        estado["hover_idx"] = None

        btn_desp.bgcolor = tk["PRIMARY"] if eh_desp else ft.Colors.TRANSPARENT
        btn_desp.content = ft.Text(
            "Despesas",
            size=11,
            weight=ft.FontWeight.W_600,
            color=tk["ON_PRIMARY"] if eh_desp else tk["TEXT_MUTED"],
        )
        btn_rec.bgcolor = tk["PRIMARY"] if not eh_desp else ft.Colors.TRANSPARENT
        btn_rec.content = ft.Text(
            "Receitas",
            size=11,
            weight=ft.FontWeight.W_600,
            color=tk["ON_PRIMARY"] if not eh_desp else tk["TEXT_MUTED"],
        )

        itens_todos = desp_norm if eh_desp else rec_norm
        soma_itens = sum(x["_valor_norm"] for x in itens_todos)
        total_hint = total_despesas if eh_desp else total_receitas
        total_efetivo = (
            max(soma_itens, _num(total_hint))
            if total_hint is not None and _num(total_hint) > 0.005
            else soma_itens
        )

        estado["itens_todos"] = itens_todos
        estado["total_efetivo"] = total_efetivo

        top_itens = itens_todos[:limite]
        linhas_containers.clear()
        cores_mapa: dict[str, str] = {}

        if is_loading:
            lista_col.controls = [
                ft.Column(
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
                                        skeleton_box(tk, width=116, height=12, border_radius=RADIUS_SM, is_dark=is_dark),
                                    ],
                                ),
                                skeleton_box(tk, width=74, height=12, border_radius=RADIUS_SM, is_dark=is_dark),
                            ],
                        ),
                        skeleton_box(tk, height=6, border_radius=RADIUS_FULL, is_dark=is_dark),
                    ],
                )
                for _ in range(4)
            ]
        elif not top_itens:
            lista_col.controls = [
                ft.Container(
                    padding=pad(v=18, h=8),
                    alignment=ft.Alignment(0, 0),
                    content=ft.Text(
                        "Sem despesas categorizadas neste período."
                        if eh_desp
                        else "Sem receitas categorizadas neste período.",
                        size=12,
                        color=tk["TEXT_MUTED"],
                        text_align=ft.TextAlign.CENTER,
                    ),
                )
            ]
        else:
            linhas: list[ft.Control] = []
            for idx_cat, cat in enumerate(top_itens):
                nome = str(cat.get("nome") or cat.get("categoria") or "Outros")
                val = cat["_valor_norm"]
                pct = (val / total_efetivo * 100.0) if total_efetivo > 0.005 else 0.0
                cor = str(cat.get("_cor_resolvida") or cor_categoria_mes(idx_cat))
                cores_mapa[nome] = cor
                pct_txt = f"{pct:.1f}%".replace(".", ",")
                valor_pct_txt = f"{_fmt(val, privacy_hidden)} · {pct_txt}"

                def _on_linha_hover(e: Any, idx_h: int = idx_cat) -> None:
                    if _eh_hover_ativo(e):
                        set_hover_categoria(idx_h)
                    elif estado["hover_idx"] == idx_h:
                        set_hover_categoria(None)

                linha_ctrl = ft.Container(
                    border_radius=RADIUS_SM,
                    border=borda(1, ft.Colors.TRANSPARENT),
                    bgcolor=ft.Colors.TRANSPARENT,
                    padding=pad(h=6, v=4),
                    ink=True,
                    on_hover=_on_linha_hover,
                    on_click=lambda e, c=cat: _disparar_click_categoria(c, e),
                    tooltip=f"Filtrar {nome} em Relatórios",
                    content=ft.Column(
                        spacing=5,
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
                                                bgcolor=cor,
                                            ),
                                            ft.Text(
                                                nome,
                                                size=13,
                                                color=tk["TEXT_PRIMARY"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                                expand=True,
                                            ),
                                        ],
                                    ),
                                    ft.Text(
                                        valor_pct_txt,
                                        size=13,
                                        color=tk["TEXT_PRIMARY"],
                                        max_lines=1,
                                    ),
                                ],
                            ),
                            ft.Container(
                                height=6,
                                border_radius=RADIUS_FULL,
                                bgcolor=tk["SURFACE_ALT"],
                                clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                                content=ft.ProgressBar(
                                    value=_clamp01(pct / 100.0),
                                    color=cor,
                                    bgcolor=tk["SURFACE_ALT"],
                                    bar_height=6,
                                    border_radius=RADIUS_FULL,
                                ),
                            ),
                        ],
                    ),
                )
                linhas_containers.append((linha_ctrl, cor))
                linhas.append(
                    ft.GestureDetector(
                        mouse_cursor=ft.MouseCursor.CLICK,
                        content=linha_ctrl,
                    )
                )
            lista_col.controls = linhas

        donut_host.content = _construir_donut_canvas(
            itens=itens_todos,
            total=total_efetivo,
            privacy_hidden=privacy_hidden,
            is_dark=is_dark,
            tk=tk,
            is_loading=is_loading,
            hover_idx=None,
            on_slice_hover=set_hover_categoria,
            on_slice_click=lambda idx_s: (
                _disparar_click_categoria(itens_todos[idx_s])
                if 0 <= idx_s < len(itens_todos)
                else None
            ),
        )

        card.modo_ativo = modo
        card.total_ativo = round(total_efetivo, 2)
        card.categorias_visiveis = top_itens
        card.cores_categorias = cores_mapa
        card.categoria_em_foco = None
        if notificar:
            _invocar(on_modo_change, modo)
        _safe_update(card)

    def set_modo(novo_modo: str) -> None:
        estado["modo"] = "receitas" if str(novo_modo).lower() == "receitas" else "despesas"
        _render_modo(notificar=True)

    btn_desp.on_click = lambda e: set_modo("despesas")
    btn_rec.on_click = lambda e: set_modo("receitas")

    seletor = ft.Container(
        bgcolor=tk["SURFACE_ALT"],
        border_radius=RADIUS_FULL,
        border=borda(1, tk["BORDER"]),
        padding=pad(all_=2),
        content=ft.Row(spacing=2, tight=True, controls=[btn_desp, btn_rec]),
    )

    card.content = ft.Column(
        spacing=GUTTER_LG,
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=GUTTER_SM,
                controls=[
                    ft.Text(
                        "Categorias do Mês",
                        size=15,
                        weight=ft.FontWeight.W_600,
                        color=tk["TEXT_PRIMARY"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                    seletor,
                ],
            ),
            donut_host,
            lista_col,
        ],
    )

    card.set_modo = set_modo
    card.set_hover_categoria = set_hover_categoria
    _render_modo(notificar=False)
    return card


# =============================================================================
# 2. CARD DIREITO — MEUS DEMBOXES (PAGINADO 3 EM 3)
# =============================================================================
def _resolver_nome_pote_canonico(box: dict[str, Any]) -> str:
    """
    Resolve a badge canônica do Pote Financeiro.
    NUNCA retorna '6 Potes' ou 'Pote Vinculado'.
    """
    nome_raw = str(box.get("pote_nome") or box.get("nome_pote") or "").strip()
    if nome_raw and nome_raw.lower() not in _ROTULOS_POTE_PROIBIDOS:
        return nome_raw
    pos = box.get("pote_posicao") or box.get("posicao_pote") or box.get("pote_numero")
    try:
        if pos is not None and int(pos) in (1, 2, 3, 4, 5, 6):
            return nome_pote_padrao(int(pos))
    except Exception:
        pass
    return ""


def _resolver_icone_dembox(box: dict[str, Any], cor: str) -> ft.Control:
    ic = str(box.get("icone") or box.get("emoji") or "").strip()
    if ic and len(ic) <= 8 and ord(ic[0]) > 127:
        return ft.Text(ic, size=16)
    mapa = {
        "two_wheeler": ft.Icons.TWO_WHEELER_ROUNDED,
        "home": ft.Icons.HOME_OUTLINED,
        "person": ft.Icons.PERSON_OUTLINED,
        "directions_car": ft.Icons.DIRECTIONS_CAR_OUTLINED,
        "flight": ft.Icons.FLIGHT_OUTLINED,
        "savings": ft.Icons.SAVINGS_OUTLINED,
        "inventory_2": ft.Icons.INVENTORY_2_OUTLINED,
    }
    chave = ic.lower().replace("-", "_").replace(" ", "_")
    return ft.Icon(mapa.get(chave, ft.Icons.SAVINGS_OUTLINED), size=16, color=cor)


def build_meus_demboxes_card(
    *,
    demboxes: list[dict[str, Any]] | None = None,
    guardado_total: float | None = None,
    consumido_total: float | None = None,
    compromissos_total: float | None = None,
    page_size: int = 3,
    pagina_inicial: int = 0,
    privacy_hidden: bool = False,
    is_dark: bool = True,
    is_loading: bool = False,
    tokens: dict[str, Any] | None = None,
    on_gerenciar_demboxes: Callable | None = None,
    on_abastecer: Callable[[dict[str, Any]], Any] | None = None,
    on_gastar: Callable[[dict[str, Any]], Any] | None = None,
    on_box_click: Callable[[dict[str, Any]], Any] | None = None,
    col: dict[str, int] | None = None,
) -> ft.Container:
    """
    Card 'Meus DemBoxes' com resumo de 3 métricas, paginação real ‹ › (de 3 em 3),
    badges canônicas de Pote, preservação de saldo negativo real e ações
    '+ Abastecer' e '− Gastar'.
    Expõe: `.pagina_atual`, `.total_paginas`, `.itens_pagina`, `.next_page()`,
    `.prev_page()`, `.set_page(idx)`.
    """
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    boxes = [b for b in (demboxes or []) if isinstance(b, dict)]
    por_pagina = max(1, int(page_size or 3))
    total_pags = max(1, math.ceil(len(boxes) / por_pagina))

    v_guardado = (
        _num(guardado_total)
        if guardado_total is not None
        else sum(_num(b.get("saldo_atual", b.get("valor_atual", 0.0))) for b in boxes)
    )
    v_consumido = (
        _num(consumido_total)
        if consumido_total is not None
        else sum(max(0.0, _num(b.get("total_gasto", b.get("consumido", 0.0)))) for b in boxes)
    )
    v_compromissos = (
        _num(compromissos_total)
        if compromissos_total is not None
        else sum(max(0.0, _num(b.get("compromissos", b.get("comprometido", 0.0)))) for b in boxes)
    )

    cor_link = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    cor_guardado = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    cor_subcard_bg = tk["SURFACE_ALT"] if is_dark else tk["BG"]
    cor_trilho = tk["BG"] if is_dark else tk["BORDER"]

    estado = {"pagina": max(0, min(total_pags - 1, int(pagina_inicial or 0)))}

    lista_col = ft.Column(spacing=GUTTER_MD, controls=[])
    txt_pag = ft.Text("", size=11, color=tk["TEXT_MUTED"])

    card = ft.Container(
        col=col or {"xs": 12, "lg": 6},
        bgcolor=tk["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tk["BORDER"]),
        shadow=_sombra_card(is_dark),
        padding=pad(all_=GUTTER_LG),
    )

    def _construir_subcard(box: dict[str, Any]) -> ft.Container:
        nome = str(box.get("nome") or "DemBox").strip()
        saldo_atual = _num(box.get("saldo_atual", box.get("valor_atual", 0.0)))
        meta = max(0.0, _num(box.get("meta_mensal", box.get("meta", box.get("valor_meta", 0.0)))))
        consumido = max(0.0, _num(box.get("total_gasto", box.get("consumido", 0.0))))
        sobra_box = box.get("sobra_disponivel")
        nome_pote = _resolver_nome_pote_canonico(box)
        cor_box = cor_pote_adaptativa(
            posicao=box.get("pote_posicao"),
            nome=nome_pote or nome,
            cor_salva=box.get("cor"),
            is_dark=is_dark,
        )

        # Percentual e status
        if meta > 0.005:
            pct = (max(0.0, saldo_atual) / meta) * 100.0
        elif saldo_atual > 0.005:
            pct = 100.0
        else:
            pct = 0.0

        status_custom = str(box.get("status_badge") or "").strip()
        if status_custom:
            badge_status_txt = status_custom
        elif saldo_atual < -0.005:
            badge_status_txt = "Negativo"
        elif meta > 0.005 and saldo_atual >= meta - 0.005:
            badge_status_txt = "100%"
        elif bool(box.get("coberto", False)):
            badge_status_txt = "Coberto"
        else:
            badge_status_txt = ""

        # Resumo rodapé
        resumo_custom = str(box.get("resumo_rodape") or "").strip()
        if resumo_custom:
            txt_rodape = resumo_custom
        elif saldo_atual < -0.005:
            txt_rodape = f"Saldo negativo: {_fmt(saldo_atual, privacy_hidden)}"
        elif consumido > 0.005:
            if sobra_box is not None:
                txt_rodape = f"Consumido: {_fmt(consumido, privacy_hidden)} · Sobra {_fmt(sobra_box, privacy_hidden)}"
            else:
                txt_rodape = f"Consumido: {_fmt(consumido, privacy_hidden)}"
        elif meta > 0.005 and saldo_atual >= meta - 0.005:
            txt_rodape = "Ciclo mensal coberto"
        elif meta > 0.005:
            falta = max(0.0, meta - saldo_atual)
            txt_rodape = f"Falta {_fmt(falta, privacy_hidden)} ({pct:.0f}%)"
        else:
            txt_rodape = f"Saldo atual: {_fmt(saldo_atual, privacy_hidden)}"

        # Badges (sempre respeitando a proibição de "6 Potes"/"Pote Vinculado")
        header_esq: list[ft.Control] = [
            ft.Container(
                width=32,
                height=32,
                border_radius=RADIUS_SM,
                bgcolor=T.cor_com_opacidade(cor_box, 0.16),
                alignment=ft.Alignment(0, 0),
                content=_resolver_icone_dembox(box, cor_box),
            ),
            ft.Text(
                nome,
                size=14,
                weight=ft.FontWeight.W_600,
                color=tk["TEXT_PRIMARY"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
        ]
        if nome_pote:
            header_esq.append(
                ft.Container(
                    bgcolor=tk["SURFACE"] if is_dark else tk["SURFACE"],
                    border=borda(1, tk["BORDER"]),
                    border_radius=RADIUS_FULL,
                    padding=pad(h=8, v=2),
                    content=ft.Text(
                        nome_pote,
                        size=10,
                        weight=ft.FontWeight.W_600,
                        color=tk["TEXT_MUTED"],
                        max_lines=1,
                    ),
                )
            )
        if badge_status_txt:
            eh_neg = saldo_atual < -0.005
            header_esq.append(
                ft.Container(
                    bgcolor=tk["ERROR_CONTAINER"] if eh_neg else tk["PRIMARY_CONTAINER"],
                    border_radius=RADIUS_FULL,
                    padding=pad(h=8, v=2),
                    content=ft.Text(
                        badge_status_txt,
                        size=10,
                        weight=ft.FontWeight.W_600,
                        color=tk["ON_ERROR_CONTAINER"] if eh_neg else tk["ON_PRIMARY_CONTAINER"],
                        max_lines=1,
                    ),
                )
            )

        # Valor à direita preserva saldo negativo real (ex: -R$ 74,00)
        cor_valor_dir = (
            tk["ERROR"]
            if (not privacy_hidden and saldo_atual < -0.005)
            else (cor_guardado if (meta > 0.005 and saldo_atual >= meta - 0.005) else tk["TEXT_PRIMARY"])
        )
        txt_valor_dir = (
            f"{_fmt(saldo_atual, privacy_hidden)} de {_fmt(meta, privacy_hidden)}"
            if meta > 0.005
            else _fmt(saldo_atual, privacy_hidden)
        )

        # Mini-botões funcionais + Abastecer / − Gastar
        acoes: list[ft.Control] = []
        if callable(on_abastecer) or box.get("mostrar_acoes", True):
            acoes.append(
                ft.Container(
                    bgcolor=tk["PRIMARY_CONTAINER"],
                    border_radius=RADIUS_SM,
                    padding=pad(h=10, v=4),
                    ink=True,
                    on_click=(lambda e, b=box: _invocar(on_abastecer, b)) if callable(on_abastecer) else None,
                    content=ft.Text(
                        "+ Abastecer",
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=tk["ON_PRIMARY_CONTAINER"],
                    ),
                )
            )
        if callable(on_gastar) or box.get("mostrar_acoes", True):
            acoes.append(
                ft.Container(
                    bgcolor=tk["SURFACE"],
                    border=borda(1, tk["BORDER"]),
                    border_radius=RADIUS_SM,
                    padding=pad(h=10, v=4),
                    ink=True,
                    on_click=(lambda e, b=box: _invocar(on_gastar, b)) if callable(on_gastar) else None,
                    content=ft.Text(
                        "− Gastar",
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=tk["TEXT_MUTED"],
                    ),
                )
            )

        cor_rodape = (
            tk["ERROR"]
            if (not privacy_hidden and saldo_atual < -0.005)
            else (cor_guardado if txt_rodape == "Ciclo mensal coberto" else tk["TEXT_MUTED"])
        )

        return ft.Container(
            bgcolor=cor_subcard_bg,
            border_radius=RADIUS_MD,
            border=borda(1, tk["BORDER"]),
            padding=pad(all_=GUTTER_MD),
            ink=callable(on_box_click),
            on_click=(lambda e, b=box: _invocar(on_box_click, b)) if callable(on_box_click) else None,
            content=ft.Column(
                spacing=GUTTER_SM,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=GUTTER_SM,
                        controls=[
                            ft.Row(
                                spacing=6,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                expand=True,
                                controls=header_esq,
                            ),
                            ft.Text(
                                txt_valor_dir,
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=cor_valor_dir,
                                max_lines=1,
                            ),
                        ],
                    ),
                    ft.Container(
                        height=8,
                        border_radius=RADIUS_FULL,
                        bgcolor=cor_trilho,
                        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                        content=ft.ProgressBar(
                            value=_clamp01(pct / 100.0),
                            color=tk["ERROR"] if saldo_atual < -0.005 else cor_box,
                            bgcolor=cor_trilho,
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
                                txt_rodape,
                                size=12,
                                color=cor_rodape,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            ft.Row(spacing=6, tight=True, controls=acoes),
                        ],
                    ),
                ],
            ),
        )

    def _render_pagina() -> None:
        p = estado["pagina"]
        ini = p * por_pagina
        fatia = boxes[ini : ini + por_pagina]
        txt_pag.value = f"{p + 1}/{total_pags}" if total_pags > 1 else ""

        if is_loading:
            lista_col.controls = [
                ft.Container(
                    bgcolor=cor_subcard_bg,
                    border_radius=RADIUS_MD,
                    border=borda(1, tk["BORDER"]),
                    padding=pad(all_=GUTTER_MD),
                    content=ft.Column(
                        spacing=GUTTER_SM,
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
                                            skeleton_box(tk, width=32, height=32, border_radius=RADIUS_SM, is_dark=is_dark),
                                            skeleton_box(tk, width=110, height=14, border_radius=RADIUS_SM, is_dark=is_dark),
                                        ],
                                    ),
                                    skeleton_box(tk, width=76, height=13, border_radius=RADIUS_SM, is_dark=is_dark),
                                ],
                            ),
                            skeleton_box(tk, height=8, border_radius=RADIUS_FULL, is_dark=is_dark),
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                spacing=GUTTER_SM,
                                controls=[
                                    skeleton_box(tk, width=128, height=11, border_radius=RADIUS_SM, is_dark=is_dark),
                                    skeleton_box(tk, width=82, height=22, border_radius=RADIUS_SM, is_dark=is_dark),
                                ],
                            ),
                        ],
                    ),
                )
                for _ in range(3)
            ]
        elif not fatia:
            lista_col.controls = [
                ft.Container(
                    padding=pad(v=24, h=12),
                    alignment=ft.Alignment(0, 0),
                    content=ft.Column(
                        spacing=6,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.INVENTORY_2_OUTLINED, size=26, color=tk["TEXT_MUTED"]),
                            ft.Text(
                                "Nenhum DemBox cadastrado ainda.",
                                size=12,
                                color=tk["TEXT_MUTED"],
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ],
                    ),
                )
            ]
        else:
            lista_col.controls = [_construir_subcard(b) for b in fatia]

        card.pagina_atual = p
        card.total_paginas = total_pags
        card.itens_pagina = fatia
        _safe_update(card)

    def set_page(idx: int) -> None:
        estado["pagina"] = int(idx) % total_pags
        _render_pagina()

    def next_page(e: Any = None) -> None:
        set_page(estado["pagina"] + 1)

    def prev_page(e: Any = None) -> None:
        set_page(estado["pagina"] - 1)

    def _btn_pag(simbolo: str, tooltip: str, handler: Callable) -> ft.Container:
        return ft.Container(
            width=24,
            height=24,
            border_radius=RADIUS_FULL,
            bgcolor=tk["SURFACE_ALT"],
            border=borda(1, tk["BORDER"]),
            alignment=ft.Alignment(0, 0),
            ink=True,
            tooltip=tooltip,
            on_click=handler,
            content=ft.Text(simbolo, size=13, weight=ft.FontWeight.W_600, color=tk["TEXT_MUTED"]),
        )

    def _metrica_resumo(rotulo: str, valor: float, cor_valor: str) -> ft.Column:
        val_ctrl: ft.Control = (
            skeleton_box(tk, width=78, height=14, border_radius=RADIUS_SM, is_dark=is_dark)
            if is_loading
            else ft.Text(
                _fmt(valor, privacy_hidden),
                size=14,
                weight=ft.FontWeight.W_600,
                color=cor_valor,
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )
        return ft.Column(
            spacing=2,
            expand=True,
            controls=[
                ft.Text(rotulo, size=11, weight=ft.FontWeight.W_600, color=tk["TEXT_MUTED"]),
                val_ctrl,
            ],
        )

    faixa_resumo = ft.Container(
        bgcolor=tk["SURFACE_ALT"],
        border_radius=RADIUS_MD,
        padding=pad(all_=GUTTER_MD),
        content=ft.Row(
            spacing=GUTTER_SM,
            controls=[
                _metrica_resumo("Guardado", v_guardado, cor_guardado),
                _metrica_resumo("Consumido", v_consumido, tk["TEXT_PRIMARY"]),
                _metrica_resumo("Compromissos", v_compromissos, tk["TEXT_PRIMARY"]),
            ],
        ),
    )

    link_gerenciar = ft.Container(
        ink=callable(on_gerenciar_demboxes),
        border_radius=RADIUS_SM,
        padding=pad(h=4, v=2),
        on_click=(lambda e: _invocar(on_gerenciar_demboxes, e)) if callable(on_gerenciar_demboxes) else None,
        content=ft.Text(
            "Gerenciar ›",
            size=12,
            weight=ft.FontWeight.W_500,
            color=cor_link,
        ),
    )

    card.content = ft.Column(
        spacing=GUTTER_LG,
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=GUTTER_SM,
                controls=[
                    ft.Row(
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                "Meus DemBoxes",
                                size=15,
                                weight=ft.FontWeight.W_600,
                                color=tk["TEXT_PRIMARY"],
                            ),
                            _btn_pag("‹", "Página anterior", prev_page),
                            _btn_pag("›", "Próxima página", next_page),
                            txt_pag,
                        ],
                    ),
                    link_gerenciar,
                ],
            ),
            faixa_resumo,
            lista_col,
        ],
    )

    card.set_page = set_page
    card.next_page = next_page
    card.prev_page = prev_page
    _render_pagina()
    return card


# =============================================================================
# 3. FAIXA 3 COMBINADA (6/12 + 6/12)
# =============================================================================
def build_desktop_categorias_demboxes_row(
    *,
    categorias_card: ft.Control,
    demboxes_card: ft.Control,
) -> ft.ResponsiveRow:
    """Agrupa Categorias do Mês (6/12) e Meus DemBoxes (6/12) na Faixa 3."""
    return ft.ResponsiveRow(
        columns=12,
        spacing=GUTTER_LG,
        run_spacing=GUTTER_LG,
        controls=[categorias_card, demboxes_card],
    )
