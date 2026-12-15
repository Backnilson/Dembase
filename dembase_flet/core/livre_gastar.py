"""
=============================================================================
DemBase — core/livre_gastar.py
FONTE ÚNICA DE VERDADE para o cálculo de "Livre para gastar" (Desktop == Mobile).

Módulo de domínio 100% puro (ZERO Flet, ZERO I/O):
- `calcular_livre_para_gastar(...)` calcula de forma determinística e unificada:
  1. `livre_real_hoje` (Valor principal do card no mês atual):
     Baseado exclusivamente no saldo atual real das contas bancárias ativas do perfil
     (`saldo_contas_real`, sem antecipar receitas pendentes), descontando compromissos
     e faturas abertas a descoberto (respeitando cobertura já reservada em DemBox Fatura,
     Migration 053) até antes da próxima receita pendente, respeitando o menor ponto do
     fluxo diário real (`min_fluxo_real`) e o teto do planejamento mensal
     (`livre_projetado_mes`).
  2. `livre_projetado_mes` (Subtítulo verde do card + Seção 2 do modal):
     Projeção do mês considerando receitas pagas + pendentes, reservas de contas fixas /
     potes prioritários / meta de Liberdade e trava do Pior Dia de forma 100% idêntica
     no Desktop e no Mobile.

Política de valores negativos (padrão DemBase):
- Preserva déficit real negativo sem floor artificial em `0.0` (ex.: `-R$ 150,00`),
  permitindo que o card e o modal sinalizem claramente insuficiência de caixa ou déficit
  orçamentário em vermelho (`ERROR`) tanto no Desktop quanto no Mobile.

Regras por competência:
- `"atual"`: `livre_real_hoje` limitado pelo caixa real + fluxo real + teto mensal;
  `subtitulo_prefixo = "Com pendentes:"`.
- `"passado"`: competência encerrada — `livre_real_hoje = livre_projetado_mes`;
  `subtitulo_prefixo = "Mês fechado:"`.
- `"futuro"`: competência futura — `livre_real_hoje = livre_projetado_mes`;
  `subtitulo_prefixo = f"Projeção {competencia_abrev}:"`.
=============================================================================
"""
from __future__ import annotations

import calendar
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal

from core.dembox_fatura import fatura_esta_paga, restante_fatura

CENT = 0.005

CompetenciaTipo = Literal["atual", "passado", "futuro"]

MESES_NOMES_PT: tuple[str, ...] = (
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
)

MESES_ABREV_PT: tuple[str, ...] = (
    "Jan",
    "Fev",
    "Mar",
    "Abr",
    "Mai",
    "Jun",
    "Jul",
    "Ago",
    "Set",
    "Out",
    "Nov",
    "Dez",
)


# =============================================================================
# HELPERS PUROS
# =============================================================================

