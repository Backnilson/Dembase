"""
Plano de Ondas (4 Semanas Fixas do Mês) Unificado ao Travar pelo Pior Dia + DemBox Ponte.

Módulo de serviço financeiro (sem dependência de Flet/UI):
- `calcular_plano_ondas(...)`: motor puro que organiza o mês em 4 Semanas Fixas
  (`semana_1`: 01–07, `semana_2`: 08–14, `semana_3`: 15–21, `semana_4`: 22–fim),
  cruza faturas de cartão com saldo guardado no DemBox Fatura (sem dupla contagem),
  elimina duplicatas de DemBoxes mensais e compras individuais de cartão, aplica
  rollover natural entre semanas + cascata reversa anti-dupla-trava via DemBox Ponte,
  suporta Ponte da Virada (1..5 dias do próximo mês) e reatribuição manual.
- `unificar_trava_pior_dia(...)`: unifica `Travar pelo Pior Dia` com
  `retido_proximas_ondas_hoje` sem jamais descontar duas vezes o que já foi
  provisionado em DemBox Ponte.
- `carregar_plano_ondas_mes(...)`: orquestrador de leitura usando `supabase_client`.
- `salvar_alocacao_manual_onda(...)` / `salvar_config_ponte_virada(...)`: persistência idempotente.
- `reservar_em_dembox_ponte(...)` / `abastecer_dembox_direto(...)`: ações de reserva 1-clique.
"""
from __future__ import annotations

import calendar
import math
import re
import unicodedata
from datetime import date, datetime
from typing import Any

from core import security as _sec
from core.dembox_fatura import fatura_esta_paga, restante_fatura

CENT = 0.005
PREFIXO_ORIGEM_PONTE = "ponte_onda"
SEMANA_IDS = ("semana_1", "semana_2", "semana_3", "semana_4")

_SUBTIPOS_TECNICOS_DEMBOX = (
    "provision",
    "provisao",
    "cobertura",
    "aporte",
    "resgate",
    "transfer",
    "abastecimento",
    "pagamento de fatura",
)

_DESCRICOES_TECNICAS_DEMBOX = (
    "provisao caixinha",
    "provisao dembox",
    "cobertura de saldo",
    "abastecimento via plano",
    "aporte dembox",
    "aporte caixinha",
    "resgate dembox",
    "resgate caixinha",
    "transferencia dembox",
    "transferencia caixinha",
)


# =============================================================================
# HELPERS PUROS
# =============================================================================

def _f(v: Any) -> float:
    if isinstance(v, bool) or v is None:
        return 0.0
    try:
        val = float(v)
        return val if math.isfinite(val) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _fmt_brl(valor: float) -> str:
    v = round(_f(valor), 2)
    neg = v < -CENT
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"-R$ {s}" if neg else f"R$ {s}"


def _parse_date(v: Any) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _norm_txt(v: Any) -> str:
    s = unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", s).strip().lower()


def _norm_nome_cartao(v: Any) -> str:
    s = _norm_txt(v)
    for pref in ("fatura ", "dembox fatura ", "dembox ", "cartao ", "cartoes "):
        if s.startswith(pref):
            s = s[len(pref):].strip()
    return s


def _clamp_dias_ponte(dias: Any, padrao: int = 3) -> int:
    try:
        v = int(dias if dias is not None else padrao)
    except (TypeError, ValueError):
        v = padrao
    return max(1, min(5, v))


def _status_eh_pago(status: Any) -> bool:
    return str(status or "").strip().lower() in ("pago", "paga", "efetivado", "quitado", "quitada", "recebido")


def _status_eh_cancelado(status: Any) -> bool:
    return str(status or "").strip().lower() in ("cancelado", "cancelada", "estornado", "estornada")


def _eh_subtipo_provisionamento(subtipo: Any) -> bool:
    s = _norm_txt(subtipo)
    return s in ("provisionamento", "provisao", "aporte") or "provision" in s


def _eh_lancamento_cartao(d: dict) -> bool:
    """Retorna True se o lançamento for compra em cartão de crédito (nunca entra avulso)."""
    if str(d.get("cartao_id") or "").strip():
        return True
    if str(d.get("fatura_id") or "").strip():
        return True
    forma = _norm_txt(d.get("forma_movimentacao") or d.get("forma") or d.get("meio_pagamento"))
    if not forma:
        return False
    return ("credito" in forma) or (forma in ("cartao", "cartao de credito", "cartao credito"))


def _eh_lancamento_tecnico_dembox(d: dict) -> bool:
    """Retorna True para transações internas/técnicas de DemBox (provisão, cobertura, aporte, resgate, transferência)."""
    sub = _norm_txt(d.get("subtipo"))
    if sub and any(tok in sub for tok in _SUBTIPOS_TECNICOS_DEMBOX):
        return True
    desc = _norm_txt(d.get("descricao"))
    if desc and any(tok in desc for tok in _DESCRICOES_TECNICAS_DEMBOX):
        return True
    return False


def _num_semana_por_dia(dia: int) -> int:
    """Mapeia o dia do mês para as 4 semanas fixas: 01–07 -> 1, 08–14 -> 2, 15–21 -> 3, 22+ -> 4."""
    d = int(dia)
    if d <= 7:
        return 1
    if d <= 14:
        return 2
    if d <= 21:
        return 3
    return 4


def _id_semana_por_dia(dia: int) -> str:
    return SEMANA_IDS[_num_semana_por_dia(dia) - 1]


def _num_semana_por_id(semana_id: str) -> int:
    try:
        return SEMANA_IDS.index(semana_id) + 1
    except ValueError:
        return 1


def _normalizar_destino_manual(alvo: str, ondas_validas: set[str]) -> str | None:
    """Aceita `semana_1..semana_4` e converte legado `onda_AAAA-MM-DD` para a semana correspondente."""
    s = str(alvo or "").strip()
    if s in ondas_validas:
        return s
    m_leg = re.match(r"^onda_\d{4}-\d{2}-(\d{2})$", s)
    if m_leg:
        return _id_semana_por_dia(int(m_leg.group(1)))
    m_sem = re.match(r"^sem(?:ana)?[_\-\s]?([1-4])$", s, flags=re.IGNORECASE)
    if m_sem:
        return SEMANA_IDS[int(m_sem.group(1)) - 1]
    return None


def _chave_origem_ponte(ano: int, mes: int, onda_id: str) -> str:
    return f"{PREFIXO_ORIGEM_PONTE}:{int(ano):04d}-{int(mes):02d}:{str(onda_id).strip()}"


def _extrair_onda_id_dembox_ponte(
    box: dict,
    ano: int,
    mes: int,
    mapa_label_para_onda: dict[str, str],
    ondas_validas: set[str],
) -> str | None:
    """
    Identifica se um DemBox é uma DemBox Ponte do mês (ano, mes) e retorna
    a `semana_k` alvo correspondente (ou None se for DemBox regular).
    """
    if not isinstance(box, dict):
        return None

    prefixo_mes = f"{PREFIXO_ORIGEM_PONTE}:{int(ano):04d}-{int(mes):02d}:"
    origem = str(box.get("origem_sistema") or "").strip()
    if origem.startswith(prefixo_mes):
        alvo = origem[len(prefixo_mes):].strip()
        norm = _normalizar_destino_manual(alvo, ondas_validas)
        if norm:
            return norm

    nome = str(box.get("nome") or "").strip()
    desc = str(box.get("descricao") or "").strip()
    texto = f"{nome} {desc}"

    if prefixo_mes in texto:
        idx = texto.find(prefixo_mes) + len(prefixo_mes)
        token = texto[idx:].split()[0].strip("])},.;")
        norm = _normalizar_destino_manual(token, ondas_validas)
        if norm:
            return norm

    m_sem = re.search(r"ponte\s*[·\-:]\s*(?:onda\s*)?sem(?:ana)?\.?\s*([1-4])", texto, flags=re.IGNORECASE)
    if m_sem:
        return SEMANA_IDS[int(m_sem.group(1)) - 1]

    m_nome = re.search(r"ponte\s*[·\-:]\s*onda\s*(\d{1,2})/(\d{1,2})", texto, flags=re.IGNORECASE)
    if m_nome:
        dia_m = int(m_nome.group(1))
        mes_m = int(m_nome.group(2))
        if mes_m == int(mes):
            return _id_semana_por_dia(dia_m)
        lbl_norm = f"{dia_m:02d}/{mes_m:02d}"
        if lbl_norm in mapa_label_para_onda:
            return mapa_label_para_onda[lbl_norm]

    return None


def _resolver_onda_por_dia(
    dia: int,
    dias_ondas: list[int] | None = None,
    onda_ids: list[str] | None = None,
) -> str:
    """Compatibilidade: mapeia o dia do mês diretamente para a semana fixa (`semana_1`..`semana_4`)."""
    return _id_semana_por_dia(dia)


