"""
=============================================================================
DemBase v3 — views/widgets/ondas_mobile.py  (Flet 1.0.1)
Tela dedicada "Plano de Ondas" Mobile (`width < 1024px`, Dark & Light Mode),
fiel aos protótipos Stitch Mobile e à paridade visual com DemBoxes /
Investimentos / Calendário Mobile:

  1. Linha 3 — Pílula largura total "Ponte da Virada" com `ft.Switch` real
     (+ chips compactos de janela 1d..5d quando ativa)
  2. Resumo Executivo Compacto (2 cards empilhados enxutos usando
     `T.build_kpi_subtle_gradient` 100% opaco — ZERO `with_opacity`):
     - Card 1: "Veredito de Hoje" (`✓ Cobertas`/alerta, `Livre: R$ X`,
       retenção se houver, 2 pílulas `Liberdade 25%` + `Prazeres 75%`)
     - Card 2: "Projeção do Mês" (Salário Puro + 4 mini-colunas limpas:
       `Entradas` | `Comp.` | `Coberto` | `Pend.`)
  3. Peça Central Assinatura — Card interativo "Curva das 4 Ondas"
     (via `views.widgets.ondas_chart_mobile.construir_card_curva_ondas_mobile`)
  4. Painel Contextual 1 — "Raio-X" da Onda Selecionada (status, Saldo trazido,
     Entradas, Já coberto, Retido p/ próximas em âmbar quando > 0, Pendente,
     Saldo final + CTA inteligente "Reservar R$ X em DemBox" ou faixa clicável
     para pular à primeira onda com déficit)
  5. Painel Contextual 2 — "Contas & Lançamentos da Onda" (badge contagem,
     lista com divisores 1px, pílula data, título 1 linha + tag abaixo,
     valor formatado + menu `⇄ Mover` nos itens elegíveis)

Blindagem Flet 1.0.1 Anti-Gray-Box:
  - ZERO `expand` em filhos diretos de `Row(wrap=True)` ou `Column(wrap=True)`.
  - ZERO `expand=True` vertical dentro de ancestrais com `scroll`.
  - ZERO `Container(alignment=...)` sem `width` explícito em badges/chips/botões.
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
    "pago", "paga", "pendente", "coberto", "coberta", "quitado", "quitada",
    "já guardado no dembox", "ja guardado no dembox",
    "coberta no dembox", "coberto no dembox",
    "parcialmente coberto", "parcial", "guardado",
})


# =============================================================================
# PALETA MOBILE STITCH (DARK & LIGHT MODE — 100% OPACA E FIEL AOS PROTÓTIPOS)
# =============================================================================
def _obter_paleta_ondas_mobile(is_dark: bool) -> dict[str, Any]:
    """Tokens visuais exatos Stitch Mobile Dark & Light Mode."""
    if is_dark:
        return {
            "is_dark": True,
            "bg": "#0B0F17",
            "card_bg": "#141B26",
            "card_high": "#1C2534",
            "border": "#222D3D",
            "border_variant": "#2E3B4E",
            "text_primary": "#F3F4F6",
            "text_muted": "#9CA3AF",
            "primary": "#10B981",
            "primary_text": "#10B981",
            "on_primary": "#052E1E",
            "primary_container": "#0E2923",
            "on_primary_container": "#34D399",
            "primary_border": "#165143",
            "secondary": "#F59E0B",
            "secondary_text": "#FBBF24",
            "secondary_container": "#2A1F0D",
            "on_secondary_container": "#FBBF24",
            "secondary_border": "#614213",
            "error": "#EF4444",
            "error_text": "#F87171",
            "error_container": "#2B1418",
            "on_error_container": "#F87171",
            "error_border": "#5E232A",
            "btn_primary_bg": "#10B981",
            "btn_primary_fg": "#052E1E",
            "notice_bg": "#0B0F17",
            "notice_border": "#222D3D",
            "notice_fg": "#9CA3AF",
            "mover_bg": "#1C2534",
            "mover_border": "#222D3D",
            "mover_fg": "#9CA3AF",
            "badge_neutral_bg": "#1C2534",
            "badge_neutral_fg": "#9CA3AF",
            "badge_neutral_border": "#222D3D",
        }

    return {
        "is_dark": False,
        "bg": "#F4F6F9",
        "card_bg": "#FFFFFF",
        "card_high": "#F8FAFC",
        "border": "#E5E7EB",
        "border_variant": "#CBD5E1",
        "text_primary": "#0F172A",
        "text_muted": "#475569",
        "primary": "#059669",
        "primary_text": "#047857",
        "on_primary": "#FFFFFF",
        "primary_container": "#ECFDF5",
        "on_primary_container": "#047857",
        "primary_border": "#A7F3D0",
        "secondary": "#D97706",
        "secondary_text": "#B45309",
        "secondary_container": "#FEF3C7",
        "on_secondary_container": "#92400E",
        "secondary_border": "#FCD34D",
        "error": "#DC2626",
        "error_text": "#DC2626",
        "error_container": "#FEE2E2",
        "on_error_container": "#B91C1C",
        "error_border": "#FECACA",
        "btn_primary_bg": "#047857",
        "btn_primary_fg": "#FFFFFF",
        "notice_bg": "#F8FAFC",
        "notice_border": "#E5E7EB",
        "notice_fg": "#0F172A",
        "mover_bg": "#F8FAFC",
        "mover_border": "#E5E7EB",
        "mover_fg": "#0F172A",
        "badge_neutral_bg": "#F8FAFC",
        "badge_neutral_fg": "#475569",
        "badge_neutral_border": "#E5E7EB",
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
    """Formata moeda pt-BR respeitando o modo privacidade (`R$ •••`)."""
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


def _onda_id(onda: dict[str, Any], idx: int) -> str:
    raw = onda.get("onda_id") or onda.get("semana_id") or onda.get("id")
    s = str(raw or "").strip()
    return s if s else f"semana_{idx + 1}"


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
    return bool(onda.get("eh_onda_atual") or onda.get("semana_atual"))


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
    if onda.get("deficit_liquido") is not None:
        v = _f(onda.get("deficit_liquido"))
        if v > _CENT:
            return v
    if onda.get("falta_cobrir") is not None:
        return _f(onda.get("falta_cobrir"))
    return _f(onda.get("deficit_liquido", 0.0))


def _onda_retido(onda: dict[str, Any]) -> float:
    return _f(onda.get("retido_para_proximas_ondas", onda.get("retido", 0.0)))


def _onda_saldo_final(onda: dict[str, Any]) -> float:
    raw = onda.get("saldo_final", onda.get("saldo_fim", onda.get("sobra_projetada", 0.0)))
    return _f(raw)


def _onda_periodo_mobile(onda: dict[str, Any], mes: int | None = None) -> str:
    """Formata período curto do Raio-X Mobile (ex.: `15–21 Dez` ou `15–21`)."""
    d_ini = onda.get("dia_inicio")
    d_fim = onda.get("dia_fim")
    if d_ini is not None and d_fim is not None:
        try:
            di = int(d_ini)
            df = int(d_fim)
            mes_abrev = ""
            if mes is not None and 1 <= int(mes) <= 12:
                mes_abrev = f" {_MESES_ABREV[int(mes) - 1]}"
            return f"{di:02d}–{df:02d}{mes_abrev}"
        except (TypeError, ValueError):
            pass
    lbl = str(onda.get("label_data") or onda.get("periodo") or onda.get("label") or "").strip()
    if lbl:
        if mes is not None and 1 <= int(mes) <= 12:
            mes_abrev = _MESES_ABREV[int(mes) - 1]
            if mes_abrev.lower() not in lbl.lower():
                return f"{lbl} {mes_abrev}"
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


def obter_onda_inicial_id(ondas: list[dict[str, Any]]) -> str | None:
    """Retorna o `onda_id` da Onda Atual (`eh_onda_atual` / `semana_atual`), ou a Onda 1."""
    validas = [o for o in (ondas or []) if isinstance(o, dict)]
    if not validas:
        return None
    for idx, onda in enumerate(validas):
        if _onda_eh_atual(onda):
            return _onda_id(onda, idx)
    return _onda_id(validas[0], 0)


def normalizar_onda_selecionada_id(
    ondas: list[dict[str, Any]],
    onda_id: str | int | None,
) -> str | None:
    """Garante um `onda_id` válido dentro de `ondas`, aceitando id ou índice."""
    validas = [o for o in (ondas or []) if isinstance(o, dict)]
    if not validas:
        return None
    if onda_id is None:
        return obter_onda_inicial_id(validas)
    if isinstance(onda_id, int) and not isinstance(onda_id, bool):
        if 0 <= onda_id < len(validas):
            return _onda_id(validas[onda_id], onda_id)
        return obter_onda_inicial_id(validas)

    alvo = str(onda_id).strip()
    if alvo:
        for idx, onda in enumerate(validas):
            if _onda_id(onda, idx) == alvo:
                return alvo
        if alvo.isdigit():
            idx_num = int(alvo)
            if 0 <= idx_num < len(validas):
                return _onda_id(validas[idx_num], idx_num)
    return obter_onda_inicial_id(validas)


def _resolver_onda_e_indice(
    ondas: list[dict[str, Any]],
    onda_selecionada_id: str | int | None,
) -> tuple[int, dict[str, Any]]:
    alvo_id = normalizar_onda_selecionada_id(ondas, onda_selecionada_id)
    for idx, onda in enumerate(ondas):
        if _onda_id(onda, idx) == alvo_id:
            return idx, onda
    return 0, ondas[0]


def _chave_sessao_onda_mobile(ano: int | None, mes: int | None) -> str:
    if ano is not None and mes is not None:
        return f"ondas_mobile_sel_id_{int(ano):04d}_{int(mes):02d}"
    return "ondas_mobile_sel_id_default"


def _formatar_lista_ondas_deficit(ordens: list[int]) -> str:
    if not ordens:
        return ""
    if len(ordens) == 1:
        return f"Onda {ordens[0]}"
    if len(ordens) == 2:
        return f"Ondas {ordens[0]} e {ordens[1]}"
    corpo = ", ".join(str(n) for n in ordens[:-1])
    return f"Ondas {corpo} e {ordens[-1]}"


def _rotulo_status_item_mobile(
    item: dict[str, Any],
    p: dict[str, Any],
) -> tuple[str, str, str, bool]:
    """Retorna `(texto, bg, fg, eh_pendente)` para o badge do item no Mobile."""
    lbl_svc = str(item.get("status_label") or "").strip().lower()
    if lbl_svc in ("parcialmente coberto", "parcial"):
        return ("Parcial", p["secondary_container"], p["on_secondary_container"], True)
    if lbl_svc in (
        "já guardado no dembox",
        "ja guardado no dembox",
        "coberta no dembox",
        "coberto no dembox",
    ):
        return ("Coberta no DemBox", p["primary_container"], p["on_primary_container"], False)
    if lbl_svc in ("pago", "paga", "quitado", "quitada"):
        return ("Pago", p["primary_container"], p["on_primary_container"], False)

    st_cob = str(item.get("status_cobertura") or "").strip().lower()
    if bool(item.get("coberto_dembox")) or st_cob in ("coberto", "dembox", "coberto_dembox", "guardado"):
        return ("Coberta no DemBox", p["primary_container"], p["on_primary_container"], False)

    status_raw = st_cob or str(item.get("status") or item.get("status_item") or "").strip().lower()
    if status_raw in ("pago", "paga", "quitado", "quitada"):
        return ("Pago", p["primary_container"], p["on_primary_container"], False)
    if status_raw in ("parcial", "parcialmente_coberto", "parcialmente coberto"):
        return ("Parcial", p["secondary_container"], p["on_secondary_container"], True)

    val_cob = _f(item.get("valor_coberto"))
    val_falt = _f(item.get("valor_faltando"))
    if val_cob > _CENT and val_falt > _CENT:
        return ("Parcial", p["secondary_container"], p["on_secondary_container"], True)

    return ("Pendente", p["secondary_container"], p["on_secondary_container"], True)


def _texto_apoio_item_mobile(
    item: dict[str, Any],
    st_txt: str,
    alocado_manual: bool,
) -> str:
    """Informação curta complementar sem duplicar o badge de status."""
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

    sub_svc = str(item.get("subtitulo") or "").strip()
    if sub_svc:
        _add(sub_svc)
    if bool(item.get("ponte_virada")):
        _add("Ponte da Virada")
    if alocado_manual:
        _add("Manual")
    return " · ".join(partes)


def _resolver_builder_curva_ondas_mobile() -> Callable[..., ft.Container]:
    from views.widgets.ondas_chart_mobile import construir_card_curva_ondas_mobile
    return construir_card_curva_ondas_mobile


def calcular_largura_grafico_mobile(page: ft.Page | None) -> float:
    """Estima largura útil finita do gráfico no Mobile (nunca <= 0)."""
    raw_w = getattr(page, "width", None) if page is not None else None
    if raw_w is None:
        return 330.0
    try:
        w = float(raw_w)
        if not math.isfinite(w) or w <= 0:
            return 330.0
        # Desconta padding lateral da página (32px) + padding interno do card (28px)
        return max(260.0, min(680.0, round(w - 60.0, 1)))
    except (TypeError, ValueError):
        return 330.0


def _badge_compacta(
    texto: str,
    *,
    bgcolor: str,
    fgcolor: str,
    border_color: str | None = None,
    data_id: str | None = None,
    weight: ft.FontWeight = ft.FontWeight.W_600,
    size: float = 10.5,
) -> ft.Container:
    """Badge/pílula segura para Flet 1.0.1 (sem `alignment` em Container sem width)."""
    return ft.Container(
        data=data_id,
        padding=pad(h=8, v=2),
        border_radius=RADIUS_FULL,
        bgcolor=bgcolor,
        border=borda(1, border_color) if border_color else None,
        content=ft.Text(
            texto,
            size=size,
            weight=weight,
            color=fgcolor,
            max_lines=1,
            no_wrap=True,
        ),
    )


# =============================================================================
# 1. LINHA 3 — PÍLULA "PONTE DA VIRADA" (LARGURA TOTAL)
# =============================================================================
def construir_pilula_ponte_mobile(
    *,
    ponte_ativa: bool = False,
    ponte_dias: int = 3,
    is_dark: bool = True,
    carregando: bool = False,
    on_toggle_ponte: Callable[[bool], Any] | None = None,
    on_select_ponte_dias: Callable[[int], Any] | None = None,
) -> ft.Container:
    """
    Pílula limpa em largura total com ícone de calendário + "Ponte da Virada"
    à esquerda e `ft.Switch` real à direita (+ seletor 1d..5d quando ativa).
    """
    p = _obter_paleta_ondas_mobile(is_dark)

    def _on_sw_change(e: ft.ControlEvent) -> None:
        if callable(on_toggle_ponte):
            on_toggle_ponte(bool(getattr(e.control, "value", False)))

    sw_ponte = ft.Switch(
        data="ondas_mobile_ponte_switch",
        value=bool(ponte_ativa),
        active_color=p["primary"],
        scale=0.85,
        tooltip="Antecipa contas dos primeiros dias do mês seguinte para a última onda deste mês.",
        on_change=_on_sw_change,
    )

    esq_controls: list[ft.Control] = [
        ft.Icon(
            ft.Icons.CALENDAR_MONTH_ROUNDED,
            size=18,
            color=p["primary_text"] if not is_dark else p["primary"],
        ),
        ft.Text(
            "Ponte da Virada",
            size=13,
            weight=ft.FontWeight.W_600,
            color=p["text_primary"],
            max_lines=1,
            no_wrap=True,
        ),
    ]
    if carregando:
        esq_controls.append(
            ft.ProgressRing(
                width=14,
                height=14,
                stroke_width=2.0,
                color=p["primary"],
            )
        )

    col_controls: list[ft.Control] = [
        ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Row(
                    spacing=8,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=esq_controls,
                ),
                sw_ponte,
            ],
        ),
    ]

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
                    data=f"ondas_mobile_ponte_dias_{d}",
                    padding=pad(h=9, v=4),
                    border_radius=RADIUS_FULL,
                    bgcolor=p["btn_primary_bg"] if ativo_d else p["card_high"],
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
                        no_wrap=True,
                    ),
                )
            )
        col_controls.append(
            ft.Row(
                data="ondas_mobile_ponte_dias_row",
                spacing=6,
                run_spacing=6,
                wrap=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=chips_dias,
            )
        )

    return ft.Container(
        data="ondas_mobile_ponte_card",
        border_radius=14,
        bgcolor=p["card_bg"],
        border=borda(1, p["primary"] if ponte_ativa else p["border"]),
        shadow=T.card_shadow(is_dark),
        padding=pad(h=14, v=6 if not ponte_ativa else 8),
        content=ft.Column(
            spacing=8,
            tight=True,
            controls=col_controls,
        ),
    )


# =============================================================================
# 2. RESUMO EXECUTIVO COMPACTO (2 CARDS EMPILHADOS COM DEGRADÊ OPACO)
# =============================================================================
def construir_resumo_executivo_mobile(
    resumo: dict[str, Any],
    *,
    is_dark: bool = True,
    ocultar_valores: bool = False,
) -> ft.Column:
    """
    2 Cards Executivos empilhados enxutos usando obrigatoriamente
    `T.build_kpi_subtle_gradient(accent_hex, is_dark)` (100% opaco, ZERO `with_opacity`):
      - Card 1: Veredito de Hoje
      - Card 2: Projeção do Mês (Salário Puro)
    """
    p = _obter_paleta_ondas_mobile(is_dark)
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

    # ── Card 1: Veredito de Hoje ──────────────────────────────────────────────
    tem_alerta_deficit = not todas_cobertas
    tem_retencao = retido_hoje > _CENT

    if tem_alerta_deficit and livre_hoje <= _CENT:
        veredito_accent = "#EF4444" if is_dark else "#DC2626"
        veredito_border = p["error_border"]
        badge_bg = p["error_container"]
        badge_fg = p["on_error_container"]
        badge_texto = "Atenção"
    elif tem_retencao or tem_alerta_deficit:
        veredito_accent = "#F59E0B" if is_dark else "#D97706"
        veredito_border = p["secondary_border"]
        badge_bg = p["secondary_container"]
        badge_fg = p["on_secondary_container"]
        badge_texto = "Retenção" if tem_retencao else "Atenção"
    else:
        veredito_accent = "#10B981" if is_dark else "#059669"
        veredito_border = p["primary_border"]
        badge_bg = p["primary_container"]
        badge_fg = p["on_primary_container"]
        badge_texto = "✓ Cobertas"

    cor_livre_hoje = (
        p["primary_text"]
        if livre_hoje > _CENT
        else (p["error_text"] if tem_alerta_deficit else p["secondary_text"])
    )

    veredito_controls: list[ft.Control] = [
        ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=6,
            controls=[
                ft.Row(
                    spacing=5,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(
                            ft.Icons.VERIFIED_USER_ROUNDED,
                            size=17,
                            color=p["primary_text"] if (not tem_alerta_deficit and not tem_retencao) else veredito_accent,
                        ),
                        ft.Text(
                            "Veredito de Hoje",
                            size=13.5,
                            weight=ft.FontWeight.W_600,
                            color=p["text_primary"],
                            max_lines=1,
                            no_wrap=True,
                        ),
                        _badge_compacta(
                            badge_texto,
                            bgcolor=badge_bg,
                            fgcolor=badge_fg,
                            data_id="ondas_mobile_veredito_badge",
                        ),
                    ],
                ),
                ft.Text(
                    f"Livre: {_fmt_valor(livre_hoje, ocultar_valores)}",
                    data="ondas_mobile_veredito_livre",
                    size=13.5,
                    weight=ft.FontWeight.W_700,
                    color=cor_livre_hoje,
                    max_lines=1,
                    no_wrap=True,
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
        txt_ret_det = f"Retido p/ próximas: {_fmt_valor(retido_hoje, ocultar_valores)}"
        if alvos_ret:
            txt_ret_det += f" · p/ {alvos_ret}"
        veredito_controls.append(
            ft.Container(
                data="ondas_mobile_veredito_retencao",
                padding=pad(h=10, v=6),
                border_radius=10,
                bgcolor=p["secondary_container"],
                border=borda(1, p["secondary_border"]),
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

    # 2 pílulas iguais (expand=1, wrap=False) com label + valor empilhados para jamais espremer "Liberdade 25%"
    veredito_controls.append(
        ft.Row(
            spacing=8,
            wrap=False,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    data="ondas_mobile_sugestao_liberdade",
                    expand=1,
                    border_radius=10,
                    bgcolor=p["primary_container"],
                    border=borda(1, p["primary_border"]),
                    padding=pad(h=10, v=8),
                    content=ft.Column(
                        spacing=2,
                        tight=True,
                        controls=[
                            ft.Text(
                                f"Liberdade {perc_lib}%",
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=p["on_primary_container"],
                                max_lines=1,
                                no_wrap=True,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                _fmt_valor(sug_lib, ocultar_valores),
                                size=13.5,
                                weight=ft.FontWeight.W_700,
                                color=p["primary_text"],
                                max_lines=1,
                                no_wrap=True,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                    ),
                ),
                ft.Container(
                    data="ondas_mobile_sugestao_prazeres",
                    expand=1,
                    border_radius=10,
                    bgcolor=p["card_high"],
                    border=borda(1, p["border"]),
                    padding=pad(h=10, v=8),
                    content=ft.Column(
                        spacing=2,
                        tight=True,
                        controls=[
                            ft.Text(
                                f"Prazeres {perc_praz}%",
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=p["text_muted"],
                                max_lines=1,
                                no_wrap=True,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                _fmt_valor(sug_praz, ocultar_valores),
                                size=13.5,
                                weight=ft.FontWeight.W_700,
                                color=p["text_primary"],
                                max_lines=1,
                                no_wrap=True,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                    ),
                ),
            ],
        )
    )

    card_veredito = ft.Container(
        data="ondas_mobile_kpi_veredito",
        bgcolor=p["card_bg"],
        gradient=T.build_kpi_subtle_gradient(veredito_accent, is_dark),
        border_radius=18,
        border=borda(1, veredito_border),
        shadow=sombra,
        padding=pad(all_=14),
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=veredito_controls,
        ),
    )

    # ── Card 2: Projeção do Mês (Salário Puro) ────────────────────────────────
    def _mini_col(
        titulo: str,
        valor: float,
        cor_val: str,
        *,
        pad_left: int = 8,
        pad_right: int = 6,
    ) -> ft.Container:
        return ft.Container(
            expand=1,
            padding=pad(left=pad_left, right=pad_right, top=0, bottom=0),
            content=ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Text(
                        titulo,
                        size=10.5,
                        weight=ft.FontWeight.W_600,
                        color=p["text_muted"],
                        max_lines=1,
                        no_wrap=True,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        _fmt_valor(valor, ocultar_valores),
                        size=11.5,
                        weight=ft.FontWeight.W_700,
                        color=cor_val,
                        max_lines=1,
                        no_wrap=True,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

    def _vdiv() -> ft.Container:
        return ft.Container(width=1, height=28, bgcolor=p["border"])

    cor_sal_puro = p["primary_text"] if sal_puro >= -_CENT else p["error_text"]
    accent_projecao = "#10B981" if is_dark else "#059669"

    card_projecao = ft.Container(
        data="ondas_mobile_kpi_projecao",
        bgcolor=p["card_bg"],
        gradient=T.build_kpi_subtle_gradient(accent_projecao, is_dark),
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=14),
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Row(
                            spacing=6,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(
                                    ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED,
                                    size=17,
                                    color=p["primary_text"] if not is_dark else p["primary"],
                                ),
                                ft.Text(
                                    "Projeção do Mês",
                                    size=13.5,
                                    weight=ft.FontWeight.W_600,
                                    color=p["text_primary"],
                                    max_lines=1,
                                    no_wrap=True,
                                ),
                            ],
                        ),
                        ft.Text(
                            _fmt_valor(sal_puro, ocultar_valores),
                            data="ondas_mobile_kpi_projecao_valor",
                            size=19,
                            weight=ft.FontWeight.BOLD,
                            color=cor_sal_puro,
                            max_lines=1,
                            no_wrap=True,
                        ),
                    ],
                ),
                ft.Container(
                    padding=pad(top=10),
                    border=ft.Border(top=ft.BorderSide(1, p["border"])),
                    content=ft.Row(
                        spacing=0,
                        wrap=False,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            _mini_col("Entradas", tot_ent, p["primary_text"], pad_left=0, pad_right=6),
                            _vdiv(),
                            _mini_col("Comp.", tot_comp, p["text_primary"], pad_left=6, pad_right=6),
                            _vdiv(),
                            _mini_col("Coberto", tot_cob, p["primary_text"], pad_left=6, pad_right=6),
                            _vdiv(),
                            _mini_col(
                                "Pend.",
                                tot_pend,
                                p["secondary_text"] if tot_pend > _CENT else p["text_muted"],
                                pad_left=6,
                                pad_right=0,
                            ),
                        ],
                    ),
                ),
            ],
        ),
    )

    return ft.Column(
        data="ondas_mobile_resumo_section",
        spacing=10,
        tight=True,
        controls=[card_veredito, card_projecao],
    )


# =============================================================================
# 4. PAINEL CONTEXTUAL 1 — RAIO-X DA ONDA SELECIONADA
# =============================================================================
def construir_card_raio_x_mobile(
    ondas: list[dict[str, Any]],
    onda_selecionada_id: str | int | None,
    *,
    mes: int | None = None,
    is_dark: bool = True,
    ocultar_valores: bool = False,
    on_select_onda: Callable[[str], Any] | None = None,
    on_reservar_dembox: Callable[[dict[str, Any]], Any] | None = None,
) -> ft.Container:
    """Card Raio-X completo da onda selecionada no Mobile (Dark & Light)."""
    p = _obter_paleta_ondas_mobile(is_dark)
    sombra = T.card_shadow(is_dark)
    idx_sel, onda = _resolver_onda_e_indice(ondas, onda_selecionada_id)

    ordem = _onda_ordem(onda, idx_sel)
    periodo_txt = _onda_periodo_mobile(onda, mes=mes)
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

    # Badges no topo direito (sem `alignment` em Containers sem width!)
    badges: list[ft.Control] = []
    if entrada > _CENT or status_ent in ("recebida", "parcial", "prevista"):
        lbl_ent = (
            "Recebida"
            if status_ent in ("recebida", "pago", "recebido")
            else ("Parcial" if status_ent == "parcial" else "Prevista")
        )
        badges.append(
            _badge_compacta(
                lbl_ent,
                bgcolor=p["badge_neutral_bg"],
                fgcolor=p["badge_neutral_fg"],
                border_color=p["badge_neutral_border"],
                data_id="ondas_mobile_rx_badge_entrada",
            )
        )
    if eh_atual:
        badges.append(
            _badge_compacta(
                "Atual",
                bgcolor=p["badge_neutral_bg"],
                fgcolor=p["badge_neutral_fg"],
                border_color=p["badge_neutral_border"],
                data_id="ondas_mobile_rx_badge_atual",
            )
        )

    if deficit > _CENT:
        badges.append(
            _badge_compacta(
                f"Falta {_fmt_valor(deficit, ocultar_valores)}",
                bgcolor=p["error_container"],
                fgcolor=p["on_error_container"],
                data_id="ondas_mobile_rx_badge_status",
                weight=ft.FontWeight.W_700,
            )
        )
    else:
        badges.append(
            _badge_compacta(
                "No azul",
                bgcolor=p["primary_container"],
                fgcolor=p["on_primary_container"],
                data_id="ondas_mobile_rx_badge_status",
            )
        )

    def _linha_numerica(
        rotulo: str,
        valor_str: str,
        cor_val: str,
        *,
        sub_rotulo: str | None = None,
        data_id: str | None = None,
    ) -> ft.Container:
        esq_col: list[ft.Control] = [
            ft.Text(
                rotulo,
                size=12.5,
                weight=ft.FontWeight.W_500,
                color=p["text_muted"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        ]
        if sub_rotulo:
            esq_col.append(
                ft.Text(
                    sub_rotulo,
                    size=10.5,
                    color=p["text_muted"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                )
            )
        return ft.Container(
            data=data_id,
            padding=pad(v=3),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Column(spacing=1, tight=True, expand=True, controls=esq_col),
                    ft.Text(
                        valor_str,
                        size=13,
                        weight=ft.FontWeight.W_600,
                        color=cor_val,
                        max_lines=1,
                        no_wrap=True,
                    ),
                ],
            ),
        )

    cor_saldo_ant = (
        p["error_text"]
        if saldo_ant < -_CENT
        else (p["primary_text"] if saldo_ant > _CENT else p["text_primary"])
    )

    linhas_fluxo: list[ft.Control] = [
        _linha_numerica(
            "Saldo trazido",
            _fmt_valor(saldo_ant, ocultar_valores, signed=(abs(saldo_ant) > _CENT)),
            cor_saldo_ant,
            data_id="ondas_mobile_rx_saldo_trazido",
        ),
        _linha_numerica(
            "Entradas",
            _fmt_valor(entrada, ocultar_valores, signed=(entrada > _CENT)),
            p["primary_text"] if entrada > _CENT else p["text_muted"],
            data_id="ondas_mobile_rx_entradas",
        ),
        _linha_numerica(
            "Já coberto",
            _fmt_valor(coberto, ocultar_valores),
            p["text_primary"],
            sub_rotulo=(
                f"Inclui {_fmt_valor(ponte_cob, ocultar_valores)} DemBox Ponte"
                if ponte_cob > _CENT
                else None
            ),
            data_id="ondas_mobile_rx_coberto",
        ),
    ]

    # Retido p/ próximas: SEMPRE exibido com destaque âmbar quando > 0
    if retido > _CENT:
        alvos_ret = ", ".join(
            str(d.get("label_data") or d.get("titulo_destino") or "")
            for d in det_ret
            if isinstance(d, dict) and (d.get("label_data") or d.get("titulo_destino"))
        )
        val_ret_str = _fmt_valor(retido, ocultar_valores)
        if alvos_ret:
            val_ret_str = f"{val_ret_str} · p/ {alvos_ret}"
        linhas_fluxo.append(
            ft.Container(
                data="ondas_mobile_rx_retido",
                margin=pad(v=3),
                padding=pad(h=10, v=7),
                border_radius=10,
                bgcolor=p["secondary_container"],
                border=borda(1, p["secondary_border"]),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Text(
                            "Retido p/ próximas",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=p["on_secondary_container"],
                            max_lines=1,
                            no_wrap=True,
                        ),
                        ft.Text(
                            val_ret_str,
                            size=12.5,
                            weight=ft.FontWeight.W_700,
                            color=p["on_secondary_container"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ],
                ),
            )
        )

    linhas_fluxo.append(
        _linha_numerica(
            "Pendente",
            _fmt_valor(pendente, ocultar_valores),
            p["secondary_text"] if pendente > _CENT else p["text_primary"],
            data_id="ondas_mobile_rx_pendente",
        )
    )

    if deficit > _CENT and abs(deficit - pendente) > _CENT:
        linhas_fluxo.append(
            _linha_numerica(
                "Falta cobrir",
                _fmt_valor(deficit, ocultar_valores),
                p["error_text"],
                data_id="ondas_mobile_rx_falta_cobrir",
            )
        )

    # Divisor 1px + Saldo final em negrito
    cor_saldo_final = p["primary_text"] if saldo_final >= -_CENT else p["error_text"]
    linha_saldo_final = ft.Container(
        data="ondas_mobile_rx_saldo_final",
        padding=pad(top=10),
        border=ft.Border(top=ft.BorderSide(1, p["border"])),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Text(
                    "Saldo final",
                    size=14,
                    weight=ft.FontWeight.W_700,
                    color=p["text_primary"],
                    max_lines=1,
                ),
                ft.Text(
                    _fmt_valor(saldo_final, ocultar_valores, signed=True),
                    data="ondas_mobile_rx_saldo_final_valor",
                    size=16,
                    weight=ft.FontWeight.BOLD,
                    color=cor_saldo_final,
                    max_lines=1,
                    no_wrap=True,
                ),
            ],
        ),
    )

    # Rodapé de Ação Inteligente (Botão DemBox ou Banner clicável para primeira onda com déficit)
    rodape_ctrl: ft.Control | None = None
    if deficit > _CENT:
        rodape_ctrl = ft.Container(
            data="ondas_mobile_btn_reservar_dembox",
            height=42,
            border_radius=RADIUS_MD,
            bgcolor=p["btn_primary_bg"],
            padding=pad(h=14, v=0),
            ink=callable(on_reservar_dembox),
            on_click=(
                (lambda _, _o=onda: on_reservar_dembox(_o))
                if callable(on_reservar_dembox)
                else None
            ),
            content=ft.Row(
                height=42,
                spacing=8,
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
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )
    else:
        outras_com_deficit: list[tuple[str, int]] = []
        for i_o, o_it in enumerate(ondas):
            if i_o == idx_sel:
                continue
            if _onda_deficit(o_it) > _CENT:
                outras_com_deficit.append((_onda_id(o_it, i_o), _onda_ordem(o_it, i_o)))

        if outras_com_deficit:
            primeiro_id_def = outras_com_deficit[0][0]
            rotulo_defs = _formatar_lista_ondas_deficit([n for _, n in outras_com_deficit])
            rodape_ctrl = ft.Container(
                data="ondas_mobile_banner_outras_ondas_deficit",
                border_radius=RADIUS_MD,
                bgcolor=p["notice_bg"],
                border=borda(1, p["notice_border"]),
                padding=pad(h=12, v=10),
                ink=callable(on_select_onda),
                on_click=(
                    (lambda _, _target_id=primeiro_id_def: on_select_onda(_target_id))
                    if callable(on_select_onda)
                    else None
                ),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Text(
                            f"{rotulo_defs} com déficit · Toque para reservar em DemBox",
                            size=12,
                            weight=ft.FontWeight.W_500,
                            color=p["notice_fg"],
                            max_lines=2,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            expand=True,
                        ),
                        ft.Icon(
                            ft.Icons.CHEVRON_RIGHT_ROUNDED,
                            size=18,
                            color=p["primary_text"],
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
                data="ondas_mobile_rx_titulo",
                size=15,
                weight=ft.FontWeight.W_700,
                color=p["text_primary"],
            ),
            ft.Row(
                spacing=5,
                run_spacing=4,
                tight=True,
                wrap=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=badges,
            ),
        ],
    )

    card_controls: list[ft.Control] = [
        cabecalho_rx,
        ft.Column(spacing=2, tight=True, controls=linhas_fluxo),
        linha_saldo_final,
    ]
    if rodape_ctrl is not None:
        card_controls.append(rodape_ctrl)

    return ft.Container(
        data="ondas_mobile_raio_x_card",
        bgcolor=p["card_bg"],
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=14),
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=card_controls,
        ),
    )


# =============================================================================
# 5. PAINEL CONTEXTUAL 2 — CONTAS & LANÇAMENTOS DA ONDA
# =============================================================================
def construir_card_itens_mobile(
    ondas: list[dict[str, Any]],
    onda_selecionada_id: str | int | None,
    *,
    is_dark: bool = True,
    ocultar_valores: bool = False,
    on_mover_item: Callable[[str, str | None], Any] | None = None,
) -> ft.Container:
    """Card Contas & Lançamentos da Onda selecionada no Mobile (Dark & Light)."""
    p = _obter_paleta_ondas_mobile(is_dark)
    sombra = T.card_shadow(is_dark)
    idx_sel, onda = _resolver_onda_e_indice(ondas, onda_selecionada_id)
    onda_id = _onda_id(onda, idx_sel)

    receitas = _onda_receitas(onda)
    itens = _onda_itens_compromissos(onda)
    total_itens = len(receitas) + len(itens)
    rotulo_qtd = f"{total_itens} {'item' if total_itens == 1 else 'itens'}"

    linhas_ui: list[ft.Control] = []

    def _pill_data(dt_txt: str) -> ft.Container:
        return ft.Container(
            padding=pad(h=7, v=4),
            border_radius=RADIUS_SM,
            bgcolor=p["card_high"],
            border=borda(1, p["border"]),
            content=ft.Text(
                dt_txt or "--/--",
                size=11,
                weight=ft.FontWeight.W_600,
                color=p["text_muted"],
                max_lines=1,
                no_wrap=True,
            ),
        )

    # 1) Entradas / receitas previstas ou recebidas na onda
    for r_idx, rec in enumerate(receitas):
        desc_r = str(rec.get("descricao") or rec.get("titulo") or "Receita / Salário").strip()
        val_r = _f(rec.get("valor"))
        dt_r = formatar_data_curta_br(rec.get("data")) or str(onda.get("label_data") or "")
        eh_pago_r = bool(rec.get("pago")) or str(rec.get("status") or "").strip().lower() in (
            "pago", "recebido", "recebida", "efetivado",
        )
        sub_r = "Entrada recebida" if eh_pago_r else "Entrada prevista"
        conta_r = str(rec.get("conta_nome") or rec.get("conta") or "").strip()
        if conta_r:
            sub_r = f"{sub_r} · {conta_r}"

        tem_borda_topo = len(linhas_ui) > 0
        linhas_ui.append(
            ft.Container(
                data=f"ondas_mobile_receita_row_{r_idx}",
                padding=pad(top=10 if tem_borda_topo else 4, bottom=10),
                border=ft.Border(top=ft.BorderSide(1, p["border"])) if tem_borda_topo else None,
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Row(
                            spacing=10,
                            expand=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                _pill_data(dt_r),
                                ft.Column(
                                    spacing=2,
                                    tight=True,
                                    expand=True,
                                    controls=[
                                        ft.Text(
                                            desc_r,
                                            size=13.5,
                                            weight=ft.FontWeight.W_600,
                                            color=p["text_primary"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                        ft.Text(
                                            sub_r,
                                            size=11.5,
                                            weight=ft.FontWeight.W_500,
                                            color=p["primary_text"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        ft.Text(
                            _fmt_valor(val_r, ocultar_valores, signed=True),
                            size=13,
                            weight=ft.FontWeight.W_700,
                            color=p["primary_text"],
                            max_lines=1,
                            no_wrap=True,
                        ),
                    ],
                ),
            )
        )

    # 2) Compromissos / Faturas / DemBoxes / Despesas da onda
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

        st_txt, st_bg, st_fg, eh_pendente_it = _rotulo_status_item_mobile(it, p)
        apoio_txt = _texto_apoio_item_mobile(it, st_txt, alocado_manual)

        # Menu `⇄ Mover` nos itens elegíveis
        menu_items: list[ft.PopupMenuItem] = []
        pode_mover = bool(
            item_chave and (eh_pendente_it or alocado_manual or bool(it.get("permite_mover")))
        )
        if pode_mover:
            for o_idx, outra in enumerate(ondas):
                oid_dest = _onda_id(outra, o_idx)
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

        controles_dir: list[ft.Control] = [
            ft.Text(
                _fmt_valor(val_it, ocultar_valores, minus_if_pos=True),
                size=13,
                weight=ft.FontWeight.W_700,
                color=p["text_primary"],
                max_lines=1,
                no_wrap=True,
            ),
        ]
        if menu_items:
            controles_dir.append(
                ft.PopupMenuButton(
                    data=f"ondas_mobile_btn_mover_{i_idx}",
                    tooltip="Mover conta para outra onda",
                    padding=0,
                    bgcolor=p["card_bg"],
                    menu_position=ft.PopupMenuPosition.UNDER,
                    items=menu_items,
                    content=ft.Container(
                        padding=pad(h=8, v=5),
                        border_radius=RADIUS_SM,
                        bgcolor=p["mover_bg"],
                        border=borda(1, p["mover_border"]),
                        content=ft.Text(
                            "⇄ Mover",
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=p["mover_fg"],
                            max_lines=1,
                            no_wrap=True,
                        ),
                    ),
                )
            )

        tags_abaixo: list[ft.Control] = [
            _badge_compacta(
                st_txt,
                bgcolor=st_bg,
                fgcolor=st_fg,
                size=10.5,
            )
        ]
        if apoio_txt:
            tags_abaixo.append(
                ft.Text(
                    apoio_txt,
                    size=10.5,
                    color=p["text_muted"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                )
            )

        tem_borda_topo = len(linhas_ui) > 0
        linhas_ui.append(
            ft.Container(
                data=f"ondas_mobile_item_row_{i_idx}",
                padding=pad(top=10 if tem_borda_topo else 4, bottom=10),
                border=ft.Border(top=ft.BorderSide(1, p["border"])) if tem_borda_topo else None,
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Row(
                            spacing=10,
                            expand=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                _pill_data(dt_it),
                                ft.Column(
                                    spacing=4,
                                    tight=True,
                                    expand=True,
                                    controls=[
                                        ft.Text(
                                            desc,
                                            size=13.5,
                                            weight=ft.FontWeight.W_600,
                                            color=p["text_primary"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                        ft.Row(
                                            spacing=6,
                                            run_spacing=4,
                                            wrap=True,
                                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                            controls=tags_abaixo,
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        ft.Row(
                            spacing=6,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=controles_dir,
                        ),
                    ],
                ),
            )
        )

    if not linhas_ui:
        linhas_ui.append(
            ft.Container(
                data="ondas_mobile_itens_empty",
                padding=pad(h=12, v=20),
                content=ft.Column(
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=6,
                    tight=True,
                    controls=[
                        ft.Icon(
                            ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED,
                            size=24,
                            color=p["text_muted"],
                        ),
                        ft.Text(
                            "Nenhum lançamento ou conta nesta onda.",
                            size=12.5,
                            weight=ft.FontWeight.W_600,
                            color=p["text_primary"],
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
        controls=[
            ft.Text(
                "Contas & Lançamentos da Onda",
                size=14,
                weight=ft.FontWeight.W_700,
                color=p["text_primary"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
                expand=True,
            ),
            _badge_compacta(
                rotulo_qtd,
                bgcolor=p["badge_neutral_bg"],
                fgcolor=p["badge_neutral_fg"],
                border_color=p["badge_neutral_border"],
                data_id="ondas_mobile_itens_count_badge",
            ),
        ],
    )

    return ft.Container(
        data="ondas_mobile_itens_card",
        bgcolor=p["card_bg"],
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=sombra,
        padding=pad(all_=14),
        content=ft.Column(
            spacing=8,
            tight=True,
            controls=[
                cabecalho_itens,
                ft.Column(
                    data="ondas_mobile_itens_list",
                    spacing=0,
                    tight=True,
                    controls=linhas_ui,
                ),
            ],
        ),
    )


# =============================================================================
# ESTADO VAZIO ORIENTATIVO MOBILE
# =============================================================================
def construir_estado_vazio_ondas_mobile(
    *,
    is_dark: bool = True,
    on_lancar_receita: Callable[[], Any] | None = None,
    on_ver_calendario: Callable[[], Any] | None = None,
) -> ft.Container:
    p = _obter_paleta_ondas_mobile(is_dark)
    return ft.Container(
        data="ondas_mobile_empty_state",
        bgcolor=p["card_bg"],
        border_radius=18,
        border=borda(1, p["border"]),
        shadow=T.card_shadow(is_dark),
        padding=pad(h=20, v=28),
        content=ft.Column(
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=12,
            tight=True,
            controls=[
                ft.Container(
                    width=52,
                    height=52,
                    border_radius=RADIUS_FULL,
                    bgcolor=p["primary_container"],
                    alignment=ft.Alignment(0, 0),
                    content=ft.Icon(
                        ft.Icons.WAVES_ROUNDED,
                        size=26,
                        color=p["on_primary_container"],
                    ),
                ),
                ft.Text(
                    "Nenhuma semana com entradas neste mês",
                    size=15,
                    weight=ft.FontWeight.W_700,
                    color=p["text_primary"],
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Text(
                    "Lance suas receitas previstas para visualizar a curva das 4 ondas e organizar suas contas.",
                    size=12.5,
                    color=p["text_muted"],
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.CENTER,
                    spacing=8,
                    wrap=True,
                    controls=[
                        ft.Container(
                            data="ondas_mobile_btn_lancar_receita",
                            height=40,
                            padding=pad(h=16, v=0),
                            border_radius=RADIUS_MD,
                            bgcolor=p["btn_primary_bg"],
                            ink=callable(on_lancar_receita),
                            on_click=(lambda _: on_lancar_receita()) if callable(on_lancar_receita) else None,
                            content=ft.Row(
                                height=40,
                                tight=True,
                                alignment=ft.MainAxisAlignment.CENTER,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(
                                        "Lançar receita",
                                        size=12.5,
                                        weight=ft.FontWeight.W_600,
                                        color=p["btn_primary_fg"],
                                        no_wrap=True,
                                    )
                                ],
                            ),
                        ),
                        ft.Container(
                            data="ondas_mobile_btn_ver_calendario",
                            height=40,
                            padding=pad(h=16, v=0),
                            border_radius=RADIUS_MD,
                            bgcolor=p["card_high"],
                            border=borda(1, p["border"]),
                            ink=callable(on_ver_calendario),
                            on_click=(lambda _: on_ver_calendario()) if callable(on_ver_calendario) else None,
                            content=ft.Row(
                                height=40,
                                tight=True,
                                alignment=ft.MainAxisAlignment.CENTER,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(
                                        "Ver Calendário",
                                        size=12.5,
                                        weight=ft.FontWeight.W_600,
                                        color=p["text_primary"],
                                        no_wrap=True,
                                    )
                                ],
                            ),
                        ),
                    ],
                ),
            ],
        ),
    )


# =============================================================================
# COMPOSIÇÃO PURA / STATELESS DA TELA MOBILE COMPLETA
# =============================================================================
def construir_layout_ondas_mobile(
    plano: dict[str, Any],
    *,
    page: ft.Page | None = None,
    onda_selecionada_id: str | int | None = None,
    is_dark: bool = True,
    ocultar_valores: bool = False,
    carregando: bool = False,
    chart_width: float | None = None,
    on_select_onda: Callable[[str], Any] | None = None,
    on_toggle_ponte: Callable[[bool], Any] | None = None,
    on_select_ponte_dias: Callable[[int], Any] | None = None,
    on_reservar_dembox: Callable[[dict[str, Any]], Any] | None = None,
    on_mover_item: Callable[[str, str | None], Any] | None = None,
    on_lancar_receita: Callable[[], Any] | None = None,
    on_ver_calendario: Callable[[], Any] | None = None,
) -> ft.Column:
    """
    Constrói a árvore completa da tela Plano de Ondas Mobile (Dark & Light Mode).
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
        construir_pilula_ponte_mobile(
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
            construir_estado_vazio_ondas_mobile(
                is_dark=is_dark,
                on_lancar_receita=on_lancar_receita,
                on_ver_calendario=on_ver_calendario,
            )
        )
    else:
        sel_id = normalizar_onda_selecionada_id(ondas, onda_selecionada_id)

        controles.append(
            construir_resumo_executivo_mobile(
                resumo,
                is_dark=is_dark,
                ocultar_valores=ocultar_valores,
            )
        )

        builder_curva = _resolver_builder_curva_ondas_mobile()
        larg_chart = (
            float(chart_width)
            if (chart_width is not None and math.isfinite(float(chart_width)) and float(chart_width) > 0)
            else calcular_largura_grafico_mobile(page)
        )
        controles.append(
            builder_curva(
                page=page,
                plano=pl,
                onda_selecionada_id=sel_id,
                on_select_onda=on_select_onda or (lambda _oid: None),
                oculto=ocultar_valores,
                is_dark=is_dark,
                chart_width=larg_chart,
            )
        )

        controles.append(
            construir_card_raio_x_mobile(
                ondas,
                sel_id,
                mes=int(mes) if mes is not None else None,
                is_dark=is_dark,
                ocultar_valores=ocultar_valores,
                on_select_onda=on_select_onda,
                on_reservar_dembox=on_reservar_dembox,
            )
        )

        controles.append(
            construir_card_itens_mobile(
                ondas,
                sel_id,
                is_dark=is_dark,
                ocultar_valores=ocultar_valores,
                on_mover_item=on_mover_item,
            )
        )

    return ft.Column(
        data="ondas_mobile_root",
        spacing=12,
        tight=True,
        controls=controles,
    )


