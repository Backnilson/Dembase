"""
=============================================================================
DemBase v3 — views/widgets/livre_gastar_modal.py (Flet 1.0.1)
Modal compartilhado (Desktop e Mobile) de Raio-X do card "Livre para gastar":
  - Seção 1: Livre Real Hoje (Valor Principal — 100% real, sem receitas pendentes)
  - Seção 2: Projeção do Mês (Com Receitas Pendentes, reservas e trava Pior Dia)

Também centraliza os helpers puros de formatação monetária e do subtítulo verde
usados identicamente pelo Card Desktop (`desktop_kpi_strip.py`) e pelo Card Hero
Mobile (`home_mobile_cards.py`), garantindo paridade absoluta PC == Mobile,
blindagem Anti-Gray-Box Flet 1.0.1 e respeito total ao modo privacidade (Olhinho).
=============================================================================
"""
from __future__ import annotations

import math
import re
from typing import Any, Callable

import flet as ft

from core import theme as T
from core.constants import formatar_data_br, formatar_moeda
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

MASCARA_SUBTITULO = "R$ ••••"
_RE_MOEDA_TEXTO = re.compile(r"-?\s*R\$\s*-?[\d\.,]+")


def _num(valor: Any, default: float = 0.0) -> float:
    try:
        v = float(valor if valor is not None else default)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def formatar_moeda_livre(
    valor: Any,
    privacy_hidden: bool = False,
    mascara: str = MASCARA_SUBTITULO,
) -> str:
    """
    Formata valor monetário de 'Livre para gastar' de forma unificada PC == Mobile:
    - Respeita `privacy_hidden` retornando `mascara`.
    - Valores negativos exibem sinal antes do prefixo (`-R$ X,XX`).
    - Evita `-R$ 0,00` normalizando valores próximos de zero (`abs(v) < 0.005`).
    """
    if privacy_hidden:
        return mascara
    v = _num(valor, 0.0)
    if abs(v) < 0.005:
        return formatar_moeda(0.0)
    if v < -0.005:
        return f"-{formatar_moeda(abs(v))}"
    return formatar_moeda(v)


def _resolver_prefixo_subtitulo(
    subtitulo_prefixo: str | None = None,
    competencia_tipo: str | None = None,
    competencia_abrev: str | None = None,
) -> str:
    pref = str(subtitulo_prefixo or "").strip()
    if pref:
        return pref if pref.endswith(":") else f"{pref}:"
    tipo = str(competencia_tipo or "atual").strip().lower()
    if tipo == "passado":
        return "Mês fechado:"
    if tipo == "futuro":
        abrev = str(competencia_abrev or "").strip()
        return f"Projeção {abrev}:" if abrev else "Projeção mês:"
    return "Com pendentes:"


def construir_subtitulo_livre_gastar(
    *,
    livre_projetado_mes: float | None = None,
    subtitulo_prefixo: str | None = None,
    livre_gastar_detalhe: dict[str, Any] | None = None,
    protegido_texto: str | None = None,
    privacy_hidden: bool = False,
    competencia_tipo: str | None = None,
    competencia_abrev: str | None = None,
    fallback_legado: str = "Protegido · contas fixas reservadas",
) -> tuple[str, bool]:
    """
    Monta o texto enxuto de 1 linha do subtítulo verde do card 'Livre para gastar'
    (idêntico no Desktop e no Mobile), garantindo:
      - Zero truncamento com '...' no card Desktop (~187px úteis) e Mobile (360px+).
      - Mascaramento completo (`R$ ••••`) quando `privacy_hidden=True` (nunca vaza
        valor nem cor vermelha).
      - Compatibilidade retroativa quando chamado apenas com `protegido_texto` legado.

    Retorna `(texto_final, eh_negativo_visivel)`.
    """
    det = livre_gastar_detalhe if isinstance(livre_gastar_detalhe, dict) else {}

    tem_projecao = (
        livre_projetado_mes is not None
        or "livre_projetado_mes" in det
        or bool(det.get("subtitulo_prefixo"))
    )

    if tem_projecao:
        val_proj = _num(
            livre_projetado_mes
            if livre_projetado_mes is not None
            else det.get("livre_projetado_mes", 0.0),
            0.0,
        )
        prefixo = _resolver_prefixo_subtitulo(
            subtitulo_prefixo=subtitulo_prefixo or det.get("subtitulo_prefixo"),
            competencia_tipo=competencia_tipo or det.get("competencia_tipo"),
            competencia_abrev=competencia_abrev or det.get("competencia_abrev"),
        )
        val_txt = (
            MASCARA_SUBTITULO
            if privacy_hidden
            else formatar_moeda_livre(val_proj, privacy_hidden=False)
        )
        eh_neg = (not privacy_hidden) and (val_proj < -0.005)
        return f"{prefixo} {val_txt} ›", eh_neg

    # Fallback seguro para chamadas legadas sem `livre_projetado_mes` / `livre_gastar_detalhe`
    bruto = str(protegido_texto or "").strip() or fallback_legado
    if privacy_hidden:
        bruto = _RE_MOEDA_TEXTO.sub(MASCARA_SUBTITULO, bruto)
    return bruto, False