def _proximo_mes(ano: int, mes: int) -> tuple[int, int]:
    return (ano + 1, 1) if mes == 12 else (ano, mes + 1)


def _guardado_de_box_fatura(bf: dict) -> float:
    """
    Lê o saldo efetivamente guardado em um DemBox Fatura suportando tanto
    `SituacaoBox` (dataclass retornada por `listar_boxes_fatura`) quanto `dict`.
    """
    if not isinstance(bf, dict):
        return 0.0
    sit = bf.get("situacao")
    val: Any = None
    if isinstance(sit, dict):
        val = sit.get("guardado")
    elif sit is not None:
        val = getattr(sit, "guardado", None)
    if val is None:
        val = bf.get("guardado")
    if val is None:
        val = bf.get("saldo_disponivel")
    if val is None:
        val = bf.get("saldo_atual")
    return round(max(0.0, _f(val)), 2)


def _fatura_id_de_box_fatura(bf: dict) -> str | None:
    if not isinstance(bf, dict):
        return None
    sit = bf.get("situacao")
    if isinstance(sit, dict):
        fid = sit.get("fatura_id") or (sit.get("fatura") or {}).get("id") if isinstance(sit.get("fatura"), dict) else sit.get("fatura_id")
        if fid:
            return str(fid).strip()
    elif sit is not None:
        fid = getattr(sit, "fatura_id", None)
        if fid:
            return str(fid).strip()
    return None


def _resolver_semana_guardado_box_fatura(
    bf: dict | None,
    ano: int,
    mes: int,
    semana_vencimento: str,
) -> tuple[str, str]:
    """
    Determina em qual semana do mês `(ano, mes)` o DemBox Fatura foi abastecido
    (retorna `(semana_id, data_iso)`).
    - Prioriza aportes efetivados registrados em `bf["movimentos"]` dentro do mês.
    - Fallback: `data_guardado`/`data_aporte` do box; se não informado, `semana_1`
      (ou a própria `semana_vencimento` se já for `semana_1`).
    """
    data_fallback = f"{ano:04d}-{mes:02d}-01"
    if isinstance(bf, dict):
        datas_mes: list[date] = []
        for mv in (bf.get("movimentos") or []):
            if not isinstance(mv, dict):
                continue
            if str(mv.get("status") or "efetivado").strip().lower() != "efetivado":
                continue
            if str(mv.get("tipo") or "").strip().lower() not in ("aporte", "transf_entrada"):
                continue
            dt_mv = None
            for campo in ("data_efetivacao", "data_efetivada", "data", "data_prevista", "criado_em"):
                dt_mv = _parse_date(mv.get(campo))
                if dt_mv is not None:
                    break
            if dt_mv is not None and dt_mv.year == ano and dt_mv.month == mes:
                datas_mes.append(dt_mv)
        if datas_mes:
            dt_ref = min(datas_mes)
            return _id_semana_por_dia(dt_ref.day), dt_ref.isoformat()

        for campo in ("data_guardado", "data_aporte", "data_provisao"):
            dt_b = _parse_date(bf.get(campo))
            if dt_b is not None and dt_b.year == ano and dt_b.month == mes:
                return _id_semana_por_dia(dt_b.day), dt_b.isoformat()

    if semana_vencimento == "semana_1":
        return "semana_1", data_fallback
    return "semana_1", data_fallback


# =============================================================================
# 1. MOTOR PURO: CALCULAR PLANO DE ONDAS (4 SEMANAS FIXAS DO MÊS)
# =============================================================================

