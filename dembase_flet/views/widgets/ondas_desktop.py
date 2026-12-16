"""
=============================================================================
DemBase v3 — views/widgets/ondas_desktop.py  (Flet 1.0.1)
Tela dedicada "Plano de Ondas" Desktop (`width >= 1024px`, Dark & Light Mode),
fiel aos protótipos Stitch Desktop e à paridade visual com DemBoxes / Início /
Contas & Cartões Desktop:

  1. Barra de Subtítulo + Controle "Ponte da Virada" em 1 linha limpa
  2. Linha Superior — 2 Cards Executivos lado a lado (50% / 50%, expand=1):
     - Esquerdo: "Projeção do Mês" (Salário Puro + 4 mini-colunas separadas
       por divisores verticais sutis) com `build_kpi_subtle_gradient` opaco
     - Direito: "Veredito de Hoje" (status, Livre hoje, sugestão Liberdade/
       Prazeres sem culpa + retenção se houver) com `build_kpi_subtle_gradient`
  3. Peça Central Assinatura — Card "Curva das 4 Ondas" (via `ondas_chart_desktop`)
  4. Painel Inferior Contextual — "Detalhes da Onda Selecionada" (46% / 54%):
     - Coluna Esquerda (`expand=46`): Card Raio-X da onda selecionada +
       CTA inteligente ("Reservar R$ X em DemBox" se déficit, ou faixa
       clicável âmbar para saltar à primeira onda com déficit)
     - Coluna Direita (`expand=54`): Card "Contas & Lançamentos da Onda"
       (receitas da semana + compromissos/faturas/DemBoxes + menu `⇄ Mover`)

Blindagem Flet 1.0.1 Anti-Gray-Box:
  - ZERO `expand` em filhos diretos de `Row(wrap=True)` ou `Column(wrap=True)`.
  - ZERO `expand=True` vertical dentro de ancestrais com `scroll`.
  - Todos os `expand` numéricos são estritamente `int >= 1`.
  - Dimensões sempre finitas e não-negativas, ZERO `None` em `controls=[...]`.
  - ZERO hex de 8 dígitos; gradientes KPI 100% opacos via `build_kpi_subtle_gradient`.
  - Seleção da onda isolada em `page.session` (multi-usuário safe).
=============================================================================
"""
from __future__ import annotations

import math
from typing import Any, Callable

import flet as ft

from core import theme as T
from core.constants import (
    formatar_data_curta_br,
    formatar_moeda,
    session_get,
    session_set,
)
from core.theme import (
    RADIUS_FULL,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    borda,
    pad,
)


PRIVACY_MASK = "R$ •••"
_CENT = 0.005

_MESES_ABREV = (
    "Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
    "Jul", "Ago", "Set", "Out", "Nov", "Dez",
)

_ROTULOS_STATUS_REDUNDANTES = frozenset({
    "pago", "paga", "pendente", "coberto", "quitado", "quitada",
    "já guardado no dembox", "ja guardado no dembox",
    "parcialmente coberto", "parcial", "guardado",
})


# =============================================================================
# PALETA DESKTOP STITCH (DARK & LIGHT MODE)
# =============================================================================
def _obter_paleta_ondas_desktop(is_dark: bool) -> dict[str, Any]:
    """Tokens visuais exatos Stitch Desktop Dark & Light Mode."""
    if is_dark:
        return {
            "is_dark": True,
            "bg": "#0B0F17",
            "card_bg": "#141B26",
            "card_high": "#1C2534",
            "item_bg": "#0B0F17",
            "border": "#222D3D",
            "border_variant": "#2E3B4E",
            "text_primary": "#F3F4F6",
            "text_muted": "#9CA3AF",
            "primary": "#10B981",
            "primary_text": "#10B981",
            "on_primary": "#052E1E",
            "primary_container": "#0E2923",
            "on_primary_container": "#34D399",
            "secondary": "#F59E0B",
            "secondary_text": "#FBBF24",
            "secondary_container": "#2A1F0D",
            "on_secondary_container": "#FBBF24",
            "error": "#EF4444",
            "error_text": "#F87171",
            "error_container": "#2B1418",
            "on_error_container": "#F87171",
            "info": "#3B82F6",
            "info_text": "#60A5FA",
            "info_bg": T.cor_com_opacidade("#3B82F6", 0.16),
            "btn_primary_bg": "#10B981",
            "btn_primary_fg": "#052E1E",
            "banner_warn_bg": T.cor_com_opacidade("#2A1F0D", 0.75),
        }

    return {
        "is_dark": False,
        "bg": "#F4F6F9",
        "card_bg": "#FFFFFF",
        "card_high": "#F1F5F9",
        "item_bg": "#F8FAFC",
        "border": "#E5E7EB",
        "border_variant": "#CBD5E1",
        "text_primary": "#0F172A",
        "text_muted": "#637289",
        "primary": "#059669",
        "primary_text": "#065F46",
        "on_primary": "#FFFFFF",
        "primary_container": "#ECFDF5",
        "on_primary_container": "#065F46",
        "secondary": "#D97706",
        "secondary_text": "#92400E",
        "secondary_container": "#FEF3C7",
        "on_secondary_container": "#92400E",
        "error": "#DC2626",
        "error_text": "#DC2626",
        "error_container": "#FEE2E2",
        "on_error_container": "#991B1B",
        "info": "#2563EB",
        "info_text": "#2563EB",
        "info_bg": T.cor_com_opacidade("#3B82F6", 0.12),
        "btn_primary_bg": "#047857",
        "btn_primary_fg": "#FFFFFF",
        "banner_warn_bg": "#FEF3C7",
    }


# =============================================================================
# HELPERS PUROS DE EXTRAÇÃO, FORMATAÇÃO E SESSÃO
# =============================================================================
def _f(v: Any) -> float:
    try:
        val = float(v or 0.0)
        return val if math.isfinite(val) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _fmt_valor(
    valor: float,
    ocultar_valores: bool = False,
    *,
    signed: bool = False,
    minus_if_pos: bool = False,
) -> str:
    """Formata moeda em pt-BR (`-R$ X,XX` para negativos) respeitando privacidade (`R$ •••`)."""
    if ocultar_valores:
        return PRIVACY_MASK
    v = round(_f(valor), 2)
    if minus_if_pos:
        if v > _CENT:
            return f"-{formatar_moeda(abs(v))}"
        return formatar_moeda(0.0)
    if signed:
        if v > _CENT:
            return f"+{formatar_moeda(abs(v))}"
        if v < -_CENT:
            return f"-{formatar_moeda(abs(v))}"
        return formatar_moeda(0.0)
    if v < -_CENT:
        return f"-{formatar_moeda(abs(v))}"
    if abs(v) <= _CENT:
        return formatar_moeda(0.0)
    return formatar_moeda(abs(v))


def _onda_ordem(onda: dict[str, Any], idx: int) -> int:
    raw = onda.get("ordem") or onda.get("semana")
    try:
        n = int(raw)
        if n >= 1:
            return n
    except (TypeError, ValueError):
        pass
    return idx + 1


def _onda_eh_atual(onda: dict[str, Any]) -> bool:
    return bool(onda.get("eh_onda_atual", onda.get("semana_atual", False)))


def _onda_saldo_anterior(onda: dict[str, Any]) -> float:
    return _f(onda.get("saldo_anterior", onda.get("saldo_inicio", 0.0)))


def _onda_entrada(onda: dict[str, Any]) -> float:
    return _f(onda.get("entrada_total", onda.get("entradas", 0.0)))


def _onda_coberto(onda: dict[str, Any]) -> float:
    return _f(
        onda.get(
            "total_coberto_dembox_ou_pago",
            onda.get("saidas_alocadas", onda.get("coberto", 0.0)),
        )
    )


def _onda_pendente(onda: dict[str, Any]) -> float:
    return _f(onda.get("total_pendente", onda.get("pendente", 0.0)))


def _onda_deficit(onda: dict[str, Any]) -> float:
    return _f(onda.get("deficit_liquido", onda.get("falta_cobrir", 0.0)))


def _onda_retido(onda: dict[str, Any]) -> float:
    return _f(onda.get("retido_para_proximas_ondas", onda.get("retido", 0.0)))


def _onda_saldo_final(onda: dict[str, Any]) -> float:
    raw = onda.get("saldo_final", onda.get("saldo_fim", onda.get("sobra_projetada", 0.0)))
    return _f(raw)


def _onda_periodo_longo(onda: dict[str, Any], mes: int | None = None) -> str:
    """Formata período legível para o Raio-X (ex.: `15 a 21 Dez` ou `15–21`)."""
    d_ini = onda.get("dia_inicio")
    d_fim = onda.get("dia_fim")
    if d_ini is not None and d_fim is not None:
        try:
            di = int(d_ini)
            df = int(d_fim)
            mes_abrev = ""
            if mes is not None and 1 <= int(mes) <= 12:
                mes_abrev = f" {_MESES_ABREV[int(mes) - 1]}"
            return f"{di:02d} a {df:02d}{mes_abrev}"
        except (TypeError, ValueError):
            pass
    lbl = str(onda.get("periodo") or onda.get("label_data") or onda.get("label") or "").strip()
    if lbl:
        return lbl
    return str(onda.get("titulo") or "").strip()


