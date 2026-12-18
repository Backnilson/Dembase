"""
=============================================================================
DemBase v3 — views/widgets/analises_mobile_graficos.py  (Flet 1.0.1)
Componentes nativos Mobile (< 1024px) da Aba 2 (`Gráficos`) da tela `Análises`,
seguindo o Blueprint Stitch Dark & Light Mode e as 5 Regras Anti-Gray-Box:

  A. `construir_card_raio_x_categorias_mobile`:
     - Segmented toggles `[Despesas | Receitas]` e `[Categorias | Subcategorias]`
     - Pill clicável `⇄ vs <MêsAnt>`
     - Donut centralizado (`176x176` finito via `construir_donut_categorias_analises`)
     - Lista top 4 (expansível via `Ver todas (N) ›`), accordion inline de
       subcategorias e rodapé 1 linha com `Ver nos Relatórios ›`
  B. `construir_card_seis_potes_mobile`:
     - Card unificado com divisores finos `1px` para os 6 Potes
     - Cores 100% travadas nas cores oficiais DemBase de `core/potes.py`
       (`Contas Fixas`, `Dia a Dia`, `Metas`, `Prazeres`, `Evolução`, `Liberdade`)
     - Barra com marcador vertical `|` posicionado no % decorrido do mês
       (`#FFFFFF` Dark / `#0F172A` Light, trilha `#E2E8F0` Light)
  C. `construir_card_raio_x_credito_mobile`:
     - Card enxuto sem sub-caixas pesadas
     - Barra dupla À vista (cyan) vs Parcelado (amber) 100% blindada contra
       `total == 0` e `expand=0`
     - Lista limpa de cartões com divisores `1px` e estado vazio amigável
=============================================================================
"""
from __future__ import annotations

import math
from typing import Any, Callable

import flet as ft

from core import theme as T
from core.theme import pad, borda
from core.constants import formatar_moeda
from core.potes import POTES_PADRAO
from views.widgets.analises_charts import (
    MASCARA_PRIVACIDADE,
    construir_donut_categorias_analises,
)


DEFAULT_CATS_LIMIT = 4

# =============================================================================
# TRAVA OFICIAL DE CORES DOS 6 POTES (core/potes.py:POTES_PADRAO)
# =============================================================================
CORES_OFICIAIS_6_POTES: dict[int, str] = {
    int(p["posicao"]): str(p["cor"])
    for p in POTES_PADRAO
}

_PALETA_CATEGORIAS_DARK: tuple[str, ...] = (
    "#10B981",  # Esmeralda
    "#38BDF8",  # Sky
    "#818CF8",  # Índigo
    "#F472B6",  # Rosa
    "#F59E0B",  # Âmbar
    "#A78BFA",  # Violeta
    "#2DD4BF",  # Turquesa
    "#FB7185",  # Coral
)

_PALETA_CATEGORIAS_LIGHT: tuple[str, ...] = (
    "#059669",  # Esmeralda
    "#0284C7",  # Sky
    "#4F46E5",  # Índigo
    "#DB2777",  # Rosa
    "#D97706",  # Âmbar
    "#7C3AED",  # Violeta
    "#0D9488",  # Turquesa
    "#E11D48",  # Coral
)

_CORES_GENERICAS_CAT = {"", "#64748b", "#94a3b8"}


# =============================================================================
# HELPERS PUROS DE FORMATAÇÃO, CORES E SANITIZAÇÃO
# =============================================================================
def _num(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val if val is not None else default)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _clamp01(val: Any) -> float:
    return max(0.0, min(1.0, _num(val)))


def _fmt_moeda(valor: Any, privacy_hidden: bool = False, *, com_sinal: bool = False) -> str:
    if privacy_hidden:
        return MASCARA_PRIVACIDADE
    v = _num(valor)
    if v < -0.005:
        return f"-{formatar_moeda(abs(v))}"
    if com_sinal and v > 0.005:
        return f"+{formatar_moeda(v)}"
    return formatar_moeda(v)


def _mascarar_texto_moeda(texto: str, privacy_hidden: bool) -> str:
    if not privacy_hidden or "R$" not in texto:
        return texto
    txt_l = texto.lower()
    if "/dia restante" in txt_l:
        return f"{MASCARA_PRIVACIDADE}/dia restante"
    if "/dia livre" in txt_l:
        return f"{MASCARA_PRIVACIDADE}/dia livre"
    if "a aplicar" in txt_l:
        return f"{MASCARA_PRIVACIDADE} a aplicar"
    if "acima" in txt_l:
        return f"+{MASCARA_PRIVACIDADE} acima"
    return MASCARA_PRIVACIDADE


def _resolver_posicao_pote(posicao: Any, nome: str | None = None) -> int:
    try:
        pos = int(posicao)
        if pos in CORES_OFICIAIS_6_POTES:
            return pos
    except (TypeError, ValueError):
        pass

    n = str(nome or "").strip().lower()
    if "fix" in n:
        return 1
    if "dia" in n:
        return 2
    if "meta" in n:
        return 3
    if "prazer" in n:
        return 4
    if "evolu" in n:
        return 5
    if "liberdad" in n:
        return 6
    return 1


def _cor_oficial_pote(posicao: Any, nome: str | None = None) -> str:
    """Retorna ESTRITAMENTE a cor oficial do pote em `core/potes.py:POTES_PADRAO`."""
    pos = _resolver_posicao_pote(posicao, nome)
    return CORES_OFICIAIS_6_POTES[pos]


def _resolver_cor_categoria(cor_raw: Any, idx: int, is_dark: bool) -> str:
    paleta = _PALETA_CATEGORIAS_DARK if is_dark else _PALETA_CATEGORIAS_LIGHT
    s = str(cor_raw or "").strip()
    if not s or s.lower() in _CORES_GENERICAS_CAT:
        return paleta[idx % len(paleta)]
    return s