def calcular_plano_ondas(
    ano: int,
    mes: int,
    receitas: list[dict],
    despesas: list[dict] | None = None,
    faturas: list[dict] | None = None,
    demboxes: list[dict] | None = None,
    demboxes_fatura: list[dict] | None = None,
    alocacoes_manuais: dict[str, str] | None = None,
    ponte_virada_ativa: bool = False,
    ponte_virada_dias: int = 3,
    itens_proximo_mes: list[dict] | None = None,
    saldo_inicial: float = 0.0,
    hoje: date | str | None = None,
    perc_liberdade: float = 25.0,
    perc_prazeres: float | None = None,
    gasto_livre_por_onda: dict[str, float] | None = None,
) -> dict:
    """
    Calcula o Plano Semanal (4 Semanas Fixas do Mês) para `(ano, mes)` de forma
    100% pura e determinística, garantindo prova real ao centavo:
      - `total_compromissos` = soma de cada compromisso único (zero duplicatas)
      - `salario_puro_projetado = round(total_entradas - total_compromissos, 2)`
      - `saldo_fim(semana_4) == round(saldo_inicial + salario_puro_projetado, 2)`
    """
    a = int(ano)
    m = max(1, min(12, int(mes)))
    ult_dia = calendar.monthrange(a, m)[1]
    hoje_dt = _parse_date(hoje) or date.today()
    ponte_ativa = bool(ponte_virada_ativa)
    ponte_dias = _clamp_dias_ponte(ponte_virada_dias, padrao=3)
    saldo_ini_val = round(_f(saldo_inicial), 2)

    p_lib = round(max(0.0, min(100.0, _f(perc_liberdade))), 1)
    p_praz = round(100.0 - p_lib, 1) if perc_prazeres is None else round(max(0.0, min(100.0, _f(perc_prazeres))), 1)

    alocs_man_raw = {str(k): str(v) for k, v in (alocacoes_manuais or {}).items() if k and v}
    gastos_livres = dict(gasto_livre_por_onda or {})

    # ── 1. Agrupar receitas operacionais do mês nas 4 semanas fixas ──────────
    receitas_por_semana: dict[str, list[dict]] = {sid: [] for sid in SEMANA_IDS}
    total_entradas_check = 0.0

    for rec in (receitas or []):
        if not isinstance(rec, dict):
            continue
        if _status_eh_cancelado(rec.get("status")):
            continue
        if rec.get("is_reembolso") is True:
            continue
        val = round(_f(rec.get("valor")), 2)
        if val <= CENT:
            continue

        dt_r = _parse_date(rec.get("data") or rec.get("data_vencimento") or rec.get("data_pagamento"))
        if dt_r is not None:
            if dt_r.year != a or dt_r.month != m:
                continue
            dia_r = dt_r.day
        elif rec.get("dia") is not None:
            dia_r = max(1, min(ult_dia, int(rec["dia"])))
        else:
            continue

        sid = _id_semana_por_dia(dia_r)
        receitas_por_semana[sid].append(
            {
                "id": rec.get("id"),
                "descricao": str(rec.get("descricao") or "Receita").strip() or "Receita",
                "valor": val,
                "status": str(rec.get("status") or "Pendente").strip(),
                "pago": _status_eh_pago(rec.get("status")),
                "data": f"{a:04d}-{m:02d}-{dia_r:02d}",
                "dia": dia_r,
            }
        )
        total_entradas_check = round(total_entradas_check + val, 2)

    # Sem receitas operacionais no mês -> estado vazio orientativo sem quebrar
    if total_entradas_check <= CENT:
        resumo_vazio = {
            "total_entradas": 0.0,
            "total_compromissos": 0.0,
            "total_coberto": 0.0,
            "total_pendente": 0.0,
            "salario_puro_projetado": 0.0,
            "saldo_inicial": saldo_ini_val,
            "saldo_final_mes": saldo_ini_val,
            "sobra_onda_atual_bruta": 0.0,
            "retido_proximas_ondas_hoje": 0.0,
            "detalhes_retencao_hoje": [],
            "sobra_real_hoje": 0.0,
            "sugestao_liberdade_hoje": 0.0,
            "sugestao_prazeres_hoje": 0.0,
            "perc_liberdade": p_lib,
            "perc_prazeres": p_praz,
            "todas_futuras_cobertas": True,
            "cobertura_dembox_ponte_total": 0.0,
            "texto_trava_caixa_livre": "✅ Próximas semanas cobertas · sobra 100% livre",
            "texto_veredito_home": "Cadastre suas receitas do mês para montar as 4 semanas",
        }
        return {
            "ano": a,
            "mes": m,
            "tem_receitas": False,
            "ponte_virada_ativa": ponte_ativa,
            "ponte_virada_dias": ponte_dias,
            "ondas": [],
            "resumo": resumo_vazio,
        }

    # Monta as 4 Semanas Fixas do mês
    janelas_semanas = [
        ("semana_1", 1, 1, 7),
        ("semana_2", 2, 8, 14),
        ("semana_3", 3, 15, 21),
        ("semana_4", 4, 22, ult_dia),
    ]

    ondas: list[dict] = []
    onda_ids: list[str] = list(SEMANA_IDS)
    ondas_validas: set[str] = set(SEMANA_IDS)
    mapa_label_para_onda: dict[str, str] = {}

    for sid, ordem, d_ini, d_fim in janelas_semanas:
        recs_sem = sorted(receitas_por_semana[sid], key=lambda r: (r["data"], r["descricao"]))
        entrada_tot = round(sum(r["valor"] for r in recs_sem), 2)
        if not recs_sem:
            st_ent = "Sem entrada"
        elif all(r["pago"] for r in recs_sem):
            st_ent = "Recebida"
        elif any(r["pago"] for r in recs_sem):
            st_ent = "Parcial"
        else:
            st_ent = "Prevista"

        label_janela = f"{d_ini:02d}–{d_fim:02d}"
        titulo_sem = f"Semana {ordem} ({label_janela})"
        data_ref_ent = recs_sem[0]["data"] if recs_sem else f"{a:04d}-{m:02d}-{d_ini:02d}"
        gasto_livre_sem = round(max(0.0, _f(gastos_livres.get(sid, 0.0))), 2)

        ondas.append(
            {
                "onda_id": sid,
                "semana_id": sid,
                "ordem": ordem,
                "dia": d_ini,
                "dia_inicio": d_ini,
                "dia_fim": d_fim,
                "data_entrada": data_ref_ent,
                "label_data": label_janela,
                "titulo": titulo_sem,
                "status_entrada": st_ent,
                "janela_inicio": f"{a:04d}-{m:02d}-{d_ini:02d}",
                "janela_fim": f"{a:04d}-{m:02d}-{d_fim:02d}",
                "eh_onda_atual": False,
                "badge_atual": "",
                "receitas": recs_sem,
                "entrada_total": entrada_tot,
                "saldo_inicial_absorvido": saldo_ini_val if ordem == 1 else 0.0,
                "saldo_inicio": 0.0,
                "saldo_anterior": 0.0,
                "saidas_alocadas": 0.0,
                "total_coberto_dembox_ou_pago": 0.0,
                "pendentes_descobertos": 0.0,
                "total_pendente": 0.0,
                "cobertura_dembox_ponte": 0.0,
                "gasto_livre_ajustado": gasto_livre_sem,
                "saldo_proprio": 0.0,
                "saldo_fim": 0.0,
                "saldo_final": 0.0,
                "deficit_liquido": 0.0,
                "retido_para_proximas_ondas": 0.0,
                "detalhes_retencao": [],
                "sobra_projetada": 0.0,
                "status_onda": "coberta",
                "badge_texto": "Coberta · No azul",
                "itens": [],
                "itens_pendentes": [],
                "itens_cobertos": [],
                "candidatos_abastecimento_direto": [],
                "demboxes_ponte": [],
            }
        )
        mapa_label_para_onda[label_janela] = sid
        mapa_label_para_onda[f"Sem. {ordem}"] = sid

    ondas_por_id = {o["onda_id"]: o for o in ondas}

    # Identifica a semana atual em relação a `hoje_dt`
    if (hoje_dt.year, hoje_dt.month) == (a, m):
        idx_atual = _num_semana_por_dia(hoje_dt.day) - 1
    elif (hoje_dt.year, hoje_dt.month) > (a, m):
        idx_atual = 3
    else:
        idx_atual = 0
    ondas[idx_atual]["eh_onda_atual"] = True
    ondas[idx_atual]["badge_atual"] = "Semana atual"

    # Normaliza alocações manuais (suporta semana_1..semana_4 e legado onda_AAAA-MM-DD)
    alocs_man: dict[str, str] = {}
    for k_it, v_dest in alocs_man_raw.items():
        norm_dest = _normalizar_destino_manual(v_dest, ondas_validas)
        if norm_dest:
            alocs_man[k_it] = norm_dest

    # ── 2. Classificar DemBoxes Ponte vs DemBoxes Regulares ──────────────────
    demboxes_ponte_ids: set[str] = set()
    demboxes_regulares: dict[str, dict] = {}

    for bx in (demboxes or []):
        if not isinstance(bx, dict):
            continue
        if bx.get("ativo") is False:
            continue
        if str(bx.get("tipo_box") or "padrao").strip().lower() == "fatura":
            continue

        bid = str(bx.get("id") or "").strip()
        saldo_bx = round(
            max(0.0, _f(bx.get("saldo_disponivel") if bx.get("saldo_disponivel") is not None else bx.get("saldo_atual"))),
            2,
        )
        alvo_ponte = _extrair_onda_id_dembox_ponte(bx, a, m, mapa_label_para_onda, ondas_validas)
        if alvo_ponte:
            if bid:
                demboxes_ponte_ids.add(bid)
            ondas_por_id[alvo_ponte]["cobertura_dembox_ponte"] = round(
                ondas_por_id[alvo_ponte]["cobertura_dembox_ponte"] + saldo_bx, 2
            )
            ondas_por_id[alvo_ponte]["demboxes_ponte"].append(
                {
                    "caixinha_id": bid,
                    "nome": str(bx.get("nome") or f"Ponte · {ondas_por_id[alvo_ponte]['titulo']}"),
                    "origem_sistema": bx.get("origem_sistema") or _chave_origem_ponte(a, m, alvo_ponte),
                    "saldo_atual": saldo_bx,
                    "valor_meta": round(_f(bx.get("valor_meta")), 2),
                }
            )
        else:
            if bid:
                demboxes_regulares[bid] = bx

    # Mapa de DemBox Fatura por fatura_id, cartao_id e nome normalizado do cartão
    box_fatura_por_fatura: dict[str, dict] = {}
    box_fatura_por_cartao: dict[str, dict] = {}
    box_fatura_por_nome: dict[str, dict] = {}
    saldo_restante_bf: dict[str, float] = {}

    for idx_bf, bf in enumerate(demboxes_fatura or []):
        if not isinstance(bf, dict):
            continue
        if bf.get("ativo") is False:
            continue
        bf_key = str(bf.get("id") or f"bf_{idx_bf}")
        saldo_restante_bf[bf_key] = _guardado_de_box_fatura(bf)

        fid_sit = _fatura_id_de_box_fatura(bf)
        if fid_sit:
            box_fatura_por_fatura[fid_sit] = bf
        for f_rel in (bf.get("faturas") or []):
            if isinstance(f_rel, dict) and f_rel.get("id"):
                box_fatura_por_fatura.setdefault(str(f_rel["id"]).strip(), bf)

        cid_c = str(bf.get("cartao_id") or "").strip()
        if cid_c:
            box_fatura_por_cartao[cid_c] = bf

        nomes_cand = [
            bf.get("cartao_nome"),
            (bf.get("cartoes") or {}).get("nome") if isinstance(bf.get("cartoes"), dict) else None,
            bf.get("nome"),
        ]
        for nc in nomes_cand:
            nn = _norm_nome_cartao(nc)
            if nn:
                box_fatura_por_nome.setdefault(nn, bf)

    # ── 3. Normalizar compromissos (Faturas, Despesas avulsas, DemBoxes, Ponte Virada)
    itens_normalizados: list[dict] = []
    faturas_incluidas_ids: set[str] = set()
    data_provisao_lanc_por_box: dict[str, date] = {}
    seq_fallback = 0

    def _registrar_item(
        *,
        item_chave: str,
        titulo: str,
        tipo_item: str,
        data_ref: str,
        dia_ref: int,
        valor_total: float,
        valor_coberto: float,
        valor_faltando: float,
        impacto_fluxo_semana: float,
        status_cobertura: str,
        status_label: str,
        eh_informativo: bool = False,
        ponte_virada: bool = False,
        caixinha_id: str | None = None,
        fatura_id: str | None = None,
        cartao_id: str | None = None,
        onda_forcada_id: str | None = None,
        subtitulo: str = "",
        permite_manual: bool = True,
    ) -> None:
        if onda_forcada_id and onda_forcada_id in ondas_validas:
            onda_padrao = onda_forcada_id
        else:
            onda_padrao = _id_semana_por_dia(dia_ref)

        onda_manual = alocs_man.get(item_chave) if permite_manual else None
        alocado_man = bool(onda_manual and onda_manual in ondas_validas)
        onda_final = onda_manual if alocado_man else onda_padrao

        v_tot_r = round(max(0.0, valor_total), 2)
        itens_normalizados.append(
            {
                "item_chave": item_chave,
                "titulo": titulo,
                "subtitulo": subtitulo,
                "tipo_item": tipo_item,
                "data": data_ref,
                "dia": dia_ref,
                "valor_total": v_tot_r,
                "valor": v_tot_r,
                "valor_coberto": round(max(0.0, valor_coberto), 2),
                "valor_faltando": round(max(0.0, valor_faltando), 2),
                "impacto_fluxo_semana": round(max(0.0, impacto_fluxo_semana), 2),
                "status_cobertura": status_cobertura,  # "pago" | "coberto" | "pendente"
                "status_label": status_label,
                "eh_informativo": bool(eh_informativo),
                "ponte_virada": bool(ponte_virada),
                "caixinha_id": caixinha_id,
                "fatura_id": fatura_id,
                "cartao_id": cartao_id,
                "onda_padrao_id": onda_padrao,
                "onda_id": onda_final,
                "alocado_manualmente": alocado_man,
            }
        )

    # 3A. Faturas de Cartão do mês (cruzadas com DemBox Fatura, zero dupla contagem)
    for fat in (faturas or []):
        if not isinstance(fat, dict):
            continue
        dt_venc = _parse_date(fat.get("data_vencimento") or fat.get("data"))
        if dt_venc is None:
            continue
        if dt_venc.year != a or dt_venc.month != m:
            continue

        fid = str(fat.get("id") or "").strip()
        if fid and fid in faturas_incluidas_ids:
            continue
        if fid:
            faturas_incluidas_ids.add(fid)

        cartao_id = str(fat.get("cartao_id") or "").strip() or None
        cartao_nome = (
            str(fat.get("cartao_nome") or "").strip()
            or (str((fat.get("cartoes") or {}).get("nome") or "").strip() if isinstance(fat.get("cartoes"), dict) else "")
            or str(fat.get("descricao") or "Fatura Cartão").strip()
        )
        titulo_fat = cartao_nome if cartao_nome.lower().startswith("fatura") else f"Fatura {cartao_nome}"

        v_tot = round(max(0.0, _f(fat.get("valor_total") if fat.get("valor_total") is not None else fat.get("valor"))), 2)
        if v_tot <= CENT:
            continue

        # Casamento com DemBox Fatura: fatura_id -> cartao_id -> nome normalizado do cartão
        bf = (
            (box_fatura_por_fatura.get(fid) if fid else None)
            or (box_fatura_por_cartao.get(cartao_id) if cartao_id else None)
            or box_fatura_por_nome.get(_norm_nome_cartao(cartao_nome))
        )
        bf_id = str(bf.get("id") or "").strip() if isinstance(bf, dict) else None
        bf_key = str(bf.get("id") or "") if isinstance(bf, dict) else ""
        if isinstance(bf, dict) and not bf_key:
            for k_cand, obj_cand in enumerate(demboxes_fatura or []):
                if obj_cand is bf:
                    bf_key = f"bf_{k_cand}"
                    break

        semana_venc = _id_semana_por_dia(dt_venc.day)
        seq_fallback += 1
        chave_fat = f"fat:{fid}" if fid else f"fat:{cartao_id or seq_fallback}:{dt_venc.isoformat()}"

        if fatura_esta_paga(fat):
            dt_pg = _parse_date(fat.get("data_pagamento"))
            sem_pg = _id_semana_por_dia(dt_pg.day) if (dt_pg and dt_pg.year == a and dt_pg.month == m) else semana_venc
            _registrar_item(
                item_chave=chave_fat,
                titulo=titulo_fat,
                tipo_item="fatura",
                data_ref=dt_venc.isoformat(),
                dia_ref=dt_venc.day,
                valor_total=v_tot,
                valor_coberto=v_tot,
                valor_faltando=0.0,
                impacto_fluxo_semana=v_tot,
                status_cobertura="pago",
                status_label="Pago",
                caixinha_id=bf_id,
                fatura_id=fid or None,
                cartao_id=cartao_id,
                onda_forcada_id=sem_pg,
                subtitulo="Fatura paga",
            )
            continue

        rest = restante_fatura(fat) if fat.get("valor_total") is not None else v_tot
        ja_pago_direto = round(max(0.0, v_tot - rest), 2)
        disp_bf = saldo_restante_bf.get(bf_key, 0.0) if bf_key else 0.0
        guardado_aplicado = round(min(rest, disp_bf), 2)
        if bf_key:
            saldo_restante_bf[bf_key] = round(max(0.0, disp_bf - guardado_aplicado), 2)

        v_falta = round(max(0.0, rest - guardado_aplicado), 2)
        if v_falta <= CENT:
            v_falta = 0.0
        v_cob = round(max(0.0, v_tot - v_falta), 2)

        if v_falta <= CENT:
            st_cob = "coberto"
            st_lbl = "Já guardado no DemBox"
        elif guardado_aplicado > CENT or ja_pago_direto > CENT:
            st_cob = "pendente"
            st_lbl = "Parcialmente coberto"
        else:
            st_cob = "pendente"
            st_lbl = "Pendente"

        # Se houve valor guardado no DemBox Fatura em semana diferente da de vencimento,
        # debita o guardado na semana em que foi abastecido e mostra a fatura na semana
        # de vencimento sem duplicar o débito (impacto_fluxo_semana = ja_pago_direto).
        sem_guard, dt_guard_iso = _resolver_semana_guardado_box_fatura(bf, a, m, semana_venc)
        num_sem_guard = _num_semana_por_id(sem_guard)

        if guardado_aplicado > CENT and sem_guard != semana_venc:
            # 1) Débito real na semana em que o dinheiro foi guardado no DemBox Fatura
            dt_g_obj = _parse_date(dt_guard_iso)
            dia_g = dt_g_obj.day if dt_g_obj else 1
            _registrar_item(
                item_chave=f"fatguard:{fid or seq_fallback}",
                titulo=f"DemBox · {titulo_fat}",
                tipo_item="provisao_fatura",
                data_ref=dt_guard_iso,
                dia_ref=dia_g,
                valor_total=guardado_aplicado,
                valor_coberto=guardado_aplicado,
                valor_faltando=0.0,
                impacto_fluxo_semana=guardado_aplicado,
                status_cobertura="coberto",
                status_label="Já guardado no DemBox",
                caixinha_id=bf_id,
                fatura_id=fid or None,
                cartao_id=cartao_id,
                onda_forcada_id=sem_guard,
                subtitulo=f"Guardado p/ vencimento em {dt_venc.strftime('%d/%m')}",
                permite_manual=False,
            )

            # 2) Item da fatura na semana de vencimento (custo = apenas valor_faltando + ja_pago_direto)
            if v_falta <= CENT:
                sub_fat = f"Guardado na Sem. {num_sem_guard} · Já guardado no DemBox"
                eh_info = (ja_pago_direto <= CENT)
            else:
                sub_fat = f"Guardado {_fmt_brl(guardado_aplicado)} na Sem. {num_sem_guard} · falta {_fmt_brl(v_falta)}"
                eh_info = False

            _registrar_item(
                item_chave=chave_fat,
                titulo=titulo_fat,
                tipo_item="fatura",
                data_ref=dt_venc.isoformat(),
                dia_ref=dt_venc.day,
                valor_total=v_tot,
                valor_coberto=v_cob,
                valor_faltando=v_falta,
                impacto_fluxo_semana=ja_pago_direto,
                status_cobertura=st_cob,
                status_label=st_lbl,
                eh_informativo=eh_info,
                caixinha_id=bf_id,
                fatura_id=fid or None,
                cartao_id=cartao_id,
                onda_forcada_id=semana_venc,
                subtitulo=sub_fat,
            )
        else:
            if v_falta <= CENT:
                sub_fat = f"Guardado na Sem. {num_sem_guard} · Já guardado no DemBox"
            elif guardado_aplicado > CENT:
                sub_fat = f"DemBox Fatura: {_fmt_brl(guardado_aplicado)} guardado · falta {_fmt_brl(v_falta)}"
            else:
                sub_fat = f"Vence em {dt_venc.strftime('%d/%m')}"

            _registrar_item(
                item_chave=chave_fat,
                titulo=titulo_fat,
                tipo_item="fatura",
                data_ref=dt_venc.isoformat(),
                dia_ref=dt_venc.day,
                valor_total=v_tot,
                valor_coberto=v_cob,
                valor_faltando=v_falta,
                impacto_fluxo_semana=v_cob,
                status_cobertura=st_cob,
                status_label=st_lbl,
                caixinha_id=bf_id,
                fatura_id=fid or None,
                cartao_id=cartao_id,
                onda_forcada_id=semana_venc,
                subtitulo=sub_fat,
            )

    # 3B. Despesas avulsas do mês (EXCLUINDO compras no cartão, lançamentos técnicos e itens de DemBox)
    for desp in (despesas or []):
        if not isinstance(desp, dict):
            continue
        if _status_eh_cancelado(desp.get("status")):
            continue
        val = round(_f(desp.get("valor")), 2)
        if val <= CENT:
            continue

        # Bug 3: Compras individuais no cartão de crédito NUNCA entram avulsas (apenas a Fatura consolidada)
        if _eh_lancamento_cartao(desp):
            continue

        dt_d = _parse_date(desp.get("data") or desp.get("data_vencimento") or desp.get("data_pagamento"))
        if dt_d is not None:
            if dt_d.year != a or dt_d.month != m:
                continue
            dia_d = dt_d.day
            dt_iso = dt_d.isoformat()
        elif desp.get("dia") is not None:
            dia_d = max(1, min(ult_dia, int(desp["dia"])))
            dt_iso = f"{a:04d}-{m:02d}-{dia_d:02d}"
            dt_d = date(a, m, dia_d)
        else:
            continue

        cx_id = str(desp.get("caixinha_id") or "").strip() or None

        # Bug 2a: Excluir estritamente transações internas/técnicas de DemBox
        if _eh_lancamento_tecnico_dembox(desp):
            if cx_id and cx_id in demboxes_regulares and cx_id not in data_provisao_lanc_por_box:
                data_provisao_lanc_por_box[cx_id] = dt_d
            continue

        # Bug 2b: Excluir estritamente despesas individuais vinculadas a qualquer DemBox (pagas ou previstas)
        if cx_id:
            continue

        eh_pago = _status_eh_pago(desp.get("status"))
        titulo_d = str(desp.get("descricao") or desp.get("categoria_nome") or "Despesa").strip() or "Despesa"
        seq_fallback += 1
        chave_d = f"lanc:{desp.get('id')}" if desp.get("id") else f"lanc:{dt_iso}:{seq_fallback}"

        if eh_pago:
            _registrar_item(
                item_chave=chave_d,
                titulo=titulo_d,
                tipo_item="despesa",
                data_ref=dt_iso,
                dia_ref=dia_d,
                valor_total=val,
                valor_coberto=val,
                valor_faltando=0.0,
                impacto_fluxo_semana=val,
                status_cobertura="pago",
                status_label="Pago",
                subtitulo="Pago",
            )
        else:
            _registrar_item(
                item_chave=chave_d,
                titulo=titulo_d,
                tipo_item="despesa",
                data_ref=dt_iso,
                dia_ref=dia_d,
                valor_total=val,
                valor_coberto=0.0,
                valor_faltando=val,
                impacto_fluxo_semana=0.0,
                status_cobertura="pendente",
                status_label="Pendente",
                subtitulo=f"Vence em {dia_d:02d}/{m:02d}",
            )

    # 3C. DemBoxes Regulares — cada DemBox mensal entra EXATAMENTE UMA VEZ no mês
    for bid, bx in demboxes_regulares.items():
        modalidade = str(bx.get("modalidade") or "provisao_mensal").strip().lower()
        if modalidade == "divida":
            continue

        meta_bx = round(
            max(0.0, _f(bx.get("valor_provisionado_periodo") if bx.get("valor_provisionado_periodo") is not None else bx.get("valor_meta"))),
            2,
        )
        guardado_bx = round(
            max(0.0, _f(bx.get("saldo_disponivel") if bx.get("saldo_disponivel") is not None else bx.get("saldo_atual"))),
            2,
        )
        consumido_bx = round(
            max(0.0, _f(bx.get("valor_consumido") if bx.get("valor_consumido") is not None else bx.get("total_gasto"))),
            2,
        )
        falta_expl = bx.get("falta_provisionar")
        if falta_expl is not None:
            falta_bx = round(max(0.0, _f(falta_expl)), 2)
        else:
            falta_bx = round(max(0.0, meta_bx - (guardado_bx + consumido_bx)), 2)

        if meta_bx <= CENT and falta_bx <= CENT and guardado_bx <= CENT and consumido_bx <= CENT:
            continue

        dt_bx = data_provisao_lanc_por_box.get(bid) or _parse_date(bx.get("data_provisao") or bx.get("data_alvo"))
        if dt_bx is not None and dt_bx.year == a and dt_bx.month == m:
            dia_bx = dt_bx.day
            dt_bx_iso = dt_bx.isoformat()
        elif dt_bx is not None:
            dia_bx = max(1, min(ult_dia, dt_bx.day))
            dt_bx_iso = f"{a:04d}-{m:02d}-{dia_bx:02d}"
        else:
            dia_bx = 1
            dt_bx_iso = f"{a:04d}-{m:02d}-01"

        nome_bx = str(bx.get("nome") or "DemBox").strip()
        v_tot_bx = round(meta_bx if meta_bx > CENT else (guardado_bx + consumido_bx + falta_bx), 2)
        if falta_bx > v_tot_bx:
            v_tot_bx = round(falta_bx, 2)

        if falta_bx <= CENT:
            _registrar_item(
                item_chave=f"box:{bid}",
                titulo=f"DemBox · {nome_bx}",
                tipo_item="dembox",
                data_ref=dt_bx_iso,
                dia_ref=dia_bx,
                valor_total=v_tot_bx,
                valor_coberto=v_tot_bx,
                valor_faltando=0.0,
                impacto_fluxo_semana=v_tot_bx,
                status_cobertura="coberto",
                status_label="Já guardado no DemBox",
                caixinha_id=bid,
                subtitulo="Já guardado no DemBox",
            )
        else:
            v_cob_bx = round(max(0.0, v_tot_bx - falta_bx), 2)
            st_lbl_bx = "Parcialmente coberto" if v_cob_bx > CENT else "Pendente"
            _registrar_item(
                item_chave=f"box:{bid}",
                titulo=f"DemBox · {nome_bx}",
                tipo_item="dembox",
                data_ref=dt_bx_iso,
                dia_ref=dia_bx,
                valor_total=v_tot_bx,
                valor_coberto=v_cob_bx,
                valor_faltando=falta_bx,
                impacto_fluxo_semana=v_cob_bx,
                status_cobertura="pendente",
                status_label=st_lbl_bx,
                caixinha_id=bid,
                subtitulo=f"Falta abastecer {_fmt_brl(falta_bx)} no DemBox",
            )

    # 3D. Ponte da Virada (dias 1..ponte_dias do próximo mês absorvidos na Semana 4)
    if ponte_ativa and itens_proximo_mes:
        prox_a, prox_m = _proximo_mes(a, m)
        for it_pm in itens_proximo_mes:
            if not isinstance(it_pm, dict):
                continue
            if _status_eh_cancelado(it_pm.get("status")):
                continue
            tipo_pm = str(it_pm.get("tipo_item") or "ponte_virada").strip().lower()
            if tipo_pm != "fatura":
                if _eh_lancamento_cartao(it_pm) or _eh_lancamento_tecnico_dembox(it_pm):
                    continue
                if str(it_pm.get("caixinha_id") or "").strip():
                    continue

            val_pm = round(_f(it_pm.get("valor") if it_pm.get("valor") is not None else it_pm.get("valor_total")), 2)
            if val_pm <= CENT:
                continue
            dt_pm = _parse_date(it_pm.get("data_vencimento") or it_pm.get("data"))
            if dt_pm is None:
                continue
            if dt_pm.year != prox_a or dt_pm.month != prox_m:
                continue
            if not (1 <= dt_pm.day <= ponte_dias):
                continue

            eh_pago_pm = _status_eh_pago(it_pm.get("status")) or fatura_esta_paga(it_pm)
            seq_fallback += 1
            chave_pm = f"ponte:{it_pm.get('id')}" if it_pm.get("id") else f"ponte:{dt_pm.isoformat()}:{seq_fallback}"
            titulo_pm = str(it_pm.get("descricao") or it_pm.get("titulo") or "Compromisso Virada").strip()
            _registrar_item(
                item_chave=chave_pm,
                titulo=titulo_pm,
                tipo_item=tipo_pm,
                data_ref=dt_pm.isoformat(),
                dia_ref=dt_pm.day,
                valor_total=val_pm,
                valor_coberto=val_pm if eh_pago_pm else 0.0,
                valor_faltando=0.0 if eh_pago_pm else val_pm,
                impacto_fluxo_semana=val_pm if eh_pago_pm else 0.0,
                status_cobertura="pago" if eh_pago_pm else "pendente",
                status_label="Pago" if eh_pago_pm else "Pendente",
                ponte_virada=True,
                caixinha_id=str(it_pm.get("caixinha_id") or "").strip() or None,
                fatura_id=str(it_pm.get("fatura_id") or "").strip() or None,
                onda_forcada_id="semana_4",
                subtitulo=f"Ponte da Virada · vence {dt_pm.strftime('%d/%m')}",
            )

    # ── 4. Distribuir itens nas 4 semanas + Rollover Natural ─────────────────
    for it in itens_normalizados:
        o = ondas_por_id[it["onda_id"]]
        o["itens"].append(it)
        if it["status_cobertura"] == "pendente" and it["valor_faltando"] > CENT:
            o["itens_pendentes"].append(it)
            if it.get("caixinha_id"):
                o["candidatos_abastecimento_direto"].append(
                    {
                        "caixinha_id": it["caixinha_id"],
                        "titulo": it["titulo"],
                        "valor_faltando": it["valor_faltando"],
                        "tipo_item": it["tipo_item"],
                    }
                )
        else:
            o["itens_cobertos"].append(it)

    saldo_corrente = saldo_ini_val
    for o in ondas:
        o["itens"].sort(key=lambda x: (x["ponte_virada"], x["data"], x["titulo"]))
        o["itens_pendentes"].sort(key=lambda x: (x["ponte_virada"], x["data"], x["titulo"]))
        o["itens_cobertos"].sort(key=lambda x: (x["ponte_virada"], x["data"], x["titulo"]))

        saidas_aloc = round(sum(it["impacto_fluxo_semana"] for it in o["itens"]), 2)
        pend_desc = round(sum(it["valor_faltando"] for it in o["itens"]), 2)

        o["saldo_inicio"] = round(saldo_corrente, 2)
        o["saldo_anterior"] = o["saldo_inicio"]
        o["saidas_alocadas"] = saidas_aloc
        o["total_coberto_dembox_ou_pago"] = saidas_aloc
        o["pendentes_descobertos"] = pend_desc
        o["total_pendente"] = pend_desc

        fluxo_proprio = round(o["entrada_total"] - saidas_aloc - pend_desc - o["gasto_livre_ajustado"], 2)
        o["saldo_proprio"] = fluxo_proprio

        saldo_fim_k = round(o["saldo_inicio"] + fluxo_proprio, 2)
        o["saldo_fim"] = saldo_fim_k
        o["saldo_final"] = saldo_fim_k
        saldo_corrente = saldo_fim_k

    # ── 5. Cascata Reversa (Semana 4 -> Semana 1) + Anti-Dupla-Trava via DemBox Ponte
    # - `deficit_liquido_j`: buraco real acumulado (saldo_fim_j < 0 após abater DemBox Ponte)
    # - `retido_para_proximas_ondas`: quanto a semana anterior precisa segurar para
    #   cobrir o consumo líquido das semanas futuras (abatendo DemBox Ponte, zero dupla trava)
    for j in range(len(ondas) - 1, -1, -1):
        oj = ondas[j]
        oj["deficit_liquido"] = round(max(0.0, -oj["saldo_fim"] - oj["cobertura_dembox_ponte"]), 2)

        fluxo_apos_ret_j = round(oj["saldo_proprio"] - oj["retido_para_proximas_ondas"], 2)
        consumo_liq_j = round(max(0.0, -fluxo_apos_ret_j - oj["cobertura_dembox_ponte"]), 2)

        if consumo_liq_j > CENT and j > 0:
            ant = ondas[j - 1]
            ant["retido_para_proximas_ondas"] = round(ant["retido_para_proximas_ondas"] + consumo_liq_j, 2)
            ant["detalhes_retencao"].append(
                {
                    "onda_destino_id": oj["onda_id"],
                    "label_data": oj["label_data"],
                    "titulo_destino": oj["titulo"],
                    "valor": consumo_liq_j,
                    "texto": f"Retido para cobrir {oj['titulo']}",
                }
            )

    for o in ondas:
        o["sobra_projetada"] = round(
            o["saldo_fim"] + o["cobertura_dembox_ponte"] - o["retido_para_proximas_ondas"],
            2,
        )
        if o["deficit_liquido"] > CENT:
            o["status_onda"] = "deficit"
            o["badge_texto"] = f"Falta {_fmt_brl(o['deficit_liquido'])}"
        elif o["retido_para_proximas_ondas"] > CENT:
            o["status_onda"] = "atencao"
            o["badge_texto"] = f"Retém {_fmt_brl(o['retido_para_proximas_ondas'])}"
        else:
            o["status_onda"] = "coberta"
            o["badge_texto"] = "Coberta · No azul"

    # ── 6. Resumo Consolidado & Prova Real ao Centavo ────────────────────────
    total_entradas = round(sum(o["entrada_total"] for o in ondas), 2)
    total_coberto = round(sum(o["saidas_alocadas"] for o in ondas), 2)
    total_pendente = round(sum(o["pendentes_descobertos"] for o in ondas), 2)
    total_compromissos = round(total_coberto + total_pendente, 2)
    cobertura_ponte_total = round(sum(o["cobertura_dembox_ponte"] for o in ondas), 2)
    salario_puro = round(total_entradas - total_compromissos, 2)

    onda_atual = ondas[idx_atual]
    sobra_onda_atual_bruta = round(
        max(0.0, onda_atual["saldo_fim"] + onda_atual["cobertura_dembox_ponte"]),
        2,
    )
    retido_hoje = round(onda_atual["retido_para_proximas_ondas"], 2)
    detalhes_ret_hoje = list(onda_atual["detalhes_retencao"])
    # Fórmula exata de sobra_real_hoje:
    # saldo_fim da semana atual (+ eventual DemBox Ponte já aplicada nela),
    # descontada a retenção necessária para semanas futuras (zero dupla trava).
    sobra_real_hoje = round(max(0.0, sobra_onda_atual_bruta - retido_hoje), 2)

    sugestao_liberdade = round(sobra_real_hoje * (p_lib / 100.0), 2)
    sugestao_prazeres = round(max(0.0, sobra_real_hoje - sugestao_liberdade), 2)

    ondas_futuras = ondas[idx_atual + 1:]
    todas_futuras_cobertas = all(o["deficit_liquido"] <= CENT for o in ondas_futuras)

    if retido_hoje > CENT:
        if len(detalhes_ret_hoje) == 1:
            lbl_dest = detalhes_ret_hoje[0].get("titulo_destino") or f"Semana ({detalhes_ret_hoje[0]['label_data']})"
            texto_trava = f"🔒 {_fmt_brl(retido_hoje)} reservados p/ {lbl_dest} · Ver semanas ›"
            texto_veredito = f"Retido {_fmt_brl(retido_hoje)} p/ {lbl_dest}"
        else:
            texto_trava = f"🔒 {_fmt_brl(retido_hoje)} reservados p/ próximas semanas · Ver semanas ›"
            texto_veredito = f"Retido {_fmt_brl(retido_hoje)} p/ próximas semanas"
    else:
        texto_trava = "✅ Próximas semanas cobertas · sobra 100% livre"
        if ondas_futuras:
            prox = ondas_futuras[0]
            sinal = "+" if prox["sobra_projetada"] >= -CENT else "-"
            texto_veredito = (
                f"Hoje: {_fmt_brl(sobra_real_hoje)} livre · "
                f"Próx. ({prox['label_data']}): {sinal}{_fmt_brl(abs(prox['sobra_projetada']))} livres"
            )
        else:
            texto_veredito = f"Hoje: {_fmt_brl(sobra_real_hoje)} livre · Mês fechado no azul"

    return {
        "ano": a,
        "mes": m,
        "tem_receitas": True,
        "ponte_virada_ativa": ponte_ativa,
        "ponte_virada_dias": ponte_dias,
        "ondas": ondas,
        "resumo": {
            "total_entradas": total_entradas,
            "total_compromissos": total_compromissos,
            "total_coberto": total_coberto,
            "total_pendente": total_pendente,
            "salario_puro_projetado": salario_puro,
            "saldo_inicial": saldo_ini_val,
            "saldo_final_mes": ondas[-1]["saldo_fim"],
            "sobra_onda_atual_bruta": sobra_onda_atual_bruta,
            "retido_proximas_ondas_hoje": retido_hoje,
            "detalhes_retencao_hoje": detalhes_ret_hoje,
            "sobra_real_hoje": sobra_real_hoje,
            "sugestao_liberdade_hoje": sugestao_liberdade,
            "sugestao_prazeres_hoje": sugestao_prazeres,
            "perc_liberdade": p_lib,
            "perc_prazeres": p_praz,
            "todas_futuras_cobertas": todas_futuras_cobertas,
            "cobertura_dembox_ponte_total": cobertura_ponte_total,
            "texto_trava_caixa_livre": texto_trava,
            "texto_veredito_home": texto_veredito,
        },
    }