def _resolver_tokens_modal(
    is_dark: bool = True,
    tokens: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Normaliza tokens Dark/Light (aceita formato UPPERCASE do Mobile ou Desktop)."""
    base = T.get_desktop_tokens(is_dark)
    if isinstance(tokens, dict):
        for k, v in tokens.items():
            if isinstance(v, str) and v:
                base[k] = v
                base[k.upper()] = v
    base["IS_DARK"] = bool(is_dark)
    return base


def _formatar_data_curta(data_str: Any) -> str:
    s = str(data_str or "").strip()
    if not s:
        return ""
    try:
        br = formatar_data_br(s[:10])
        return br[:5] if len(br) >= 5 else br
    except Exception:
        return s[:10]


def _normalizar_dados_modal(dados_livre: dict[str, Any] | None) -> dict[str, Any]:
    """Extrai e normaliza o payload `livre_gastar_detalhe` (ou estado do Dashboard)."""
    raw = dados_livre if isinstance(dados_livre, dict) else {}
    det = raw.get("livre_gastar_detalhe") if isinstance(raw.get("livre_gastar_detalhe"), dict) else raw
    sec1 = det.get("secao_real_hoje") if isinstance(det.get("secao_real_hoje"), dict) else {}
    sec2 = det.get("secao_projecao_mes") if isinstance(det.get("secao_projecao_mes"), dict) else {}

    livre_real = _num(
        det.get("livre_real_hoje")
        if det.get("livre_real_hoje") is not None
        else raw.get("livre_real_hoje", raw.get("livre_gastar", 0.0)),
        0.0,
    )
    livre_proj = _num(
        det.get("livre_projetado_mes")
        if det.get("livre_projetado_mes") is not None
        else raw.get("livre_projetado_mes", livre_real),
        livre_real,
    )
    comp_tipo = str(det.get("competencia_tipo") or raw.get("competencia_tipo") or "atual").strip().lower()
    if comp_tipo not in ("atual", "passado", "futuro"):
        comp_tipo = "atual"
    comp_label = str(det.get("competencia_label") or raw.get("competencia_label") or "").strip()
    comp_abrev = str(det.get("competencia_abrev") or raw.get("competencia_abrev") or "").strip()

    return {
        "competencia_tipo": comp_tipo,
        "competencia_label": comp_label,
        "competencia_abrev": comp_abrev,
        "livre_real_hoje": round(livre_real, 2),
        "livre_projetado_mes": round(livre_proj, 2),
        "secao_real_hoje": sec1,
        "secao_projecao_mes": sec2,
        "raw": raw,
    }


def _linha_memoria(
    rotulo: str,
    valor_texto: str,
    *,
    tk: dict[str, Any],
    cor_valor: str | None = None,
    destaque: bool = False,
    subtexto: str | None = None,
) -> ft.Column:
    """Linha limpa de memória de cálculo (Anti-Gray-Box: Row(wrap=False) + Text(expand=True))."""
    controles: list[ft.Control] = [
        ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=GUTTER_SM,
            controls=[
                ft.Text(
                    rotulo,
                    size=12.5 if destaque else 12,
                    weight=ft.FontWeight.W_700 if destaque else ft.FontWeight.W_400,
                    color=tk["TEXT_PRIMARY"] if destaque else tk["TEXT_MUTED"],
                    max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    expand=True,
                ),
                ft.Text(
                    valor_texto,
                    size=13 if destaque else 12.5,
                    weight=ft.FontWeight.BOLD if destaque else ft.FontWeight.W_600,
                    color=cor_valor or tk["TEXT_PRIMARY"],
                    max_lines=1,
                ),
            ],
        )
    ]
    if subtexto:
        controles.append(
            ft.Text(
                subtexto,
                size=11,
                color=tk["TEXT_MUTED"],
                max_lines=2,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )
    return ft.Column(spacing=2, tight=True, controls=controles)


def _banner_info(
    icone: Any,
    texto: str,
    *,
    cor_icone: str,
    cor_texto: str,
    cor_bg: str,
    cor_borda: str,
) -> ft.Container:
    return ft.Container(
        bgcolor=cor_bg,
        border_radius=RADIUS_SM,
        border=borda(1, cor_borda),
        padding=pad(h=10, v=8),
        content=ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(icone, size=15, color=cor_icone),
                ft.Text(
                    texto,
                    size=11.5,
                    color=cor_texto,
                    weight=ft.FontWeight.W_500,
                    expand=True,
                ),
            ],
        ),
    )


def construir_conteudo_modal_livre_gastar(
    dados_livre: dict[str, Any] | None,
    *,
    privacy_hidden: bool = False,
    is_dark: bool = True,
    tokens: dict[str, Any] | None = None,
    mobile: bool = False,
) -> ft.Column:
    """
    Constrói o conteúdo completo e compartilhado (PC == Mobile) do modal Raio-X
    de 'Livre para gastar' com:
      - Seção 1: Livre Real Hoje (Valor Principal)
      - Seção 2: Projeção do Mês (Com Receitas Pendentes)

    Função pura e testável com Blindagem Anti-Gray-Box Flet 1.0.1 (sem `expand=True`
    em filhos de ancestrais com scroll, sem `None`, dimensões finitas `>= 0`).
    """
    tk = _resolver_tokens_modal(is_dark=is_dark, tokens=tokens)
    norm = _normalizar_dados_modal(dados_livre)

    comp_tipo = norm["competencia_tipo"]
    comp_label = norm["competencia_label"]
    livre_real = norm["livre_real_hoje"]
    livre_proj = norm["livre_projetado_mes"]
    s1 = norm["secao_real_hoje"]
    s2 = norm["secao_projecao_mes"]
    raw = norm["raw"]

    def _fmt(v: Any) -> str:
        return formatar_moeda_livre(v, privacy_hidden=privacy_hidden)

    def _fmt_neg(v: Any) -> str:
        if privacy_hidden:
            return f"-{MASCARA_SUBTITULO}"
        val = abs(_num(v, 0.0))
        if val < 0.005:
            return formatar_moeda(0.0)
        return f"-{formatar_moeda(val)}"

    def _fmt_pos(v: Any) -> str:
        if privacy_hidden:
            return f"+{MASCARA_SUBTITULO}"
        val = abs(_num(v, 0.0))
        if val < 0.005:
            return formatar_moeda(0.0)
        return f"+{formatar_moeda(val)}"

    cor_prim = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    cor_valor_real = tk["ERROR"] if (not privacy_hidden and livre_real < -0.005) else tk["TEXT_PRIMARY"]
    cor_valor_proj = tk["ERROR"] if (not privacy_hidden and livre_proj < -0.005) else cor_prim

    # =========================================================================
    # SEÇÃO 1 — LIVRE REAL HOJE (VALOR PRINCIPAL)
    # =========================================================================
    saldo_contas = _num(s1.get("saldo_contas_real", raw.get("saldo_contas", 0.0)), 0.0)
    comp_total = _num(s1.get("compromissos_ate_prox_receita", 0.0), 0.0)
    desp_pend_prox = _num(s1.get("despesas_pendentes_ate_prox_receita", 0.0), 0.0)
    fat_desc_prox = _num(s1.get("faturas_descobertas_ate_prox_receita", 0.0), 0.0)
    cob_dembox = _num(s1.get("cobertura_dembox_fatura", 0.0), 0.0)
    caixa_apos_comp = _num(
        s1.get("caixa_apos_compromissos", saldo_contas - comp_total),
        saldo_contas - comp_total,
    )
    prox_rec_dt = _formatar_data_curta(s1.get("proxima_receita_data"))
    prox_rec_val = _num(s1.get("proxima_receita_valor", 0.0), 0.0)
    prox_rec_desc = str(s1.get("proxima_receita_descricao") or "").strip()
    min_fluxo_real = _num(s1.get("min_fluxo_real", caixa_apos_comp), caixa_apos_comp)
    dt_pior_real = _formatar_data_curta(s1.get("data_pior_dia_real"))
    teto_caixa_hoje = _num(
        s1.get("teto_caixa_hoje", min(saldo_contas, caixa_apos_comp, min_fluxo_real)),
        min(saldo_contas, caixa_apos_comp, min_fluxo_real),
    )
    teto_plan = _num(s1.get("teto_planejamento_mensal", livre_proj), livre_proj)
    nota_s1_raw = str(s1.get("nota") or "").strip()

    linhas_s1: list[ft.Control] = []

    if comp_tipo == "atual":
        linhas_s1.append(
            _linha_memoria(
                "Saldo atual real nas contas",
                _fmt(saldo_contas),
                tk=tk,
                cor_valor=tk["ERROR"] if (not privacy_hidden and saldo_contas < -0.005) else tk["TEXT_PRIMARY"],
            )
        )

        partes_sub_comp: list[str] = []
        if desp_pend_prox > 0.005:
            partes_sub_comp.append(f"Contas: {_fmt(desp_pend_prox)}")
        if fat_desc_prox > 0.005:
            partes_sub_comp.append(f"Faturas a descoberto: {_fmt(fat_desc_prox)}")
        if prox_rec_dt and prox_rec_val > 0.005:
            lbl_rec = f" ({prox_rec_desc})" if prox_rec_desc else ""
            partes_sub_comp.append(f"Antes de {prox_rec_dt}: {_fmt_pos(prox_rec_val)}{lbl_rec}")
        elif not prox_rec_dt:
            partes_sub_comp.append("Sem nova receita pendente prevista no mês")

        linhas_s1.append(
            _linha_memoria(
                "(-) Compromissos / Faturas pendentes até o próximo recebimento",
                _fmt_neg(comp_total),
                tk=tk,
                cor_valor=tk["ERROR"] if (not privacy_hidden and comp_total > 0.005) else tk["TEXT_MUTED"],
                subtexto=" · ".join(partes_sub_comp) if partes_sub_comp else None,
            )
        )

        if cob_dembox > 0.005:
            linhas_s1.append(
                _linha_memoria(
                    "DemBox Fatura já reservado",
                    _fmt(cob_dembox),
                    tk=tk,
                    cor_valor=cor_prim,
                    subtexto="Já debitado da conta — não descontado em duplicidade.",
                )
            )

        if min_fluxo_real < caixa_apos_comp - 0.005:
            lbl_pior_r = f"Trava do pior dia real ({dt_pior_real})" if dt_pior_real else "Trava do pior dia real"
            linhas_s1.append(
                _linha_memoria(
                    lbl_pior_r,
                    _fmt(min_fluxo_real),
                    tk=tk,
                    cor_valor=tk["SECONDARY"] if is_dark else tk["ON_SECONDARY_CONTAINER"],
                    subtexto="Menor saldo real projetado antes das entradas futuras.",
                )
            )

        if teto_plan < teto_caixa_hoje - 0.005:
            linhas_s1.append(
                _linha_memoria(
                    "Limitado pelo planejamento mensal",
                    _fmt(teto_plan),
                    tk=tk,
                    cor_valor=tk["SECONDARY"] if is_dark else tk["ON_SECONDARY_CONTAINER"],
                    subtexto="Respeita o teto seguro projetado do mês.",
                )
            )

        linhas_s1.append(ft.Divider(height=1, thickness=1, color=tk["BORDER"]))
        linhas_s1.append(
            _linha_memoria(
                "(=) Disponível Real Hoje",
                _fmt(livre_real),
                tk=tk,
                cor_valor=cor_valor_real,
                destaque=True,
            )
        )
        nota_s1 = nota_s1_raw or "Não conta receitas pendentes que ainda não caíram."
    elif comp_tipo == "passado":
        linhas_s1.append(
            _linha_memoria(
                "(=) Resultado Realizado da Competência",
                _fmt(livre_real),
                tk=tk,
                cor_valor=cor_valor_real,
                destaque=True,
            )
        )
        nota_s1 = nota_s1_raw or "Competência fechada: exibe o resultado consolidado do mês sem misturar o saldo de hoje."
    else:
        linhas_s1.append(
            _linha_memoria(
                "(=) Disponível Projetado na Competência",
                _fmt(livre_real),
                tk=tk,
                cor_valor=cor_valor_real,
                destaque=True,
            )
        )
        nota_s1 = nota_s1_raw or "Competência futura: não antecipa saldo de hoje; reflete o planejamento previsto do mês."

    titulo_s1 = (
        "1. Livre Real Hoje"
        if comp_tipo == "atual"
        else ("1. Resultado do Mês Fechado" if comp_tipo == "passado" else "1. Projeção da Competência")
    )

    cor_borda_s1 = (
        T.cor_com_opacidade(tk["ERROR"], 0.45)
        if (not privacy_hidden and livre_real < -0.005)
        else T.cor_com_opacidade(tk["PRIMARY"], 0.40)
    )

    secao_1_card = ft.Container(
        data="modal_livre_secao_real_hoje",
        bgcolor=tk["SURFACE_ALT"],
        border_radius=RADIUS_MD,
        border=borda(1, cor_borda_s1),
        padding=pad(all_=14 if mobile else 16),
        content=ft.Column(
            spacing=10,
            tight=True,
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
                                ft.Icon(
                                    ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED,
                                    size=17,
                                    color=tk["ERROR"] if (not privacy_hidden and livre_real < -0.005) else tk["PRIMARY"],
                                ),
                                ft.Text(
                                    titulo_s1,
                                    size=13.5,
                                    weight=ft.FontWeight.W_700,
                                    color=tk["TEXT_PRIMARY"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    expand=True,
                                ),
                            ],
                        ),
                        ft.Container(
                            bgcolor=tk["PRIMARY_CONTAINER"],
                            border_radius=RADIUS_FULL,
                            padding=pad(h=8, v=2),
                            content=ft.Text(
                                "Principal",
                                size=10.5,
                                weight=ft.FontWeight.W_600,
                                color=tk["ON_PRIMARY_CONTAINER"],
                            ),
                        ),
                    ],
                ),
                ft.Text(
                    _fmt(livre_real),
                    size=26 if mobile else 28,
                    weight=ft.FontWeight.BOLD,
                    color=cor_valor_real,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
                ft.Column(spacing=7, tight=True, controls=linhas_s1),
                _banner_info(
                    ft.Icons.INFO_OUTLINE_ROUNDED,
                    nota_s1,
                    cor_icone=cor_prim,
                    cor_texto=tk["TEXT_MUTED"],
                    cor_bg=tk["SURFACE"],
                    cor_borda=tk["BORDER"],
                ),
            ],
        ),
    )

    # =========================================================================
    # SEÇÃO 2 — PROJEÇÃO DO MÊS (COM RECEITAS PENDENTES)
    # =========================================================================
    rec_pagas = _num(s2.get("receitas_pagas", 0.0), 0.0)
    rec_pend = _num(s2.get("receitas_pendentes", 0.0), 0.0)
    rec_tot = _num(s2.get("receitas_totais", raw.get("receitas", rec_pagas + rec_pend)), 0.0)
    desp_tot = _num(s2.get("despesas_totais", raw.get("despesas", 0.0)), 0.0)
    fat_ab = _num(s2.get("faturas_abertas", raw.get("faturas_abertas", raw.get("faturas", 0.0))), 0.0)
    res_prio = _num(s2.get("reservas_prioritarios", 0.0), 0.0)
    meta_lib = _num(s2.get("meta_liberdade", raw.get("meta_liberdade_alvo", 0.0)), 0.0)
    praz_gasto = _num(s2.get("prazeres_gasto", raw.get("prazeres_gasto", 0.0)), 0.0)
    proj_bruto = _num(s2.get("livre_projetado_bruto", livre_proj), livre_proj)
    travado_pd = bool(s2.get("travado_pior_dia", raw.get("travado_pior_dia", False)))
    menor_sf = _num(s2.get("menor_saldo_futuro", livre_proj), livre_proj)
    dt_gargalo = _formatar_data_curta(s2.get("data_gargalo"))
    retido_pd = _num(s2.get("retido_pior_dia", 0.0), 0.0)

    linhas_s2: list[ft.Control] = [
        _linha_memoria(
            "Entradas realizadas (Pagas)",
            _fmt(rec_pagas),
            tk=tk,
            cor_valor=cor_prim if (not privacy_hidden and rec_pagas > 0.005) else tk["TEXT_PRIMARY"],
        ),
        _linha_memoria(
            "(+) Entradas pendentes",
            _fmt_pos(rec_pend),
            tk=tk,
            cor_valor=cor_prim if (not privacy_hidden and rec_pend > 0.005) else tk["TEXT_MUTED"],
        ),
        _linha_memoria(
            "(=) Total de entradas no mês",
            _fmt(rec_tot),
            tk=tk,
            cor_valor=tk["TEXT_PRIMARY"],
        ),
        _linha_memoria(
            "(-) Saídas do período",
            _fmt_neg(desp_tot),
            tk=tk,
            cor_valor=tk["ERROR"] if (not privacy_hidden and desp_tot > 0.005) else tk["TEXT_MUTED"],
        ),
    ]

    if fat_ab > 0.005:
        linhas_s2.append(
            _linha_memoria(
                "Faturas abertas no mês",
                _fmt(fat_ab),
                tk=tk,
                cor_valor=tk["SECONDARY"] if is_dark else tk["ON_SECONDARY_CONTAINER"],
                subtexto="Cartões em aberto considerados no fluxo do período.",
            )
        )

    if res_prio > 0.005:
        linhas_s2.append(
            _linha_memoria(
                "(-) Reservas (contas fixas e potes prioritários)",
                _fmt_neg(res_prio),
                tk=tk,
                cor_valor=tk["TEXT_MUTED"],
            )
        )

    if meta_lib > 0.005:
        linhas_s2.append(
            _linha_memoria(
                "(-) Meta Guardar / Liberdade",
                _fmt_neg(meta_lib),
                tk=tk,
                cor_valor=tk["TEXT_MUTED"],
            )
        )

    if praz_gasto > 0.005:
        linhas_s2.append(
            _linha_memoria(
                "(-) Já gasto em Prazeres",
                _fmt_neg(praz_gasto),
                tk=tk,
                cor_valor=tk["TEXT_MUTED"],
            )
        )

    bloco_trava_pd: list[ft.Control] = []
    if travado_pd and (retido_pd > 0.005 or menor_sf < proj_bruto - 0.005):
        dt_txt = f" em {dt_gargalo}" if dt_gargalo else ""
        ret_txt = f" ({_fmt(retido_pd)} retidos até folga no fluxo)" if retido_pd > 0.005 else ""
        msg_trava = f"Travado pelo Pior Dia{dt_txt}: teto seguro de {_fmt(livre_proj)}{ret_txt}."
        bloco_trava_pd.append(
            _banner_info(
                ft.Icons.SHIELD_ROUNDED,
                msg_trava,
                cor_icone=tk["SECONDARY"] if is_dark else tk["ON_SECONDARY_CONTAINER"],
                cor_texto=tk["ON_SECONDARY_CONTAINER"],
                cor_bg=tk["SECONDARY_CONTAINER"],
                cor_borda=T.cor_com_opacidade(tk["SECONDARY"], 0.45),
            )
        )

    linhas_s2.append(ft.Divider(height=1, thickness=1, color=tk["BORDER"]))
    linhas_s2.append(
        _linha_memoria(
            "(=) Livre Projetado no Mês",
            _fmt(livre_proj),
            tk=tk,
            cor_valor=cor_valor_proj,
            destaque=True,
        )
    )

    secao_2_card = ft.Container(
        data="modal_livre_secao_projecao_mes",
        bgcolor=tk["SURFACE_ALT"],
        border_radius=RADIUS_MD,
        border=borda(1, tk["BORDER"]),
        padding=pad(all_=14 if mobile else 16),
        content=ft.Column(
            spacing=10,
            tight=True,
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
                                ft.Icon(
                                    ft.Icons.VERIFIED_USER_OUTLINED,
                                    size=17,
                                    color=cor_valor_proj,
                                ),
                                ft.Text(
                                    "2. Projeção do Mês (Com Pendentes)",
                                    size=13.5,
                                    weight=ft.FontWeight.W_700,
                                    color=tk["TEXT_PRIMARY"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    expand=True,
                                ),
                            ],
                        ),
                    ],
                ),
                ft.Text(
                    _fmt(livre_proj),
                    size=22 if mobile else 24,
                    weight=ft.FontWeight.BOLD,
                    color=cor_valor_proj,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
                *bloco_trava_pd,
                ft.Column(spacing=7, tight=True, controls=linhas_s2),
            ],
        ),
    )

    controles_corpo: list[ft.Control] = []
    if comp_label:
        controles_corpo.append(
            ft.Text(
                f"Competência: {comp_label}",
                size=12,
                weight=ft.FontWeight.W_500,
                color=tk["TEXT_MUTED"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )
    controles_corpo.extend([secao_1_card, secao_2_card])

    return ft.Column(
        data="modal_livre_gastar_body",
        tight=True,
        spacing=GUTTER_MD,
        scroll=ft.ScrollMode.AUTO,
        controls=controles_corpo,
    )


def abrir_modal_livre_gastar(
    page: ft.Page,
    dados_livre: dict[str, Any] | None,
    *,
    privacy_hidden: bool = False,
    is_dark: bool | None = None,
    tokens: dict[str, Any] | None = None,
    mobile: bool = False,
    on_abrir_painel_sobra: Callable | None = None,
) -> ft.AlertDialog:
    """
    Abre o modal compartilhado de Raio-X 'Livre para gastar' (idêntico no Desktop
    e no Mobile), usando `T.abrir_dialogo` / `T.fechar_dialogo` (Flet 1.0.1).
    """
    if is_dark is None:
        tema_atual = T.obter_tema_sessao(page)
        dark_flag = str(tema_atual).lower() != "light"
    else:
        dark_flag = bool(is_dark)

    tk = _resolver_tokens_modal(is_dark=dark_flag, tokens=tokens)

    corpo = construir_conteudo_modal_livre_gastar(
        dados_livre,
        privacy_hidden=privacy_hidden,
        is_dark=dark_flag,
        tokens=tk,
        mobile=mobile,
    )

    pg_w = int(_num(getattr(page, "width", 390 if mobile else 1280), 390 if mobile else 1280))
    max_w = 380 if mobile else 520
    largura = max(280, min(max_w, pg_w - 32))

    dlg_ref: list[ft.AlertDialog] = []

    def _fechar(_=None):
        if dlg_ref:
            T.fechar_dialogo(page, dlg_ref[0])

    def _ir_painel_sobra(_=None):
        _fechar()
        if callable(on_abrir_painel_sobra):
            try:
                on_abrir_painel_sobra()
            except Exception:
                pass

    acoes: list[ft.Control] = []
    if (not mobile) and callable(on_abrir_painel_sobra):
        acoes.append(
            ft.TextButton(
                content=ft.Text(
                    "Ajustar % Guardar",
                    size=12.5,
                    weight=ft.FontWeight.W_600,
                    color=tk["PRIMARY"] if dark_flag else tk["ON_PRIMARY_CONTAINER"],
                ),
                on_click=_ir_painel_sobra,
            )
        )
    acoes.append(
        ft.FilledButton(
            content=ft.Text(
                "Entendi",
                size=13,
                weight=ft.FontWeight.W_600,
                color=tk["ON_PRIMARY"],
            ),
            on_click=_fechar,
            style=ft.ButtonStyle(
                bgcolor=tk["PRIMARY"],
                shape=ft.RoundedRectangleBorder(radius=RADIUS_MD),
                padding=pad(h=18, v=10),
            ),
        )
    )

    dlg = ft.AlertDialog(
        modal=True,
        bgcolor=tk["SURFACE"],
        shape=ft.RoundedRectangleBorder(radius=RADIUS_LG),
        title=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=GUTTER_SM,
            controls=[
                ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    expand=True,
                    controls=[
                        ft.Icon(ft.Icons.VERIFIED_USER_OUTLINED, size=20, color=tk["PRIMARY"]),
                        ft.Text(
                            "Livre para gastar",
                            size=17,
                            weight=ft.FontWeight.W_700,
                            color=tk["TEXT_PRIMARY"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            expand=True,
                        ),
                    ],
                ),
                ft.IconButton(
                    icon=ft.Icons.CLOSE_ROUNDED,
                    icon_size=18,
                    icon_color=tk["TEXT_MUTED"],
                    tooltip="Fechar",
                    on_click=_fechar,
                ),
            ],
        ),
        content=ft.Container(
            width=largura,
            content=corpo,
        ),
        actions=acoes,
        actions_alignment=ft.MainAxisAlignment.END,
    )
    dlg_ref.append(dlg)
    T.abrir_dialogo(page, dlg)
    return dlg