def _num(valor: Any, default: float = 0.0) -> float:
    try:
        if valor is None or isinstance(valor, bool):
            return default
        v = float(valor)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _parse_date(valor: Any) -> date | None:
    if valor is None or valor == "":
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    s = str(valor).strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        pass
    for fmt in ("%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _norm_txt(v: Any) -> str:
    s = unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", s).strip().lower()


def _status_eh_pago(status: Any) -> bool:
    return _norm_txt(status) in ("pago", "paga", "efetivado", "efetivada", "quitado", "quitada", "recebido", "recebida")


def _status_eh_cancelado(status: Any) -> bool:
    return _norm_txt(status) in ("cancelado", "cancelada", "estornado", "estornada")


def _eh_compra_cartao(tx: dict[str, Any]) -> bool:
    if str(tx.get("cartao_id") or "").strip():
        return True
    if str(tx.get("fatura_id") or "").strip():
        return True
    forma = _norm_txt(tx.get("forma_movimentacao") or tx.get("forma") or tx.get("meio_pagamento"))
    if not forma:
        return False
    if ("credito" in forma) or (forma in ("cartao", "cartao de credito", "cartao credito")):
        return not bool(str(tx.get("conta_id") or "").strip())
    return False


def _eh_consumo_caixinha_neutro(tx: dict[str, Any]) -> bool:
    if bool(tx.get("neutro_caixinha")):
        return True
    sub = _norm_txt(tx.get("subtipo"))
    return sub in ("consumo caixinha", "consumo dembox")


def formatar_moeda_livre(valor: float) -> str:
    """Formata BRL padronizado PC == Mobile (negativos sempre como '-R$ X,XX')."""
    v = round(_num(valor, 0.0), 2)
    if abs(v) < CENT:
        v = 0.0
    neg = v < -CENT
    corpo = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"-R$ {corpo}" if neg else f"R$ {corpo}"


def _guardado_dembox_fatura(box: dict[str, Any]) -> float:
    """Extrai o saldo efetivamente guardado em um DemBox Fatura (dict ou dataclass SituacaoBox)."""
    if not isinstance(box, dict):
        return 0.0
    sit = box.get("situacao")
    val: Any = None
    if isinstance(sit, dict):
        val = sit.get("guardado")
    elif sit is not None:
        val = getattr(sit, "guardado", None)
    if val is None:
        val = box.get("guardado")
    if val is None:
        val = box.get("saldo_disponivel")
    if val is None:
        val = box.get("saldo_atual")
    return round(max(0.0, _num(val, 0.0)), 2)


def _fatura_id_box_fatura(box: dict[str, Any]) -> str:
    if not isinstance(box, dict):
        return ""
    sit = box.get("situacao")
    if isinstance(sit, dict):
        fid = sit.get("fatura_id")
        if not fid and isinstance(sit.get("fatura"), dict):
            fid = sit["fatura"].get("id")
        if fid:
            return str(fid).strip()
    elif sit is not None:
        fid = getattr(sit, "fatura_id", None)
        if fid:
            return str(fid).strip()
    return str(box.get("fatura_id") or "").strip()


def classificar_competencia(
    *,
    mes: int | None = None,
    ano: int | None = None,
    data_inicio: str | date | datetime | None = None,
    data_fim: str | date | datetime | None = None,
    hoje: date | datetime | str | None = None,
    eh_mes_fechado: bool = False,
) -> dict[str, Any]:
    """
    Classifica a competência selecionada em `"atual"`, `"passado"` ou `"futuro"`
    e retorna rótulos canônicos (`competencia_label`, `competencia_abrev`, `subtitulo_prefixo`).
    """
    hoje_d = _parse_date(hoje) or date.today()
    di = _parse_date(data_inicio)
    df = _parse_date(data_fim)
    if di and df and df < di:
        di, df = df, di

    m = max(1, min(12, int(mes or (df.month if df else (di.month if di else hoje_d.month)))))
    a = int(ano or (df.year if df else (di.year if di else hoje_d.year)))

    ult_dia = calendar.monthrange(a, m)[1]
    if di is None:
        di = date(a, m, 1)
    if df is None:
        df = date(a, m, ult_dia)

    if eh_mes_fechado or df < hoje_d or (a, m) < (hoje_d.year, hoje_d.month):
        comp_tipo: CompetenciaTipo = "passado"
    elif di > hoje_d or (a, m) > (hoje_d.year, hoje_d.month):
        comp_tipo = "futuro"
    else:
        comp_tipo = "atual"

    comp_label = f"{MESES_NOMES_PT[m - 1]} {a}"
    comp_abrev = f"{MESES_ABREV_PT[m - 1]}/{str(a)[-2:]}"

    if comp_tipo == "passado":
        prefixo = "Mês fechado:"
    elif comp_tipo == "futuro":
        prefixo = f"Projeção {comp_abrev}:"
    else:
        prefixo = "Com pendentes:"

    return {
        "competencia_tipo": comp_tipo,
        "competencia_label": comp_label,
        "competencia_abrev": comp_abrev,
        "subtitulo_prefixo": prefixo,
        "data_inicio": di,
        "data_fim": df,
        "hoje": hoje_d,
        "mes": m,
        "ano": a,
    }


def _normalizar_faturas_abertas(
    faturas_abertas: list[dict[str, Any]] | None,
    *,
    dt_ini: date,
    dt_fim: date,
) -> list[dict[str, Any]]:
    """Normaliza faturas abertas suportando tanto a saída de `_extrair_faturas_contas_desktop` quanto registros brutos."""
    saida: list[dict[str, Any]] = []
    vistas: set[str] = set()

    for idx, fat in enumerate(faturas_abertas or []):
        if not isinstance(fat, dict):
            continue
        if fat.get("tipo") and str(fat.get("tipo")).strip().lower() != "fatura":
            continue
        if fatura_esta_paga(fat):
            continue

        if fat.get("valor") is not None and fat.get("valor_total") is None and fat.get("fatura_valor") is None:
            restante = round(max(0.0, _num(fat.get("valor"), 0.0)), 2)
        else:
            fat_compat = {
                "valor_total": (
                    fat.get("valor_total")
                    if fat.get("valor_total") is not None
                    else fat.get("fatura_valor", fat.get("valor", 0.0))
                ),
                "valor_pago": (
                    fat.get("valor_pago")
                    if fat.get("valor_pago") is not None
                    else fat.get("fatura_pago", 0.0)
                ),
                "valor_pago_parcial": fat.get("valor_pago_parcial", 0.0),
                "status": fat.get("status") or fat.get("fatura_status") or "aberta",
                "data_pagamento": fat.get("data_pagamento"),
                "pagamento_lancamento_id": fat.get("pagamento_lancamento_id"),
            }
            restante = restante_fatura(fat_compat)

        if restante <= CENT:
            continue

        fid = str(fat.get("fatura_id") or fat.get("id") or "").strip()
        cid = str(fat.get("cartao_id") or "").strip()
        titulo = str(
            fat.get("titulo")
            or fat.get("cartao_nome")
            or fat.get("nome")
            or f"Fatura {idx + 1}"
        ).strip()

        chave = fid or f"{cid}:{titulo}:{fat.get('data_vencimento') or ''}"
        if chave in vistas:
            continue
        vistas.add(chave)

        dt_raw = fat.get("data_vencimento_original") or fat.get("data_vencimento")
        dt_venc = _parse_date(dt_raw)
        if dt_venc is None or dt_venc.year >= 9000:
            dt_venc = dt_fim
        elif dt_venc > dt_fim:
            # Se a fatura pertence explicitamente à competência atual mas vence após dt_fim
            # (ex.: filtro parcial), só consideramos dentro do horizonte se couber na competência;
            # caso contrário mantemos a data real para a comparação cronológica.
            pass

        saida.append({
            "fatura_id": fid,
            "cartao_id": cid,
            "titulo": titulo,
            "data_vencimento": dt_venc,
            "valor_restante": restante,
        })

    saida.sort(key=lambda x: (x["data_vencimento"], -x["valor_restante"], x["titulo"]))
    return saida


def _aplicar_cobertura_dembox_fatura(
    faturas_norm: list[dict[str, Any]],
    demboxes_fatura: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], float]:
    """
    Desconta de cada fatura aberta o saldo efetivamente guardado no seu DemBox Fatura
    (Migration 053: esse valor já foi debitado de `contas.saldo_atual` no `+ Guardar`,
    portanto NÃO pode ser descontado novamente do caixa real).
    """
    pool_por_fatura: dict[str, float] = {}
    pool_por_cartao: dict[str, float] = {}

    for box in (demboxes_fatura or []):
        if not isinstance(box, dict):
            continue
        if box.get("ativo") is False:
            continue
        guardado = _guardado_dembox_fatura(box)
        if guardado <= CENT:
            continue
        fid = _fatura_id_box_fatura(box)
        cid = str(box.get("cartao_id") or "").strip()
        if fid:
            pool_por_fatura[fid] = round(pool_por_fatura.get(fid, 0.0) + guardado, 2)
        elif cid:
            pool_por_cartao[cid] = round(pool_por_cartao.get(cid, 0.0) + guardado, 2)

    faturas_liq: list[dict[str, Any]] = []
    cobertura_total = 0.0

    for fat in faturas_norm:
        restante = fat["valor_restante"]
        fid = fat["fatura_id"]
        cid = fat["cartao_id"]
        coberto = 0.0

        if fid and pool_por_fatura.get(fid, 0.0) > CENT:
            usar = min(restante, pool_por_fatura[fid])
            pool_por_fatura[fid] = round(pool_por_fatura[fid] - usar, 2)
            coberto = round(coberto + usar, 2)

        falta = round(max(0.0, restante - coberto), 2)
        if falta > CENT and cid and pool_por_cartao.get(cid, 0.0) > CENT:
            usar = min(falta, pool_por_cartao[cid])
            pool_por_cartao[cid] = round(pool_por_cartao[cid] - usar, 2)
            coberto = round(coberto + usar, 2)

        descoberto = round(max(0.0, restante - coberto), 2)
        cobertura_total = round(cobertura_total + coberto, 2)

        faturas_liq.append({
            **fat,
            "coberto_dembox": coberto,
            "valor_descoberto": descoberto,
        })

    return faturas_liq, round(cobertura_total, 2)