# =============================================================================
# 2. UNIFICAÇÃO COM TRAVAR PELO PIOR DIA
# =============================================================================

def unificar_trava_pior_dia(
    protecao_fluxo: dict | None,
    plano_ondas: dict | None,
    sobra_disponivel_bruta: float,
    travar_ativo: bool = True,
) -> dict:
    """
    Unifica a trava 'Travar pelo Pior Dia' com o Plano Semanal sem jamais
    descontar duas vezes o que já foi provisionado em DemBox Ponte.
    """
    sobra_bruta = round(max(0.0, _f(sobra_disponivel_bruta)), 2)
    pf = protecao_fluxo if isinstance(protecao_fluxo, dict) else {}
    po = plano_ondas if isinstance(plano_ondas, dict) else {}
    resumo_po = po.get("resumo") if isinstance(po.get("resumo"), dict) else {}
    tem_ondas = bool(po.get("tem_receitas") and resumo_po)

    retido_ondas = round(max(0.0, _f(resumo_po.get("retido_proximas_ondas_hoje"))), 2) if tem_ondas else 0.0
    cobertura_ponte = round(max(0.0, _f(resumo_po.get("cobertura_dembox_ponte_total"))), 2) if tem_ondas else 0.0
    detalhes_ret = list(resumo_po.get("detalhes_retencao_hoje") or []) if tem_ondas else []
    texto_trava = (
        str(resumo_po.get("texto_trava_caixa_livre") or "")
        if tem_ondas
        else "✅ Próximas semanas cobertas · sobra 100% livre"
    )

    tem_pf = bool(pf and ("menor_saldo_futuro" in pf or "teto_seguro_gasto" in pf))
    menor_saldo_raw = _f(pf.get("menor_saldo_futuro", sobra_bruta)) if tem_pf else sobra_bruta
    # Compensa cobertura já provisionada em DemBox Ponte para impedir dupla trava
    menor_saldo_ajustado = round(menor_saldo_raw + cobertura_ponte, 2) if tem_pf else sobra_bruta

    if not travar_ativo:
        return {
            "travar_ativo": False,
            "sobra_disponivel_bruta": sobra_bruta,
            "sobra_disponivel_liquida": sobra_bruta,
            "retencao_aplicada": 0.0,
            "retido_proximas_ondas_hoje": retido_ondas,
            "cobertura_dembox_ponte_total": cobertura_ponte,
            "menor_saldo_futuro_ajustado": menor_saldo_ajustado,
            "origem_trava": "desativada",
            "texto_trava_caixa_livre": texto_trava,
            "detalhes_retencao": detalhes_ret,
        }

    if tem_ondas:
        sobra_por_ondas = round(max(0.0, sobra_bruta - retido_ondas), 2)
        if tem_pf and not resumo_po.get("todas_futuras_cobertas", True):
            sobra_liquida = round(max(0.0, min(sobra_por_ondas, max(0.0, menor_saldo_ajustado))), 2)
            origem = "unificada"
        else:
            sobra_liquida = sobra_por_ondas
            origem = "ondas" if retido_ondas > CENT else "livre"
    elif tem_pf:
        sobra_liquida = round(max(0.0, min(sobra_bruta, menor_saldo_raw)), 2)
        origem = "pior_dia" if sobra_liquida + CENT < sobra_bruta else "livre"
    else:
        sobra_liquida = sobra_bruta
        origem = "livre"

    retencao_aplicada = round(max(0.0, sobra_bruta - sobra_liquida), 2)
    return {
        "travar_ativo": True,
        "sobra_disponivel_bruta": sobra_bruta,
        "sobra_disponivel_liquida": sobra_liquida,
        "retencao_aplicada": retencao_aplicada,
        "retido_proximas_ondas_hoje": retido_ondas,
        "cobertura_dembox_ponte_total": cobertura_ponte,
        "menor_saldo_futuro_ajustado": menor_saldo_ajustado,
        "origem_trava": origem,
        "texto_trava_caixa_livre": texto_trava,
        "detalhes_retencao": detalhes_ret,
    }