def _paleta_graficos_mobile(is_dark: bool) -> dict[str, Any]:
    if is_dark:
        return {
            "is_dark": True,
            "bg": "#0B0F17",
            "surface": "#141B26",
            "surface_subtle": "#0B0F17",
            "surface_alt": "#1C2534",
            "track_inactive": "#1C2534",
            "outline": "#222D3D",
            "outline_variant": "#2E3B4E",
            "text_primary": "#F3F4F6",
            "text_muted": "#9CA3AF",
            "primary": "#10B981",
            "on_primary": "#052E1E",
            "primary_container": T.cor_com_opacidade("#10B981", 0.14),
            "on_primary_container": "#10B981",
            "secondary": "#F59E0B",
            "secondary_text": "#F59E0B",
            "secondary_container": "#2A1F0D",
            "on_secondary_container": "#F59E0B",
            "error": "#EF4444",
            "error_container": T.cor_com_opacidade("#F87171", 0.14),
            "on_error_container": "#F87171",
            "purple_accent": "#A78BFA",
            "purple_badge_bg": T.cor_com_opacidade("#A78BFA", 0.16),
            "purple_badge_fg": "#A78BFA",
            "cyan_pill_bg": T.cor_com_opacidade("#06B6D4", 0.14),
            "cyan_pill_border": T.cor_com_opacidade("#22D3EE", 0.35),
            "cyan_pill_fg": "#22D3EE",
            "sky": "#38BDF8",
            "sky_bar": "#38BDF8",
            "amber_bar": "#F59E0B",
            "hoje_marker": "#FFFFFF",
            "card_shadow": None,
        }

    return {
        "is_dark": False,
        "bg": "#F4F6F9",
        "surface": "#FFFFFF",
        "surface_subtle": "#F1F5F9",
        "surface_alt": "#F1F5F9",
        "track_inactive": "#E2E8F0",
        "outline": "#E5E7EB",
        "outline_variant": "#CBD5E1",
        "text_primary": "#0F172A",
        "text_muted": "#475569",
        "primary": "#047857",
        "on_primary": "#FFFFFF",
        "primary_container": "#ECFDF5",
        "on_primary_container": "#047857",
        "secondary": "#D97706",
        "secondary_text": "#B45309",
        "secondary_container": "#FEF3C7",
        "on_secondary_container": "#B45309",
        "error": "#DC2626",
        "error_container": "#FEF2F2",
        "on_error_container": "#B91C1C",
        "purple_accent": "#7C3AED",
        "purple_badge_bg": "#F3E8FF",
        "purple_badge_fg": "#6D28D9",
        "cyan_pill_bg": "#ECFEFF",
        "cyan_pill_border": "#A5F3FC",
        "cyan_pill_fg": "#0E7490",
        "sky": "#0369A1",
        "sky_bar": "#0284C7",
        "amber_bar": "#D97706",
        "hoje_marker": "#0F172A",
        "card_shadow": T.card_shadow(False),
    }


def _construir_badge_variacao(
    delta: float | dict[str, Any] | None,
    *,
    rotulo_comp: str | None,
    inverso: bool,
    pal: dict[str, Any],
) -> ft.Container | None:
    """
    Constrói pílula compacta de variação MoM (`▼ -25,9% vs Nov/26`, `= 0% vs Nov`, `Novo`).
    Nunca usa `alignment` sem `width` explícito (Anti-Gray-Box).
    """
    if delta is None:
        return None
    sufixo = f" vs {rotulo_comp}" if rotulo_comp else ""

    if isinstance(delta, dict):
        lbl_raw = str(delta.get("label") or "").strip()
        if not lbl_raw:
            return None
        ic = str(delta.get("icone") or "").strip()
        sent = str(delta.get("sentimento") or "neutro").lower()

        if delta.get("eh_novo"):
            txt = f"{ic} {lbl_raw}".strip()
        elif lbl_raw.startswith("="):
            txt = f"{lbl_raw}{sufixo}"
        else:
            txt = f"{ic} {lbl_raw}{sufixo}".strip()

        if sent == "positivo":
            bg, fg = pal["primary_container"], pal["on_primary_container"]
        elif sent == "negativo":
            bg, fg = pal["error_container"], pal["on_error_container"]
        else:
            bg, fg = pal["surface_alt"], pal["text_muted"]

        return ft.Container(
            padding=pad(h=8, v=2),
            border_radius=999,
            bgcolor=bg,
            content=ft.Text(
                txt,
                size=10.5,
                weight=ft.FontWeight.W_600,
                color=fg,
                max_lines=1,
            ),
        )

    val = _num(delta, float("nan"))
    if not math.isfinite(val):
        return None

    if abs(val) < 0.05:
        txt = f"= 0%{sufixo}"
        bg, fg = pal["surface_alt"], pal["text_muted"]
    elif val > 0:
        num_s = f"{abs(val):.1f}".replace(".0", "").replace(".", ",")
        txt = f"▲ +{num_s}%{sufixo}"
        if inverso:
            bg, fg = pal["error_container"], pal["on_error_container"]
        else:
            bg, fg = pal["primary_container"], pal["on_primary_container"]
    else:
        num_s = f"{abs(val):.1f}".replace(".0", "").replace(".", ",")
        txt = f"▼ -{num_s}%{sufixo}"
        if inverso:
            bg, fg = pal["primary_container"], pal["on_primary_container"]
        else:
            bg, fg = pal["error_container"], pal["on_error_container"]

    return ft.Container(
        padding=pad(h=8, v=2),
        border_radius=999,
        bgcolor=bg,
        content=ft.Text(
            txt,
            size=10.5,
            weight=ft.FontWeight.W_600,
            color=fg,
            max_lines=1,
        ),
    )


def _pill_segmentado(
    data_id: str,
    label: str,
    ativo: bool,
    on_click: Callable[[], None] | None,
    pal: dict[str, Any],
) -> ft.Container:
    return ft.Container(
        data=data_id,
        padding=pad(h=10, v=4),
        border_radius=999,
        bgcolor=pal["primary"] if ativo else ft.Colors.TRANSPARENT,
        ink=True,
        on_click=(lambda _: on_click()) if callable(on_click) else None,
        content=ft.Text(
            label,
            size=11,
            weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_500,
            color=pal["on_primary"] if ativo else pal["text_muted"],
            max_lines=1,
        ),
    )


def _grupo_segmentado(itens: list[ft.Control], pal: dict[str, Any]) -> ft.Container:
    return ft.Container(
        padding=pad(all_=2),
        border_radius=999,
        bgcolor=pal["surface_subtle"],
        border=borda(1, pal["outline"]),
        content=ft.Row(spacing=2, tight=True, controls=itens),
    )