def _onda_itens_compromissos(onda: dict[str, Any]) -> list[dict[str, Any]]:
    itens = [it for it in (onda.get("itens") or []) if isinstance(it, dict)]
    if not itens:
        itens = [
            it
            for it in (list(onda.get("itens_pendentes") or []) + list(onda.get("itens_cobertos") or []))
            if isinstance(it, dict)
        ]
    return itens


def _onda_receitas(onda: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in (onda.get("receitas") or []) if isinstance(r, dict)]


def obter_indice_onda_inicial(ondas: list[dict[str, Any]]) -> int:
    """Retorna o índice da Onda Atual (`eh_onda_atual` / `semana_atual`), ou 0."""
    for idx, onda in enumerate(ondas or []):
        if isinstance(onda, dict) and _onda_eh_atual(onda):
            return idx
    return 0


def normalizar_indice_onda(ondas: list[dict[str, Any]], indice: int | None) -> int:
    """Garante índice válido dentro de `ondas`, evitando `IndexError`."""
    if not ondas:
        return 0
    if indice is None:
        return obter_indice_onda_inicial(ondas)
    try:
        idx = int(indice)
    except (TypeError, ValueError):
        return obter_indice_onda_inicial(ondas)
    if 0 <= idx < len(ondas):
        return idx
    return obter_indice_onda_inicial(ondas)


def _chave_sessao_onda_selecionada(ano: int | None, mes: int | None) -> str:
    if ano is not None and mes is not None:
        return f"ondas_desktop_sel_idx_{int(ano):04d}_{int(mes):02d}"
    return "ondas_desktop_sel_idx_default"


def _formatar_lista_ondas_deficit(ordens: list[int]) -> str:
    if not ordens:
        return ""
    if len(ordens) == 1:
        return f"Onda {ordens[0]}"
    if len(ordens) == 2:
        return f"Ondas {ordens[0]} e {ordens[1]}"
    corpo = ", ".join(str(n) for n in ordens[:-1])
    return f"Ondas {corpo} e {ordens[-1]}"


def _rotulo_status_item_desktop(
    item: dict[str, Any],
    p: dict[str, Any],
) -> tuple[str, str, str, str]:
    """Retorna `(texto, bg, fg, cor_borda)` para o badge de status de um item."""
    lbl_svc = str(item.get("status_label") or "").strip().lower()
    if lbl_svc in ("parcialmente coberto", "parcial"):
        return (
            "Parcialmente coberto",
            p["secondary_container"],
            p["on_secondary_container"],
            T.cor_com_opacidade(p["secondary"], 0.30),
        )
    if lbl_svc in ("já guardado no dembox", "ja guardado no dembox", "coberta no dembox", "coberto no dembox"):
        return (
            "Já guardado no DemBox",
            p["primary_container"],
            p["on_primary_container"],
            T.cor_com_opacidade(p["primary"], 0.30),
        )
    if lbl_svc in ("pago", "paga", "quitado", "quitada"):
        return (
            "Pago",
            p["primary_container"],
            p["on_primary_container"],
            T.cor_com_opacidade(p["primary"], 0.30),
        )

    st_cob = str(item.get("status_cobertura") or "").strip().lower()
    if bool(item.get("coberto_dembox")) or st_cob in ("coberto", "dembox", "coberto_dembox", "guardado"):
        return (
            "Já guardado no DemBox",
            p["primary_container"],
            p["on_primary_container"],
            T.cor_com_opacidade(p["primary"], 0.30),
        )
    status_raw = st_cob or str(item.get("status") or item.get("status_item") or "").strip().lower()
    if status_raw in ("pago", "paga", "quitado", "quitada"):
        return (
            "Pago",
            p["primary_container"],
            p["on_primary_container"],
            T.cor_com_opacidade(p["primary"], 0.30),
        )
    if status_raw in ("parcial", "parcialmente_coberto", "parcialmente coberto"):
        return (
            "Parcialmente coberto",
            p["secondary_container"],
            p["on_secondary_container"],
            T.cor_com_opacidade(p["secondary"], 0.30),
        )
    val_cob = _f(item.get("valor_coberto"))
    val_falt = _f(item.get("valor_faltando"))
    if val_cob > _CENT and val_falt > _CENT:
        return (
            "Parcialmente coberto",
            p["secondary_container"],
            p["on_secondary_container"],
            T.cor_com_opacidade(p["secondary"], 0.30),
        )
    return (
        "Pendente",
        p["secondary_container"],
        p["on_secondary_container"],
        T.cor_com_opacidade(p["secondary"], 0.30),
    )


def _texto_secundario_item_desktop(
    item: dict[str, Any],
    st_txt: str,
    dt_curta: str,
    alocado_manual: bool,
) -> str:
    """Retorna somente informação complementar sem repetir o badge de status."""
    vistos: set[str] = {st_txt.strip().lower()}
    partes: list[str] = []

    def _add(txt: str) -> None:
        for seg in str(txt or "").split("·"):
            t = seg.strip()
            chave = t.lower()
            if not t or chave in vistos or chave in _ROTULOS_STATUS_REDUNDANTES:
                continue
            vistos.add(chave)
            partes.append(t)

    tipo = str(item.get("tipo_item") or "").strip().lower()
    if tipo == "fatura":
        _add("Cartão")
    elif tipo == "dembox":
        _add("DemBox")

    sub_svc = str(item.get("subtitulo") or "").strip()
    if sub_svc:
        _add(sub_svc)
    if dt_curta and st_txt in ("Pendente", "Parcialmente coberto") and not any("vence" in s.lower() for s in partes):
        _add(f"Vence em {dt_curta}")

    cat_it = str(item.get("categoria") or "").strip()
    if cat_it:
        _add(cat_it)
    if bool(item.get("ponte_virada")):
        _add("Ponte da Virada")
    if alocado_manual:
        _add("Alocado manualmente")
    return " · ".join(partes)


def _resolver_builder_curva_ondas() -> Callable[..., ft.Container]:
    from views.widgets.ondas_chart_desktop import construir_card_curva_ondas_desktop
    return construir_card_curva_ondas_desktop


def calcular_largura_grafico_desktop(page: ft.Page | None) -> float:
    """Estima largura útil finita do card do gráfico no Desktop (nunca <= 0)."""
    raw_w = getattr(page, "width", None) if page is not None else None
    if raw_w is None:
        return 1000.0
    try:
        w = float(raw_w)
        if not math.isfinite(w) or w <= 0:
            return 1000.0
        # Desconta sidebar (~224px) e paddings laterais do shell/card (~96px)
        return max(720.0, min(1160.0, round(w - 320.0, 1)))
    except (TypeError, ValueError):
        return 1000.0