# =============================================================================
# 3. ORQUESTRADOR & PERSISTÊNCIA (USA EXCLUSIVAMENTE supabase_client)
# =============================================================================

def _extrair_lancamentos_calendario(
    dados_calendario: dict | None,
    ano: int,
    mes: int,
) -> tuple[list[dict], list[dict]]:
    """Extrai (receitas, despesas) de `dados_calendario['dias']` para (ano, mes)."""
    receitas: list[dict] = []
    despesas: list[dict] = []
    if not isinstance(dados_calendario, dict):
        return receitas, despesas

    for dia_obj in (dados_calendario.get("dias") or []):
        if not isinstance(dia_obj, dict):
            continue
        dt_dia = _parse_date(dia_obj.get("data"))
        if dt_dia is None or dt_dia.year != ano or dt_dia.month != mes:
            continue
        for lanc in (dia_obj.get("lancamentos") or []):
            if not isinstance(lanc, dict):
                continue
            item = dict(lanc)
            item.setdefault("data", dia_obj.get("data"))
            tp = str(item.get("tipo") or "").strip().lower()
            if tp == "receita":
                receitas.append(item)
            elif tp == "despesa":
                despesas.append(item)
    return receitas, despesas


def carregar_plano_ondas_mes(
    db: Any,
    ano: int,
    mes: int,
    page: Any = None,
    perfil_id: str | None = None,
    ponte_virada_ativa: bool | None = None,
    ponte_virada_dias: int | None = None,
    dados_calendario: dict | None = None,
    resumo_potes: dict | None = None,
    resumo_caixinhas: dict | None = None,
    demboxes_fatura_pre: list[dict] | None = None,
) -> dict:
    """
    Carrega e calcula o Plano Semanal (4 Semanas Fixas) do mês combinando dados
    já carregados (ou buscando via `db` em paralelo preservando `ContextVar`)
    com a configuração persistida de alocações manuais e Ponte da Virada.
    """
    import contextvars
    from concurrent.futures import ThreadPoolExecutor

    a = int(ano)
    m = max(1, min(12, int(mes)))
    ult_dia = calendar.monthrange(a, m)[1]
    dt_ini = f"{a:04d}-{m:02d}-01"
    dt_fim = f"{a:04d}-{m:02d}-{ult_dia:02d}"

    # Fase 1: busca em paralelo todas as fontes independentes do mês atual
    tarefas_base: dict[str, Any] = {}
    if hasattr(db, "obter_ondas_config_mes"):
        tarefas_base["cfg"] = lambda: db.obter_ondas_config_mes(a, m, page=page) or {}
    if dados_calendario is None:
        tarefas_base["cal"] = lambda: db.obter_calendario_financeiro_mes(
            m, a, data_inicio=dt_ini, data_fim=dt_fim
        )
    if resumo_caixinhas is None:
        tarefas_base["res_cx"] = lambda: db.obter_resumo_caixinhas(
            data_inicio=dt_ini, data_fim=dt_fim
        )
    if demboxes_fatura_pre is None and hasattr(db, "listar_boxes_fatura"):
        tarefas_base["boxes_fatura"] = lambda: db.listar_boxes_fatura(mes_ref=m, ano_ref=a) or []
    if hasattr(db, "listar_faturas"):
        tarefas_base["faturas_db"] = lambda: db.listar_faturas(mes=m, ano=a) or []
    if resumo_potes is None and hasattr(db, "obter_config_caixa_livre_mes"):
        tarefas_base["cfg_cl"] = lambda: db.obter_config_caixa_livre_mes(mes=m, ano=a) or {}

    res_par: dict[str, Any] = {}
    if len(tarefas_base) == 1:
        k_u, fn_u = next(iter(tarefas_base.items()))
        try:
            res_par[k_u] = fn_u()
        except Exception:
            res_par[k_u] = None
    elif len(tarefas_base) > 1:
        with ThreadPoolExecutor(
            max_workers=min(5, len(tarefas_base)),
            thread_name_prefix="dembase-ondas",
        ) as pool:
            futs = {
                k: pool.submit(contextvars.copy_context().run, fn)
                for k, fn in tarefas_base.items()
            }
            for k, fut in futs.items():
                try:
                    res_par[k] = fut.result()
                except Exception:
                    res_par[k] = None

    cfg = res_par.get("cfg") if isinstance(res_par.get("cfg"), dict) else {}

    alocs_manuais = dict(cfg.get("alocacoes_manuais") or {})
    ponte_ativa = (
        bool(ponte_virada_ativa)
        if ponte_virada_ativa is not None
        else bool(cfg.get("ponte_virada_ativa", False))
    )
    ponte_dias = (
        _clamp_dias_ponte(ponte_virada_dias)
        if ponte_virada_dias is not None
        else _clamp_dias_ponte(cfg.get("ponte_virada_dias", 3))
    )

    # 1. Calendário financeiro do mês
    cal = dados_calendario if dados_calendario is not None else (res_par.get("cal") or {})
    receitas, despesas = _extrair_lancamentos_calendario(cal, a, m)

    # 2. DemBoxes regulares do período
    res_cx = resumo_caixinhas if resumo_caixinhas is not None else (res_par.get("res_cx") or {})
    demboxes = list(res_cx.get("caixinhas") or []) if isinstance(res_cx, dict) else []

    # 3. DemBoxes Fatura e Faturas do mês
    demboxes_fatura: list[dict] = (
        list(demboxes_fatura_pre)
        if demboxes_fatura_pre is not None
        else list(res_par.get("boxes_fatura") or [])
    )

    cartao_nome_por_id: dict[str, str] = {}
    faturas_map: dict[str, dict] = {}
    for bf in demboxes_fatura:
        if not isinstance(bf, dict):
            continue
        cid_bf = str(bf.get("cartao_id") or "").strip()
        nome_c = (
            (bf.get("cartoes") or {}).get("nome") if isinstance(bf.get("cartoes"), dict) else None
        ) or bf.get("cartao_nome") or bf.get("nome")
        if cid_bf and nome_c:
            cartao_nome_por_id[cid_bf] = str(nome_c).strip()

        for f_it in (bf.get("faturas") or []):
            if isinstance(f_it, dict) and f_it.get("id"):
                f_copy = dict(f_it)
                if not f_copy.get("cartao_nome") and nome_c:
                    f_copy["cartao_nome"] = str(nome_c).strip()
                faturas_map[str(f_it["id"])] = f_copy

    if isinstance(cal, dict):
        for cf in (cal.get("cartoes_faturas") or []):
            if isinstance(cf, dict):
                fid = str(cf.get("id") or cf.get("fatura_id") or "").strip()
                if fid and fid not in faturas_map:
                    f_copy = dict(cf)
                    cid_cf = str(f_copy.get("cartao_id") or "").strip()
                    if not f_copy.get("cartao_nome") and cid_cf in cartao_nome_por_id:
                        f_copy["cartao_nome"] = cartao_nome_por_id[cid_cf]
                    faturas_map[fid] = f_copy

    faturas_db = res_par.get("faturas_db")
    if not faturas_db and hasattr(db, "listar_faturas") and not faturas_map:
        try:
            faturas_db = db.listar_faturas() or []
        except Exception:
            faturas_db = []
    for lf in (faturas_db or []):
        if isinstance(lf, dict) and lf.get("id"):
            fid = str(lf["id"])
            if fid not in faturas_map:
                f_copy = dict(lf)
                cid_lf = str(f_copy.get("cartao_id") or "").strip()
                if not f_copy.get("cartao_nome") and cid_lf in cartao_nome_por_id:
                    f_copy["cartao_nome"] = cartao_nome_por_id[cid_lf]
                faturas_map[fid] = f_copy

    faturas = list(faturas_map.values())

    # 4. Percentual Liberdade / Prazeres vindo de resumo_potes (ou config)
    perc_lib = 25.0
    rp = resumo_potes
    if rp is None:
        cfg_cl = res_par.get("cfg_cl")
        if isinstance(cfg_cl, dict) and cfg_cl.get("pct_investimento") is not None:
            perc_lib = _f(cfg_cl.get("pct_investimento"))
    elif isinstance(rp, dict):
        cl = rp.get("caixa_livre") if isinstance(rp.get("caixa_livre"), dict) else {}
        cfg_d = rp.get("config_dinamica") if isinstance(rp.get("config_dinamica"), dict) else {}
        if cl.get("pct_slider_investimento") is not None:
            perc_lib = _f(cl.get("pct_slider_investimento"))
        elif cfg_d.get("pct_investimento") is not None:
            perc_lib = _f(cfg_d.get("pct_investimento"))

    # 5. Ponte da Virada: primeiros N dias do próximo mês
    itens_prox_mes: list[dict] = []
    if ponte_ativa:
        prox_a, prox_m = _proximo_mes(a, m)
        dt_pm_ini = f"{prox_a:04d}-{prox_m:02d}-01"
        dt_pm_fim = f"{prox_a:04d}-{prox_m:02d}-{ponte_dias:02d}"
        try:
            cal_pm = db.obter_calendario_financeiro_mes(
                prox_m, prox_a, data_inicio=dt_pm_ini, data_fim=dt_pm_fim
            )
            _, desp_pm = _extrair_lancamentos_calendario(cal_pm, prox_a, prox_m)
            itens_prox_mes.extend(desp_pm)
        except Exception:
            pass

    saldo_ini = _f(cal.get("saldo_base_inicial")) if isinstance(cal, dict) else 0.0

    return calcular_plano_ondas(
        ano=a,
        mes=m,
        receitas=receitas,
        despesas=despesas,
        faturas=faturas,
        demboxes=demboxes,
        demboxes_fatura=demboxes_fatura,
        alocacoes_manuais=alocs_manuais,
        ponte_virada_ativa=ponte_ativa,
        ponte_virada_dias=ponte_dias,
        itens_proximo_mes=itens_prox_mes,
        saldo_inicial=saldo_ini,
        perc_liberdade=perc_lib,
    )