# =============================================================================
# CONTROLLER REATIVO ISOLADO POR SESSÃO (MULTI-USUÁRIO SAFE)
# =============================================================================
class PlanoOndasMobileController:
    """
    Controlador reativo da tela Plano de Ondas Mobile (`width < 1024px`).
    - Persiste `selected_wave_id` isoladamente em `page.session` por competência.
    - Abre sempre na Onda Atual (`eh_onda_atual` / `semana_atual`), ou Onda 1.
    - Re-renderiza em tempo real ao trocar onda, privacidade, Ponte da Virada ou mês.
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
        self._selected_wave_id: str | None = None

        self._on_toggle_ponte = on_toggle_ponte
        self._on_select_ponte_dias = on_select_ponte_dias
        self._on_reservar_dembox = on_reservar_dembox
        self._on_mover_item = on_mover_item
        self._on_lancar_receita = on_lancar_receita
        self._on_ver_calendario = on_ver_calendario

        self.root = ft.Column(
            data="ondas_mobile_container",
            spacing=12,
            tight=True,
            controls=[
                construir_pilula_ponte_mobile(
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
    def selected_wave_id(self) -> str | None:
        return self._selected_wave_id

    @property
    def selected_wave_index(self) -> int:
        ondas = [o for o in (self.plano.get("ondas") or []) if isinstance(o, dict)]
        if not ondas:
            return 0
        idx, _ = _resolver_onda_e_indice(ondas, self._selected_wave_id)
        return idx

    def _ler_id_sessao(self, ano: int | None, mes: int | None) -> str | None:
        if self.page is None:
            return None
        chave = _chave_sessao_onda_mobile(ano, mes)
        val = session_get(self.page, chave, None)
        if val is None:
            return None
        s = str(val).strip()
        return s if s else None

    def _salvar_id_sessao(self, ano: int | None, mes: int | None, onda_id: str | None) -> None:
        if self.page is None:
            return
        chave = _chave_sessao_onda_mobile(ano, mes)
        session_set(self.page, chave, onda_id)

    def resetar_selecao_competencia(self, ano: int | None = None, mes: int | None = None) -> None:
        """Limpa a seleção salva na sessão para a competência ao trocar mês/perfil."""
        self._competencia_atual = (None, None)
        self._selected_wave_id = None
        if self.page is not None:
            chave = _chave_sessao_onda_mobile(ano, mes)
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
            salvo = self._ler_id_sessao(comp[0], comp[1])
            self._selected_wave_id = normalizar_onda_selecionada_id(ondas, salvo)
        else:
            self._selected_wave_id = normalizar_onda_selecionada_id(ondas, self._selected_wave_id)

        if ondas:
            self._salvar_id_sessao(comp[0], comp[1], self._selected_wave_id)

        self.render(atualizar_ui=atualizar_ui)

    def select_wave(self, onda_id_or_idx: str | int, *, atualizar_ui: bool = True) -> None:
        ondas = [o for o in (self.plano.get("ondas") or []) if isinstance(o, dict)]
        novo_id = normalizar_onda_selecionada_id(ondas, onda_id_or_idx)
        self._selected_wave_id = novo_id
        self._salvar_id_sessao(self._competencia_atual[0], self._competencia_atual[1], novo_id)
        self.render(atualizar_ui=atualizar_ui)

    def set_privacidade(self, oculto: bool, *, atualizar_ui: bool = True) -> None:
        self.ocultar_valores = bool(oculto)
        self.render(atualizar_ui=atualizar_ui)

    def set_loading(self, carregando: bool, *, atualizar_ui: bool = True) -> None:
        self.carregando = bool(carregando)
        self.render(atualizar_ui=atualizar_ui)

    def render(self, *, atualizar_ui: bool = True) -> None:
        layout = construir_layout_ondas_mobile(
            self.plano,
            page=self.page,
            onda_selecionada_id=self._selected_wave_id,
            is_dark=self.is_dark,
            ocultar_valores=self.ocultar_valores,
            carregando=self.carregando,
            chart_width=calcular_largura_grafico_mobile(self.page),
            on_select_onda=self.select_wave,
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


def construir_plano_ondas_mobile(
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
) -> PlanoOndasMobileController:
    """Factory pública do controlador da tela Plano de Ondas Mobile."""
    return PlanoOndasMobileController(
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