# =============================================================================
# A. CARD "RAIO-X DE CATEGORIAS"
# =============================================================================
def construir_card_raio_x_categorias_mobile(
    *,
    categorias_data: dict[str, Any] | None,
    tipo_ativo: str = "despesas",
    visao_ativa: str = "categorias",
    categoria_expandida_id: str | None = None,
    mostrar_todas_cats: bool = False,
    rotulo_comp_curto: str | None = None,
    rotulo_comp_abrev: str | None = None,
    on_tipo_change: Callable[[str], None] | None = None,
    on_visao_change: Callable[[str], None] | None = None,
    on_abrir_comparacao: Callable[[], None] | None = None,
    on_toggle_categoria: Callable[[str], None] | None = None,
    on_toggle_mostrar_todas: Callable[[], None] | None = None,
    on_ver_relatorios_cats: Callable[[], None] | None = None,
    on_ver_categoria_relatorio: Callable[[str, str], None] | None = None,
    is_dark: bool = True,
    privacy_hidden: bool = False,
) -> ft.Container:
    """Card mobile `Raio-X de Categorias` com Donut 176x176, lista expansível e drill-down."""
    pal = _paleta_graficos_mobile(is_dark)
    dados = categorias_data if isinstance(categorias_data, dict) else {}

    eh_desp = not str(tipo_ativo or "despesas").strip().lower().startswith("rec")
    eh_sub = str(visao_ativa or "categorias").strip().lower().startswith("sub")
    rotulo_comp = rotulo_comp_curto or rotulo_comp_abrev
    tem_comp = bool(rotulo_comp)

    total_geral = max(0.0, _num(dados.get("total_geral", 0.0)))
    cats_brutas = [c for c in (dados.get("categorias") or []) if isinstance(c, dict)]
    subs_brutas = [s for s in (dados.get("subcategorias") or []) if isinstance(s, dict)]

    # Mapeia cores consistentes por categoria (garantindo paridade Donut <-> Lista)
    cats_normalizadas: list[dict[str, Any]] = []
    cor_por_cat_chave: dict[str, str] = {}
    for idx, cat in enumerate(cats_brutas):
        key_c = str(
            cat.get("categoria_id")
            or cat.get("chave")
            or cat.get("id")
            or cat.get("nome")
            or cat.get("categoria")
            or idx
        )
        cor_c = _resolver_cor_categoria(cat.get("cor"), idx, is_dark)
        cor_por_cat_chave[key_c] = cor_c
        if cat.get("chave"):
            cor_por_cat_chave[str(cat["chave"])] = cor_c
        if cat.get("categoria_id"):
            cor_por_cat_chave[str(cat["categoria_id"])] = cor_c
        item_norm = dict(cat)
        item_norm["cor"] = cor_c
        item_norm["_key"] = key_c
        cats_normalizadas.append(item_norm)

    if eh_sub:
        itens_exibir: list[dict[str, Any]] = []
        if subs_brutas:
            for idx, sub in enumerate(subs_brutas):
                cat_k = str(
                    sub.get("categoria_id")
                    or sub.get("categoria_chave")
                    or sub.get("categoria_nome")
                    or ""
                )
                cor_s = cor_por_cat_chave.get(cat_k) or _resolver_cor_categoria(sub.get("cor"), idx, is_dark)
                key_s = str(
                    sub.get("chave")
                    or sub.get("subcategoria_id")
                    or sub.get("id")
                    or f"{cat_k}::{sub.get('nome') or idx}"
                )
                item_s = dict(sub)
                item_s["cor"] = cor_s
                item_s["_key"] = key_s
                itens_exibir.append(item_s)
        else:
            for idx_c, cat in enumerate(cats_normalizadas):
                subs_c = [s for s in (cat.get("subcategorias") or []) if isinstance(s, dict)]
                if subs_c:
                    for idx_s, s in enumerate(subs_c):
                        v_s = max(0.0, _num(s.get("total", s.get("valor", 0.0))))
                        itens_exibir.append(
                            {
                                "_key": str(s.get("chave") or s.get("subcategoria_id") or f"{cat['_key']}::{idx_s}"),
                                "categoria_id": cat.get("categoria_id") or cat["_key"],
                                "categoria_nome": str(cat.get("nome") or cat.get("categoria") or ""),
                                "nome": str(s.get("nome") or s.get("subcategoria") or "Geral"),
                                "total": v_s,
                                "pct": (v_s / total_geral * 100.0) if total_geral > 0.005 else 0.0,
                                "cor": cat["cor"],
                                "delta": s.get("delta"),
                                "qtd_lancamentos": int(_num(s.get("qtd_lancamentos", s.get("qtd", 0)))),
                            }
                        )
                else:
                    itens_exibir.append(dict(cat))
        itens_exibir.sort(key=lambda x: _num(x.get("total", x.get("valor", 0.0))), reverse=True)
    else:
        itens_exibir = cats_normalizadas

    # Linha 1: Título + [Despesas] | [Receitas]
    toggle_fluxo = _grupo_segmentado(
        [
            _pill_segmentado(
                "analises_cat_tipo_despesas",
                "Despesas",
                eh_desp,
                (lambda: on_tipo_change("despesas")) if callable(on_tipo_change) else None,
                pal,
            ),
            _pill_segmentado(
                "analises_cat_tipo_receitas",
                "Receitas",
                not eh_desp,
                (lambda: on_tipo_change("receitas")) if callable(on_tipo_change) else None,
                pal,
            ),
        ],
        pal,
    )

    linha_1 = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Text(
                "Raio-X de Categorias",
                size=14,
                weight=ft.FontWeight.W_700,
                color=pal["text_primary"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
                expand=True,
            ),
            toggle_fluxo,
        ],
    )

    # Linha 2: pill `⇄ vs Nov/26` + [Categorias] | [Subcategorias]
    pill_comp = ft.Container(
        data="analises_cat_btn_comparar",
        padding=pad(h=10, v=4),
        border_radius=999,
        bgcolor=pal["cyan_pill_bg"],
        border=borda(1, pal["cyan_pill_border"]),
        ink=True,
        on_click=(lambda _: on_abrir_comparacao()) if callable(on_abrir_comparacao) else None,
        content=ft.Text(
            f"⇄ vs {rotulo_comp}" if tem_comp else "⇄ Comparar",
            size=11,
            weight=ft.FontWeight.W_600,
            color=pal["cyan_pill_fg"],
            max_lines=1,
        ),
    )

    toggle_visao = _grupo_segmentado(
        [
            _pill_segmentado(
                "analises_cat_modo_categorias",
                "Categorias",
                not eh_sub,
                (lambda: on_visao_change("categorias")) if callable(on_visao_change) else None,
                pal,
            ),
            _pill_segmentado(
                "analises_cat_modo_subcategorias",
                "Subcategorias",
                eh_sub,
                (lambda: on_visao_change("subcategorias")) if callable(on_visao_change) else None,
                pal,
            ),
        ],
        pal,
    )

    linha_2 = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        wrap=True,
        spacing=8,
        run_spacing=6,
        controls=[pill_comp, toggle_visao],
    )

    # Donut centralizado com dimensões explícitas finitas (176x176)
    donut_fatias = itens_exibir if eh_sub else cats_normalizadas
    donut_ctrl = construir_donut_categorias_analises(
        donut_fatias,
        total_geral,
        selected_id=categoria_expandida_id if not eh_sub else None,
        page_ou_dark=is_dark,
        privacy_hidden=privacy_hidden,
        tamanho=176,
        espessura=18,
        subtitulo_padrao="em despesas" if eh_desp else "em receitas",
    )
    bloco_donut = ft.Row(
        alignment=ft.MainAxisAlignment.CENTER,
        controls=[donut_ctrl],
    )

    # Lista de categorias / subcategorias (Top 4 por padrão)
    visiveis = itens_exibir if mostrar_todas_cats else itens_exibir[:DEFAULT_CATS_LIMIT]
    linhas_lista: list[ft.Control] = []

    if not visiveis or total_geral <= 0.005:
        linhas_lista.append(
            ft.Container(
                padding=pad(v=14),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            f"Sem {'despesas' if eh_desp else 'receitas'} registradas neste período.",
                            size=12,
                            color=pal["text_muted"],
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ],
                ),
            )
        )
    else:
        for idx, item in enumerate(visiveis):
            if idx > 0:
                linhas_lista.append(ft.Divider(height=1, thickness=1, color=pal["outline"]))

            key_it = str(item.get("_key") or item.get("categoria_id") or item.get("chave") or idx)
            cat_id_drill = str(item.get("categoria_id") or key_it)
            nome_it = str(item.get("nome") or item.get("categoria") or "Sem Categoria")
            cat_pai = str(item.get("categoria_nome") or "").strip()
            nome_exib = f"{nome_it} · {cat_pai}" if (eh_sub and cat_pai and cat_pai != nome_it) else nome_it
            val_it = max(0.0, _num(item.get("total", item.get("valor", 0.0))))
            pct_it = _num(
                item.get("pct") if item.get("pct") is not None else item.get("percentual"),
                (val_it / total_geral * 100.0) if total_geral > 0.005 else 0.0,
            )
            cor_it = str(item.get("cor") or _resolver_cor_categoria(None, idx, is_dark))
            qtd_it = int(_num(item.get("qtd_lancamentos", item.get("qtd", 0))))
            subs_it = [s for s in (item.get("subcategorias") or []) if isinstance(s, dict)]

            eh_exp = (not eh_sub) and (categoria_expandida_id is not None) and (str(categoria_expandida_id) == key_it)
            delta_raw = (item.get("delta") if item.get("delta") is not None else item.get("delta_pct")) if tem_comp else None
            badge_var = _construir_badge_variacao(
                delta_raw,
                rotulo_comp=rotulo_comp,
                inverso=eh_desp,
                pal=pal,
            )

            direita_topo: list[ft.Control] = [
                ft.Text(
                    _fmt_moeda(val_it, privacy_hidden),
                    size=13,
                    weight=ft.FontWeight.W_700,
                    color=pal["text_primary"],
                    max_lines=1,
                ),
                ft.Text(
                    f"· {pct_it:.0f}%",
                    size=11,
                    weight=ft.FontWeight.W_500,
                    color=pal["text_muted"],
                    max_lines=1,
                ),
            ]
            if not eh_sub:
                direita_topo.append(
                    ft.Icon(
                        ft.Icons.EXPAND_LESS_ROUNDED if eh_exp else ft.Icons.EXPAND_MORE_ROUNDED,
                        size=16,
                        color=pal["text_muted"],
                    )
                )

            item_controls: list[ft.Control] = [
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
                                ft.Container(width=10, height=10, border_radius=999, bgcolor=cor_it),
                                ft.Text(
                                    nome_exib,
                                    size=13.5,
                                    weight=ft.FontWeight.W_600,
                                    color=pal["text_primary"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    expand=True,
                                ),
                            ],
                        ),
                        ft.Row(
                            spacing=4,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=direita_topo,
                        ),
                    ],
                ),
                ft.ProgressBar(
                    value=_clamp01(pct_it / 100.0),
                    color=cor_it,
                    bgcolor=pal["track_inactive"],
                    height=6,
                    border_radius=999,
                ),
            ]

            if badge_var is not None:
                item_controls.append(
                    ft.Row(
                        alignment=ft.MainAxisAlignment.END,
                        controls=[badge_var],
                    )
                )

            if eh_exp:
                sub_rows: list[ft.Control] = []
                if subs_it:
                    for sub in subs_it:
                        s_nome = str(sub.get("nome") or sub.get("subcategoria") or "Geral")
                        s_val = max(0.0, _num(sub.get("total", sub.get("valor", 0.0))))
                        s_pct = _num(
                            sub.get("pct") if sub.get("pct") is not None else sub.get("percentual"),
                            (s_val / val_it * 100.0) if val_it > 0.005 else 0.0,
                        )
                        sub_rows.append(
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                spacing=8,
                                controls=[
                                    ft.Text(
                                        s_nome,
                                        size=12,
                                        color=pal["text_primary"],
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                        expand=True,
                                    ),
                                    ft.Text(
                                        f"{_fmt_moeda(s_val, privacy_hidden)} ({s_pct:.0f}%)",
                                        size=11.5,
                                        weight=ft.FontWeight.W_600,
                                        color=pal["text_muted"],
                                        max_lines=1,
                                    ),
                                ],
                            )
                        )
                else:
                    sub_rows.append(
                        ft.Text(
                            "Sem subcategorias detalhadas neste período.",
                            size=11.5,
                            color=pal["text_muted"],
                        )
                    )

                tipo_drill = "Despesa" if eh_desp else "Receita"
                sub_footer_controls: list[ft.Control] = [
                    ft.Text(
                        f"{qtd_it} lançamento" if qtd_it == 1 else f"{qtd_it} lançamentos",
                        size=11,
                        color=pal["text_muted"],
                    ),
                ]
                if callable(on_ver_categoria_relatorio):
                    sub_footer_controls.append(
                        ft.Container(
                            data=f"analises_cat_ver_tudo_{key_it}",
                            padding=pad(h=6, v=2),
                            border_radius=6,
                            ink=True,
                            on_click=lambda _, _cid=cat_id_drill, _tp=tipo_drill: on_ver_categoria_relatorio(_cid, _tp),
                            content=ft.Text(
                                "Ver tudo ›",
                                size=11.5,
                                weight=ft.FontWeight.W_600,
                                color=pal["primary"],
                            ),
                        )
                    )

                item_controls.append(
                    ft.Container(
                        data=f"analises_cat_accordion_{key_it}",
                        margin=ft.Margin(top=4, left=0, right=0, bottom=0),
                        padding=pad(left=10, top=4, bottom=2),
                        border=ft.Border(
                            left=ft.BorderSide(2, T.cor_com_opacidade(cor_it, 0.50)),
                        ),
                        content=ft.Column(
                            spacing=6,
                            tight=True,
                            controls=[
                                *sub_rows,
                                ft.Divider(height=1, thickness=1, color=pal["outline"]),
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=sub_footer_controls,
                                ),
                            ],
                        ),
                    )
                )

            def _on_click_item(_, _k=key_it, _cid=cat_id_drill):
                if eh_sub:
                    if callable(on_ver_categoria_relatorio):
                        on_ver_categoria_relatorio(_cid, "Despesa" if eh_desp else "Receita")
                elif callable(on_toggle_categoria):
                    on_toggle_categoria(_k)

            linhas_lista.append(
                ft.Container(
                    data=f"analises_cat_item_{key_it}",
                    padding=pad(v=10),
                    border_radius=10,
                    ink=True,
                    on_click=_on_click_item,
                    content=ft.Column(
                        spacing=6,
                        tight=True,
                        controls=item_controls,
                    ),
                )
            )

    # Rodapé 1 linha: `Ver todas (N) ›` (esquerda) + `Ver nos Relatórios ›` (direita)
    total_itens = len(itens_exibir)
    if total_itens > DEFAULT_CATS_LIMIT:
        lbl_ver_todas = "Mostrar menos ‹" if mostrar_todas_cats else f"Ver todas ({total_itens}) ›"
        btn_ver_todas: ft.Control = ft.Container(
            data="analises_cat_ver_todas",
            padding=pad(h=4, v=2),
            border_radius=6,
            ink=True,
            on_click=(lambda _: on_toggle_mostrar_todas()) if callable(on_toggle_mostrar_todas) else None,
            content=ft.Text(
                lbl_ver_todas,
                size=12,
                weight=ft.FontWeight.W_600,
                color=pal["text_muted"],
                max_lines=1,
            ),
        )
    else:
        lbl_qtd = (
            f"Ver todas ({total_itens})"
            if total_itens > 0
            else "Sem categorias"
        )
        btn_ver_todas = ft.Container(
            data="analises_cat_ver_todas",
            padding=pad(h=4, v=2),
            border_radius=6,
            ink=callable(on_toggle_mostrar_todas) and total_itens > 0,
            on_click=(
                (lambda _: on_toggle_mostrar_todas())
                if (callable(on_toggle_mostrar_todas) and total_itens > 0)
                else None
            ),
            content=ft.Text(
                lbl_qtd,
                size=12,
                weight=ft.FontWeight.W_500,
                color=pal["text_muted"],
                max_lines=1,
            ),
        )

    btn_ver_relatorios = ft.Container(
        data="analises_cat_ver_relatorios",
        padding=pad(h=4, v=2),
        border_radius=6,
        ink=True,
        on_click=(lambda _: on_ver_relatorios_cats()) if callable(on_ver_relatorios_cats) else None,
        content=ft.Text(
            "Ver nos Relatórios ›",
            size=12,
            weight=ft.FontWeight.W_600,
            color=pal["primary"],
            max_lines=1,
        ),
    )

    rodape_cats = ft.Column(
        spacing=10,
        tight=True,
        controls=[
            ft.Divider(height=1, thickness=1, color=pal["outline"]),
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[btn_ver_todas, btn_ver_relatorios],
            ),
        ],
    )

    return ft.Container(
        data="analises_card_raio_x_categorias",
        padding=pad(all_=16),
        bgcolor=pal["surface"],
        border_radius=16,
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        content=ft.Column(
            spacing=12,
            tight=True,
            controls=[
                linha_1,
                linha_2,
                bloco_donut,
                ft.Column(spacing=0, tight=True, controls=linhas_lista),
                rodape_cats,
            ],
        ),
    )


