"""
=============================================================================
DemBase v3 — core/alertas.py
Domínio 100% puro para a Central de Alertas (Sininho / Aba Avisos).

Regras invioláveis:
  - ZERO dependências de Flet, Supabase ou I/O.
  - 5 gatilhos obrigatórios:
      1. Despesas Pendentes vencendo (<= 3 dias) ou atrasadas
      2. Faturas de Cartão de Crédito próximas do vencimento ou vencidas
      3. DemBoxes: provisão agendada pendente E DemBox com saldo negativo
      4. Repasses Pendentes de Apps / Trabalho (Card #3)
      5. Manutenção Preventiva por KM (Card #3)
  - Regra anti-ruído obrigatória:
      Salário e receitas fixas comuns (`tipo='Receita'` sem `perfil_trabalho_id`)
      NUNCA geram avisos no Sininho.
  - Ordenação determinística por urgência:
      Atrasado/Crítico (0) -> Vence Hoje (1) -> Próximos 3 dias (2),
      depois `dias_restantes` ascendente e `valor` descendente.
=============================================================================
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Optional

JANELA_DIAS_PROXIMO: int = 3
LIMIAR_DIAS_ATRASO_ANTIGO: int = 60
LIMIAR_MANUTENCAO_PCT: float = 90.0
LIMIAR_MANUTENCAO_KM_RESTANTES: float = 100.0

PRIORIDADE_URGENCIA: dict[str, int] = {
    "critico": 0,
    "hoje": 1,
    "proximo": 2,
}

ROTULO_URGENCIA: dict[str, str] = {
    "critico": "Atrasado / Crítico",
    "hoje": "Vence Hoje",
    "proximo": "Próximos dias",
}

TIPOS_ALERTA_VALIDOS: tuple[str, ...] = (
    "despesa_pendente",
    "fatura",
    "dembox_provisao",
    "dembox_negativo",
    "repasse_trabalho",
    "manutencao_km",
    "reembolso_pendente",
)


@dataclass
class AlertaFinanceiro:
    chave_ciclo: str
    tipo: str
    urgencia: str
    prioridade_ord: int
    titulo: str
    subtitulo: str
    valor: Optional[float]
    data_ref: Optional[str]
    dias_restantes: Optional[int]
    entidade_id: str
    acao_tipo: str
    acao_payload: dict[str, Any] = field(default_factory=dict)
    cor_semantica: str = "alerta"
    icone: str = "notifications_active"


# =============================================================================
# HELPERS INTERNOS PUROS
# =============================================================================
def _hoje(ref: Optional[date] = None) -> date:
    if isinstance(ref, datetime):
        return ref.date()
    if isinstance(ref, date):
        return ref
    return date.today()


def _parse_data(valor: Any) -> Optional[date]:
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()
    if not texto:
        return None
    if len(texto) >= 10 and texto[4:5] == "-" and texto[7:8] == "-":
        try:
            return date.fromisoformat(texto[:10])
        except ValueError:
            return None
    partes = texto[:10].split("/")
    if len(partes) == 3 and all(p.isdigit() for p in partes):
        try:
            return date(int(partes[2]), int(partes[1]), int(partes[0]))
        except ValueError:
            return None
    return None


def _to_float(valor: Any, default: float = 0.0) -> float:
    if valor is None or isinstance(valor, bool):
        return default
    try:
        return float(valor)
    except (TypeError, ValueError):
        return default


def _fmt_brl(valor: float) -> str:
    v = abs(float(valor or 0.0))
    inteiro, frac = f"{v:,.2f}".split(".")
    inteiro_br = inteiro.replace(",", ".")
    return f"R$ {inteiro_br},{frac}"


def _fmt_data_br(dt: date) -> str:
    return dt.strftime("%d/%m/%Y")


def _classificar_urgencia_por_dias(
    dias_restantes: int,
    *,
    forcar_critico: bool = False,
) -> tuple[str, int, str]:
    """Retorna (urgencia, prioridade_ord, cor_semantica)."""
    if forcar_critico or dias_restantes < 0:
        return "critico", PRIORIDADE_URGENCIA["critico"], "erro"
    if dias_restantes == 0:
        return "hoje", PRIORIDADE_URGENCIA["hoje"], "alerta"
    return "proximo", PRIORIDADE_URGENCIA["proximo"], "info"


def _texto_prazo(dias_restantes: int, dt: date, verbo_passado: str = "Venceu", verbo_futuro: str = "Vence") -> str:
    if dias_restantes < 0:
        atraso = abs(dias_restantes)
        sufixo = "dia" if atraso == 1 else "dias"
        return f"{verbo_passado} há {atraso} {sufixo} ({_fmt_data_br(dt)})"
    if dias_restantes == 0:
        return f"{verbo_futuro} hoje ({_fmt_data_br(dt)})"
    if dias_restantes == 1:
        return f"{verbo_futuro} amanhã ({_fmt_data_br(dt)})"
    return f"{verbo_futuro} em {dias_restantes} dias ({_fmt_data_br(dt)})"


def _eh_credito(forma: Any) -> bool:
    s = str(forma or "").strip().lower()
    return s in ("crédito", "credito", "cartão de crédito", "cartao de credito", "cartao", "cartão")


# =============================================================================
# GATILHO 1: DESPESAS PENDENTES (EXCLUINDO SALÁRIO / RECEITAS COMUNS)
# =============================================================================
def gerar_alertas_despesas_pendentes(
    lancamentos: Optional[Iterable[Mapping[str, Any]]],
    *,
    hoje: Optional[date] = None,
    janela_dias: int = JANELA_DIAS_PROXIMO,
) -> list[AlertaFinanceiro]:
    """
    Gera alertas para Despesas Pendentes vencendo em até `janela_dias` ou atrasadas.

    Exclusões obrigatórias:
      - Receitas comuns (Salário, etc.) — aceita APENAS `tipo == 'Despesa'`.
      - Provisões agendadas de DemBox (`subtipo == 'Provisionamento'`), tratadas no Gatilho 3.
      - Compras no Crédito / vinculadas a fatura (`forma_movimentacao` crédito ou `fatura_id`),
        tratadas de forma consolidada no Gatilho 2 (Faturas).
    """
    ref = _hoje(hoje)
    alertas: list[AlertaFinanceiro] = []

    for item in lancamentos or ():
        if not isinstance(item, Mapping):
            continue

        tipo = str(item.get("tipo") or "").strip().lower()
        if not tipo.startswith("despesa"):
            # Regra anti-ruído inviolável: Receitas (Salário etc.) e Transferências nunca entram aqui
            continue

        status = str(item.get("status") or "").strip().lower()
        if status != "pendente":
            continue

        subtipo = str(item.get("subtipo") or "").strip().lower()
        if subtipo == "provisionamento":
            continue

        if item.get("fatura_id") or _eh_credito(item.get("forma_movimentacao")):
            continue

        dt_ref = _parse_data(item.get("data_vencimento") or item.get("data"))
        if dt_ref is None:
            continue

        dias = (dt_ref - ref).days
        if dias > janela_dias:
            continue

        ent_id = str(item.get("id") or "").strip()
        if not ent_id:
            continue

        valor = round(_to_float(item.get("valor"), 0.0), 2)
        if valor <= 0.0:
            continue

        urgencia, prio, cor = _classificar_urgencia_por_dias(dias)
        descricao = str(item.get("descricao") or "Despesa pendente").strip() or "Despesa pendente"
        data_iso = dt_ref.isoformat()
        prazo_txt = _texto_prazo(dias, dt_ref, verbo_passado="Atrasada", verbo_futuro="Vence")
        if dias < 0:
            atraso = abs(dias)
            prazo_txt = f"Atrasada há {atraso} {'dia' if atraso == 1 else 'dias'} ({_fmt_data_br(dt_ref)})"

        alertas.append(
            AlertaFinanceiro(
                chave_ciclo=f"despesa:{ent_id}:{data_iso}",
                tipo="despesa_pendente",
                urgencia=urgencia,
                prioridade_ord=prio,
                titulo=descricao,
                subtitulo=f"{prazo_txt} · {_fmt_brl(valor)}",
                valor=valor,
                data_ref=data_iso,
                dias_restantes=dias,
                entidade_id=ent_id,
                acao_tipo="dar_baixa_despesa",
                acao_payload={
                    "lancamento_id": ent_id,
                    "valor": valor,
                    "conta_id": item.get("conta_id"),
                    "caixinha_id": item.get("caixinha_id"),
                    "descricao": descricao,
                },
                cor_semantica=cor,
                icone="receipt_long",
            )
        )

    return alertas


# =============================================================================
# GATILHO 2: FATURAS DE CARTÃO DE CRÉDITO
# =============================================================================
def gerar_alertas_faturas(
    faturas: Optional[Iterable[Mapping[str, Any]]],
    *,
    hoje: Optional[date] = None,
    janela_dias: int = JANELA_DIAS_PROXIMO,
) -> list[AlertaFinanceiro]:
    """
    Gera alertas para faturas não pagas com saldo em aberto vencendo em até
    `janela_dias` ou já vencidas.
    """
    ref = _hoje(hoje)
    alertas: list[AlertaFinanceiro] = []

    for fat in faturas or ():
        if not isinstance(fat, Mapping):
            continue

        status = str(fat.get("status") or "").strip().lower()
        if status == "paga":
            continue

        valor_total = _to_float(fat.get("valor_total"), 0.0)
        valor_pago = _to_float(fat.get("valor_pago"), 0.0)
        valor_restante = round(valor_total - valor_pago, 2)
        if valor_restante <= 0.005:
            continue

        dt_venc = _parse_data(fat.get("data_vencimento"))
        if dt_venc is None:
            continue

        dias = (dt_venc - ref).days
        if dias > janela_dias and status != "vencida":
            continue

        fat_id = str(fat.get("id") or "").strip()
        if not fat_id:
            continue

        cartao_id = str(fat.get("cartao_id") or "").strip()
        cartao_rel = fat.get("cartoes") if isinstance(fat.get("cartoes"), Mapping) else {}
        cartao_nome = str(
            fat.get("cartao_nome")
            or cartao_rel.get("nome")
            or "Cartão de Crédito"
        ).strip()

        urgencia, prio, cor = _classificar_urgencia_por_dias(
            dias,
            forcar_critico=(status == "vencida"),
        )
        data_iso = dt_venc.isoformat()
        prazo_txt = _texto_prazo(dias, dt_venc, verbo_passado="Vencida", verbo_futuro="Vence")
        if dias < 0:
            atraso = abs(dias)
            prazo_txt = f"Vencida há {atraso} {'dia' if atraso == 1 else 'dias'} ({_fmt_data_br(dt_venc)})"

        alertas.append(
            AlertaFinanceiro(
                chave_ciclo=f"fatura:{fat_id}:{data_iso}",
                tipo="fatura",
                urgencia=urgencia,
                prioridade_ord=prio,
                titulo=f"Fatura {cartao_nome}",
                subtitulo=f"{prazo_txt} · {_fmt_brl(valor_restante)} em aberto",
                valor=valor_restante,
                data_ref=data_iso,
                dias_restantes=dias,
                entidade_id=fat_id,
                acao_tipo="abrir_fatura",
                acao_payload={
                    "fatura_id": fat_id,
                    "cartao_id": cartao_id,
                    "cartao_nome": cartao_nome,
                    "valor_restante": valor_restante,
                    "conta_debito_id": cartao_rel.get("conta_debito_id"),
                },
                cor_semantica=cor,
                icone="credit_card",
            )
        )

    return alertas


# =============================================================================
# GATILHO 3: DEMBOXES (PROVISÃO AGENDADA + SALDO NEGATIVO)
# =============================================================================
def gerar_alertas_demboxes(
    demboxes: Optional[Iterable[Mapping[str, Any]]],
    *,
    hoje: Optional[date] = None,
    janela_dias: int = JANELA_DIAS_PROXIMO,
) -> list[AlertaFinanceiro]:
    """
    Gera alertas para DemBoxes:
      3a) Provisão agendada pendente chegando na data de abastecer (<= hoje + janela_dias) ou atrasada.
      3b) DemBox com saldo negativo aguardando cobertura (sempre urgência `critico`).
    """
    ref = _hoje(hoje)
    mes_ciclo = ref.strftime("%Y-%m")
    alertas: list[AlertaFinanceiro] = []

    for cx in demboxes or ():
        if not isinstance(cx, Mapping):
            continue

        cx_id = str(cx.get("id") or "").strip()
        if not cx_id:
            continue
        cx_nome = str(cx.get("nome") or "DemBox").strip() or "DemBox"

        # 3a) Provisões agendadas pendentes
        provisoes = cx.get("provisoes_pendentes") or []
        if isinstance(provisoes, list):
            for prov in provisoes:
                if not isinstance(prov, Mapping):
                    continue
                prov_id = str(prov.get("id") or "").strip()
                if not prov_id:
                    continue
                dt_prov = _parse_data(prov.get("data_vencimento") or prov.get("data"))
                if dt_prov is None:
                    continue
                dias = (dt_prov - ref).days
                if dias > janela_dias:
                    continue
                valor_prov = round(_to_float(prov.get("valor"), 0.0), 2)
                if valor_prov <= 0.0:
                    continue

                urgencia, prio, cor = _classificar_urgencia_por_dias(dias)
                data_iso = dt_prov.isoformat()
                eh_divida_cx = str(cx.get("modalidade") or "provisao_mensal").strip().lower() in ("divida", "quitacao")
                abater_auto = bool(prov.get("abater_ao_confirmar", False))
                prazo_txt = _texto_prazo(dias, dt_prov, verbo_passado="Provisão atrasada", verbo_futuro="Abastecer")
                if dias < 0:
                    atraso = abs(dias)
                    prazo_txt = f"Provisão atrasada há {atraso} {'dia' if atraso == 1 else 'dias'} ({_fmt_data_br(dt_prov)})"

                titulo_alerta = f"Provisão Dívida · {cx_nome}" if eh_divida_cx else f"Abastecer DemBox {cx_nome}"
                sufixo_abater = " · Abate ao confirmar" if (eh_divida_cx and abater_auto) else ""

                alertas.append(
                    AlertaFinanceiro(
                        chave_ciclo=f"dembox_prov:{prov_id}:{data_iso}",
                        tipo="dembox_provisao",
                        urgencia=urgencia,
                        prioridade_ord=prio,
                        titulo=titulo_alerta,
                        subtitulo=f"{prazo_txt} · {_fmt_brl(valor_prov)}{sufixo_abater}",
                        valor=valor_prov,
                        data_ref=data_iso,
                        dias_restantes=dias,
                        entidade_id=prov_id,
                        acao_tipo="pagar_provisao_dembox",
                        acao_payload={
                            "lancamento_id": prov_id,
                            "caixinha_id": cx_id,
                            "caixinha_nome": cx_nome,
                            "modalidade": "divida" if eh_divida_cx else "provisao_mensal",
                            "abater_ao_confirmar": abater_auto,
                            "conta_id": prov.get("conta_id") or cx.get("conta_id"),
                            "pote_id": cx.get("pote_id"),
                            "valor": valor_prov,
                        },
                        cor_semantica=cor,
                        icone="inventory_2",
                    )
                )

        # 3b) DemBox com saldo negativo aguardando cobertura
        saldo_raw = cx.get("saldo_disponivel")
        if saldo_raw is None:
            saldo_raw = cx.get("saldo_atual")
        if saldo_raw is None:
            saldo_raw = cx.get("saldo_disponivel_global")
        saldo = round(_to_float(saldo_raw, 0.0), 2)

        if saldo < -0.005:
            deficit = round(abs(saldo), 2)
            alertas.append(
                AlertaFinanceiro(
                    chave_ciclo=f"dembox_neg:{cx_id}:{mes_ciclo}",
                    tipo="dembox_negativo",
                    urgencia="critico",
                    prioridade_ord=PRIORIDADE_URGENCIA["critico"],
                    titulo=f"DemBox {cx_nome} no negativo",
                    subtitulo=f"Saldo de -{_fmt_brl(deficit)} aguardando cobertura",
                    valor=deficit,
                    data_ref=ref.isoformat(),
                    dias_restantes=-1,
                    entidade_id=cx_id,
                    acao_tipo="cobrir_dembox",
                    acao_payload={
                        "caixinha_id": cx_id,
                        "caixinha_nome": cx_nome,
                        "valor_deficit": deficit,
                        "conta_id": cx.get("conta_id"),
                        "pote_id": cx.get("pote_id"),
                        "dembox": dict(cx),
                    },
                    cor_semantica="erro",
                    icone="warning_amber",
                )
            )

    return alertas


# =============================================================================
# GATILHO 4: REPASSES PENDENTES DE APPS / TRABALHO (CARD #3)
# =============================================================================
def gerar_alertas_repasses_trabalho(
    lancamentos: Optional[Iterable[Mapping[str, Any]]],
    *,
    hoje: Optional[date] = None,
    janela_dias: int = JANELA_DIAS_PROXIMO,
) -> list[AlertaFinanceiro]:
    """
    Gera alertas para Repasses Pendentes de Apps / Perfis de Trabalho.

    Regra anti-ruído inviolável:
      Exige `tipo == 'Receita'`, `status == 'Pendente'` E `perfil_trabalho_id`
      preenchido. Receitas comuns (Salário, etc.) possuem `perfil_trabalho_id=None`
      e são estritamente ignoradas.
    """
    ref = _hoje(hoje)
    alertas: list[AlertaFinanceiro] = []

    for item in lancamentos or ():
        if not isinstance(item, Mapping):
            continue

        tipo = str(item.get("tipo") or "").strip().lower()
        if tipo != "receita":
            continue

        status = str(item.get("status") or "").strip().lower()
        if status != "pendente":
            continue

        pt_id = str(item.get("perfil_trabalho_id") or "").strip()
        if not pt_id:
            # Receita comum (ex: Salário) — NUNCA gera alerta
            continue

        dt_repasse = _parse_data(item.get("data"))
        if dt_repasse is None:
            continue

        dias = (dt_repasse - ref).days
        if dias > janela_dias:
            continue

        lanc_id = str(item.get("id") or "").strip()
        if not lanc_id:
            continue

        valor = round(_to_float(item.get("valor"), 0.0), 2)
        if valor <= 0.0:
            continue

        fonte_rel = item.get("trabalho_fontes") if isinstance(item.get("trabalho_fontes"), Mapping) else {}
        perfil_rel = item.get("perfis_trabalho") if isinstance(item.get("perfis_trabalho"), Mapping) else {}
        fonte_nome = str(item.get("fonte_nome") or fonte_rel.get("nome") or "").strip()
        perfil_nome = str(item.get("perfil_trabalho_nome") or perfil_rel.get("nome") or "Trabalho").strip()
        origem_label = fonte_nome or perfil_nome

        urgencia, prio, cor = _classificar_urgencia_por_dias(dias)
        data_iso = dt_repasse.isoformat()
        if dias < 0:
            atraso = abs(dias)
            prazo_txt = f"Repasse atrasado há {atraso} {'dia' if atraso == 1 else 'dias'} ({_fmt_data_br(dt_repasse)})"
        elif dias == 0:
            prazo_txt = f"Repasse previsto para hoje ({_fmt_data_br(dt_repasse)})"
        elif dias == 1:
            prazo_txt = f"Repasse previsto para amanhã ({_fmt_data_br(dt_repasse)})"
        else:
            prazo_txt = f"Repasse previsto em {dias} dias ({_fmt_data_br(dt_repasse)})"

        alertas.append(
            AlertaFinanceiro(
                chave_ciclo=f"repasse:{lanc_id}:{data_iso}",
                tipo="repasse_trabalho",
                urgencia=urgencia,
                prioridade_ord=prio,
                titulo=f"Repasse {origem_label}",
                subtitulo=f"{prazo_txt} · {_fmt_brl(valor)}",
                valor=valor,
                data_ref=data_iso,
                dias_restantes=dias,
                entidade_id=lanc_id,
                acao_tipo="confirmar_repasse",
                acao_payload={
                    "lancamento_id": lanc_id,
                    "perfil_trabalho_id": pt_id,
                    "fonte_trabalho_id": item.get("fonte_trabalho_id"),
                    "conta_id": item.get("conta_id"),
                    "valor": valor,
                    "origem_label": origem_label,
                },
                cor_semantica=cor,
                icone="account_balance_wallet",
            )
        )

    return alertas


# =============================================================================
# GATILHO 5: MANUTENÇÃO PREVENTIVA POR KM (CARD #3)
# =============================================================================
def gerar_alertas_manutencao_km(
    perfis_trabalho: Optional[Iterable[Mapping[str, Any]]],
    km_por_perfil: Optional[Mapping[str, float]] = None,
    *,
    hoje: Optional[date] = None,
    limiar_pct: float = LIMIAR_MANUTENCAO_PCT,
    limiar_km_restantes: float = LIMIAR_MANUTENCAO_KM_RESTANTES,
) -> list[AlertaFinanceiro]:
    """
    Gera alertas de manutenção preventiva por KM quando `manutencao_km=True`
    e a quilometragem acumulada atingiu ou está próxima do limite configurado.
    """
    ref = _hoje(hoje)
    mapa_km = km_por_perfil or {}
    alertas: list[AlertaFinanceiro] = []

    for perfil in perfis_trabalho or ():
        if not isinstance(perfil, Mapping):
            continue
        if perfil.get("ativo") is False:
            continue

        pt_id = str(perfil.get("id") or "").strip()
        if not pt_id:
            continue

        cfg = perfil.get("campos_extras_config")
        if not isinstance(cfg, Mapping) or not cfg.get("manutencao_km"):
            continue

        intervalo = round(_to_float(cfg.get("manutencao_intervalo_km"), 0.0), 2)
        if intervalo <= 0.0:
            continue

        ultimo_km = round(max(0.0, _to_float(cfg.get("manutencao_ultimo_km"), 0.0)), 2)
        km_total = round(max(0.0, _to_float(mapa_km.get(pt_id), 0.0)), 2)
        km_desde = round(
            max(0.0, km_total - ultimo_km) if ultimo_km > 0 and km_total >= ultimo_km else km_total,
            2,
        )
        km_restantes = round(intervalo - km_desde, 2)
        progresso_pct = round((km_desde / intervalo) * 100.0, 2)

        if km_restantes > 0 and progresso_pct < limiar_pct and km_restantes > limiar_km_restantes:
            continue

        nome = str(perfil.get("nome") or "Veículo").strip() or "Veículo"
        if km_restantes <= 0:
            urgencia = "critico"
            prio = PRIORIDADE_URGENCIA["critico"]
            cor = "erro"
            dias_ord = -1
            excesso = abs(km_restantes)
            if excesso > 0:
                sub = f"Limite de {intervalo:.0f} km ultrapassado em {excesso:.0f} km ({km_desde:.0f} km rodados)"
            else:
                sub = f"Limite de {intervalo:.0f} km atingido ({km_desde:.0f} km rodados)"
        elif progresso_pct >= 98.0 or km_restantes <= 20.0:
            urgencia = "hoje"
            prio = PRIORIDADE_URGENCIA["hoje"]
            cor = "alerta"
            dias_ord = 0
            sub = f"Faltam {km_restantes:.0f} km para manutenção ({progresso_pct:.0f}% de {intervalo:.0f} km)"
        else:
            urgencia = "proximo"
            prio = PRIORIDADE_URGENCIA["proximo"]
            cor = "info"
            dias_ord = 1
            sub = f"Faltam {km_restantes:.0f} km para manutenção ({progresso_pct:.0f}% de {intervalo:.0f} km)"

        chave = f"manut_km:{pt_id}:{int(round(ultimo_km))}:{int(round(intervalo))}"
        alertas.append(
            AlertaFinanceiro(
                chave_ciclo=chave,
                tipo="manutencao_km",
                urgencia=urgencia,
                prioridade_ord=prio,
                titulo=f"Manutenção · {nome}",
                subtitulo=sub,
                valor=None,
                data_ref=ref.isoformat(),
                dias_restantes=dias_ord,
                entidade_id=pt_id,
                acao_tipo="registrar_manutencao_km",
                acao_payload={
                    "perfil_trabalho_id": pt_id,
                    "perfil_nome": nome,
                    "km_atual": km_total,
                    "km_desde_ultima": km_desde,
                    "km_restantes": km_restantes,
                    "intervalo_km": intervalo,
                    "ultimo_km": ultimo_km,
                    "progresso_pct": progresso_pct,
                },
                cor_semantica=cor,
                icone="build",
            )
        )

    return alertas


# =============================================================================
# GATILHO 6: REEMBOLSOS PENDENTES DE EMPRÉSTIMOS A TERCEIROS
# =============================================================================
def gerar_alertas_reembolsos_pendentes(
    lancamentos: Optional[Iterable[Mapping[str, Any]]],
    *,
    hoje: Optional[date] = None,
    janela_dias: int = JANELA_DIAS_PROXIMO,
) -> list[AlertaFinanceiro]:
    """
    Gera alertas para receitas pendentes de reembolso (`tipo='Receita'`,
    `status='Pendente'`, `is_reembolso=True`) quando a data prevista for hoje,
    atrasada ou dentro da janela de proximidade (`<= hoje + janela_dias`).

    Regra anti-ruído inviolável:
      Exige `is_reembolso=True`. Receitas comuns (Salário, etc.) são estritamente
      ignoradas.
    """
    ref = _hoje(hoje)
    alertas: list[AlertaFinanceiro] = []

    for item in lancamentos or ():
        if not isinstance(item, Mapping):
            continue

        tipo = str(item.get("tipo") or "").strip().lower()
        if tipo != "receita":
            continue

        status = str(item.get("status") or "").strip().lower()
        if status != "pendente":
            continue

        if not bool(item.get("is_reembolso")):
            # Regra anti-ruído: receitas comuns nunca geram alerta de reembolso
            continue

        dt_ref = _parse_data(item.get("data_vencimento") or item.get("data"))
        if dt_ref is None:
            continue

        dias = (dt_ref - ref).days
        if dias > janela_dias:
            continue

        lanc_id = str(item.get("id") or "").strip()
        if not lanc_id:
            continue

        valor = round(_to_float(item.get("valor"), 0.0), 2)
        if valor <= 0.0:
            continue

        pessoa = str(item.get("emprestimo_pessoa") or "").strip() or "Terceiro"
        descricao = str(item.get("descricao") or "").strip()
        urgencia, prio, cor = _classificar_urgencia_por_dias(dias)
        data_iso = dt_ref.isoformat()

        if dias < 0:
            atraso = abs(dias)
            prazo_txt = f"Atrasado há {atraso} {'dia' if atraso == 1 else 'dias'} ({_fmt_data_br(dt_ref)})"
        elif dias == 0:
            prazo_txt = f"Previsto para hoje ({_fmt_data_br(dt_ref)})"
        elif dias == 1:
            prazo_txt = f"Previsto para amanhã ({_fmt_data_br(dt_ref)})"
        else:
            prazo_txt = f"Previsto em {dias} dias ({_fmt_data_br(dt_ref)})"

        subtitulo = f"{prazo_txt} · {descricao}" if descricao else prazo_txt

        alertas.append(
            AlertaFinanceiro(
                chave_ciclo=f"reembolso:{lanc_id}:{data_iso}",
                tipo="reembolso_pendente",
                urgencia=urgencia,
                prioridade_ord=prio,
                titulo=f"Receber / Cobrar {_fmt_brl(valor)} de {pessoa}",
                subtitulo=subtitulo,
                valor=valor,
                data_ref=data_iso,
                dias_restantes=dias,
                entidade_id=lanc_id,
                acao_tipo="confirmar_reembolso",
                acao_payload={
                    "lancamento_id": lanc_id,
                    "emprestimo_origem_id": item.get("emprestimo_origem_id"),
                    "emprestimo_pessoa": pessoa,
                    "conta_id": item.get("conta_id"),
                    "valor": valor,
                    "descricao": descricao,
                },
                cor_semantica=cor,
                icone="payments",
            )
        )

    return alertas


# =============================================================================
# CONSOLIDAÇÃO, FILTRO DE DISPENSADOS E ORDENAÇÃO DETERMINÍSTICA
# =============================================================================
def _extrair_chaves_dispensadas(
    chaves_dispensadas: Optional[Iterable[str] | Mapping[str, Any]],
) -> set[str]:
    if not chaves_dispensadas:
        return set()
    if isinstance(chaves_dispensadas, Mapping):
        return {str(k).strip() for k in chaves_dispensadas.keys() if str(k).strip()}
    return {str(k).strip() for k in chaves_dispensadas if str(k).strip()}


def filtrar_e_ordenar_alertas(
    alertas: Optional[Iterable[AlertaFinanceiro]],
    chaves_dispensadas: Optional[Iterable[str] | Mapping[str, Any]] = None,
) -> list[AlertaFinanceiro]:
    """
    Remove alertas dispensados no ciclo, reforça a guarda anti-ruído de receitas
    comuns, deduplica por `chave_ciclo` e ordena deterministicamente:
      1. `prioridade_ord` (0=critico, 1=hoje, 2=proximo)
      2. `dias_restantes` ascendente (mais atrasado / mais próximo primeiro)
      3. `valor` descendente (maior impacto financeiro primeiro)
      4. `titulo` e `chave_ciclo` para estabilidade total.
    """
    dispensados = _extrair_chaves_dispensadas(chaves_dispensadas)
    vistos: set[str] = set()
    filtrados: list[AlertaFinanceiro] = []

    for alerta in alertas or ():
        if not isinstance(alerta, AlertaFinanceiro):
            continue
        if alerta.tipo not in TIPOS_ALERTA_VALIDOS:
            continue

        # Guarda defensiva anti-ruído: repasse_trabalho exige perfil_trabalho_id
        if alerta.tipo == "repasse_trabalho":
            if not str((alerta.acao_payload or {}).get("perfil_trabalho_id") or "").strip():
                continue

        # Guarda defensiva: reembolso_pendente exige lancamento_id ou entidade_id
        if alerta.tipo == "reembolso_pendente":
            if not str((alerta.acao_payload or {}).get("lancamento_id") or alerta.entidade_id or "").strip():
                continue

        chave = str(alerta.chave_ciclo or "").strip()
        if not chave or chave in dispensados or chave in vistos:
            continue

        vistos.add(chave)
        filtrados.append(alerta)

    def _sort_key(a: AlertaFinanceiro) -> tuple[int, int, float, str, str]:
        prio = PRIORIDADE_URGENCIA.get(a.urgencia, a.prioridade_ord)
        if a.dias_restantes is not None:
            dias_ord = int(a.dias_restantes)
        else:
            dias_ord = -1 if prio == 0 else 999
        val_ord = -float(a.valor) if a.valor is not None else 0.0
        return (prio, dias_ord, val_ord, (a.titulo or "").lower(), a.chave_ciclo)

    filtrados.sort(key=_sort_key)
    return filtrados


def eh_aviso_antigo(
    alerta: AlertaFinanceiro,
    limiar_dias: int = LIMIAR_DIAS_ATRASO_ANTIGO,
) -> bool:
    """
    Retorna True quando o aviso representa uma conta/pendência atrasada há
    estritamente mais de `limiar_dias` dias (padrão: > 60 dias / 2 meses).
    """
    if not isinstance(alerta, AlertaFinanceiro):
        return False
    if alerta.urgencia != "critico":
        return False
    if alerta.dias_restantes is None:
        return False
    return int(alerta.dias_restantes) < -int(limiar_dias)


def filtrar_avisos_antigos(
    alertas: Optional[Iterable[AlertaFinanceiro]],
    limiar_dias: int = LIMIAR_DIAS_ATRASO_ANTIGO,
) -> list[AlertaFinanceiro]:
    """Filtra todos os avisos com atraso superior a `limiar_dias` dias."""
    return [
        a for a in (alertas or ())
        if eh_aviso_antigo(a, limiar_dias=limiar_dias)
    ]
