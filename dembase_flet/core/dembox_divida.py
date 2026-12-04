"""
=============================================================================
DemBase v3 — core/dembox_divida.py
Domínio 100% puro (sem Flet, sem Supabase, sem I/O) para:
  - Agendamento único e recorrente mensal de provisões em DemBoxes de Dívida
  - Teto Inteligente & Auto-Stop na Quitação (ajuste exato da última parcela)
  - Recálculo dinâmico por adiantamento, abatimento direto, alteração de meta
    ou estorno atômico de provisão já paga
  - Consistência acumulativa na virada de mês bidirecional
  - Trava anti-órfão obrigatória para provisões de dívida
=============================================================================
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Optional

from core.recorrencia import calcular_proxima_data

MODO_GUARDAR_AGORA = "agora"
MODO_AGENDAR_UNICA = "unica"
MODO_AGENDAR_RECORRENTE = "recorrente"

ORIGEM_ABATIMENTO_CAIXINHA = "caixinha"
ORIGEM_ABATIMENTO_CONTA = "conta"

ESCOPO_SOMENTE_MES = "individual"
ESCOPO_ESTE_E_FUTUROS = "proximos"

MODO_DESLOCAMENTO_CASCATA = "cascata"
MODO_DESLOCAMENTO_ACUMULAR = "acumular"

MAX_PARCELAS_DIVIDA = 120  # Limite de segurança (10 anos) para evitar loops infinitos

_MESES_ABREV_PT = {
    1: "Jan", 2: "Fev", 3: "Mar", 4: "Abr", 5: "Mai", 6: "Jun",
    7: "Jul", 8: "Ago", 9: "Set", 10: "Out", 11: "Nov", 12: "Dez",
}


@dataclass(frozen=True)
class ParcelaProvisaoDivida:
    numero: int
    total_parcelas: int
    data: date
    valor: float
    caixinha_id: str
    conta_id: str
    pote_id: Optional[str] = None
    abater_ao_confirmar: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "parcela_atual": self.numero,
            "total_parcelas": self.total_parcelas,
            "data": self.data.isoformat(),
            "data_vencimento": self.data.isoformat(),
            "valor": self.valor,
            "caixinha_id": self.caixinha_id,
            "conta_id": self.conta_id,
            "pote_id": self.pote_id,
            "abater_ao_confirmar": self.abater_ao_confirmar,
            "status": "Pendente",
            "tipo": "Despesa",
            "subtipo": "Provisionamento",
            "forma_movimentacao": "Débito",
        }


@dataclass(frozen=True)
class PlanoRecalculoDivida:
    atualizar: list[dict[str, Any]]
    cancelar_ids: list[str]
    inserir: list[dict[str, Any]]
    mantidas: list[dict[str, Any]]
    total_pendente_final: float
    falta_guardar: float
    serie_encerrada: bool


def _to_cents(valor: Any) -> int:
    try:
        return max(0, int(round(float(valor or 0.0) * 100)))
    except (TypeError, ValueError):
        return 0


def _from_cents(cents: int) -> float:
    return round(max(0, int(cents)) / 100.0, 2)


def _parse_date(valor: Any) -> Optional[date]:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    txt = str(valor or "").strip()
    if len(txt) >= 10 and txt[4:5] == "-" and txt[7:8] == "-":
        try:
            return date.fromisoformat(txt[:10])
        except ValueError:
            return None
    return None


def _fmt_brl(valor: float) -> str:
    v = abs(float(valor or 0.0))
    inteiro, frac = f"{v:,.2f}".split(".")
    return f"R$ {inteiro.replace(',', '.')},{frac}"


def eh_modalidade_divida(modalidade: Optional[str]) -> bool:
    return str(modalidade or "provisao_mensal").strip().lower() in ("divida", "quitacao")


def validar_vinculo_provisao_divida(payload: Mapping[str, Any]) -> None:
    """Trava anti-órfão: toda provisão de dívida exige caixinha_id e conta_id válidos."""
    if not isinstance(payload, Mapping):
        raise ValueError("Payload de provisão inválido.")
    if not str(payload.get("caixinha_id") or "").strip():
        raise ValueError("Provisão de dívida exige vínculo real com um DemBox (caixinha_id).")
    if not str(payload.get("conta_id") or "").strip():
        raise ValueError("Provisão de dívida exige uma conta bancária de origem (conta_id).")


def ancorar_data_com_dia(data_base: date, dia_vencimento: Optional[int] = None) -> date:
    """Ajusta o dia da data_base para `dia_vencimento` com clamp no último dia do mês."""
    if dia_vencimento is None:
        return data_base
    dia = max(1, min(31, int(dia_vencimento)))
    ult_dia = calendar.monthrange(data_base.year, data_base.month)[1]
    return date(data_base.year, data_base.month, min(dia, ult_dia))


def gerar_cronograma_provisao_divida(
    *,
    valor_total_divida: float,
    total_ja_guardado: float,
    valor_parcela: float,
    data_inicio: date,
    caixinha_id: str,
    conta_id: str,
    pote_id: Optional[str] = None,
    abater_ao_confirmar: bool = False,
    dia_vencimento: Optional[int] = None,
    recorrente: bool = True,
) -> list[ParcelaProvisaoDivida]:
    """
    Gera o cronograma determinístico de provisões para um DemBox de Dívida:
      - Trava anti-órfão: exige `caixinha_id` e `conta_id` preenchidos.
      - Teto Inteligente & Auto-Stop: nunca ultrapassa `falta_guardar`
        (`valor_total_divida - total_ja_guardado`).
      - Ajusta automaticamente a última parcela para o valor exato restante e
        gera ZERO parcelas após atingir 100%.
    """
    cid = str(caixinha_id or "").strip()
    cta = str(conta_id or "").strip()
    if not cid:
        raise ValueError("Provisão de dívida exige vínculo real com um DemBox (caixinha_id).")
    if not cta:
        raise ValueError("Selecione a conta bancária de origem.")

    parcela_cents = _to_cents(valor_parcela)
    if parcela_cents <= 0:
        raise ValueError("Informe um valor de provisão maior que zero.")

    meta_cents = _to_cents(valor_total_divida)
    guardado_cents = _to_cents(total_ja_guardado)
    falta_cents = max(0, meta_cents - guardado_cents)

    if meta_cents > 0 and falta_cents <= 0:
        return []

    dt_ancora = ancorar_data_com_dia(data_inicio, dia_vencimento)
    pote_limpo = str(pote_id).strip() if pote_id else None

    # Caso único (não recorrente)
    if not recorrente:
        val_unico_cents = min(parcela_cents, falta_cents) if meta_cents > 0 else parcela_cents
        if val_unico_cents <= 0:
            return []
        return [
            ParcelaProvisaoDivida(
                numero=1,
                total_parcelas=1,
                data=dt_ancora,
                valor=_from_cents(val_unico_cents),
                caixinha_id=cid,
                conta_id=cta,
                pote_id=pote_limpo,
                abater_ao_confirmar=bool(abater_ao_confirmar),
            )
        ]

    # Caso recorrente mensal com teto inteligente e auto-stop
    if meta_cents <= 0:
        raise ValueError("Defina o Valor Total da Dívida para agendar recorrência com teto automático.")

    qtd_cheias = falta_cents // parcela_cents
    resto_cents = falta_cents % parcela_cents
    valores_cents: list[int] = [parcela_cents] * qtd_cheias
    if resto_cents > 0:
        valores_cents.append(resto_cents)

    if len(valores_cents) > MAX_PARCELAS_DIVIDA:
        valores_cents = valores_cents[:MAX_PARCELAS_DIVIDA]

    total_n = len(valores_cents)
    parcelas: list[ParcelaProvisaoDivida] = []
    # Mantém o dia âncora original (mesmo se data_inicio caiu em fevereiro)
    dia_alvo = max(1, min(31, int(dia_vencimento))) if dia_vencimento is not None else dt_ancora.day

    for idx, v_cents in enumerate(valores_cents):
        dt_base_mes = calcular_proxima_data(date(dt_ancora.year, dt_ancora.month, 1), "mensal", idx)
        ult_dia = calendar.monthrange(dt_base_mes.year, dt_base_mes.month)[1]
        dt_parcela = date(dt_base_mes.year, dt_base_mes.month, min(dia_alvo, ult_dia))
        parcelas.append(
            ParcelaProvisaoDivida(
                numero=idx + 1,
                total_parcelas=total_n,
                data=dt_parcela,
                valor=_from_cents(v_cents),
                caixinha_id=cid,
                conta_id=cta,
                pote_id=pote_limpo,
                abater_ao_confirmar=bool(abater_ao_confirmar),
            )
        )

    return parcelas


def recalcular_provisoes_pendentes_divida(
    *,
    valor_total_divida: float,
    total_ja_guardado: float,
    provisoes_pendentes: Iterable[Mapping[str, Any]],
    valor_mensal_serie: Optional[float] = None,
    caixinha_id: Optional[str] = None,
    conta_id: Optional[str] = None,
    pote_id: Optional[str] = None,
    abater_ao_confirmar: bool = False,
    dia_vencimento: Optional[int] = None,
    data_base_expansao: Optional[date] = None,
) -> PlanoRecalculoDivida:
    """
    Recalcula dinamicamente as provisões futuras ainda `Pendentes` após:
      - Adiantamento avulso (`+ Guardar` imediato);
      - Abatimento direto de conta bancária;
      - Alteração do Valor Total da Dívida (`valor_meta`);
      - Estorno / reversão de uma provisão já `Paga`.

    Garante que `sum(pendentes_finais) <= falta_guardar` (nunca ultrapassa 100%)
    e, quando há série recorrente ativa com `valor_mensal_serie > 0`, recompõe
    parcelas caso um estorno ou aumento de meta reabra saldo restante.
    """
    meta_cents = _to_cents(valor_total_divida)
    guardado_cents = _to_cents(total_ja_guardado)
    falta_cents = max(0, meta_cents - guardado_cents)
    serie_cents = _to_cents(valor_mensal_serie) if (valor_mensal_serie is not None and float(valor_mensal_serie or 0) > 0) else 0

    # Ordena pendentes cronologicamente
    ordenadas = sorted(
        [dict(p) for p in (provisoes_pendentes or []) if isinstance(p, Mapping) and p.get("id")],
        key=lambda x: (str(x.get("data_vencimento") or x.get("data") or "9999-12-31")[:10], str(x.get("id") or "")),
    )

    if falta_cents <= 0:
        return PlanoRecalculoDivida(
            atualizar=[],
            cancelar_ids=[str(p["id"]) for p in ordenadas],
            inserir=[],
            mantidas=[],
            total_pendente_final=0.0,
            falta_guardar=0.0,
            serie_encerrada=True,
        )

    restante = falta_cents
    atualizar: list[dict[str, Any]] = []
    cancelar_ids: list[str] = []
    mantidas: list[dict[str, Any]] = []
    inserir: list[dict[str, Any]] = []
    ultima_data: Optional[date] = None
    ultima_conta = str(conta_id or "").strip() or None
    ultimo_pote = str(pote_id or "").strip() or None
    ultima_cx = str(caixinha_id or "").strip() or None
    ultimo_abater = bool(abater_ao_confirmar)

    for p in ordenadas:
        pid = str(p["id"])
        val_atual_cents = _to_cents(p.get("valor"))
        dt_p = _parse_date(p.get("data_vencimento") or p.get("data"))
        if dt_p is not None:
            ultima_data = dt_p
        if not ultima_conta and p.get("conta_id"):
            ultima_conta = str(p["conta_id"])
        if not ultimo_pote and p.get("pote_id"):
            ultimo_pote = str(p["pote_id"])
        if not ultima_cx and p.get("caixinha_id"):
            ultima_cx = str(p["caixinha_id"])
        if p.get("abater_ao_confirmar") is not None:
            ultimo_abater = bool(p.get("abater_ao_confirmar"))

        if restante <= 0:
            cancelar_ids.append(pid)
            continue

        # Se a parcela pertencer a uma série recorrente e estava truncada como última parcela,
        # pode voltar até `serie_cents` se houve estorno ou aumento de meta.
        teto_parcela = val_atual_cents
        if serie_cents > 0 and p.get("recorrente_id"):
            teto_parcela = max(val_atual_cents, serie_cents)
        if teto_parcela <= 0:
            cancelar_ids.append(pid)
            continue

        novo_cents = min(teto_parcela, restante)
        restante -= novo_cents
        novo_val = _from_cents(novo_cents)

        item_final = dict(p)
        item_final["valor"] = novo_val
        mantidas.append(item_final)

        if novo_cents != val_atual_cents:
            atualizar.append({
                "id": pid,
                "valor": novo_val,
                "valor_anterior": _from_cents(val_atual_cents),
            })

    # Se ainda resta saldo a cobrir e há série recorrente ativa, projeta parcelas extras até 100%
    if restante > 0 and serie_cents > 0 and ultima_cx and ultima_conta:
        dt_ref = ultima_data or data_base_expansao
        if dt_ref is not None:
            prox_mes = calcular_proxima_data(date(dt_ref.year, dt_ref.month, 1), "mensal", 1)
            dia_alvo = dia_vencimento if dia_vencimento is not None else dt_ref.day
            dt_inicio_extra = ancorar_data_com_dia(prox_mes, dia_alvo)
            extras = gerar_cronograma_provisao_divida(
                valor_total_divida=_from_cents(restante),
                total_ja_guardado=0.0,
                valor_parcela=_from_cents(serie_cents),
                data_inicio=dt_inicio_extra,
                caixinha_id=ultima_cx,
                conta_id=ultima_conta,
                pote_id=ultimo_pote,
                abater_ao_confirmar=ultimo_abater,
                dia_vencimento=dia_alvo,
                recorrente=True,
            )
            for ex in extras:
                d_ex = ex.to_dict()
                inserir.append(d_ex)
                mantidas.append(d_ex)
                restante -= _to_cents(ex.valor)

    # Renumera parcela_atual / total_parcelas das mantidas
    total_final = len(mantidas)
    for idx, item in enumerate(mantidas, start=1):
        item["parcela_atual"] = idx
        item["total_parcelas"] = total_final

    tot_pend_cents = sum(_to_cents(m.get("valor")) for m in mantidas)
    return PlanoRecalculoDivida(
        atualizar=atualizar,
        cancelar_ids=cancelar_ids,
        inserir=inserir,
        mantidas=mantidas,
        total_pendente_final=_from_cents(tot_pend_cents),
        falta_guardar=_from_cents(falta_cents),
        serie_encerrada=(falta_cents <= 0),
    )


def calcular_estado_divida_periodo(
    *,
    valor_meta: float,
    total_injecoes_pagas: float,
    total_abatido_pago: float,
    provisoes_pendentes_periodo: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """
    Calcula o estado acumulativo íntegro de um DemBox de Dívida em qualquer mês
    (passado, atual ou futuro) durante navegação bidirecional:
      - `total_guardado`, `total_abatido`, `saldo_em_caixa`, `falta_guardar` e
        `pct_conquista` são sempre acumulativos (nunca zeram ao trocar de mês).
      - `provisao_agendada` e `provisoes_pendentes` pertencem estritamente ao
        mês/período visualizado.
    """
    meta = round(max(0.0, float(valor_meta or 0.0)), 2)
    guardado = round(max(0.0, float(total_injecoes_pagas or 0.0)), 2)
    abatido = round(max(0.0, float(total_abatido_pago or 0.0)), 2)
    saldo_caixa = round(max(0.0, guardado - abatido), 2)
    falta = round(max(0.0, meta - guardado), 2)
    pct = min(1.0, max(0.0, guardado / meta)) if meta > 0 else 0.0

    pendentes = [
        dict(p)
        for p in (provisoes_pendentes_periodo or [])
        if isinstance(p, Mapping) and str(p.get("status") or "Pendente").strip().lower() == "pendente"
    ]
    pendentes.sort(key=lambda x: str(x.get("data_vencimento") or x.get("data") or "")[:10])
    prov_agendada = round(sum(max(0.0, float(p.get("valor") or 0.0)) for p in pendentes), 2)

    return {
        "valor_meta": meta,
        "total_guardado": guardado,
        "total_abatido": abatido,
        "saldo_atual": saldo_caixa,
        "saldo_disponivel": saldo_caixa,
        "falta_guardar": falta,
        "pct_conquista": pct,
        "provisao_agendada": prov_agendada,
        "provisoes_pendentes": pendentes,
        "proxima_provisao_pendente": pendentes[0] if pendentes else None,
    }


def resumir_cronograma_divida(parcelas: list[ParcelaProvisaoDivida]) -> str:
    """Resumo humano curto para exibição em tempo real no modal de agendamento."""
    if not parcelas:
        return "Dívida já atingiu 100% do valor total — nenhuma provisão futura necessária."
    n = len(parcelas)
    if n == 1:
        p = parcelas[0]
        return f"1 provisão de {_fmt_brl(p.valor)} em {p.data.strftime('%d/%m/%Y')}"

    primeira = parcelas[0]
    ultima = parcelas[-1]
    fim_str = ultima.data.strftime("%d/%m/%Y")
    if abs(ultima.valor - primeira.valor) < 0.005:
        return f"{n}x de {_fmt_brl(primeira.valor)} · término em {fim_str}"
    return (
        f"{n - 1}x de {_fmt_brl(primeira.valor)} + última de {_fmt_brl(ultima.valor)} "
        f"({n} meses · término em {fim_str})"
    )


# =============================================================================
# MOTOR DE REBALANCEAMENTO AUTOMÁTICO BIDIRECIONAL & CRONOGRAMA FLEXÍVEL
# =============================================================================
def _ym(dt: date) -> str:
    return f"{dt.year:04d}-{dt.month:02d}"


def _parse_ym(ym_str: str) -> Optional[tuple[int, int]]:
    s = str(ym_str or "").strip()
    if len(s) >= 7 and s[4:5] == "-":
        try:
            a, m = int(s[:4]), int(s[5:7])
            if 1 <= m <= 12:
                return (a, m)
        except ValueError:
            return None
    return None


def _fmt_mes_ano_pt(dt: date) -> str:
    return f"{_MESES_ABREV_PT.get(dt.month, str(dt.month))}/{dt.year}"


def _proximo_mes_livre(
    ultima_data: date,
    meses_ocupados: set[str],
    meses_pulados: set[str],
    dia_alvo: int,
) -> date:
    """Encontra o próximo mês cronológico livre (nem ocupado nem pulado)."""
    passo = 1
    while passo <= MAX_PARCELAS_DIVIDA + 24:
        base_mes = calcular_proxima_data(date(ultima_data.year, ultima_data.month, 1), "mensal", passo)
        chave = _ym(base_mes)
        if chave not in meses_ocupados and chave not in meses_pulados:
            return ancorar_data_com_dia(base_mes, dia_alvo)
        passo += 1
    base_mes = calcular_proxima_data(date(ultima_data.year, ultima_data.month, 1), "mensal", passo)
    return ancorar_data_com_dia(base_mes, dia_alvo)


def rebalancear_cronograma_divida(
    *,
    valor_total_divida: float,
    total_ja_guardado: float,
    provisoes_pendentes: Iterable[Mapping[str, Any]],
    valor_base_mensal: float,
    meses_pulados: Iterable[str] = (),
    caixinha_id: Optional[str] = None,
    conta_id: Optional[str] = None,
    pote_id: Optional[str] = None,
    recorrente_id: Optional[str] = None,
    abater_ao_confirmar: bool = False,
    dia_vencimento: Optional[int] = None,
    data_base_expansao: Optional[date] = None,
) -> PlanoRecalculoDivida:
    """
    Motor de Rebalanceamento Automático com 4 Regras Invioláveis:
      1. Invariante 100%: `total_ja_guardado + sum(pendentes_finais) == valor_total_divida`
      2. Imutabilidade do Passado (`Pago`): só atua sobre `provisoes_pendentes`
      3. Preservação de Parcelas Personalizadas (`valor_personalizado=True`):
         rebalanceia prioritariamente as parcelas automáticas (`valor_personalizado=False`)
         do fim do cronograma; só reduz/corta personalizadas se `sum(custom) > falta`.
      4. Integridade de Vínculo & Anti-Lixo: toda nova parcela nasce com `caixinha_id` e
         `conta_id` reais e nunca cria parcelas em `meses_pulados` nem com valor `<= 0`.
    """
    meta_cents = _to_cents(valor_total_divida)
    guardado_cents = _to_cents(total_ja_guardado)
    falta_cents = max(0, meta_cents - guardado_cents)
    base_cents = _to_cents(valor_base_mensal)
    pulados_set = {str(m).strip()[:7] for m in (meses_pulados or ()) if _parse_ym(str(m))}

    ordenadas = sorted(
        [dict(p) for p in (provisoes_pendentes or []) if isinstance(p, Mapping)],
        key=lambda x: (str(x.get("data_vencimento") or x.get("data") or "9999-12-31")[:10], str(x.get("id") or "")),
    )

    if falta_cents <= 0:
        return PlanoRecalculoDivida(
            atualizar=[],
            cancelar_ids=[str(p["id"]) for p in ordenadas if p.get("id")],
            inserir=[],
            mantidas=[],
            total_pendente_final=0.0,
            falta_guardar=0.0,
            serie_encerrada=True,
        )

    # Descobre metadados padrão a partir das pendentes caso não explicitados
    cx_alvo = str(caixinha_id or "").strip() or None
    cta_alvo = str(conta_id or "").strip() or None
    pote_alvo = str(pote_id or "").strip() or None
    rec_alvo = str(recorrente_id or "").strip() or None
    abater_alvo = bool(abater_ao_confirmar)
    ultima_dt: Optional[date] = None
    meses_ocupados: set[str] = set()

    for p in ordenadas:
        dt_p = _parse_date(p.get("data_vencimento") or p.get("data"))
        if dt_p is not None:
            ultima_dt = dt_p if (ultima_dt is None or dt_p > ultima_dt) else ultima_dt
            meses_ocupados.add(_ym(dt_p))
        if not cx_alvo and p.get("caixinha_id"):
            cx_alvo = str(p["caixinha_id"])
        if not cta_alvo and p.get("conta_id"):
            cta_alvo = str(p["conta_id"])
        if not pote_alvo and p.get("pote_id"):
            pote_alvo = str(p["pote_id"])
        if not rec_alvo and p.get("recorrente_id"):
            rec_alvo = str(p["recorrente_id"])
        if p.get("abater_ao_confirmar") is not None:
            abater_alvo = bool(p["abater_ao_confirmar"])

    if base_cents <= 0:
        # Fallback: usa o maior valor das parcelas automáticas ou a primeira pendente
        autos_vals = [_to_cents(p.get("valor")) for p in ordenadas if not p.get("valor_personalizado")]
        base_cents = max(autos_vals) if autos_vals else (_to_cents(ordenadas[0].get("valor")) if ordenadas else falta_cents)

    customs = [p for p in ordenadas if bool(p.get("valor_personalizado"))]
    autos = [p for p in ordenadas if not bool(p.get("valor_personalizado"))]

    soma_custom_cents = sum(_to_cents(p.get("valor")) for p in customs)

    atualizar: list[dict[str, Any]] = []
    cancelar_ids: list[str] = []
    inserir: list[dict[str, Any]] = []
    mantidas: list[dict[str, Any]] = []

    if soma_custom_cents > falta_cents:
        # Excesso mesmo entre personalizadas: cancela todas as automáticas e corta personalizadas pelo final
        for a in autos:
            if a.get("id"):
                cancelar_ids.append(str(a["id"]))

        restante = falta_cents
        for c in customs:
            cid_item = str(c.get("id") or "")
            val_orig_cents = _to_cents(c.get("valor"))
            if restante <= 0:
                if cid_item:
                    cancelar_ids.append(cid_item)
                continue
            novo_cents = min(val_orig_cents, restante)
            restante -= novo_cents
            novo_val = _from_cents(novo_cents)
            item_f = dict(c)
            item_f["valor"] = novo_val
            mantidas.append(item_f)
            if cid_item and novo_cents != val_orig_cents:
                atualizar.append({
                    "id": cid_item,
                    "valor": novo_val,
                    "valor_anterior": _from_cents(val_orig_cents),
                    "valor_personalizado": True,
                })
    else:
        # Preserva 100% das personalizadas e absorve o restante nas parcelas automáticas
        for c in customs:
            mantidas.append(dict(c))

        restante_auto = falta_cents - soma_custom_cents

        for a in autos:
            aid_item = str(a.get("id") or "")
            val_orig_cents = _to_cents(a.get("valor"))
            if restante_auto <= 0:
                if aid_item:
                    cancelar_ids.append(aid_item)
                continue
            novo_cents = min(base_cents, restante_auto)
            restante_auto -= novo_cents
            novo_val = _from_cents(novo_cents)
            item_f = dict(a)
            item_f["valor"] = novo_val
            item_f["valor_personalizado"] = False
            mantidas.append(item_f)
            if aid_item and novo_cents != val_orig_cents:
                atualizar.append({
                    "id": aid_item,
                    "valor": novo_val,
                    "valor_anterior": _from_cents(val_orig_cents),
                    "valor_personalizado": False,
                })

        # Se ainda resta saldo a planejar, cria novas parcelas automáticas no fim (pulando meses_pulados)
        if restante_auto > 0 and base_cents > 0 and cx_alvo and cta_alvo:
            dt_cursor = ultima_dt or data_base_expansao or date.today()
            dia_alvo = dia_vencimento if dia_vencimento is not None else dt_cursor.day
            iter_seg = 0
            while restante_auto > 0 and iter_seg < MAX_PARCELAS_DIVIDA:
                iter_seg += 1
                dt_nova = _proximo_mes_livre(dt_cursor, meses_ocupados, pulados_set, dia_alvo)
                dt_cursor = dt_nova
                meses_ocupados.add(_ym(dt_nova))

                novo_cents = min(base_cents, restante_auto)
                restante_auto -= novo_cents
                novo_item = {
                    "data": dt_nova.isoformat(),
                    "data_vencimento": dt_nova.isoformat(),
                    "valor": _from_cents(novo_cents),
                    "caixinha_id": cx_alvo,
                    "conta_id": cta_alvo,
                    "pote_id": pote_alvo,
                    "recorrente_id": rec_alvo,
                    "serie_id": rec_alvo,
                    "abater_ao_confirmar": abater_alvo,
                    "valor_personalizado": False,
                    "status": "Pendente",
                    "tipo": "Despesa",
                    "subtipo": "Provisionamento",
                    "forma_movimentacao": "Débito",
                }
                inserir.append(novo_item)
                mantidas.append(novo_item)

    # Ordena cronologicamente todas as parcelas mantidas + inseridas e renumera
    mantidas.sort(
        key=lambda x: (str(x.get("data_vencimento") or x.get("data") or "9999-12-31")[:10], str(x.get("id") or "zzz"))
    )
    total_n = len(mantidas)
    for idx, item in enumerate(mantidas, start=1):
        item["parcela_atual"] = idx
        item["total_parcelas"] = total_n

    tot_pend_cents = sum(_to_cents(m.get("valor")) for m in mantidas)
    return PlanoRecalculoDivida(
        atualizar=atualizar,
        cancelar_ids=cancelar_ids,
        inserir=inserir,
        mantidas=mantidas,
        total_pendente_final=_from_cents(tot_pend_cents),
        falta_guardar=_from_cents(falta_cents),
        serie_encerrada=(falta_cents <= 0),
    )


def aplicar_ajuste_parcela_divida(
    *,
    valor_total_divida: float,
    total_ja_guardado: float,
    provisoes_pendentes: Iterable[Mapping[str, Any]],
    valor_base_mensal: float,
    meses_pulados: Iterable[str] = (),
    lancamento_id: Optional[str] = None,
    mes_referencia: Optional[str] = None,
    novo_valor: float = 0.0,
    caixinha_id: Optional[str] = None,
    conta_id: Optional[str] = None,
    pote_id: Optional[str] = None,
    recorrente_id: Optional[str] = None,
    abater_ao_confirmar: bool = False,
    dia_vencimento: Optional[int] = None,
) -> tuple[PlanoRecalculoDivida, list[str]]:
    """
    Aplica um ajuste de valor em uma parcela (aumentar, diminuir, zerar/pular ou
    reativar mês pulado) e retorna `(plano_rebalanceado, meses_pulados_atualizados)`.
    """
    pendentes = [dict(p) for p in (provisoes_pendentes or []) if isinstance(p, Mapping)]
    pulados = {str(m).strip()[:7] for m in (meses_pulados or ()) if _parse_ym(str(m))}
    novo_cents = _to_cents(novo_valor)

    alvo = None
    if lancamento_id:
        alvo = next((p for p in pendentes if str(p.get("id") or "") == str(lancamento_id)), None)

    if novo_cents <= 0:
        # Pular mês: remove das pendentes (zero pendência fantasma de R$ 0,00) e registra em meses_pulados
        cancelado_extra: list[str] = []
        if alvo is not None:
            dt_a = _parse_date(alvo.get("data_vencimento") or alvo.get("data"))
            if dt_a is not None:
                pulados.add(_ym(dt_a))
            if alvo.get("id"):
                cancelado_extra.append(str(alvo["id"]))
            pendentes = [p for p in pendentes if str(p.get("id") or "") != str(alvo.get("id") or "")]
        elif mes_referencia and _parse_ym(mes_referencia):
            pulados.add(str(mes_referencia).strip()[:7])

        plano = rebalancear_cronograma_divida(
            valor_total_divida=valor_total_divida,
            total_ja_guardado=total_ja_guardado,
            provisoes_pendentes=pendentes,
            valor_base_mensal=valor_base_mensal,
            meses_pulados=sorted(pulados),
            caixinha_id=caixinha_id,
            conta_id=conta_id,
            pote_id=pote_id,
            recorrente_id=recorrente_id,
            abater_ao_confirmar=abater_ao_confirmar,
            dia_vencimento=dia_vencimento,
        )
        todos_cancelados = list(dict.fromkeys(cancelado_extra + list(plano.cancelar_ids)))
        plano_final = PlanoRecalculoDivida(
            atualizar=plano.atualizar,
            cancelar_ids=todos_cancelados,
            inserir=plano.inserir,
            mantidas=plano.mantidas,
            total_pendente_final=plano.total_pendente_final,
            falta_guardar=plano.falta_guardar,
            serie_encerrada=plano.serie_encerrada,
        )
        return plano_final, sorted(pulados)

    # Caso novo_valor > 0: editar parcela existente ou reativar mês pulado
    if alvo is not None:
        alvo["valor"] = _from_cents(novo_cents)
        alvo["valor_personalizado"] = True
        dt_a = _parse_date(alvo.get("data_vencimento") or alvo.get("data"))
        if dt_a is not None:
            pulados.discard(_ym(dt_a))
    elif mes_referencia:
        ym_parsed = _parse_ym(mes_referencia)
        if ym_parsed:
            ano_r, mes_r = ym_parsed
            pulados.discard(f"{ano_r:04d}-{mes_r:02d}")
            dia_use = dia_vencimento if dia_vencimento is not None else 10
            dt_reat = ancorar_data_com_dia(date(ano_r, mes_r, 1), dia_use)
            pendentes.append({
                "id": f"reat-{ano_r:04d}-{mes_r:02d}",
                "data": dt_reat.isoformat(),
                "data_vencimento": dt_reat.isoformat(),
                "valor": _from_cents(novo_cents),
                "caixinha_id": caixinha_id,
                "conta_id": conta_id,
                "pote_id": pote_id,
                "recorrente_id": recorrente_id,
                "abater_ao_confirmar": abater_ao_confirmar,
                "valor_personalizado": True,
                "status": "Pendente",
                "tipo": "Despesa",
                "subtipo": "Provisionamento",
                "forma_movimentacao": "Débito",
            })

    plano = rebalancear_cronograma_divida(
        valor_total_divida=valor_total_divida,
        total_ja_guardado=total_ja_guardado,
        provisoes_pendentes=pendentes,
        valor_base_mensal=valor_base_mensal,
        meses_pulados=sorted(pulados),
        caixinha_id=caixinha_id,
        conta_id=conta_id,
        pote_id=pote_id,
        recorrente_id=recorrente_id,
        abater_ao_confirmar=abater_ao_confirmar,
        dia_vencimento=dia_vencimento,
    )
    return plano, sorted(pulados)


def aplicar_deslocamento_mes_parcela(
    *,
    provisoes_pendentes: Iterable[Mapping[str, Any]],
    lancamento_id: str,
    nova_data: date,
    modo: str = MODO_DESLOCAMENTO_CASCATA,
    meses_pulados: Iterable[str] = (),
    valor_total_divida: Optional[float] = None,
    total_ja_guardado: float = 0.0,
    valor_base_mensal: float = 0.0,
) -> dict[str, Any]:
    """
    Calcula o deslocamento de uma parcela pendente de dívida editada na tela de Despesas:
      - Mesmo mês (YYYY-MM igual): apenas atualiza o dia, sem pular nem alterar valores.
      - Mês diferente + modo='cascata': marca o mês original como pulado e desloca esta e
        todas as parcelas pendentes seguintes em `+delta` meses.
      - Mês diferente + modo='acumular': marca o mês original como pulado; se já existir
        parcela no mês destino, soma nela (personalizada) e remove a original; senão move.
    """
    pendentes = sorted(
        [dict(p) for p in (provisoes_pendentes or []) if isinstance(p, Mapping)],
        key=lambda x: (str(x.get("data_vencimento") or x.get("data") or "9999-12-31")[:10], str(x.get("id") or "")),
    )
    pulados = {str(m).strip()[:7] for m in (meses_pulados or ()) if _parse_ym(str(m))}

    alvo = next((p for p in pendentes if str(p.get("id") or "") == str(lancamento_id)), None)
    if not alvo:
        raise ValueError("Parcela pendente não encontrada para deslocamento.")

    dt_orig = _parse_date(alvo.get("data_vencimento") or alvo.get("data"))
    if dt_orig is None:
        raise ValueError("Data original da parcela inválida.")

    ym_orig = _ym(dt_orig)
    ym_dest = _ym(nova_data)

    # Caso 1: Mesmo mês (alterou apenas o dia)
    if ym_orig == ym_dest:
        alvo["data"] = nova_data.isoformat()
        alvo["data_vencimento"] = nova_data.isoformat()
        return {
            "acao": "apenas_dia",
            "parcelas": pendentes,
            "meses_pulados": sorted(pulados),
            "removidas_ids": [],
            "delta_meses": 0,
        }

    delta_meses = (nova_data.year - dt_orig.year) * 12 + (nova_data.month - dt_orig.month)
    pulados.add(ym_orig)
    pulados.discard(ym_dest)

    # Caso 2: Empurrar em cascata (+delta_meses para esta e todas as próximas pendentes)
    if modo == MODO_DESLOCAMENTO_CASCATA:
        idx_alvo = next(i for i, p in enumerate(pendentes) if str(p.get("id") or "") == str(lancamento_id))
        for i in range(idx_alvo, len(pendentes)):
            p = pendentes[i]
            dt_p = _parse_date(p.get("data_vencimento") or p.get("data"))
            if dt_p is None:
                continue
            if i == idx_alvo:
                dt_novo = nova_data
            else:
                dt_novo = calcular_proxima_data(dt_p, "mensal", delta_meses)
            p["data"] = dt_novo.isoformat()
            p["data_vencimento"] = dt_novo.isoformat()
        return {
            "acao": "cascata",
            "parcelas": pendentes,
            "meses_pulados": sorted(pulados),
            "removidas_ids": [],
            "delta_meses": delta_meses,
        }

    # Caso 3: Acumular no mês escolhido
    removidas_ids: list[str] = []
    dest_existente = next(
        (
            p for p in pendentes
            if str(p.get("id") or "") != str(lancamento_id)
            and _parse_date(p.get("data_vencimento") or p.get("data")) is not None
            and _ym(_parse_date(p.get("data_vencimento") or p.get("data"))) == ym_dest
        ),
        None,
    )
    if dest_existente is not None:
        soma_cents = _to_cents(dest_existente.get("valor")) + _to_cents(alvo.get("valor"))
        dest_existente["valor"] = _from_cents(soma_cents)
        dest_existente["valor_personalizado"] = True
        removidas_ids.append(str(lancamento_id))
        pendentes = [p for p in pendentes if str(p.get("id") or "") != str(lancamento_id)]
    else:
        alvo["data"] = nova_data.isoformat()
        alvo["data_vencimento"] = nova_data.isoformat()

    if valor_total_divida is not None and valor_total_divida > 0:
        plano = rebalancear_cronograma_divida(
            valor_total_divida=valor_total_divida,
            total_ja_guardado=total_ja_guardado,
            provisoes_pendentes=pendentes,
            valor_base_mensal=valor_base_mensal,
            meses_pulados=sorted(pulados),
        )
        pendentes = plano.mantidas
        removidas_ids = list(dict.fromkeys(removidas_ids + list(plano.cancelar_ids)))

    return {
        "acao": "acumular",
        "parcelas": pendentes,
        "meses_pulados": sorted(pulados),
        "removidas_ids": removidas_ids,
        "delta_meses": delta_meses,
    }


def montar_visao_cronograma_divida(
    *,
    valor_total_divida: float,
    total_ja_guardado: float,
    total_abatido: float,
    parcelas_pagas: Iterable[Mapping[str, Any]],
    parcelas_pendentes: Iterable[Mapping[str, Any]],
    meses_pulados: Iterable[str] = (),
) -> dict[str, Any]:
    """
    Consolida histórico Pago + Pendentes + Meses Pulados em ordem cronológica
    para o Painel Interativo de Parcelas, com previsão dinâmica de quitação.
    """
    meta = round(max(0.0, float(valor_total_divida or 0.0)), 2)
    guardado = round(max(0.0, float(total_ja_guardado or 0.0)), 2)
    abatido = round(max(0.0, float(total_abatido or 0.0)), 2)
    restante = round(max(0.0, meta - guardado), 2)

    linhas: list[dict[str, Any]] = []
    meses_com_pendente: set[str] = set()

    for pg in parcelas_pagas or ():
        if not isinstance(pg, Mapping):
            continue
        dt_pg = _parse_date(pg.get("data_pagamento") or pg.get("data") or pg.get("data_vencimento"))
        if dt_pg is None:
            continue
        linhas.append({
            "tipo_linha": "pago",
            "id": str(pg.get("id") or ""),
            "mes_ref": _ym(dt_pg),
            "mes_label": _fmt_mes_ano_pt(dt_pg),
            "data": dt_pg.isoformat(),
            "valor": round(float(pg.get("valor") or 0.0), 2),
            "valor_personalizado": bool(pg.get("valor_personalizado", False)),
            "abater_ao_confirmar": bool(pg.get("abater_ao_confirmar", False)),
            "editavel": False,
        })

    pendentes_ord: list[dict[str, Any]] = []
    for pd in parcelas_pendentes or ():
        if not isinstance(pd, Mapping):
            continue
        dt_pd = _parse_date(pd.get("data_vencimento") or pd.get("data"))
        if dt_pd is None:
            continue
        ym_pd = _ym(dt_pd)
        meses_com_pendente.add(ym_pd)
        item_pd = {
            "tipo_linha": "pendente",
            "id": str(pd.get("id") or ""),
            "mes_ref": ym_pd,
            "mes_label": _fmt_mes_ano_pt(dt_pd),
            "data": dt_pd.isoformat(),
            "valor": round(float(pd.get("valor") or 0.0), 2),
            "valor_personalizado": bool(pd.get("valor_personalizado", False)),
            "abater_ao_confirmar": bool(pd.get("abater_ao_confirmar", False)),
            "recorrente_id": pd.get("recorrente_id"),
            "conta_id": pd.get("conta_id"),
            "editavel": True,
        }
        pendentes_ord.append(item_pd)
        linhas.append(item_pd)

    for ym_raw in sorted({str(m).strip()[:7] for m in (meses_pulados or ()) if _parse_ym(str(m))}):
        if ym_raw in meses_com_pendente:
            continue
        parsed = _parse_ym(ym_raw)
        if not parsed:
            continue
        dt_pul = date(parsed[0], parsed[1], 1)
        linhas.append({
            "tipo_linha": "pulado",
            "id": None,
            "mes_ref": ym_raw,
            "mes_label": _fmt_mes_ano_pt(dt_pul),
            "data": dt_pul.isoformat(),
            "valor": 0.0,
            "valor_personalizado": True,
            "abater_ao_confirmar": False,
            "editavel": True,
        })

    linhas.sort(key=lambda x: (x["data"], 0 if x["tipo_linha"] == "pago" else (1 if x["tipo_linha"] == "pendente" else 2)))

    total_planejado = round(sum(p["valor"] for p in pendentes_ord), 2)
    qtd_rest = len(pendentes_ord)
    if restante <= 0.005:
        previsao_txt = "Quitada / 100% guardada!"
    elif qtd_rest > 0:
        ultima_p = max(pendentes_ord, key=lambda x: x["data"])
        dt_ult = _parse_date(ultima_p["data"])
        mes_fim_str = _fmt_mes_ano_pt(dt_ult) if dt_ult else ultima_p["mes_label"]
        suf_m = "mês restante" if qtd_rest == 1 else "meses restantes"
        previsao_txt = f"Quitação prevista: {mes_fim_str} · {qtd_rest} {suf_m}"
    else:
        previsao_txt = "Sem parcelas agendadas · Use '+ Guardar / Agendar' para planejar"

    return {
        "valor_total_divida": meta,
        "total_guardado": guardado,
        "total_abatido": abatido,
        "saldo_restante": restante,
        "total_planejado_pendente": total_planejado,
        "qtd_meses_restantes": qtd_rest,
        "previsao_quitacao_str": previsao_txt,
        "linhas": linhas,
    }