# =============================================================================
# B. CARD "RITMO & SAÚDE DOS 6 POTES"
# =============================================================================
def _estilo_badge_status_pote(status_lbl: str, pal: dict[str, Any]) -> tuple[str, str]:
    s = str(status_lbl or "").strip().lower()
    if "estour" in s or "crític" in s or "critic" in s:
        return pal["error_container"], pal["on_error_container"]
    if "alto" in s or "aten" in s or "alerta" in s:
        return pal["secondary_container"], pal["on_secondary_container"]
    if "100%" in s:
        return pal["purple_badge_bg"], pal["purple_badge_fg"]
    if "pend" in s:
        return pal["surface_alt"], pal["text_muted"]
    return pal["primary_container"], pal["on_primary_container"]


def _barra_pote_mobile(
    *,
    pos: int,
    pct_usado: float,
    cor_oficial: str,
    pct_mes_decorrido: float | None,
    mostrar_marcador_hoje: bool,
    pal: dict[str, Any],
) -> ft.Stack:
    """
    Barra de progresso finita (`height=12`) com marcador vertical `|` no % decorrido
    do mês (`#FFFFFF` Dark / `#0F172A` Light) e trilha `#E2E8F0` no Light Mode.
    ZERO `expand=0` em qualquer cenário (0%, 1..99%, 100%).
    """
    frac_usado = _clamp01(_num(pct_usado) / 100.0)
    p_usado = int(round(frac_usado * 100.0))

    fill_controls: list[ft.Control] = []
    if p_usado <= 0:
        fill_controls.append(
            ft.Container(
                data=f"analises_pote_bar_{pos}",
                width=0,
                height=8,
                border_radius=999,
                bgcolor=cor_oficial,
            )
        )
        fill_controls.append(
            ft.Container(
                expand=1,
                height=8,
                bgcolor=ft.Colors.TRANSPARENT,
            )
        )
    elif p_usado >= 100:
        fill_controls.append(
            ft.Container(
                data=f"analises_pote_bar_{pos}",
                expand=1,
                height=8,
                border_radius=999,
                bgcolor=cor_oficial,
            )
        )
    else:
        fill_controls.append(
            ft.Container(
                data=f"analises_pote_bar_{pos}",
                expand=p_usado,
                height=8,
                border_radius=999,
                bgcolor=cor_oficial,
            )
        )
        fill_controls.append(
            ft.Container(
                expand=100 - p_usado,
                height=8,
                bgcolor=ft.Colors.TRANSPARENT,
            )
        )

    track = ft.Container(
        height=8,
        margin=ft.Margin(top=2, bottom=2, left=0, right=0),
        border_radius=999,
        bgcolor=pal["track_inactive"],
        clip_behavior=ft.ClipBehavior.HARD_EDGE,
        content=ft.Row(spacing=0, controls=fill_controls),
    )

    camadas: list[ft.Control] = [track]
    if mostrar_marcador_hoje and pct_mes_decorrido is not None:
        raw_pm = _num(pct_mes_decorrido)
        frac_pm = _clamp01(raw_pm / 100.0 if raw_pm > 1.005 else raw_pm)
        p_hoje = int(round(frac_pm * 100.0))

        marker = ft.Container(
            data="analises_pote_hoje_marker",
            width=2,
            height=12,
            border_radius=2,
            bgcolor=pal["hoje_marker"],
        )
        row_marker: list[ft.Control] = []
        if p_hoje > 0:
            row_marker.append(ft.Container(expand=p_hoje, height=12))
        row_marker.append(marker)
        if p_hoje < 100:
            row_marker.append(ft.Container(expand=100 - p_hoje, height=12))
        camadas.append(ft.Row(spacing=0, controls=row_marker))

    return ft.Stack(height=12, controls=camadas)