# =============================================================================
# DATACLASS DE RESULTADO (SERIALIZÁVEL PARA SNAPSHOT / DESKTOP / MOBILE / MODAL)
# =============================================================================

@dataclass
class ResultadoLivreGastar:
    competencia_tipo: CompetenciaTipo
    competencia_label: str
    competencia_abrev: str
    subtitulo_prefixo: str
    livre_real_hoje: float
    livre_projetado_mes: float
    protegido_texto: str
    secao_real_hoje: dict[str, Any]
    secao_projecao_mes: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "competencia_tipo": self.competencia_tipo,
            "competencia_label": self.competencia_label,
            "competencia_abrev": self.competencia_abrev,
            "subtitulo_prefixo": self.subtitulo_prefixo,
            "livre_real_hoje": self.livre_real_hoje,
            "livre_projetado_mes": self.livre_projetado_mes,
            "protegido_texto": self.protegido_texto,
            "secao_real_hoje": dict(self.secao_real_hoje),
            "secao_projecao_mes": dict(self.secao_projecao_mes),
        }


# =============================================================================
# MOTOR CANÔNICO ÚNICO: calcular_livre_para_gastar
# =============================================================================

def calcular_livre_para_gastar(
    *,
    mes: int,
    ano: int,
    data_inicio: str | date | datetime,
    data_fim: str | date | datetime,
    saldo_contas_real: float,
    dados_sobra: dict[str, Any] | None,
    overview: dict[str, Any] | None = None,
    transacoes_periodo: list[dict[str, Any]] | None = None,
    faturas_abertas: list[dict[str, Any]] | None = None,
    demboxes_fatura: list[dict[str, Any]] | None = None,
    potes: list[dict[str, Any]] | None = None,
    faturas_total_mes: float | None = None,
    hoje: date | datetime | str | None = None,
    eh_mes_fechado: bool = False,
) -> ResultadoLivreGastar:
    """
    Calcula o resultado canônico unificado de "Livre para gastar" (PC == Mobile).

    Política de negativos:
      NÃO aplica floor artificial em `0.0` — preserva valores negativos reais
      (`-R$ X,XX`) quando há déficit de caixa ou déficit orçamentário no período,
      mantendo o padrão visual vermelho (`ERROR`) do DemBase.
    """
    ds = dados_sobra if isinstance(dados_sobra, dict) else {}
    ov = overview if isinstance(overview, dict) else {}
    eh_fechado = bool(eh_mes_fechado or ds.get("eh_mes_fechado", False))

    comp = classificar_competencia(
        mes=mes,
        ano=ano,
        data_inicio=data_inicio,
        data_fim=data_fim,
        hoje=hoje,
        eh_mes_fechado=eh_fechado,
    )
    comp_tipo: CompetenciaTipo = comp["competencia_tipo"]
    comp_label: str = comp["competencia_label"]
    comp_abrev: str = comp["competencia_abrev"]
    subtitulo_prefixo: str = comp["subtitulo_prefixo"]
    dt_ini: date = comp["data_inicio"]
    dt_fim: date = comp["data_fim"]
    hoje_d: date = comp["hoje"]

    # ── 1. Seção 2: Projeção do Mês (com receitas pendentes, reservas e Pior Dia) ──
    receitas_totais = round(_num(ds.get("receitas", ov.get("receitas", 0.0))), 2)
    despesas_totais = round(_num(ds.get("despesas", ov.get("despesas", 0.0))), 2)
    saldo_orcamento = round(receitas_totais - despesas_totais, 2)

    if ds.get("em_deficit"):
        def_v = _num(ds.get("deficit", 0.0))
        livre_projetado_mes = round(-abs(def_v) if def_v > CENT else saldo_orcamento, 2)
    elif "valor_livre_culpa" in ds:
        livre_projetado_mes = round(_num(ds.get("valor_livre_culpa", 0.0)), 2)
    else:
        livre_projetado_mes = saldo_orcamento

    livre_projetado_bruto = round(
        _num(ds.get("valor_livre_projetado", max(0.0, livre_projetado_mes))),
        2,
    )
    menor_saldo_futuro = round(_num(ds.get("menor_saldo_futuro", livre_projetado_mes)), 2)
    retido_pior_dia = round(
        max(0.0, _num(ds.get("valor_aguardando_blindagem", ds.get("sobra_falsa_travada", 0.0)))),
        2,
    )
    trava_habilitada = bool(ds.get("travar_pelo_teto_seguro", True))
    origem_trava = str(
        ds.get("origem_trava")
        or ("mes_fechado" if eh_fechado else ("pior_dia" if (trava_habilitada and retido_pior_dia > CENT) else "livre"))
    )
    travado_pior_dia = bool(
        (not eh_fechado)
        and comp_tipo != "passado"
        and trava_habilitada
        and (retido_pior_dia > CENT or origem_trava == "pior_dia")
    )
    data_gargalo = ds.get("data_gargalo")

    # Reservas dos potes prioritários (P1, P2, P3, P5), meta Liberdade (P6) e gasto Prazeres (P4)
    potes_src = potes if (isinstance(potes, list) and potes) else (ds.get("potes_atualizados") or [])
    reservas_prioritarios = 0.0
    meta_liberdade = round(_num(ds.get("teto_investimento", 0.0)), 2)
    prazeres_gasto = round(_num(ds.get("gasto_livre_culpa", 0.0)), 2)
    if isinstance(potes_src, list) and potes_src:
        soma_prio = 0.0
        for p in potes_src:
            if not isinstance(p, dict):
                continue
            try:
                pos = int(p.get("posicao") or 0)
            except (TypeError, ValueError):
                continue
            if pos in (1, 2, 3, 5):
                soma_prio += _num(p.get("previsto", p.get("gasto", 0.0)))
            elif pos == 6 and meta_liberdade <= CENT:
                meta_liberdade = round(_num(p.get("previsto", 0.0)), 2)
            elif pos == 4 and prazeres_gasto <= CENT:
                prazeres_gasto = round(_num(p.get("gasto", 0.0)), 2)
        reservas_prioritarios = round(soma_prio, 2)

    # ── 2. Varredura das transações do período (receitas pagas/pendentes e despesas pendentes em conta) ──
    rec_pagas_tx = 0.0
    rec_pendentes_tx = 0.0
    receitas_pendentes_futuras: list[dict[str, Any]] = []
    despesas_pendentes_conta: list[dict[str, Any]] = []

    for tx in (transacoes_periodo or []):
        if not isinstance(tx, dict):
            continue
        if _status_eh_cancelado(tx.get("status")):
            continue
        val = round(_num(tx.get("valor", 0.0)), 2)
        if val <= CENT:
            continue
        tp_low = _norm_txt(tx.get("tipo"))
        if "transfer" in tp_low:
            continue

        dt_tx = _parse_date(tx.get("data_vencimento") or tx.get("data"))
        if dt_tx is None or not (dt_ini <= dt_tx <= dt_fim):
            continue

        eh_pago = _status_eh_pago(tx.get("status"))

        if tp_low == "receita":
            if bool(tx.get("is_reembolso")):
                continue
            if eh_pago:
                rec_pagas_tx = round(rec_pagas_tx + val, 2)
            else:
                rec_pendentes_tx = round(rec_pendentes_tx + val, 2)
                # Receitas pendentes atrasadas (dt_tx < hoje_d) NÃO entram no fluxo real
                if dt_tx >= hoje_d:
                    receitas_pendentes_futuras.append({
                        "data": dt_tx,
                        "valor": val,
                        "descricao": str(
                            tx.get("descricao") or tx.get("categoria_nome") or "Receita pendente"
                        ).strip(),
                    })
        elif tp_low == "despesa":
            if eh_pago:
                continue
            if _eh_consumo_caixinha_neutro(tx):
                continue
            if _eh_compra_cartao(tx):
                continue
            despesas_pendentes_conta.append({
                "tipo": "despesa",
                "data": dt_tx,
                "valor": val,
                "valor_original": val,
                "coberto_dembox": 0.0,
                "titulo": str(
                    tx.get("descricao") or tx.get("categoria_nome") or tx.get("pote_nome") or "Despesa pendente"
                ).strip(),
                "atrasado": bool(dt_tx < hoje_d),
            })

    # Consolida receitas pagas / pendentes para a Seção 2
    if ov.get("receitas_pagas") is not None:
        receitas_pagas = round(max(0.0, _num(ov.get("receitas_pagas"), 0.0)), 2)
        receitas_pendentes = round(max(0.0, receitas_totais - receitas_pagas), 2)
    elif rec_pagas_tx > CENT or rec_pendentes_tx > CENT:
        receitas_pendentes = round(rec_pendentes_tx, 2)
        receitas_pagas = round(max(0.0, receitas_totais - receitas_pendentes), 2)
    else:
        receitas_pagas = receitas_totais
        receitas_pendentes = 0.0

    # Faturas abertas normalizadas + cobertura DemBox Fatura (anti-duplo-desconto, Migration 053)
    faturas_norm = _normalizar_faturas_abertas(faturas_abertas, dt_ini=dt_ini, dt_fim=dt_fim)
    faturas_liq, cobertura_dembox_total = _aplicar_cobertura_dembox_fatura(faturas_norm, demboxes_fatura)

    soma_faturas_abertas = round(sum(f["valor_restante"] for f in faturas_norm), 2)
    if faturas_total_mes is not None:
        faturas_abertas_kpi = round(max(0.0, _num(faturas_total_mes, 0.0)), 2)
    else:
        faturas_abertas_kpi = round(
            soma_faturas_abertas if soma_faturas_abertas > CENT else _num(ov.get("total_faturas", 0.0)),
            2,
        )

    secao_projecao_mes: dict[str, Any] = {
        "receitas_pagas": receitas_pagas,
        "receitas_pendentes": receitas_pendentes,
        "receitas_totais": receitas_totais,
        "despesas_totais": despesas_totais,
        "faturas_abertas": faturas_abertas_kpi,
        "reservas_prioritarios": reservas_prioritarios,
        "meta_liberdade": meta_liberdade,
        "prazeres_gasto": prazeres_gasto,
        "livre_projetado_bruto": livre_projetado_bruto,
        "travado_pior_dia": travado_pior_dia,
        "menor_saldo_futuro": menor_saldo_futuro,
        "data_gargalo": data_gargalo,
        "retido_pior_dia": retido_pior_dia,
        "origem_trava": origem_trava,
        "livre_projetado_mes": livre_projetado_mes,
    }

    # ── 3. Seção 1: Livre Real Hoje ──────────────────────────────────────────
    saldo_real = round(_num(saldo_contas_real, 0.0), 2)

    if comp_tipo != "atual":
        # Competência passada ou futura: o valor principal reflete a própria competência
        livre_real_hoje = livre_projetado_mes
        fator_lim = "competencia_passada" if comp_tipo == "passado" else "competencia_futura"
        nota_secao1 = (
            f"Competência encerrada ({comp_label}). Exibe o resultado fechado do mês."
            if comp_tipo == "passado"
            else f"Competência futura ({comp_label}). Exibe a projeção planejada para o mês."
        )
        secao_real_hoje: dict[str, Any] = {
            "saldo_contas_real": saldo_real,
            "compromissos_ate_prox_receita": 0.0,
            "despesas_pendentes_ate_prox_receita": 0.0,
            "faturas_descobertas_ate_prox_receita": 0.0,
            "cobertura_dembox_fatura": cobertura_dembox_total,
            "caixa_apos_compromissos": saldo_real,
            "proxima_receita_data": None,
            "proxima_receita_valor": 0.0,
            "proxima_receita_descricao": None,
            "min_fluxo_real": livre_real_hoje,
            "data_pior_dia_real": None,
            "teto_caixa_hoje": livre_real_hoje,
            "teto_planejamento_mensal": livre_projetado_mes,
            "fator_limitante": fator_lim,
            "livre_real_hoje": livre_real_hoje,
            "itens_compromissos": [],
            "nota": nota_secao1,
        }
    else:
        # Próxima receita pendente (>= hoje, dentro do período)
        receitas_pendentes_futuras.sort(key=lambda x: (x["data"], -x["valor"]))
        prox_rec = receitas_pendentes_futuras[0] if receitas_pendentes_futuras else None
        prox_rec_dt: date | None = prox_rec["data"] if prox_rec else None
        prox_rec_iso: str | None = prox_rec_dt.isoformat() if prox_rec_dt else None
        prox_rec_val: float = round(prox_rec["valor"], 2) if prox_rec else 0.0
        prox_rec_desc: str | None = prox_rec["descricao"] if prox_rec else None

        # Junta despesas pendentes em conta + faturas abertas (apenas parcela a descoberto)
        todos_compromissos: list[dict[str, Any]] = list(despesas_pendentes_conta)
        for fat in faturas_liq:
            if fat["valor_descoberto"] <= CENT:
                continue
            dt_f = fat["data_vencimento"]
            todos_compromissos.append({
                "tipo": "fatura",
                "data": dt_f,
                "valor": fat["valor_descoberto"],
                "valor_original": fat["valor_restante"],
                "coberto_dembox": fat["coberto_dembox"],
                "titulo": fat["titulo"],
                "atrasado": bool(dt_f < hoje_d),
            })

        todos_compromissos.sort(key=lambda x: (x["data"], -x["valor"], x["titulo"]))

        # Compromissos até antes da próxima receita pendente:
        # - Tudo que já venceu ou vence hoje (d <= hoje_d) consome o caixa hoje imediatamente.
        # - Mais tudo que vence estritamente antes da próxima receita pendente (d < prox_rec_dt),
        #   ou até dt_fim se não houver receita pendente futura.
        desp_ate_prox = 0.0
        fat_ate_prox = 0.0
        itens_ate_prox: list[dict[str, Any]] = []

        for comp_it in todos_compromissos:
            dt_c: date = comp_it["data"]
            entra_ate_prox = (
                (dt_c <= hoje_d)
                or (prox_rec_dt is None and dt_c <= dt_fim)
                or (prox_rec_dt is not None and dt_c < prox_rec_dt)
            )
            if entra_ate_prox:
                if comp_it["tipo"] == "fatura":
                    fat_ate_prox = round(fat_ate_prox + comp_it["valor"], 2)
                else:
                    desp_ate_prox = round(desp_ate_prox + comp_it["valor"], 2)
                itens_ate_prox.append({
                    "tipo": comp_it["tipo"],
                    "titulo": comp_it["titulo"],
                    "data": dt_c.isoformat(),
                    "valor": comp_it["valor"],
                    "valor_original": comp_it["valor_original"],
                    "coberto_dembox": comp_it["coberto_dembox"],
                    "atrasado": comp_it["atrasado"],
                })

        compromissos_ate_prox = round(desp_ate_prox + fat_ate_prox, 2)
        caixa_apos_compromissos = round(saldo_real - compromissos_ate_prox, 2)

        # Simulação cronológica dia a dia (hoje -> dt_fim):
        # - Compromissos vencidos/hoje (d <= hoje_d) debitam imediatamente em hoje_d.
        # - Registra saldo de hoje ANTES de qualquer receita pendente de hoje (nunca antecipa!).
        # - Receitas pendentes futuras entram apenas na respectiva data prevista.
        saidas_por_dia: dict[date, float] = {}
        saidas_ate_hoje = 0.0
        for comp_it in todos_compromissos:
            dt_c = comp_it["data"]
            if dt_c <= hoje_d:
                saidas_ate_hoje = round(saidas_ate_hoje + comp_it["valor"], 2)
            elif dt_c <= dt_fim:
                saidas_por_dia[dt_c] = round(saidas_por_dia.get(dt_c, 0.0) + comp_it["valor"], 2)

        entradas_por_dia: dict[date, float] = {}
        for rec_it in receitas_pendentes_futuras:
            dt_r: date = rec_it["data"]
            if hoje_d <= dt_r <= dt_fim:
                entradas_por_dia[dt_r] = round(entradas_por_dia.get(dt_r, 0.0) + rec_it["valor"], 2)

        saldo_corrente = round(saldo_real - saidas_ate_hoje, 2)
        min_fluxo_real = saldo_corrente
        data_pior_dia_real = hoje_d.isoformat()

        # Receita pendente com data == hoje só entra após testar o ponto pré-receita de hoje
        if hoje_d in entradas_por_dia:
            saldo_corrente = round(saldo_corrente + entradas_por_dia[hoje_d], 2)

        cur = hoje_d + timedelta(days=1)
        while cur <= dt_fim:
            ent_d = entradas_por_dia.get(cur, 0.0)
            sai_d = saidas_por_dia.get(cur, 0.0)
            if ent_d > CENT or sai_d > CENT:
                saldo_corrente = round(saldo_corrente + ent_d - sai_d, 2)
                if saldo_corrente < min_fluxo_real - CENT:
                    min_fluxo_real = saldo_corrente
                    data_pior_dia_real = cur.isoformat()
            cur += timedelta(days=1)

        # Trava dupla real + teto do planejamento mensal
        teto_caixa_hoje = round(min(saldo_real, caixa_apos_compromissos, min_fluxo_real), 2)
        teto_planejamento_mensal = livre_projetado_mes
        livre_real_hoje = round(min(teto_caixa_hoje, teto_planejamento_mensal), 2)

        if teto_planejamento_mensal < teto_caixa_hoje - CENT:
            fator_lim = "teto_planejamento_mensal"
        elif min_fluxo_real < caixa_apos_compromissos - CENT:
            fator_lim = "min_fluxo_real"
        elif compromissos_ate_prox > CENT:
            fator_lim = "compromissos_ate_prox_receita"
        else:
            fator_lim = "saldo_real"

        secao_real_hoje = {
            "saldo_contas_real": saldo_real,
            "compromissos_ate_prox_receita": compromissos_ate_prox,
            "despesas_pendentes_ate_prox_receita": desp_ate_prox,
            "faturas_descobertas_ate_prox_receita": fat_ate_prox,
            "cobertura_dembox_fatura": cobertura_dembox_total,
            "caixa_apos_compromissos": caixa_apos_compromissos,
            "proxima_receita_data": prox_rec_iso,
            "proxima_receita_valor": prox_rec_val,
            "proxima_receita_descricao": prox_rec_desc,
            "min_fluxo_real": min_fluxo_real,
            "data_pior_dia_real": data_pior_dia_real,
            "teto_caixa_hoje": teto_caixa_hoje,
            "teto_planejamento_mensal": teto_planejamento_mensal,
            "fator_limitante": fator_lim,
            "livre_real_hoje": livre_real_hoje,
            "itens_compromissos": itens_ate_prox,
            "nota": "Não conta receitas pendentes que ainda não caíram.",
        }

    protegido_texto = f"{subtitulo_prefixo} {formatar_moeda_livre(livre_projetado_mes)} ›"

    return ResultadoLivreGastar(
        competencia_tipo=comp_tipo,
        competencia_label=comp_label,
        competencia_abrev=comp_abrev,
        subtitulo_prefixo=subtitulo_prefixo,
        livre_real_hoje=livre_real_hoje,
        livre_projetado_mes=livre_projetado_mes,
        protegido_texto=protegido_texto,
        secao_real_hoje=secao_real_hoje,
        secao_projecao_mes=secao_projecao_mes,
    )