def salvar_alocacao_manual_onda(
    db: Any,
    ano: int,
    mes: int,
    item_chave: str,
    onda_id: str | None,
    page: Any = None,
) -> bool:
    """
    Persiste a reatribuição manual de um item para outra semana (`semana_1`..`semana_4`,
    ou restaura para a semana padrão quando `onda_id` for vazio/None/'padrao').
    """
    chave = str(item_chave or "").strip()
    if not chave:
        return False
    cfg = db.obter_ondas_config_mes(int(ano), int(mes), page=page) or {}
    alocs = dict(cfg.get("alocacoes_manuais") or {})
    alvo = str(onda_id or "").strip()
    if not alvo or alvo.lower() in ("padrao", "padrão", "default", "reset"):
        alocs.pop(chave, None)
    else:
        alocs[chave] = alvo
    db.salvar_ondas_config_mes(int(ano), int(mes), alocacoes_manuais=alocs, page=page)
    if hasattr(db, "invalidar_cache"):
        try:
            db.invalidar_cache("ondas")
            db.invalidar_cache("dashboard")
        except Exception:
            pass
    return True


def salvar_config_ponte_virada(
    db: Any,
    ano: int,
    mes: int,
    ativa: bool,
    dias: int = 3,
    page: Any = None,
) -> bool:
    """Persiste a configuração da Ponte da Virada (ativa + dias clamped 1..5)."""
    db.salvar_ondas_config_mes(
        int(ano),
        int(mes),
        ponte_virada_ativa=bool(ativa),
        ponte_virada_dias=_clamp_dias_ponte(dias),
        page=page,
    )
    if hasattr(db, "invalidar_cache"):
        try:
            db.invalidar_cache("ondas")
            db.invalidar_cache("dashboard")
        except Exception:
            pass
    return True