def construir_card_seis_potes_mobile(
    *,
    potes_ritmo: dict[str, Any] | None,
    rotulo_comp_abrev: str | None = None,
    on_ajustar_metas: Callable[[], None] | None = None,
    on_click_pote: Callable[[str], None] | None = None,
    is_dark: bool = True,
    privacy_hidden: bool = False,
) -> ft.Container:
    """
    Card unificado mobile `Ritmo & Saúde dos 6 Potes` com divisores `1px`,
    cores oficiais DemBase travadas em `core/potes.py:POTES_PADRAO` e marcador `| Hoje`.
    """
    pal = _paleta_graficos_mobile(is_dark)
    pr = potes_ritmo if isinstance(potes_ritmo, dict) else {}

    potes_lista = [p for p in (pr.get("potes") or []) if isinstance(p, dict)]
    dia_hoje = pr.get("dia_hoje")
    pct_mes_decorrido = pr.get("pct_mes_decorrido")
    mostrar_marcador = bool(pr.get("mostrar_marcador_hoje", False))
    tem_comp = bool(rotulo_comp_abrev)

    if mostrar_marcador and dia_hoje is not None:
        pct_int = int(round(_clamp01(_num(pct_mes_decorrido) / 100.0 if _num(pct_mes_decorrido) > 1.005 else _num(pct_mes_decorrido)) * 100.0))
        subtitulo = f"Dia {int(dia_hoje)} · {pct_int}% do mês decorrido"
    else:
        subtitulo = str(pr.get("subtitulo") or "Resumo dos 6 Potes")

    if mostrar_marcador and dia_hoje is not None:
        legenda_hoje: ft.Control = ft.Row(
            data="analises_potes_legenda_hoje",
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    width=2,
                    height=12,
                    border_radius=2,
                    bgcolor=pal["hoje_marker"],
                ),
                ft.Text(
                    f"Hoje (dia {int(dia_hoje)})",
                    size=11,
                    weight=ft.FontWeight.W_500,
                    color=pal["text_muted"],
                    max_lines=1,
                ),
            ],
        )
    else:
        legenda_hoje = ft.Text(
            "Ritmo mensal",
            size=11,
            weight=ft.FontWeight.W_500,
            color=pal["text_muted"],
            max_lines=1,
        )

    btn_ajustar = ft.Container(
        data="analises_potes_ajustar_metas",
        padding=pad(h=4, v=2),
        border_radius=6,
        ink=True,
        on_click=(lambda _: on_ajustar_metas()) if callable(on_ajustar_metas) else None,
        content=ft.Text(
            "Ajustar metas ›",
            size=12,
            weight=ft.FontWeight.W_600,
            color=pal["primary"],
            max_lines=1,
        ),
    )

    cabecalho = ft.Column(
        spacing=4,
        tight=True,
        controls=[
            ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        ft.Icons.MORE_HORIZ_ROUNDED,
                        size=18,
                        color=pal["purple_accent"],
                    ),
                    ft.Text(
                        "Ritmo & Saúde dos 6 Potes",
                        size=14,
                        weight=ft.FontWeight.W_700,
                        color=pal["text_primary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                ],
            ),
            ft.Text(
                subtitulo,
                size=12,
                color=pal["text_muted"],
                max_lines=1,
            ),
            ft.Container(
                padding=pad(top=2),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[legenda_hoje, btn_ajustar],
                ),
            ),
        ],
    )

    blocos_potes: list[ft.Control] = []
    if not potes_lista:
        blocos_potes.append(
            ft.Container(
                padding=pad(v=14),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            "Configure os 6 Potes para acompanhar seu ritmo mensal.",
                            size=12,
                            color=pal["text_muted"],
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ],
                ),
            )
        )
    else:
        for idx, p in enumerate(potes_lista):
            if idx > 0:
                blocos_potes.append(ft.Divider(height=1, thickness=1, color=pal["outline"]))

            nome_p = str(p.get("nome") or f"Pote {idx + 1}")
            pos = _resolver_posicao_pote(p.get("posicao") or (idx + 1), nome_p)
            pid = str(p.get("id") or p.get("pote_id") or f"pote-{pos}")
            cor_oficial = _cor_oficial_pote(pos, nome_p)

            pct_meta = _num(p.get("percentual_meta", p.get("percentual", 0.0)))
            gasto_p = max(0.0, _num(p.get("gasto", 0.0)))
            prev_p = max(0.0, _num(p.get("previsto", p.get("meta_mensal", 0.0))))
            pct_usado = _num(
                p.get("pct_usado"),
                (gasto_p / prev_p * 100.0) if prev_p > 0.005 else (100.0 if gasto_p > 0.005 else 0.0),
            )
            status_lbl = str(p.get("status_badge") or p.get("status_label") or "Pendente")
            st_bg, st_fg = _estilo_badge_status_pote(status_lbl, pal)

            qtd_lanc = int(_num(p.get("qtd_lancamentos", p.get("qtd_transacoes", 0))))
            metrica_raw = str(p.get("metrica_direita") or "").strip()
            if not metrica_raw:
                metrica_raw = "1 lançamento" if qtd_lanc == 1 else f"{qtd_lanc} lançamentos"
            metrica_dir = _mascarar_texto_moeda(metrica_raw, privacy_hidden)

            m_low = metrica_raw.lower()
            if "restante" in m_low or "acima" in m_low:
                cor_metrica = pal["on_secondary_container"]
            elif "livre" in m_low:
                cor_metrica = pal["on_primary_container"]
            else:
                cor_metrica = pal["text_muted"]

            maior_cat = str(p.get("maior_categoria") or "").strip()
            txt_maior = f"Maior peso: {maior_cat}" if maior_cat else "Maior peso: Sem lançamentos"

            delta_p = p.get("delta_comp") if tem_comp else None
            badge_mom = _construir_badge_variacao(
                delta_p,
                rotulo_comp=rotulo_comp_abrev,
                inverso=(pos != 6),
                pal=pal,
            )

            # Linha 1: dot + nome + % meta | badge de status
            l1 = ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Row(
                        spacing=7,
                        expand=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                data=f"analises_pote_dot_{pos}",
                                width=10,
                                height=10,
                                border_radius=999,
                                bgcolor=cor_oficial,
                            ),
                            ft.Text(
                                nome_p,
                                size=13.5,
                                weight=ft.FontWeight.W_600,
                                color=pal["text_primary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                f"{pct_meta:.0f}%",
                                size=11,
                                weight=ft.FontWeight.W_500,
                                color=pal["text_muted"],
                                max_lines=1,
                            ),
                        ],
                    ),
                    ft.Container(
                        padding=pad(h=8, v=2),
                        border_radius=999,
                        bgcolor=st_bg,
                        content=ft.Text(
                            status_lbl,
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=st_fg,
                            max_lines=1,
                        ),
                    ),
                ],
            )

            # Linha 2: barra com marcador vertical `| Hoje`
            l2 = _barra_pote_mobile(
                pos=pos,
                pct_usado=pct_usado,
                cor_oficial=cor_oficial,
                pct_mes_decorrido=pct_mes_decorrido,
                mostrar_marcador_hoje=mostrar_marcador,
                pal=pal,
            )

            # Linha 3: R$ gasto / R$ teto | ritmo contextual
            l3 = ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Text(
                        f"{_fmt_moeda(gasto_p, privacy_hidden)} / {_fmt_moeda(prev_p, privacy_hidden)}",
                        size=11.5,
                        weight=ft.FontWeight.W_600,
                        color=pal["text_primary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                    ft.Text(
                        metrica_dir,
                        size=11.5,
                        weight=ft.FontWeight.W_600,
                        color=cor_metrica,
                        max_lines=1,
                    ),
                ],
            )

            # Linha 4: Maior peso + badge MoM
            l4_controls: list[ft.Control] = [
                ft.Text(
                    txt_maior,
                    size=11.5,
                    color=pal["text_muted"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    expand=True,
                ),
            ]
            if badge_mom is not None:
                l4_controls.append(badge_mom)

            l4 = ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=l4_controls,
            )

            blocos_potes.append(
                ft.Container(
                    data=f"analises_pote_item_{pos}",
                    padding=pad(v=11),
                    border_radius=10,
                    ink=callable(on_click_pote),
                    on_click=(lambda _, _pid=pid: on_click_pote(_pid)) if callable(on_click_pote) else None,
                    content=ft.Column(
                        spacing=6,
                        tight=True,
                        controls=[l1, l2, l3, l4],
                    ),
                )
            )

    return ft.Container(
        data="analises_card_seis_potes",
        padding=pad(all_=16),
        bgcolor=pal["surface"],
        border_radius=16,
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=[
                cabecalho,
                ft.Column(spacing=0, tight=True, controls=blocos_potes),
            ],
        ),
    )