# =============================================================================
# 1. BARRA DE SUBTÍTULO + CONTROLE "PONTE DA VIRADA" (1 LINHA LIMPA)
# =============================================================================
def construir_barra_subtitulo_ponte_desktop(
    *,
    ponte_ativa: bool = False,
    ponte_dias: int = 3,
    is_dark: bool = True,
    carregando: bool = False,
    on_toggle_ponte: Callable[[bool], Any] | None = None,
    on_select_ponte_dias: Callable[[int], Any] | None = None,
) -> ft.Row:
    """
    1 linha limpa sem repetir o título 'Plano de Ondas':
    - Esquerda: subtítulo discreto (+ spinner sutil se carregando)
    - Direita: pílula compacta 'Ponte da Virada' com ft.Switch real
      (+ chips de janela 1d..5d apenas quando ativa)
    """
    p = _obter_paleta_ondas_desktop(is_dark)

    def _on_sw_change(e: ft.ControlEvent) -> None:
        if callable(on_toggle_ponte):
            on_toggle_ponte(bool(getattr(e.control, "value", False)))

    sw_ponte = ft.Switch(
        data="ondas_desktop_ponte_switch",
        value=bool(ponte_ativa),
        active_color=p["primary"],
        scale=0.82,
        tooltip="Antecipa contas dos primeiros dias do mês seguinte para a última onda deste mês.",
        on_change=_on_sw_change,
    )

    pilula_ponte = ft.Container(
        data="ondas_desktop_ponte_pill",
        border_radius=999,
        bgcolor=p["card_bg"],
        border=borda(1, p["primary"] if ponte_ativa else p["border"]),
        shadow=T.card_shadow(is_dark),
        padding=pad(h=14, v=4),
        content=ft.Row(
            spacing=8,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(
                    ft.Icons.CALENDAR_MONTH_ROUNDED,
                    size=16,
                    color=p["primary"],
                ),
                ft.Text(
                    "Ponte da Virada",
                    size=12.5,
                    weight=ft.FontWeight.W_600,
                    color=p["text_primary"],
                    max_lines=1,
                ),
                sw_ponte,
            ],
        ),
    )

    controles_dir: list[ft.Control] = []
    if ponte_ativa:
        dias_sel = max(1, min(5, int(ponte_dias or 3)))
        chips_dias: list[ft.Control] = [
            ft.Text(
                "Janela:",
                size=11.5,
                weight=ft.FontWeight.W_500,
                color=p["text_muted"],
            )
        ]
        for d in range(1, 6):
            ativo_d = d == dias_sel
            chips_dias.append(
                ft.Container(
                    data=f"ondas_desktop_ponte_dias_{d}",
                    padding=pad(h=9, v=4),
                    border_radius=999,
                    bgcolor=p["btn_primary_bg"] if ativo_d else p["card_bg"],
                    border=borda(1, p["btn_primary_bg"] if ativo_d else p["border"]),
                    ink=callable(on_select_ponte_dias),
                    on_click=(
                        (lambda _, _d=d: on_select_ponte_dias(_d))
                        if callable(on_select_ponte_dias)
                        else None
                    ),
                    content=ft.Text(
                        f"{d}d",
                        size=11.5,
                        weight=ft.FontWeight.W_700 if ativo_d else ft.FontWeight.W_500,
                        color=p["btn_primary_fg"] if ativo_d else p["text_primary"],
                    ),
                )
            )
        controles_dir.append(
            ft.Row(
                data="ondas_desktop_ponte_dias_row",
                spacing=4,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=chips_dias,
            )
        )
    controles_dir.append(pilula_ponte)

    controles_esq: list[ft.Control] = [
        ft.Text(
            "Visualize o sobe e desce do seu caixa semana a semana e mova contas entre ondas",
            data="ondas_desktop_subtitle",
            size=13.5,
            color=p["text_muted"],
            max_lines=2,
            overflow=ft.TextOverflow.ELLIPSIS,
            expand=True,
        ),
    ]
    if carregando:
        controles_esq.append(
            ft.ProgressRing(
                width=16,
                height=16,
                stroke_width=2.0,
                color=p["primary"],
            )
        )

    return ft.Row(
        data="ondas_desktop_header_bar",
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=16,
        controls=[
            ft.Container(
                expand=True,
                content=ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=controles_esq,
                ),
            ),
            ft.Row(
                spacing=10,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=controles_dir,
            ),
        ],
    )


# =============================================================================
# 2. LINHA SUPERIOR — 2 CARDS EXECUTIVOS LADO A LADO (50% / 50%)
# =============================================================================
def construir_kpis_executivos_ondas_desktop(
    resumo: dict[str, Any],
    ondas: list[dict[str, Any]],
    *,
    is_dark: bool = True,
    ocultar_valores: bool = False,
) -> ft.Row:
    """
    2 Cards Executivos iguais (expand=1 cada) usando obrigatoriamente
    `T.build_kpi_subtle_gradient(accent_hex, is_dark)` (mistura RGB 100% opaca):
      - Esquerdo: Projeção do Mês (Salário Puro) + 4 mini-colunas
      - Direito: Veredito de Hoje (Livre hoje + Liberdade/Prazeres sem culpa)
    """
    p = _obter_paleta_ondas_desktop(is_dark)
    sombra = T.card_shadow(is_dark)
    res = resumo if isinstance(resumo, dict) else {}

    sal_puro = _f(res.get("salario_puro_projetado"))
    tot_ent = _f(res.get("total_entradas"))
    tot_comp = _f(res.get("total_compromissos"))
    tot_cob = _f(res.get("total_coberto"))
    tot_pend = _f(res.get("total_pendente"))

    livre_hoje = _f(res.get("sobra_real_hoje"))
    retido_hoje = _f(res.get("retido_proximas_ondas_hoje"))
    detalhes_ret = list(res.get("detalhes_retencao_hoje") or [])
    sug_lib = _f(res.get("sugestao_liberdade_hoje"))
    sug_praz = _f(res.get("sugestao_prazeres_hoje"))
    perc_lib = int(round(_f(res.get("perc_liberdade", 25.0))))
    perc_praz = int(round(_f(res.get("perc_prazeres", 75.0))))
    todas_cobertas = bool(res.get("todas_futuras_cobertas", True))

    qtd_ondas = len(ondas or [])
    rotulo_ondas = f"{qtd_ondas} {'onda' if qtd_ondas == 1 else 'ondas'}"

    # ── Card Esquerdo: Projeção do Mês (Salário Puro) ─────────────────────────
    def _mini_col(
        titulo: str,
        valor: float,
        cor_val: str,
        *,
        pad_left: int = 10,
        pad_right: int = 10,
    ) -> ft.Container:
        return ft.Container(
            expand=1,
            padding=pad(left=pad_left, right=pad_right, top=0, bottom=0),
            content=ft.Column(
                spacing=2,
                controls=[
                    ft.Text(
                        titulo,
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=p["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        _fmt_valor(valor, ocultar_valores),
                        size=12.5,
                        weight=ft.FontWeight.W_700,
                        color=cor_val,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

    def _vdiv() -> ft.Container:
        return ft.Container(width=1, height=32, bgcolor=p["border"])

    cor_sal_puro = p["primary_text"] if sal_puro >= -_CENT else p["error_text"]
    accent_projecao = "#10B981" if is_dark else "#059669"

    card_projecao = ft.Container(
        data="ondas_desktop_kpi_projecao",
        expand=1,
        bgcolor=p["card_bg"],
        gradient=T.build_kpi_subtle_gradient(accent_projecao, is_dark),
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=16),
        content=ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Row(
                            spacing=8,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(
                                    ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED,
                                    size=18,
                                    color=p["primary"],
                                ),
                                ft.Text(
                                    "Projeção do Mês",
                                    size=14,
                                    weight=ft.FontWeight.W_600,
                                    color=p["text_primary"],
                                    max_lines=1,
                                ),
                            ],
                        ),
                        ft.Container(
                            data="ondas_desktop_kpi_projecao_badge",
                            padding=pad(h=10, v=3),
                            border_radius=RADIUS_FULL,
                            bgcolor=p["card_high"],
                            border=borda(1, p["border"]),
                            content=ft.Text(
                                rotulo_ondas,
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=p["text_muted"] if is_dark else p["text_primary"],
                                max_lines=1,
                            ),
                        ),
                    ],
                ),
                ft.Text(
                    _fmt_valor(sal_puro, ocultar_valores),
                    data="ondas_desktop_kpi_projecao_valor",
                    size=28,
                    weight=ft.FontWeight.BOLD,
                    color=cor_sal_puro,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
                ft.Container(
                    padding=pad(top=10),
                    border=ft.Border(top=ft.BorderSide(1, p["border"])),
                    content=ft.Row(
                        spacing=0,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            _mini_col("Entradas", tot_ent, p["primary_text"], pad_left=0, pad_right=8),
                            _vdiv(),
                            _mini_col("Compromissos", tot_comp, p["text_primary"], pad_left=10, pad_right=8),
                            _vdiv(),
                            _mini_col("Coberto", tot_cob, p["primary_text"], pad_left=10, pad_right=8),
                            _vdiv(),
                            _mini_col(
                                "Pendente",
                                tot_pend,
                                p["secondary_text"] if tot_pend > _CENT else p["text_muted"],
                                pad_left=10,
                                pad_right=0,
                            ),
                        ],
                    ),
                ),
            ],
        ),
    )

    # ── Card Direito: Veredito de Hoje ────────────────────────────────────────
    tem_alerta_deficit = not todas_cobertas
    tem_retencao = retido_hoje > _CENT

    if tem_alerta_deficit and livre_hoje <= _CENT:
        veredito_accent = "#EF4444" if is_dark else "#DC2626"
        badge_bg = p["error_container"]
        badge_fg = p["on_error_container"]
        badge_border = T.cor_com_opacidade(p["error"], 0.30)
        badge_texto = (
            f"Retido {_fmt_valor(retido_hoje, ocultar_valores)}"
            if tem_retencao
            else "Atenção: déficit nas próximas ondas"
        )
    elif tem_retencao or tem_alerta_deficit:
        veredito_accent = "#F59E0B" if is_dark else "#D97706"
        badge_bg = p["secondary_container"]
        badge_fg = p["on_secondary_container"]
        badge_border = T.cor_com_opacidade(p["secondary"], 0.35)
        badge_texto = (
            f"Retido {_fmt_valor(retido_hoje, ocultar_valores)} p/ próx. ondas"
            if tem_retencao
            else "Atenção nas próximas ondas"
        )
    else:
        veredito_accent = "#10B981" if is_dark else "#059669"
        badge_bg = p["primary_container"]
        badge_fg = p["on_primary_container"]
        badge_border = T.cor_com_opacidade(p["primary"], 0.30)
        badge_texto = "✓ Próximas ondas cobertas"

    cor_livre_hoje = (
        p["primary_text"]
        if livre_hoje > _CENT
        else (p["error_text"] if tem_alerta_deficit else p["secondary_text"])
    )

    veredito_children: list[ft.Control] = [
        ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Row(
                    spacing=8,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(
                            ft.Icons.VERIFIED_USER_ROUNDED,
                            size=18,
                            color=veredito_accent,
                        ),
                        ft.Text(
                            "Veredito de Hoje",
                            size=14,
                            weight=ft.FontWeight.W_600,
                            color=p["text_primary"],
                            max_lines=1,
                        ),
                        ft.Container(
                            data="ondas_desktop_veredito_badge",
                            padding=pad(h=10, v=3),
                            border_radius=RADIUS_FULL,
                            bgcolor=badge_bg,
                            border=borda(1, badge_border),
                            content=ft.Text(
                                badge_texto,
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=badge_fg,
                                max_lines=1,
                            ),
                        ),
                    ],
                ),
                ft.Text(
                    f"Livre hoje: {_fmt_valor(livre_hoje, ocultar_valores)}",
                    data="ondas_desktop_veredito_livre",
                    size=14,
                    weight=ft.FontWeight.BOLD,
                    color=cor_livre_hoje,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ],
        ),
    ]

    if tem_retencao:
        alvos_ret = ", ".join(
            str(d.get("label_data") or d.get("titulo_destino") or "")
            for d in detalhes_ret
            if isinstance(d, dict) and (d.get("label_data") or d.get("titulo_destino"))
        )
        txt_ret_det = f"Retido p/ próximas ondas: {_fmt_valor(retido_hoje, ocultar_valores)}"
        if alvos_ret:
            txt_ret_det += f" ({alvos_ret})"
        veredito_children.append(
            ft.Container(
                data="ondas_desktop_veredito_retencao",
                padding=pad(h=10, v=6),
                border_radius=RADIUS_SM,
                bgcolor=p["secondary_container"],
                border=borda(1, T.cor_com_opacidade(p["secondary"], 0.30)),
                content=ft.Row(
                    spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(
                            ft.Icons.LOCK_CLOCK_ROUNDED,
                            size=14,
                            color=p["on_secondary_container"],
                        ),
                        ft.Text(
                            txt_ret_det,
                            size=11.5,
                            weight=ft.FontWeight.W_600,
                            color=p["on_secondary_container"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            expand=True,
                        ),
                    ],
                ),
            )
        )

    bloco_sugestoes = ft.Column(
        spacing=8,
        controls=[
            ft.Text(
                "Sugestão para a sobra de hoje:",
                size=12,
                color=p["text_muted"],
            ),
            ft.Row(
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        data="ondas_desktop_sugestao_liberdade",
                        expand=1,
                        border_radius=10,
                        bgcolor=p["primary_container"],
                        border=borda(1, T.cor_com_opacidade(p["primary"], 0.25)),
                        padding=pad(h=12, v=10),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=6,
                            controls=[
                                ft.Text(
                                    f"Liberdade ({perc_lib}%):",
                                    size=11.5,
                                    weight=ft.FontWeight.W_600,
                                    color=p["on_primary_container"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    expand=True,
                                ),
                                ft.Text(
                                    _fmt_valor(sug_lib, ocultar_valores),
                                    size=13.5,
                                    weight=ft.FontWeight.BOLD,
                                    color=p["primary_text"],
                                    max_lines=1,
                                ),
                            ],
                        ),
                    ),
                    ft.Container(
                        data="ondas_desktop_sugestao_prazeres",
                        expand=1,
                        border_radius=10,
                        bgcolor=p["card_high"],
                        border=borda(1, p["border"]),
                        padding=pad(h=12, v=10),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=6,
                            controls=[
                                ft.Text(
                                    f"Prazeres sem culpa ({perc_praz}%):",
                                    size=11.5,
                                    weight=ft.FontWeight.W_600,
                                    color=p["text_muted"] if is_dark else p["text_primary"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    expand=True,
                                ),
                                ft.Text(
                                    _fmt_valor(sug_praz, ocultar_valores),
                                    size=13.5,
                                    weight=ft.FontWeight.BOLD,
                                    color=p["text_primary"],
                                    max_lines=1,
                                ),
                            ],
                        ),
                    ),
                ],
            ),
        ],
    )
    veredito_children.append(bloco_sugestoes)

    card_veredito = ft.Container(
        data="ondas_desktop_kpi_veredito",
        expand=1,
        bgcolor=p["card_bg"],
        gradient=T.build_kpi_subtle_gradient(veredito_accent, is_dark),
        border_radius=18,
        border=borda(1, T.cor_com_opacidade(veredito_accent, 0.35 if is_dark else 0.32)),
        shadow=sombra,
        padding=pad(all_=16),
        content=ft.Column(
            spacing=12,
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=veredito_children,
        ),
    )

    return ft.Row(
        data="ondas_desktop_kpis_row",
        spacing=16,
        vertical_alignment=ft.CrossAxisAlignment.START,
        controls=[card_projecao, card_veredito],
    )