def reservar_em_dembox_ponte(
    db: Any,
    ano: int,
    mes: int,
    onda_destino_id: str,
    label_data: str,
    valor: float,
    conta_id: str | None = None,
    data_aporte: str | None = None,
) -> dict:
    """Cria/reutiliza de forma idempotente a DemBox Ponte da semana alvo e injeta o aporte Pago."""
    valor_ok = _sec.validar_valor_monetario(
        valor,
        permitir_zero=False,
        permitir_negativo=False,
        nome_campo="Valor da reserva",
    )
    if valor_ok <= CENT:
        raise ValueError("Valor da reserva deve ser maior que zero.")
    data_aporte_ok = _sec.validar_data_iso(data_aporte, obrigatorio=False, nome_campo="Data do aporte")

    res = db.garantir_dembox_ponte(
        ano=int(ano),
        mes=int(mes),
        onda_destino_id=str(onda_destino_id),
        label_data=str(label_data),
        valor=valor_ok,
        conta_id=conta_id,
        data_aporte=data_aporte_ok,
    )
    if isinstance(res, dict) and res.get("erro"):
        return {
            **res,
            "sucesso": False,
            "erro": _sec.mensagem_erro_amigavel(
                res["erro"],
                fallback="Não foi possível realizar a reserva no DemBox Ponte.",
            ),
        }
    if hasattr(db, "invalidar_cache"):
        for tipo_cache in ("caixinhas", "resumo_caixinhas", "dashboard", "calendario", "potes_resumo"):
            try:
                db.invalidar_cache(tipo_cache)
            except Exception:
                pass
    return res