# =============================================================================
# C. CARD "RAIO-X DO CRÉDITO" (ENXUTO — SEM SUB-CAIXAS PESADAS)
# =============================================================================
def construir_card_raio_x_credito_mobile(
    *,
    credito_data: dict[str, Any] | None,
    on_ver_todos_cartoes: Callable[[], None] | None = None,
    on_click_cartao: Callable[[str], None] | None = None,
    is_dark: bool = True,
    privacy_hidden: bool = False,
) -> ft.Container:
    """
    Card enxuto mobile `Raio-X do Crédito`:
    - Barra dupla À vista (cyan) vs Parcelado (amber), 100% segura para total == 0
    - Lista limpa de cartões com divisores `1px` (sem sub-caixas pesadas)
    """
    pal = _paleta_graficos_mobile(is_dark)
    cd = credito_data if isinstance(credito_data, dict) else {}

    total_av = max(0.0, _num(cd.get("total_a_vista", 0.0)))
    total_pc = max(0.0, _num(cd.get("total_parcelado", 0.0)))
    total_mix = total_av + total_pc

    if total_mix <= 0.005:
        pct_av = 0.0
        pct_pc = 0.0
    else:
        pct_av = max(0.0, min(100.0, _num(cd.get("pct_a_vista"), (total_av / total_mix) * 100.0)))
        pct_pc = max(0.0, min(100.0, _num(cd.get("pct_parcelado"), (total_pc / total_mix) * 100.0)))

    # Header: ícone âmbar + título | `Ver todos ›`
    header = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Row(
                spacing=8,
                expand=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        ft.Icons.CREDIT_CARD_ROUNDED,
                        size=18,
                        color=pal["secondary_text"],
                    ),
                    ft.Text(
                        "Raio-X do Crédito",
                        size=14,
                        weight=ft.FontWeight.W_700,
                        color=pal["text_primary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                ],
            ),
            ft.Container(
                data="analises_credito_ver_todos",
                padding=pad(h=4, v=2),
                border_radius=6,
                ink=True,
                on_click=(lambda _: on_ver_todos_cartoes()) if callable(on_ver_todos_cartoes) else None,
                content=ft.Text(
                    "Ver todos ›",
                    size=12,
                    weight=ft.FontWeight.W_600,
                    color=pal["primary"],
                    max_lines=1,
                ),
            ),
        ],
    )

    # Barra dupla À vista vs Parcelado (ZERO expand=0, ZERO ZeroDivisionError)
    segmentos_mix: list[ft.Control] = []
    if total_mix <= 0.005:
        segmentos_mix.append(
            ft.Container(
                expand=1,
                height=8,
                border_radius=999,
                bgcolor=pal["track_inactive"],
            )
        )
    else:
        peso_av = max(1, int(round(pct_av)))
        peso_pc = max(1, int(round(pct_pc)))
        if total_av > 0.005:
            segmentos_mix.append(
                ft.Container(
                    data="barra_credito_a_vista",
                    expand=peso_av,
                    height=8,
                    border_radius=999,
                    bgcolor=pal["sky_bar"],
                )
            )
        if total_pc > 0.005:
            segmentos_mix.append(
                ft.Container(
                    data="barra_credito_parcelado",
                    expand=peso_pc,
                    height=8,
                    border_radius=999,
                    bgcolor=pal["amber_bar"],
                )
            )

    bloco_mix = ft.Column(
        data="analises_credito_barra_mix",
        spacing=6,
        tight=True,
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                wrap=True,
                spacing=6,
                run_spacing=4,
                controls=[
                    ft.Text(
                        f"● À vista {pct_av:.0f}% ({_fmt_moeda(total_av, privacy_hidden)})",
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=pal["sky"],
                        max_lines=1,
                    ),
                    ft.Text(
                        f"Parcelado {pct_pc:.0f}% ({_fmt_moeda(total_pc, privacy_hidden)}) ●",
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=pal["secondary_text"],
                        max_lines=1,
                    ),
                ],
            ),
            ft.Container(
                height=8,
                border_radius=999,
                bgcolor=pal["track_inactive"],
                clip_behavior=ft.ClipBehavior.HARD_EDGE,
                content=ft.Row(
                    spacing=2 if len(segmentos_mix) > 1 else 0,
                    controls=segmentos_mix,
                ),
            ),
        ],
    )

    # Lista enxuta de cartões com divisores finos `1px`
    cartoes_ativos = [
        c
        for c in (cd.get("cartoes_ativos") or [])
        if isinstance(c, dict) and _num(c.get("valor_fatura", c.get("valor_total", c.get("total", 0.0)))) > 0.005
    ]
    cartoes_ativos.sort(
        key=lambda c: _num(c.get("valor_fatura", c.get("valor_total", c.get("total", 0.0)))),
        reverse=True,
    )

    linhas_cartoes: list[ft.Control] = []
    if not cartoes_ativos:
        linhas_cartoes.append(
            ft.Container(
                padding=pad(v=12),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.CENTER,
                    spacing=6,
                    controls=[
                        ft.Icon(
                            ft.Icons.CREDIT_CARD_OFF_ROUNDED,
                            size=16,
                            color=pal["text_muted"],
                        ),
                        ft.Text(
                            "Nenhuma fatura ativa neste mês.",
                            size=12,
                            color=pal["text_muted"],
                        ),
                    ],
                ),
            )
        )
    else:
        soma_faturas = sum(
            max(0.0, _num(c.get("valor_fatura", c.get("valor_total", c.get("total", 0.0)))))
            for c in cartoes_ativos
        )
        for idx, cf in enumerate(cartoes_ativos):
            if idx > 0:
                linhas_cartoes.append(ft.Divider(height=1, thickness=1, color=pal["outline"]))

            cid_raw = str(cf.get("cartao_id") or cf.get("id") or "").strip()
            cid_tag = cid_raw or f"cartao-{idx}"
            nome_c = str(cf.get("nome") or cf.get("cartao_nome") or "Cartão")
            val_f = max(0.0, _num(cf.get("valor_fatura", cf.get("valor_total", cf.get("total", 0.0)))))
            dia_v_raw = (
                cf.get("dia_vencimento_efetivo")
                if cf.get("dia_vencimento_efetivo") is not None
                else cf.get("dia_vencimento")
            )
            if dia_v_raw is not None:
                dia_v = max(1, min(31, int(_num(dia_v_raw, 10))))
                vence_txt = f"Vence dia {dia_v:02d}"
            else:
                vence_txt = "Sem vencimento"

            prop_bar = _clamp01(val_f / soma_faturas) if soma_faturas > 0.005 else 0.0

            linhas_cartoes.append(
                ft.Container(
                    data=f"analises_credito_card_{cid_tag}",
                    padding=pad(v=10),
                    border_radius=8,
                    ink=callable(on_click_cartao) and bool(cid_raw),
                    on_click=(
                        (lambda _, _cid=cid_raw: on_click_cartao(_cid))
                        if (callable(on_click_cartao) and cid_raw)
                        else None
                    ),
                    content=ft.Column(
                        spacing=6,
                        tight=True,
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
                                            ft.Text(
                                                nome_c,
                                                size=13.5,
                                                weight=ft.FontWeight.W_600,
                                                color=pal["text_primary"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            ft.Text(
                                                vence_txt,
                                                size=12,
                                                color=pal["text_muted"],
                                                max_lines=1,
                                            ),
                                        ],
                                    ),
                                    ft.Text(
                                        _fmt_moeda(val_f, privacy_hidden),
                                        size=13.5,
                                        weight=ft.FontWeight.W_700,
                                        color=pal["text_primary"],
                                        max_lines=1,
                                    ),
                                ],
                            ),
                            ft.ProgressBar(
                                value=prop_bar,
                                color=pal["amber_bar"],
                                bgcolor=pal["track_inactive"],
                                height=6,
                                border_radius=999,
                            ),
                        ],
                    ),
                )
            )

    return ft.Container(
        data="analises_card_raio_x_credito",
        padding=pad(all_=16),
        bgcolor=pal["surface"],
        border_radius=16,
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        content=ft.Column(
            spacing=12,
            tight=True,
            controls=[
                header,
                bloco_mix,
                ft.Column(spacing=0, tight=True, controls=linhas_cartoes),
            ],
        ),
    )