# =============================================================================
# 4. PAINEL INFERIOR CONTEXTUAL — DETALHES DA ONDA SELECIONADA (46% / 54%)
# =============================================================================
def _construir_card_raio_x_onda(
    ondas: list[dict[str, Any]],
    selected_index: int,
    *,
    mes: int | None = None,
    is_dark: bool = True,
    ocultar_valores: bool = False,
    on_select_wave: Callable[[int], Any] | None = None,
    on_reservar_dembox: Callable[[dict[str, Any]], Any] | None = None,
) -> ft.Container:
    """Coluna Esquerda (`expand=46`): Raio-X financeiro completo da onda selecionada."""
    p = _obter_paleta_ondas_desktop(is_dark)
    sombra = T.card_shadow(is_dark)
    idx_sel = normalizar_indice_onda(ondas, selected_index)
    onda = ondas[idx_sel]

    ordem = _onda_ordem(onda, idx_sel)
    periodo_txt = _onda_periodo_longo(onda, mes=mes)
    titulo_rx = f"Onda {ordem} · {periodo_txt}" if periodo_txt else f"Onda {ordem}"

    eh_atual = _onda_eh_atual(onda)
    status_ent = str(onda.get("status_entrada") or onda.get("status") or "").strip().lower()
    saldo_ant = _onda_saldo_anterior(onda)
    entrada = _onda_entrada(onda)
    coberto = _onda_coberto(onda)
    ponte_cob = _f(onda.get("cobertura_dembox_ponte"))
    retido = _onda_retido(onda)
    det_ret = list(onda.get("detalhes_retencao") or [])
    pendente = _onda_pendente(onda)
    deficit = _onda_deficit(onda)
    saldo_final = _onda_saldo_final(onda)

    # Badges de status no topo do Raio-X
    badges: list[ft.Control] = []
    if eh_atual:
        badges.append(
            ft.Container(
                padding=pad(h=10, v=3),
                border_radius=RADIUS_FULL,
                bgcolor=p["primary_container"],
                border=borda(1, T.cor_com_opacidade(p["primary"], 0.30)),
                content=ft.Text(
                    "Semana atual",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["on_primary_container"],
                ),
            )
        )
    elif entrada > _CENT or status_ent in ("recebida", "parcial", "prevista"):
        lbl_ent = (
            "Recebida"
            if status_ent in ("recebida", "pago", "recebido")
            else ("Parcial" if status_ent == "parcial" else "Prevista")
        )
        badges.append(
            ft.Container(
                padding=pad(h=10, v=3),
                border_radius=RADIUS_FULL,
                bgcolor=p["card_high"],
                border=borda(1, p["border"]),
                content=ft.Text(
                    lbl_ent,
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["text_muted"],
                ),
            )
        )

    if deficit > _CENT:
        badges.append(
            ft.Container(
                data="ondas_desktop_rx_status_badge",
                padding=pad(h=10, v=3),
                border_radius=RADIUS_FULL,
                bgcolor=p["error_container"],
                border=borda(1, T.cor_com_opacidade(p["error"], 0.30)),
                content=ft.Text(
                    f"Falta {_fmt_valor(deficit, ocultar_valores)}",
                    size=11,
                    weight=ft.FontWeight.W_700,
                    color=p["on_error_container"],
                ),
            )
        )
    elif retido > _CENT:
        badges.append(
            ft.Container(
                data="ondas_desktop_rx_status_badge",
                padding=pad(h=10, v=3),
                border_radius=RADIUS_FULL,
                bgcolor=p["secondary_container"],
                border=borda(1, T.cor_com_opacidade(p["secondary"], 0.35)),
                content=ft.Text(
                    f"Retém {_fmt_valor(retido, ocultar_valores)}",
                    size=11,
                    weight=ft.FontWeight.W_700,
                    color=p["on_secondary_container"],
                ),
            )
        )
    else:
        badges.append(
            ft.Container(
                data="ondas_desktop_rx_status_badge",
                padding=pad(h=10, v=3),
                border_radius=RADIUS_FULL,
                bgcolor=p["primary_container"],
                border=borda(1, T.cor_com_opacidade(p["primary"], 0.30)),
                content=ft.Text(
                    "Coberta · No azul",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["on_primary_container"],
                ),
            )
        )

    def _linha_fluxo(
        rotulo: str,
        valor_str: str,
        cor_val: str,
        *,
        sub_rotulo: str | None = None,
        destaque_bg: str | None = None,
        destaque_border: str | None = None,
        cor_rotulo: str | None = None,
        mostrar_divisor_baixo: bool = True,
        data_id: str | None = None,
    ) -> ft.Container:
        col_esq_ctrls: list[ft.Control] = [
            ft.Text(
                rotulo,
                size=12.5,
                weight=ft.FontWeight.W_600 if destaque_bg else ft.FontWeight.W_500,
                color=cor_rotulo or p["text_muted"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        ]
        if sub_rotulo:
            col_esq_ctrls.append(
                ft.Text(
                    sub_rotulo,
                    size=11,
                    color=cor_rotulo or p["text_muted"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                )
            )
        row_inner = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Column(spacing=1, expand=True, controls=col_esq_ctrls),
                ft.Text(
                    valor_str,
                    size=13,
                    weight=ft.FontWeight.W_700,
                    color=cor_val,
                    max_lines=1,
                ),
            ],
        )
        if destaque_bg:
            return ft.Container(
                data=data_id,
                margin=pad(v=4),
                padding=pad(h=10, v=8),
                border_radius=RADIUS_SM,
                bgcolor=destaque_bg,
                border=borda(1, destaque_border or p["border"]),
                content=row_inner,
            )
        return ft.Container(
            data=data_id,
            padding=pad(v=9),
            border=(
                ft.Border(bottom=ft.BorderSide(1, T.cor_com_opacidade(p["border"], 0.70)))
                if mostrar_divisor_baixo
                else None
            ),
            content=row_inner,
        )

    lbl_saldo_ant = f"Saldo trazido da Onda {ordem - 1}" if ordem > 1 else "Saldo anterior"
    cor_saldo_ant = (
        p["error_text"]
        if saldo_ant < -_CENT
        else (p["primary_text"] if saldo_ant > _CENT else p["text_primary"])
    )

    linhas_fluxo: list[ft.Control] = [
        _linha_fluxo(
            lbl_saldo_ant,
            _fmt_valor(saldo_ant, ocultar_valores, signed=(abs(saldo_ant) > _CENT)),
            cor_saldo_ant,
            data_id="ondas_desktop_rx_saldo_anterior",
        ),
        _linha_fluxo(
            "Entradas da semana",
            _fmt_valor(entrada, ocultar_valores, signed=(entrada > _CENT)),
            p["primary_text"] if entrada > _CENT else p["text_muted"],
            data_id="ondas_desktop_rx_entradas",
        ),
        _linha_fluxo(
            "Já coberto / Alocado",
            _fmt_valor(coberto, ocultar_valores),
            p["text_primary"],
            sub_rotulo=(
                f"Inclui {_fmt_valor(ponte_cob, ocultar_valores)} DemBox Ponte"
                if ponte_cob > _CENT
                else None
            ),
            data_id="ondas_desktop_rx_coberto",
        ),
    ]

    # Retido p/ próximas ondas: SEMPRE destacado em âmbar quando > 0
    if retido > _CENT:
        destinos_ret = ", ".join(
            str(d.get("titulo_destino") or d.get("label_data") or "")
            for d in det_ret
            if isinstance(d, dict) and (d.get("titulo_destino") or d.get("label_data"))
        )
        linhas_fluxo.append(
            _linha_fluxo(
                "Retido p/ próximas ondas",
                _fmt_valor(retido, ocultar_valores),
                p["on_secondary_container"],
                sub_rotulo=f"Destino: {destinos_ret}" if destinos_ret else None,
                destaque_bg=p["secondary_container"],
                destaque_border=T.cor_com_opacidade(p["secondary"], 0.35),
                cor_rotulo=p["on_secondary_container"],
                mostrar_divisor_baixo=False,
                data_id="ondas_desktop_rx_retido",
            )
        )

    linhas_fluxo.append(
        _linha_fluxo(
            "Pendente nesta onda",
            _fmt_valor(pendente, ocultar_valores),
            p["secondary_text"] if pendente > _CENT else p["text_primary"],
            mostrar_divisor_baixo=True,
            data_id="ondas_desktop_rx_pendente",
        )
    )

    # Linha principal: Saldo final da Onda <N>
    cor_saldo_final = p["primary_text"] if saldo_final >= -_CENT else p["error_text"]
    linhas_fluxo.append(
        ft.Container(
            data="ondas_desktop_rx_saldo_final",
            padding=pad(top=12, bottom=2),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Text(
                        f"Saldo final da Onda {ordem}",
                        size=14,
                        weight=ft.FontWeight.W_700,
                        color=p["text_primary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                    ft.Text(
                        _fmt_valor(saldo_final, ocultar_valores, signed=True),
                        data="ondas_desktop_rx_saldo_final_valor",
                        size=20,
                        weight=ft.FontWeight.BOLD,
                        color=cor_saldo_final,
                        max_lines=1,
                    ),
                ],
            ),
        )
    )

    # Rodapé de Ação Inteligente
    rodape_ctrl: ft.Control | None = None
    if deficit > _CENT:
        # Onda selecionada tem déficit -> botão verde esmeralda largura total
        rodape_ctrl = ft.Container(
            data="ondas_desktop_btn_reservar_dembox",
            height=42,
            border_radius=RADIUS_MD,
            bgcolor=p["btn_primary_bg"],
            alignment=ft.Alignment(0, 0),
            padding=pad(h=16, v=0),
            ink=callable(on_reservar_dembox),
            on_click=(
                (lambda _, _o=onda: on_reservar_dembox(_o))
                if callable(on_reservar_dembox)
                else None
            ),
            content=ft.Row(
                spacing=8,
                tight=True,
                alignment=ft.MainAxisAlignment.CENTER,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        ft.Icons.SAVINGS_ROUNDED,
                        size=17,
                        color=p["btn_primary_fg"],
                    ),
                    ft.Text(
                        f"Reservar {_fmt_valor(deficit, ocultar_valores)} em DemBox",
                        size=13,
                        weight=ft.FontWeight.W_700,
                        color=p["btn_primary_fg"],
                        max_lines=1,
                    ),
                ],
            ),
        )
    else:
        # Onda no azul: verificar se existem outras ondas com déficit no mês
        outras_com_deficit: list[tuple[int, int]] = []
        for i_o, o_it in enumerate(ondas):
            if i_o == idx_sel:
                continue
            if _onda_deficit(o_it) > _CENT:
                outras_com_deficit.append((i_o, _onda_ordem(o_it, i_o)))

        if outras_com_deficit:
            primeiro_idx_def = outras_com_deficit[0][0]
            rotulo_defs = _formatar_lista_ondas_deficit([n for _, n in outras_com_deficit])
            rodape_ctrl = ft.Container(
                data="ondas_desktop_banner_outras_ondas_deficit",
                border_radius=10,
                bgcolor=p["banner_warn_bg"],
                border=borda(1, T.cor_com_opacidade(p["secondary"], 0.35)),
                padding=pad(h=12, v=10),
                ink=callable(on_select_wave),
                on_click=(
                    (lambda _, _target=primeiro_idx_def: on_select_wave(_target))
                    if callable(on_select_wave)
                    else None
                ),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Text(
                            f"{rotulo_defs} com déficit · Clique aqui para revisar e reservar em DemBox ›",
                            size=11.5,
                            weight=ft.FontWeight.W_600,
                            color=p["on_secondary_container"],
                            max_lines=2,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            expand=True,
                        ),
                    ],
                ),
            )

    cabecalho_rx = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        wrap=True,
        controls=[
            ft.Text(
                titulo_rx,
                data="ondas_desktop_rx_titulo",
                size=15.5,
                weight=ft.FontWeight.W_700,
                color=p["text_primary"],
            ),
            ft.Row(
                spacing=6,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=badges,
            ),
        ],
    )

    col_rx_controls: list[ft.Control] = [
        cabecalho_rx,
        ft.Column(spacing=0, controls=linhas_fluxo),
    ]
    if rodape_ctrl is not None:
        col_rx_controls.append(rodape_ctrl)

    return ft.Container(
        data="ondas_desktop_raio_x_card",
        expand=46,
        bgcolor=p["card_bg"],
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=16),
        content=ft.Column(
            spacing=12,
            controls=col_rx_controls,
        ),
    )