def abastecer_dembox_direto(
    db: Any,
    caixinha_id: str,
    valor: float,
    conta_id: str | None = None,
    data_aporte: str | None = None,
) -> dict:
    """Abastece diretamente um DemBox específico (com status='Pago') a partir do Plano Semanal."""
    cid = str(caixinha_id or "").strip()
    if not cid:
        return {"sucesso": False, "erro": "DemBox inválido."}
    try:
        v = _sec.validar_valor_monetario(
            valor,
            permitir_zero=False,
            permitir_negativo=False,
            nome_campo="Valor do abastecimento",
        )
        if v <= CENT:
            return {"sucesso": False, "erro": "Valor do abastecimento deve ser maior que zero."}
        data_aporte_ok = _sec.validar_data_iso(data_aporte, obrigatorio=False, nome_campo="Data do aporte")
    except ValueError as ex_val:
        return {
            "sucesso": False,
            "erro": _sec.mensagem_erro_amigavel(
                ex_val,
                fallback="Valor do abastecimento inválido.",
            ),
        }

    res = db.injetar_saldo_caixinha(
        caixinha_id=cid,
        valor=v,
        descricao="Abastecimento via Plano de Ondas",
        conta_id=conta_id,
        data_aporte=data_aporte_ok,
        gerar_despesa=True,
        status="Pago",
    )
    if isinstance(res, dict) and res.get("erro"):
        return {
            "sucesso": False,
            "erro": _sec.mensagem_erro_amigavel(
                res["erro"],
                fallback="Não foi possível abastecer o DemBox. Tente novamente.",
            ),
        }

    if hasattr(db, "invalidar_cache"):
        for tipo_cache in ("caixinhas", "resumo_caixinhas", "dashboard", "calendario", "potes_resumo"):
            try:
                db.invalidar_cache(tipo_cache)
            except Exception:
                pass

    return {"sucesso": True, "caixinha_id": cid, "valor": v, "resultado": res}