# =============================================================================
# PONTO DE ENTRADA DA ABA 2 — GRÁFICOS MOBILE
# =============================================================================
def construir_aba_graficos_mobile(
    *,
    categorias_data: dict[str, Any],
    tipo_ativo: str = "despesas",
    visao_ativa: str = "categorias",
    categoria_expandida_id: str | None = None,
    mostrar_todas_cats: bool = False,
    rotulo_comp_curto: str | None = None,
    rotulo_comp_abrev: str | None = None,
    potes_ritmo: dict[str, Any],
    credito_data: dict[str, Any],
    on_tipo_change: Callable[[str], None] | None = None,
    on_visao_change: Callable[[str], None] | None = None,
    on_abrir_comparacao: Callable[[], None] | None = None,
    on_toggle_categoria: Callable[[str], None] | None = None,
    on_toggle_mostrar_todas: Callable[[], None] | None = None,
    on_ver_relatorios_cats: Callable[[], None] | None = None,
    on_ver_categoria_relatorio: Callable[[str, str], None] | None = None,
    on_ajustar_metas: Callable[[], None] | None = None,
    on_click_pote: Callable[[str], None] | None = None,
    on_ver_todos_cartoes: Callable[[], None] | None = None,
    on_click_cartao: Callable[[str], None] | None = None,
    is_dark: bool = True,
    privacy_hidden: bool = False,
) -> list[ft.Control]:
    """
    Constrói a lista ordenada de cards da Aba 2 (`Gráficos`) Mobile:
      1. `Raio-X de Categorias`
      2. `Ritmo & Saúde dos 6 Potes`
      3. `Raio-X do Crédito`
    """
    card_categorias = construir_card_raio_x_categorias_mobile(
        categorias_data=categorias_data,
        tipo_ativo=tipo_ativo,
        visao_ativa=visao_ativa,
        categoria_expandida_id=categoria_expandida_id,
        mostrar_todas_cats=mostrar_todas_cats,
        rotulo_comp_curto=rotulo_comp_curto,
        rotulo_comp_abrev=rotulo_comp_abrev,
        on_tipo_change=on_tipo_change,
        on_visao_change=on_visao_change,
        on_abrir_comparacao=on_abrir_comparacao,
        on_toggle_categoria=on_toggle_categoria,
        on_toggle_mostrar_todas=on_toggle_mostrar_todas,
        on_ver_relatorios_cats=on_ver_relatorios_cats,
        on_ver_categoria_relatorio=on_ver_categoria_relatorio,
        is_dark=is_dark,
        privacy_hidden=privacy_hidden,
    )

    card_seis_potes = construir_card_seis_potes_mobile(
        potes_ritmo=potes_ritmo,
        rotulo_comp_abrev=rotulo_comp_abrev,
        on_ajustar_metas=on_ajustar_metas,
        on_click_pote=on_click_pote,
        is_dark=is_dark,
        privacy_hidden=privacy_hidden,
    )

    card_credito = construir_card_raio_x_credito_mobile(
        credito_data=credito_data,
        on_ver_todos_cartoes=on_ver_todos_cartoes,
        on_click_cartao=on_click_cartao,
        is_dark=is_dark,
        privacy_hidden=privacy_hidden,
    )

    return [card_categorias, card_seis_potes, card_credito]