def _construir_card_itens_onda(
    ondas: list[dict[str, Any]],
    selected_index: int,
    *,
    is_dark: bool = True,
    ocultar_valores: bool = False,
    on_mover_item: Callable[[str, str | None], Any] | None = None,
) -> ft.Container:
    """Coluna Direita (`expand=54`): Contas & Lançamentos da onda selecionada."""
    p = _obter_paleta_ondas_desktop(is_dark)
    sombra = T.card_shadow(is_dark)
    idx_sel = normalizar_indice_onda(ondas, selected_index)
    onda = ondas[idx_sel]
    onda_id = str(onda.get("onda_id") or "")

    receitas = _onda_receitas(onda)
    itens = _onda_itens_compromissos(onda)
    total_itens = len(receitas) + len(itens)
    rotulo_qtd = f"{total_itens} {'item' if total_itens == 1 else 'itens'}"

    linhas_ui: list[ft.Control] = []

    # 1) Entradas / receitas previstas ou recebidas na semana
    for r_idx, rec in enumerate(receitas):
        desc_r = str(rec.get("descricao") or rec.get("titulo") or "Receita / Salário").strip()
        val_r = _f(rec.get("valor"))
        dt_r = formatar_data_curta_br(rec.get("data")) or str(onda.get("label_data") or "")
        eh_pago_r = bool(rec.get("pago")) or str(rec.get("status") or "").strip().lower() in (
            "pago", "recebido", "recebida", "efetivado",
        )
        conta_r = str(rec.get("conta_nome") or rec.get("conta") or "").strip()
        sub_r = "Entrada recebida" if eh_pago_r else "Entrada prevista"
        if conta_r:
            sub_r = f"{sub_r} · {conta_r}"

        linhas_ui.append(
            ft.Container(
                data=f"ondas_desktop_receita_row_{r_idx}",
                border_radius=RADIUS_MD,
                bgcolor=p["item_bg"],
                border=borda(1, p["border"]),
                padding=pad(h=14, v=11),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=12,
                    controls=[
                        ft.Row(
                            spacing=10,
                            expand=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Container(
                                    padding=pad(h=9, v=3),
                                    border_radius=RADIUS_FULL,
                                    bgcolor=p["primary_container"],
                                    border=borda(1, T.cor_com_opacidade(p["primary"], 0.30)),
                                    content=ft.Text(
                                        dt_r or "--/--",
                                        size=11,
                                        weight=ft.FontWeight.W_600,
                                        color=p["on_primary_container"],
                                    ),
                                ),
                                ft.Container(
                                    width=32,
                                    height=32,
                                    border_radius=RADIUS_SM,
                                    bgcolor=p["primary_container"],
                                    alignment=ft.Alignment(0, 0),
                                    content=ft.Icon(
                                        ft.Icons.ARROW_UPWARD_ROUNDED,
                                        size=16,
                                        color=p["primary"],
                                    ),
                                ),
                                ft.Column(
                                    spacing=2,
                                    expand=True,
                                    controls=[
                                        ft.Text(
                                            desc_r,
                                            size=13,
                                            weight=ft.FontWeight.W_600,
                                            color=p["text_primary"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                        ft.Text(
                                            sub_r,
                                            size=11.5,
                                            color=p["text_muted"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        ft.Text(
                            _fmt_valor(val_r, ocultar_valores, signed=True),
                            size=13.5,
                            weight=ft.FontWeight.W_700,
                            color=p["primary_text"],
                            max_lines=1,
                        ),
                    ],
                ),
            )
        )

    # 2) Compromissos / Faturas / DemBoxes / Despesas da semana
    for i_idx, it in enumerate(itens):
        item_chave = str(it.get("item_chave") or it.get("chave") or it.get("id") or "")
        desc = str(it.get("titulo") or it.get("descricao") or it.get("nome") or "Compromisso").strip()
        val_raw = (
            it.get("valor_total")
            if it.get("valor_total") is not None
            else (it.get("valor") if it.get("valor") is not None else it.get("valor_faltando"))
        )
        val_it = _f(val_raw)
        dt_it = formatar_data_curta_br(it.get("data") or it.get("data_vencimento"))
        alocado_manual = bool(it.get("alocado_manualmente", it.get("alocacao_manual", False)))
        tipo_it = str(it.get("tipo_item") or "").strip().lower()

        st_txt, st_bg, st_fg, st_border = _rotulo_status_item_desktop(it, p)
        sub_txt = _texto_secundario_item_desktop(it, st_txt, dt_it, alocado_manual)
        eh_pendente_it = st_txt in ("Pendente", "Parcialmente coberto")

        # Pílula de data
        dt_bg = p["secondary_container"] if eh_pendente_it else p["card_high"]
        dt_fg = p["on_secondary_container"] if eh_pendente_it else p["text_muted"]
        dt_bdr = T.cor_com_opacidade(p["secondary"], 0.30) if eh_pendente_it else p["border"]

        # Ícone do tipo de item
        if tipo_it in ("fatura", "provisao_fatura"):
            ic_name = ft.Icons.CREDIT_CARD_ROUNDED
            ic_color = p["info_text"]
            ic_bg = p["info_bg"]
        elif tipo_it == "dembox":
            ic_name = ft.Icons.INVENTORY_2_ROUNDED
            ic_color = p["primary"]
            ic_bg = p["primary_container"]
        else:
            ic_name = ft.Icons.RECEIPT_LONG_ROUNDED
            ic_color = p["secondary"] if eh_pendente_it else p["text_muted"]
            ic_bg = p["secondary_container"] if eh_pendente_it else p["card_high"]

        # Menu rápido `⇄ Mover` nos itens elegíveis
        menu_items: list[ft.PopupMenuItem] = []
        if item_chave and (eh_pendente_it or alocado_manual):
            for o_idx, outra in enumerate(ondas):
                oid_dest = str(outra.get("onda_id") or "")
                if not oid_dest or oid_dest == onda_id:
                    continue
                ord_dest = _onda_ordem(outra, o_idx)
                lbl_dest_curto = str(outra.get("label_data") or outra.get("periodo") or "").strip()
                rot_dest = f"Onda {ord_dest} · {lbl_dest_curto}" if lbl_dest_curto else f"Onda {ord_dest}"
                menu_items.append(
                    ft.PopupMenuItem(
                        content=ft.Text(
                            f"Mover para {rot_dest}",
                            size=12.5,
                            color=p["text_primary"],
                        ),
                        on_click=(
                            (lambda _, _k=item_chave, _o=oid_dest: on_mover_item(_k, _o))
                            if callable(on_mover_item)
                            else None
                        ),
                    )
                )
            if alocado_manual or menu_items:
                menu_items.append(
                    ft.PopupMenuItem(
                        content=ft.Text(
                            "Restaurar onda padrão",
                            size=12.5,
                            weight=ft.FontWeight.W_600,
                            color=p["primary_text"],
                        ),
                        on_click=(
                            (lambda _, _k=item_chave: on_mover_item(_k, None))
                            if callable(on_mover_item)
                            else None
                        ),
                    )
                )

        controles_dir_item: list[ft.Control] = [
            ft.Text(
                _fmt_valor(val_it, ocultar_valores, minus_if_pos=True),
                size=13.5,
                weight=ft.FontWeight.W_700,
                color=p["text_primary"],
                max_lines=1,
            ),
        ]
        if menu_items:
            controles_dir_item.append(
                ft.PopupMenuButton(
                    data=f"ondas_desktop_btn_mover_{i_idx}",
                    tooltip="Mover conta para outra onda",
                    padding=0,
                    bgcolor=p["card_bg"],
                    menu_position=ft.PopupMenuPosition.UNDER,
                    items=menu_items,
                    content=ft.Container(
                        height=32,
                        padding=pad(h=10, v=0),
                        border_radius=RADIUS_SM,
                        bgcolor=p["card_high"] if is_dark else p["card_bg"],
                        border=borda(1, p["border"]),
                        alignment=ft.Alignment(0, 0),
                        content=ft.Text(
                            "⇄ Mover",
                            size=11.5,
                            weight=ft.FontWeight.W_600,
                            color=p["text_primary"],
                            max_lines=1,
                        ),
                    ),
                )
            )

        linha_titulo_item = ft.Row(
            spacing=8,
            wrap=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    desc,
                    size=13,
                    weight=ft.FontWeight.W_600,
                    color=p["text_primary"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
                ft.Container(
                    padding=pad(h=8, v=2),
                    border_radius=RADIUS_FULL,
                    bgcolor=st_bg,
                    border=borda(1, st_border),
                    content=ft.Text(
                        st_txt,
                        size=10.5,
                        weight=ft.FontWeight.W_600,
                        color=st_fg,
                        max_lines=1,
                    ),
                ),
            ],
        )

        col_info_item_ctrls: list[ft.Control] = [linha_titulo_item]
        if sub_txt:
            col_info_item_ctrls.append(
                ft.Text(
                    sub_txt,
                    size=11.5,
                    color=p["text_muted"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                )
            )

        linhas_ui.append(
            ft.Container(
                data=f"ondas_desktop_item_row_{i_idx}",
                border_radius=RADIUS_MD,
                bgcolor=p["item_bg"],
                border=borda(1, p["border"]),
                padding=pad(h=14, v=11),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=12,
                    controls=[
                        ft.Row(
                            spacing=10,
                            expand=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Container(
                                    padding=pad(h=9, v=3),
                                    border_radius=RADIUS_FULL,
                                    bgcolor=dt_bg,
                                    border=borda(1, dt_bdr),
                                    content=ft.Text(
                                        dt_it or "--/--",
                                        size=11,
                                        weight=ft.FontWeight.W_600,
                                        color=dt_fg,
                                    ),
                                ),
                                ft.Container(
                                    width=32,
                                    height=32,
                                    border_radius=RADIUS_SM,
                                    bgcolor=ic_bg,
                                    alignment=ft.Alignment(0, 0),
                                    content=ft.Icon(ic_name, size=16, color=ic_color),
                                ),
                                ft.Column(
                                    spacing=3,
                                    expand=True,
                                    controls=col_info_item_ctrls,
                                ),
                            ],
                        ),
                        ft.Row(
                            spacing=10,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=controles_dir_item,
                        ),
                    ],
                ),
            )
        )

    if not linhas_ui:
        linhas_ui.append(
            ft.Container(
                data="ondas_desktop_itens_empty",
                border_radius=RADIUS_MD,
                bgcolor=p["item_bg"],
                border=borda(1, p["border"]),
                padding=pad(h=20, v=28),
                alignment=ft.Alignment(0, 0),
                content=ft.Column(
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Icon(
                            ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED,
                            size=28,
                            color=p["text_muted"],
                        ),
                        ft.Text(
                            "Nenhum lançamento ou conta nesta onda.",
                            size=13,
                            weight=ft.FontWeight.W_600,
                            color=p["text_primary"],
                            text_align=ft.TextAlign.CENTER,
                        ),
                        ft.Text(
                            "Selecione outra onda acima ou use ⇄ em contas pendentes para reorganizar.",
                            size=11.5,
                            color=p["text_muted"],
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ],
                ),
            )
        )

    cabecalho_itens = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        wrap=True,
        controls=[
            ft.Row(
                spacing=8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text(
                        "Contas & Lançamentos da Onda",
                        size=15.5,
                        weight=ft.FontWeight.W_700,
                        color=p["text_primary"],
                    ),
                    ft.Container(
                        data="ondas_desktop_itens_count_badge",
                        padding=pad(h=10, v=3),
                        border_radius=RADIUS_FULL,
                        bgcolor=p["card_high"],
                        border=borda(1, p["border"]),
                        content=ft.Text(
                            rotulo_qtd,
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=p["text_muted"] if is_dark else p["text_primary"],
                        ),
                    ),
                ],
            ),
            ft.Text(
                "Use ⇄ para mover entre ondas",
                size=12,
                color=p["text_muted"],
            ),
        ],
    )

    return ft.Container(
        data="ondas_desktop_itens_card",
        expand=54,
        bgcolor=p["card_bg"],
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=16),
        content=ft.Column(
            spacing=12,
            controls=[
                cabecalho_itens,
                ft.Column(
                    data="ondas_desktop_itens_list",
                    spacing=10,
                    controls=linhas_ui,
                ),
            ],
        ),
    )


def construir_painel_detalhes_onda_desktop(
    ondas: list[dict[str, Any]],
    selected_index: int = 0,
    *,
    mes: int | None = None,
    is_dark: bool = True,
    ocultar_valores: bool = False,
    on_select_wave: Callable[[int], Any] | None = None,
    on_reservar_dembox: Callable[[dict[str, Any]], Any] | None = None,
    on_mover_item: Callable[[str, str | None], Any] | None = None,
) -> ft.Row:
    """Painel inferior contextual em 2 colunas (`expand=46` / `expand=54`)."""
    idx_sel = normalizar_indice_onda(ondas, selected_index)
    return ft.Row(
        data="ondas_desktop_details_row",
        spacing=16,
        vertical_alignment=ft.CrossAxisAlignment.START,
        controls=[
            _construir_card_raio_x_onda(
                ondas,
                idx_sel,
                mes=mes,
                is_dark=is_dark,
                ocultar_valores=ocultar_valores,
                on_select_wave=on_select_wave,
                on_reservar_dembox=on_reservar_dembox,
            ),
            _construir_card_itens_onda(
                ondas,
                idx_sel,
                is_dark=is_dark,
                ocultar_valores=ocultar_valores,
                on_mover_item=on_mover_item,
            ),
        ],
    )


# =============================================================================
# ESTADO VAZIO ORIENTATIVO DESKTOP
# =============================================================================
def construir_estado_vazio_ondas_desktop(
    *,
    is_dark: bool = True,
    on_lancar_receita: Callable[[], Any] | None = None,
    on_ver_calendario: Callable[[], Any] | None = None,
) -> ft.Container:
    p = _obter_paleta_ondas_desktop(is_dark)
    return ft.Container(
        data="ondas_desktop_empty_state",
        bgcolor=p["card_bg"],
        border_radius=RADIUS_LG,
        border=borda(1, p["border"]),
        shadow=T.card_shadow(is_dark),
        padding=pad(h=28, v=36),
        alignment=ft.Alignment(0, 0),
        content=ft.Column(
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=12,
            controls=[
                ft.Container(
                    width=56,
                    height=56,
                    border_radius=RADIUS_FULL,
                    bgcolor=p["primary_container"],
                    alignment=ft.Alignment(0, 0),
                    content=ft.Icon(
                        ft.Icons.WAVES_ROUNDED,
                        size=28,
                        color=p["on_primary_container"],
                    ),
                ),
                ft.Text(
                    "Nenhuma semana com entradas encontrada neste mês",
                    size=16,
                    weight=ft.FontWeight.W_700,
                    color=p["text_primary"],
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Text(
                    "O Plano de Ondas agrupa suas contas e faturas ao redor de cada semana do mês. "
                    "Lance suas receitas previstas para visualizar a curva das 4 ondas.",
                    size=13,
                    color=p["text_muted"],
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.CENTER,
                    spacing=10,
                    wrap=True,
                    controls=[
                        ft.Container(
                            data="ondas_desktop_btn_lancar_receita",
                            height=40,
                            padding=pad(h=18, v=0),
                            border_radius=RADIUS_MD,
                            bgcolor=p["btn_primary_bg"],
                            alignment=ft.Alignment(0, 0),
                            ink=callable(on_lancar_receita),
                            on_click=(lambda _: on_lancar_receita()) if callable(on_lancar_receita) else None,
                            content=ft.Text(
                                "Lançar receita",
                                size=13,
                                weight=ft.FontWeight.W_600,
                                color=p["btn_primary_fg"],
                            ),
                        ),
                        ft.Container(
                            data="ondas_desktop_btn_ver_calendario",
                            height=40,
                            padding=pad(h=18, v=0),
                            border_radius=RADIUS_MD,
                            bgcolor=p["card_bg"],
                            border=borda(1, p["border"]),
                            alignment=ft.Alignment(0, 0),
                            ink=callable(on_ver_calendario),
                            on_click=(lambda _: on_ver_calendario()) if callable(on_ver_calendario) else None,
                            content=ft.Text(
                                "Ver Calendário",
                                size=13,
                                weight=ft.FontWeight.W_600,
                                color=p["text_primary"],
                            ),
                        ),
                    ],
                ),
            ],
        ),
    )


# =============================================================================
# COMPOSIÇÃO PURA / STATELESS DA TELA DESKTOP COMPLETA
# =============================================================================
def construir_layout_ondas_desktop(
    plano: dict[str, Any],
    *,
    selected_index: int | None = None,
    is_dark: bool = True,
    ocultar_valores: bool = False,
    carregando: bool = False,
    chart_width: float = 1000.0,
    on_select_wave: Callable[[int], Any] | None = None,
    on_toggle_ponte: Callable[[bool], Any] | None = None,
    on_select_ponte_dias: Callable[[int], Any] | None = None,
    on_reservar_dembox: Callable[[dict[str, Any]], Any] | None = None,
    on_mover_item: Callable[[str, str | None], Any] | None = None,
    on_lancar_receita: Callable[[], Any] | None = None,
    on_ver_calendario: Callable[[], Any] | None = None,
) -> ft.Column:
    """
    Constrói a árvore completa da tela Plano de Ondas Desktop (Dark & Light Mode).
    Função limpa e determinística, pronta para renderização em produção e testes.
    """
    pl = plano if isinstance(plano, dict) else {}
    tem_receitas = bool(pl.get("tem_receitas", False))
    ponte_ativa = bool(pl.get("ponte_virada_ativa", False))
    ponte_dias = int(pl.get("ponte_virada_dias") or 3)
    ondas = [o for o in (pl.get("ondas") or []) if isinstance(o, dict)]
    resumo = pl.get("resumo") if isinstance(pl.get("resumo"), dict) else {}
    mes = pl.get("mes")

    controles: list[ft.Control] = [
        construir_barra_subtitulo_ponte_desktop(
            ponte_ativa=ponte_ativa,
            ponte_dias=ponte_dias,
            is_dark=is_dark,
            carregando=carregando,
            on_toggle_ponte=on_toggle_ponte,
            on_select_ponte_dias=on_select_ponte_dias,
        )
    ]

    if not tem_receitas or not ondas:
        controles.append(
            construir_estado_vazio_ondas_desktop(
                is_dark=is_dark,
                on_lancar_receita=on_lancar_receita,
                on_ver_calendario=on_ver_calendario,
            )
        )
    else:
        idx_sel = normalizar_indice_onda(ondas, selected_index)
        controles.append(
            construir_kpis_executivos_ondas_desktop(
                resumo,
                ondas,
                is_dark=is_dark,
                ocultar_valores=ocultar_valores,
            )
        )

        builder_curva = _resolver_builder_curva_ondas()
        tokens_tema = T.obter_tokens_tema("dark" if is_dark else "light")
        controles.append(
            builder_curva(
                ondas,
                idx_sel,
                on_select_wave,
                is_dark=is_dark,
                ocultar_valores=ocultar_valores,
                chart_width=chart_width,
                chart_height=220.0,
                tokens=tokens_tema,
            )
        )

        controles.append(
            construir_painel_detalhes_onda_desktop(
                ondas,
                idx_sel,
                mes=int(mes) if mes is not None else None,
                is_dark=is_dark,
                ocultar_valores=ocultar_valores,
                on_select_wave=on_select_wave,
                on_reservar_dembox=on_reservar_dembox,
                on_mover_item=on_mover_item,
            )
        )

    controles.append(ft.Container(height=24))
    return ft.Column(
        data="ondas_desktop_root",
        spacing=16,
        controls=controles,
    )


# =============================================================================
# CONTROLLER REATIVO ISOLADO POR SESSÃO (MULTI-USUÁRIO SAFE)
# =============================================================================
class PlanoOndasDesktopController:
    """
    Controlador reativo da tela Plano de Ondas Desktop.
    - Persiste `selected_wave_index` isoladamente em `page.session` por competência.
    - Revalida automaticamente o índice ao trocar de mês/ano ou perfil.
    - Re-renderiza em tempo real ao selecionar onda, alternar privacidade ou recarregar.
    """

    def __init__(
        self,
        page: ft.Page | None,
        *,
        is_dark: bool = True,
        ocultar_valores: bool = False,
        on_toggle_ponte: Callable[[bool], Any] | None = None,
        on_select_ponte_dias: Callable[[int], Any] | None = None,
        on_reservar_dembox: Callable[[dict[str, Any]], Any] | None = None,
        on_mover_item: Callable[[str, str | None], Any] | None = None,
        on_lancar_receita: Callable[[], Any] | None = None,
        on_ver_calendario: Callable[[], Any] | None = None,
    ) -> None:
        self.page = page
        self.is_dark = bool(is_dark)
        self.ocultar_valores = bool(ocultar_valores)
        self.carregando = True
        self.plano: dict[str, Any] = {}
        self._competencia_atual: tuple[int | None, int | None] = (None, None)
        self._selected_wave_index: int = 0

        self._on_toggle_ponte = on_toggle_ponte
        self._on_select_ponte_dias = on_select_ponte_dias
        self._on_reservar_dembox = on_reservar_dembox
        self._on_mover_item = on_mover_item
        self._on_lancar_receita = on_lancar_receita
        self._on_ver_calendario = on_ver_calendario

        self.root = ft.Column(
            data="ondas_desktop_container",
            spacing=16,
            controls=[
                construir_barra_subtitulo_ponte_desktop(
                    ponte_ativa=False,
                    ponte_dias=3,
                    is_dark=self.is_dark,
                    carregando=True,
                    on_toggle_ponte=self._on_toggle_ponte,
                    on_select_ponte_dias=self._on_select_ponte_dias,
                ),
            ],
        )

    @property
    def selected_wave_index(self) -> int:
        return self._selected_wave_index

    def _ler_indice_sessao(self, ano: int | None, mes: int | None) -> int | None:
        if self.page is None:
            return None
        chave = _chave_sessao_onda_selecionada(ano, mes)
        val = session_get(self.page, chave, None)
        if val is None:
            return None
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    def _salvar_indice_sessao(self, ano: int | None, mes: int | None, idx: int) -> None:
        if self.page is None:
            return
        chave = _chave_sessao_onda_selecionada(ano, mes)
        session_set(self.page, chave, int(idx))

    def resetar_selecao_competencia(self, ano: int | None = None, mes: int | None = None) -> None:
        """Limpa a seleção salva na sessão para a competência ao trocar mês/perfil."""
        self._competencia_atual = (None, None)
        if self.page is not None:
            chave = _chave_sessao_onda_selecionada(ano, mes)
            session_set(self.page, chave, None)

    def set_data(
        self,
        plano: dict[str, Any] | None,
        *,
        is_dark: bool | None = None,
        ocultar_valores: bool | None = None,
        carregando: bool = False,
        atualizar_ui: bool = True,
    ) -> None:
        self.plano = plano if isinstance(plano, dict) else {}
        if is_dark is not None:
            self.is_dark = bool(is_dark)
        if ocultar_valores is not None:
            self.ocultar_valores = bool(ocultar_valores)
        self.carregando = bool(carregando)

        ondas = [o for o in (self.plano.get("ondas") or []) if isinstance(o, dict)]
        ano = self.plano.get("ano")
        mes = self.plano.get("mes")
        comp = (int(ano) if ano is not None else None, int(mes) if mes is not None else None)

        if comp != self._competencia_atual:
            self._competencia_atual = comp
            salvo = self._ler_indice_sessao(comp[0], comp[1])
            self._selected_wave_index = normalizar_indice_onda(ondas, salvo)
        else:
            self._selected_wave_index = normalizar_indice_onda(ondas, self._selected_wave_index)

        if ondas:
            self._salvar_indice_sessao(comp[0], comp[1], self._selected_wave_index)

        self.render(atualizar_ui=atualizar_ui)

    def select_wave(self, idx: int, *, atualizar_ui: bool = True) -> None:
        ondas = [o for o in (self.plano.get("ondas") or []) if isinstance(o, dict)]
        novo_idx = normalizar_indice_onda(ondas, idx)
        self._selected_wave_index = novo_idx
        self._salvar_indice_sessao(self._competencia_atual[0], self._competencia_atual[1], novo_idx)
        self.render(atualizar_ui=atualizar_ui)

    def set_privacidade(self, oculto: bool, *, atualizar_ui: bool = True) -> None:
        self.ocultar_valores = bool(oculto)
        self.render(atualizar_ui=atualizar_ui)

    def set_loading(self, carregando: bool, *, atualizar_ui: bool = True) -> None:
        self.carregando = bool(carregando)
        self.render(atualizar_ui=atualizar_ui)

    def render(self, *, atualizar_ui: bool = True) -> None:
        layout = construir_layout_ondas_desktop(
            self.plano,
            selected_index=self._selected_wave_index,
            is_dark=self.is_dark,
            ocultar_valores=self.ocultar_valores,
            carregando=self.carregando,
            chart_width=calcular_largura_grafico_desktop(self.page),
            on_select_wave=self.select_wave,
            on_toggle_ponte=self._on_toggle_ponte,
            on_select_ponte_dias=self._on_select_ponte_dias,
            on_reservar_dembox=self._on_reservar_dembox,
            on_mover_item=self._on_mover_item,
            on_lancar_receita=self._on_lancar_receita,
            on_ver_calendario=self._on_ver_calendario,
        )
        self.root.controls = list(layout.controls)
        if atualizar_ui:
            try:
                self.root.update()
            except Exception:
                pass
            if self.page is not None:
                try:
                    self.page.update()
                except Exception:
                    pass


def construir_plano_ondas_desktop(
    page: ft.Page | None,
    *,
    is_dark: bool = True,
    ocultar_valores: bool = False,
    on_toggle_ponte: Callable[[bool], Any] | None = None,
    on_select_ponte_dias: Callable[[int], Any] | None = None,
    on_reservar_dembox: Callable[[dict[str, Any]], Any] | None = None,
    on_mover_item: Callable[[str, str | None], Any] | None = None,
    on_lancar_receita: Callable[[], Any] | None = None,
    on_ver_calendario: Callable[[], Any] | None = None,
) -> PlanoOndasDesktopController:
    """Factory pública do controlador da tela Plano de Ondas Desktop."""
    return PlanoOndasDesktopController(
        page,
        is_dark=is_dark,
        ocultar_valores=ocultar_valores,
        on_toggle_ponte=on_toggle_ponte,
        on_select_ponte_dias=on_select_ponte_dias,
        on_reservar_dembox=on_reservar_dembox,
        on_mover_item=on_mover_item,
        on_lancar_receita=on_lancar_receita,
        on_ver_calendario=on_ver_calendario,
    )
