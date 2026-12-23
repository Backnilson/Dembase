"""
=============================================================================
DemBase v3 — core/trabalho.py
Domínio 100% puro para Perfis de Trabalho (Veículo/App e Renda Extra/Serviços).

Regras invioláveis:
  - ZERO dependências de Flet, Supabase ou I/O.
  - Competência vs Caixa:
      * Receita "Pago"     -> data = data_trabalho, data_trabalho = data_trabalho, status = "Pago"
      * Receita "Pendente" -> data = data_repasse_prevista, data_trabalho = data_trabalho, status = "Pendente"
  - Dia Negativo suportado honestamente (lucro = receita - despesa < 0).
  - Campos extras modulares com memória persistente: desativar flags oculta o
    módulo na exibição sem jamais apagar dados históricos.
  - Despesas via DemBox: "Consumo Caixinha" conta como despesa operacional real;
    "Provisionamento" é excluído para evitar dupla contagem.
=============================================================================
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Optional

TIPOS_PERFIL_TRABALHO: tuple[str, ...] = ("veiculo_app", "servicos")

PERIODICIDADES_ALUGUEL: tuple[str, ...] = ("diario", "semanal", "mensal")

CORES_PADRAO_POR_TIPO: dict[str, str] = {
    "veiculo_app": "#0284C7",
    "servicos": "#7C3AED",
}

ICONES_PADRAO_POR_TIPO: dict[str, str] = {
    "veiculo_app": "two_wheeler",
    "servicos": "work",
}

MODULOS_EXTRAS_CHAVES: tuple[str, ...] = (
    "km_rodados",
    "horas_trabalhadas",
    "qtd_corridas",
    "meta_diaria",
    "meta_semanal",
    "aluguel_veiculo",
    "manutencao_km",
    "consumo_kml",
)

CAMPOS_EXTRAS_PADRAO: dict[str, Any] = {
    "km_rodados": False,
    "horas_trabalhadas": False,
    "qtd_corridas": False,
    "meta_diaria": False,
    "meta_diaria_valor": 0.0,
    "meta_semanal": False,
    "meta_semanal_valor": 0.0,
    "aluguel_veiculo": False,
    "aluguel_veiculo_valor": 0.0,
    "aluguel_veiculo_periodicidade": "semanal",
    "manutencao_km": False,
    "manutencao_intervalo_km": 1000.0,
    "manutencao_ultimo_km": 0.0,
    "manutencao_custo_por_km": 0.0,
    "consumo_kml": False,
    "preco_litro_referencia": 0.0,
}

FONTES_SUGERIDAS_POR_TIPO: dict[str, list[dict[str, Any]]] = {
    "veiculo_app": [
        {"nome": "iFood", "cor": "#EA1D2C", "prazo_repasse_dias": 7, "ordem": 1},
        {"nome": "Uber", "cor": "#111827", "prazo_repasse_dias": 0, "ordem": 2},
        {"nome": "99", "cor": "#F59E0B", "prazo_repasse_dias": 0, "ordem": 3},
        {"nome": "Particular", "cor": "#10B981", "prazo_repasse_dias": 0, "ordem": 4},
    ],
    "servicos": [
        {"nome": "Eventos", "cor": "#7C3AED", "prazo_repasse_dias": 0, "ordem": 1},
        {"nome": "Particular", "cor": "#10B981", "prazo_repasse_dias": 0, "ordem": 2},
    ],
}


def _normalizar_texto_cmp(texto: str | None) -> str:
    import unicodedata
    s = str(texto or "").strip().lower()
    return "".join(
        ch for ch in unicodedata.normalize("NFD", s)
        if unicodedata.category(ch) != "Mn"
    )


def formatar_titulo_perfil_trabalho(
    nome_perfil: str | None,
    membro_nome: str | None = None,
) -> str:
    """
    Formata o título de exibição de um Perfil de Trabalho sem duplicar o nome do
    proprietário (ex: 'Lucas' + 'Lucas · Motoboy' -> 'Lucas · Motoboy';
    'Lucas' + 'Motoboy' -> 'Lucas · Motoboy').
    """
    nome_p = str(nome_perfil or "").strip()
    dono = str(membro_nome or "").strip()

    if not nome_p:
        return dono or "Perfil de Trabalho"
    if not dono:
        return nome_p

    # Remove eventual duplicação já persistida (ex: "Lucas · Lucas · Motoboy")
    partes = [p.strip() for p in nome_p.split("·") if p.strip()]
    dono_norm = _normalizar_texto_cmp(dono)
    while len(partes) >= 2 and _normalizar_texto_cmp(partes[0]) == dono_norm and _normalizar_texto_cmp(partes[1]) == dono_norm:
        partes.pop(0)
    nome_p = " · ".join(partes) if partes else nome_p

    nome_norm = _normalizar_texto_cmp(nome_p)
    if nome_norm == dono_norm:
        return nome_p

    separadores = (" · ", "·", " - ", " – ", " — ", " / ", ": ", " | ", " ")
    for sep in separadores:
        if nome_norm.startswith(dono_norm + sep):
            return nome_p

    return f"{dono} · {nome_p}"


def _to_float(valor: Any, default: float = 0.0) -> float:
    if valor is None or isinstance(valor, bool):
        return default
    try:
        import math as _math
        f = float(valor)
        return f if _math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _to_float_opt(valor: Any) -> Optional[float]:
    if valor is None or isinstance(valor, bool) or valor == "":
        return None
    try:
        import math as _math
        f = float(valor)
        return f if _math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _to_int_opt(valor: Any) -> Optional[int]:
    if valor is None or isinstance(valor, bool) or valor == "":
        return None
    try:
        import math as _math
        f = float(valor)
        return int(f) if _math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def normalizar_data_iso(valor: Any) -> str:
    """Converte date/datetime/str (ISO ou DD/MM/YYYY) em string ISO YYYY-MM-DD."""
    if isinstance(valor, datetime):
        return valor.date().isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    s = str(valor or "").strip()
    if not s:
        raise ValueError("Data inválida ou vazia.")
    if len(s) >= 10 and s[4:5] == "-" and s[7:8] == "-":
        return date.fromisoformat(s[:10]).isoformat()
    partes = s.split("/")
    if len(partes) == 3 and all(p.isdigit() for p in partes):
        dia, mes, ano = int(partes[0]), int(partes[1]), int(partes[2])
        return date(ano, mes, dia).isoformat()
    raise ValueError(f"Formato de data não reconhecido: {valor!r}")


def calcular_data_repasse_prevista(
    data_trabalho: str,
    prazo_repasse_dias: int = 0,
    data_repasse_informada: Optional[str] = None,
) -> str:
    """Calcula a data prevista de repasse (caixa) a partir da data trabalhada."""
    if data_repasse_informada:
        return normalizar_data_iso(data_repasse_informada)
    dt = date.fromisoformat(normalizar_data_iso(data_trabalho))
    dias = max(0, int(prazo_repasse_dias or 0))
    return (dt + timedelta(days=dias)).isoformat()


def normalizar_status_receita(status: Any) -> str:
    """Normaliza status de receita para 'Pago' ou 'Pendente'."""
    s = str(status or "").strip().lower()
    if s in ("pendente", "a receber", "a_receber", "agendado", "aguardando", "aberto"):
        return "Pendente"
    return "Pago"


def normalizar_campos_extras_config(
    config: Optional[dict[str, Any]],
    atual: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Mescla e normaliza a configuração modular de campos extras.
    Desativar um campo apenas define sua flag booleana como False, preservando
    parâmetros e sem jamais apagar dados históricos.
    """
    base = dict(CAMPOS_EXTRAS_PADRAO)
    if isinstance(atual, dict):
        base.update(atual)
    if isinstance(config, dict):
        for k, v in config.items():
            if v is not None:
                base[k] = v

    resultado: dict[str, Any] = {}
    for chave_bool in MODULOS_EXTRAS_CHAVES:
        resultado[chave_bool] = bool(base.get(chave_bool, False))

    for chave_num in (
        "meta_diaria_valor",
        "meta_semanal_valor",
        "aluguel_veiculo_valor",
        "manutencao_intervalo_km",
        "manutencao_ultimo_km",
        "manutencao_custo_por_km",
        "preco_litro_referencia",
    ):
        val = max(0.0, _to_float(base.get(chave_num), CAMPOS_EXTRAS_PADRAO[chave_num]))
        resultado[chave_num] = round(val, 2)

    periodicidade = str(base.get("aluguel_veiculo_periodicidade") or "semanal").strip().lower()
    if periodicidade not in PERIODICIDADES_ALUGUEL:
        periodicidade = "semanal"
    resultado["aluguel_veiculo_periodicidade"] = periodicidade

    return resultado


def listar_modulos_extras_ativos(campos_extras_config: Optional[dict[str, Any]]) -> list[str]:
    """Retorna a lista ordenada de módulos extras ativos na configuração."""
    cfg = normalizar_campos_extras_config(campos_extras_config)
    return [k for k in MODULOS_EXTRAS_CHAVES if cfg.get(k) is True]


@dataclass
class CamposExtrasConfig:
    km_rodados: bool = False
    horas_trabalhadas: bool = False
    qtd_corridas: bool = False
    meta_diaria: bool = False
    meta_diaria_valor: float = 0.0
    meta_semanal: bool = False
    meta_semanal_valor: float = 0.0
    aluguel_veiculo: bool = False
    aluguel_veiculo_valor: float = 0.0
    aluguel_veiculo_periodicidade: str = "semanal"
    manutencao_km: bool = False
    manutencao_intervalo_km: float = 1000.0
    manutencao_ultimo_km: float = 0.0
    manutencao_custo_por_km: float = 0.0
    consumo_kml: bool = False
    preco_litro_referencia: float = 0.0

    @classmethod
    def from_dict(cls, raw: Optional[dict[str, Any]]) -> "CamposExtrasConfig":
        norm = normalizar_campos_extras_config(raw)
        return cls(**norm)

    def to_dict(self) -> dict[str, Any]:
        return normalizar_campos_extras_config(self.__dict__)


@dataclass
class PerfilTrabalho:
    membro_id: str
    nome: str
    tipo: str
    categoria_ancora_id: str
    id: Optional[str] = None
    subcategoria_ancora_id: Optional[str] = None
    cor: Optional[str] = None
    icone: Optional[str] = None
    conta_padrao_id: Optional[str] = None
    campos_extras_config: dict[str, Any] = field(default_factory=lambda: dict(CAMPOS_EXTRAS_PADRAO))
    ativo: bool = True

    def validar(self) -> None:
        if not str(self.membro_id or "").strip():
            raise ValueError("membro_id é obrigatório para o Perfil de Trabalho.")
        if not str(self.nome or "").strip():
            raise ValueError("Nome do Perfil de Trabalho é obrigatório.")
        if self.tipo not in TIPOS_PERFIL_TRABALHO:
            raise ValueError(
                f"Tipo de Perfil de Trabalho inválido: {self.tipo!r}. "
                f"Use um de {TIPOS_PERFIL_TRABALHO}."
            )
        if not str(self.categoria_ancora_id or "").strip():
            raise ValueError("Categoria âncora é obrigatória para o Perfil de Trabalho.")

    def to_payload(self) -> dict[str, Any]:
        self.validar()
        payload: dict[str, Any] = {
            "membro_id": str(self.membro_id).strip(),
            "nome": str(self.nome).strip(),
            "tipo": self.tipo,
            "categoria_ancora_id": str(self.categoria_ancora_id).strip(),
            "subcategoria_ancora_id": (
                str(self.subcategoria_ancora_id).strip()
                if self.subcategoria_ancora_id
                else None
            ),
            "cor": str(self.cor or CORES_PADRAO_POR_TIPO[self.tipo]).strip(),
            "icone": str(self.icone or ICONES_PADRAO_POR_TIPO[self.tipo]).strip(),
            "conta_padrao_id": str(self.conta_padrao_id).strip() if self.conta_padrao_id else None,
            "campos_extras_config": normalizar_campos_extras_config(self.campos_extras_config),
            "ativo": bool(self.ativo),
        }
        if self.id:
            payload["id"] = str(self.id).strip()
        return payload


@dataclass
class FonteTrabalho:
    perfil_trabalho_id: str
    nome: str
    id: Optional[str] = None
    cor: Optional[str] = None
    prazo_repasse_dias: int = 0
    conta_padrao_id: Optional[str] = None
    ativo: bool = True
    ordem: int = 0

    def validar(self) -> None:
        if not str(self.perfil_trabalho_id or "").strip():
            raise ValueError("perfil_trabalho_id é obrigatório para Fonte de Trabalho.")
        if not str(self.nome or "").strip():
            raise ValueError("Nome da fonte/app é obrigatório.")
        if int(self.prazo_repasse_dias or 0) < 0:
            raise ValueError("Prazo de repasse não pode ser negativo.")

    def to_payload(self) -> dict[str, Any]:
        self.validar()
        payload: dict[str, Any] = {
            "perfil_trabalho_id": str(self.perfil_trabalho_id).strip(),
            "nome": str(self.nome).strip(),
            "cor": str(self.cor).strip() if self.cor else None,
            "prazo_repasse_dias": max(0, int(self.prazo_repasse_dias or 0)),
            "conta_padrao_id": str(self.conta_padrao_id).strip() if self.conta_padrao_id else None,
            "ativo": bool(self.ativo),
            "ordem": int(self.ordem or 0),
        }
        if self.id:
            payload["id"] = str(self.id).strip()
        return payload


@dataclass
class FechamentoDiaInput:
    perfil_trabalho_id: str
    data_trabalho: str
    receitas: list[dict[str, Any]] = field(default_factory=list)
    novas_despesas: list[dict[str, Any]] = field(default_factory=list)
    metricas_extras: dict[str, Any] = field(default_factory=dict)
    observacao: Optional[str] = None


# =============================================================================
# DETECÇÃO DE PERFIL POR ÂNCORA (usada no /voz, Inbox e domínio)
# =============================================================================

def detectar_perfil_trabalho_por_ancora(
    perfis_trabalho: Optional[list[dict[str, Any]]],
    categoria_id: Optional[str],
    subcategoria_id: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """
    Detecta o Perfil de Trabalho ativo cuja Categoria/Subcategoria Âncora casa
    com `(categoria_id, subcategoria_id)`.
    Prioriza âncora específica (categoria + subcategoria) sobre âncora geral
    (categoria inteira com subcategoria_ancora_id == None).
    """
    if not perfis_trabalho or not categoria_id:
        return None

    cat_alvo = str(categoria_id).strip().lower()
    sub_alvo = str(subcategoria_id).strip().lower() if subcategoria_id else None

    match_geral: Optional[dict[str, Any]] = None
    for perfil in perfis_trabalho:
        if not isinstance(perfil, dict):
            continue
        if perfil.get("ativo") is False:
            continue
        p_cat = str(perfil.get("categoria_ancora_id") or "").strip().lower()
        if not p_cat or p_cat != cat_alvo:
            continue

        p_sub_raw = perfil.get("subcategoria_ancora_id")
        p_sub = str(p_sub_raw).strip().lower() if p_sub_raw else None

        if p_sub is not None:
            if sub_alvo and p_sub == sub_alvo:
                return perfil
        else:
            if match_geral is None:
                match_geral = perfil

    return match_geral


# =============================================================================
# ANTI-DUPLICIDADE DE DESPESAS NA CATEGORIA ÂNCORA
# =============================================================================

def detectar_duplicidade_despesa_ancora(
    novas_despesas: Optional[list[dict[str, Any]]],
    despesas_existentes_dia: Optional[list[dict[str, Any]]],
    *,
    tolerancia_valor: float = 0.01,
) -> dict[str, Any]:
    """
    Verifica se as novas despesas informadas no Fechamento do Dia colidem com
    despesas já registradas na categoria âncora na mesma data.

    Dispara alerta claro quando:
      1. `mesmo_valor`: já existe despesa com mesmo valor (dentro de `tolerancia_valor`) na data.
      2. `categoria_ancora_no_dia`: já existe ao menos um lançamento na categoria âncora no mesmo dia.
    """
    existentes = [d for d in (despesas_existentes_dia or []) if isinstance(d, dict)]
    novas = [d for d in (novas_despesas or []) if isinstance(d, dict)]

    total_existentes = round(sum(_to_float(d.get("valor"), 0.0) for d in existentes), 2)
    alertas: list[dict[str, Any]] = []
    nivel = "nenhum"

    if not existentes or not novas:
        return {
            "tem_alerta": False,
            "nivel": "nenhum",
            "alertas": [],
            "resumo_mensagem": "",
            "qtd_existentes_dia": len(existentes),
            "total_existentes_dia": total_existentes,
        }

    for nova in novas:
        val_novo = round(_to_float(nova.get("valor"), 0.0), 2)
        if val_novo <= 0:
            continue
        desc_nova = str(nova.get("descricao") or "").strip()

        mesmos_valores = [
            e for e in existentes
            if abs(_to_float(e.get("valor"), 0.0) - val_novo) <= tolerancia_valor
        ]
        if mesmos_valores:
            nivel = "alto"
            nomes_ex = ", ".join(
                str(e.get("descricao") or "Despesa sem descrição").strip()
                for e in mesmos_valores[:3]
            )
            msg = (
                f"Possível duplicidade: já existe lançamento de R$ {val_novo:.2f} "
                f"nesta data ({nomes_ex}). Confirme para não contar em dobro."
            )
            alertas.append({
                "tipo": "mesmo_valor",
                "mensagem": msg,
                "valor": val_novo,
                "descricao": desc_nova,
                "existentes": mesmos_valores,
            })
        else:
            if nivel == "nenhum":
                nivel = "atencao"
            msg = (
                f"Atenção: já existem {len(existentes)} lançamento(s) na categoria âncora "
                f"nesta data (total R$ {total_existentes:.2f}). Verifique se "
                f"'{desc_nova or f'R$ {val_novo:.2f}'}' ainda não foi lançado."
            )
            alertas.append({
                "tipo": "categoria_ancora_no_dia",
                "mensagem": msg,
                "valor": val_novo,
                "descricao": desc_nova,
                "existentes": existentes,
            })

    resumo_mensagem = " | ".join(a["mensagem"] for a in alertas) if alertas else ""
    return {
        "tem_alerta": len(alertas) > 0,
        "nivel": nivel,
        "alertas": alertas,
        "resumo_mensagem": resumo_mensagem,
        "qtd_existentes_dia": len(existentes),
        "total_existentes_dia": total_existentes,
    }


def verificar_duplicidade_despesa_unica(
    valor: float,
    descricao: str,
    despesas_existentes_dia: Optional[list[dict[str, Any]]],
    *,
    tolerancia_valor: float = 0.01,
) -> dict[str, Any]:
    """Atalho para verificar uma única despesa contra as despesas existentes do dia."""
    return detectar_duplicidade_despesa_ancora(
        [{"valor": valor, "descricao": descricao}],
        despesas_existentes_dia,
        tolerancia_valor=tolerancia_valor,
    )


# =============================================================================
# MONTAGEM CANÔNICA DE PAYLOADS DO FECHAMENTO DO DIA
# =============================================================================

def montar_payloads_fechamento_dia(
    perfil: dict[str, Any],
    data_trabalho: str,
    receitas: Optional[list[dict[str, Any]]] = None,
    novas_despesas: Optional[list[dict[str, Any]]] = None,
    metricas_extras: Optional[dict[str, Any]] = None,
    observacao: Optional[str] = None,
    fontes_por_id: Optional[dict[str, dict[str, Any]]] = None,
) -> dict[str, Any]:
    """
    Gera os payloads canônicos do Fechamento do Dia:
      - `fechamento_diario`: registro operacional em `trabalho_fechamentos_diarios`
      - `lancamentos_receita`: lançamentos de Receita respeitando Competência vs Caixa
      - `lancamentos_despesa`: lançamentos de Despesa operacional vinculados à âncora
      - `resumo_preview`: totais imediatos (bruto, recebido, pendente, novas despesas, lucro parcial)
    """
    if not isinstance(perfil, dict) or not perfil.get("id"):
        raise ValueError("Perfil de Trabalho inválido.")
    if not perfil.get("categoria_ancora_id"):
        raise ValueError("Perfil de Trabalho sem categoria âncora configurada.")

    data_iso = normalizar_data_iso(data_trabalho)
    perfil_id = str(perfil["id"])
    membro_id = str(perfil.get("membro_id") or "")
    cat_ancora = str(perfil["categoria_ancora_id"])
    subcat_ancora = str(perfil["subcategoria_ancora_id"]) if perfil.get("subcategoria_ancora_id") else None
    conta_padrao_perfil = str(perfil["conta_padrao_id"]) if perfil.get("conta_padrao_id") else None
    nome_perfil = str(perfil.get("nome") or "Trabalho").strip()
    fontes_map = fontes_por_id or {}

    lancamentos_receita: list[dict[str, Any]] = []
    receita_recebida = 0.0
    receita_pendente = 0.0

    for rec in (receitas or []):
        if not isinstance(rec, dict):
            continue
        valor = round(_to_float(rec.get("valor"), 0.0), 2)
        if valor <= 0:
            continue

        fonte_id = str(rec["fonte_trabalho_id"]) if rec.get("fonte_trabalho_id") else None
        fonte = fontes_map.get(fonte_id, {}) if fonte_id else {}
        fonte_nome = str(rec.get("fonte_nome") or fonte.get("nome") or "").strip()

        status = normalizar_status_receita(rec.get("status"))
        prazo_dias = int(rec.get("prazo_repasse_dias") if rec.get("prazo_repasse_dias") is not None else (fonte.get("prazo_repasse_dias") or 0))
        data_repasse_inf = rec.get("data_repasse_prevista") or rec.get("data_prevista")

        if status == "Pendente":
            data_lancamento = calcular_data_repasse_prevista(data_iso, prazo_dias, data_repasse_inf)
            receita_pendente += valor
        else:
            data_lancamento = data_iso
            receita_recebida += valor

        conta_id = (
            str(rec["conta_id"]) if rec.get("conta_id")
            else (str(fonte["conta_padrao_id"]) if fonte.get("conta_padrao_id") else conta_padrao_perfil)
        )

        desc_default = f"Fechamento {nome_perfil}" + (f" ({fonte_nome})" if fonte_nome else "")
        descricao = str(rec.get("descricao") or desc_default).strip()

        payload_rec: dict[str, Any] = {
            "tipo": "Receita",
            "subtipo": "Receita",
            "descricao": descricao,
            "valor": valor,
            "data": data_lancamento,
            "data_trabalho": data_iso,
            "status": status,
            "forma_movimentacao": str(rec.get("forma_movimentacao") or "Pix").strip(),
            "conta_id": conta_id,
            "categoria_id": cat_ancora,
            "subcategoria_id": str(rec["subcategoria_id"]) if rec.get("subcategoria_id") else subcat_ancora,
            "regra": None,
            "pote_id": None,
            "membro_id": membro_id or None,
            "perfil_trabalho_id": perfil_id,
            "fonte_trabalho_id": fonte_id,
            "fonte_importacao": "manual",
        }
        lancamentos_receita.append(payload_rec)

    lancamentos_despesa: list[dict[str, Any]] = []
    novas_despesas_total = 0.0

    for desp in (novas_despesas or []):
        if not isinstance(desp, dict):
            continue
        valor = round(_to_float(desp.get("valor"), 0.0), 2)
        if valor <= 0:
            continue

        forma = str(desp.get("forma_movimentacao") or "Pix").strip()
        if forma == "Crédito":
            status_desp = "Pendente"
        else:
            status_desp = normalizar_status_receita(desp.get("status") or "Pago")

        conta_id = (
            None if forma == "Crédito"
            else (str(desp["conta_id"]) if desp.get("conta_id") else conta_padrao_perfil)
        )
        cartao_id = str(desp["cartao_id"]) if (forma == "Crédito" and desp.get("cartao_id")) else None
        caixinha_id = str(desp["caixinha_id"]) if (forma == "Caixinha" and desp.get("caixinha_id")) else None

        descricao = str(desp.get("descricao") or f"Despesa {nome_perfil}").strip()
        payload_desp: dict[str, Any] = {
            "tipo": "Despesa",
            "subtipo": "Consumo Caixinha" if caixinha_id else "Despesa",
            "descricao": descricao,
            "valor": valor,
            "data": data_iso,
            "data_trabalho": data_iso,
            "status": status_desp,
            "forma_movimentacao": forma,
            "conta_id": conta_id,
            "cartao_id": cartao_id,
            "caixinha_id": caixinha_id,
            "categoria_id": str(desp.get("categoria_id") or cat_ancora),
            "subcategoria_id": str(desp["subcategoria_id"]) if desp.get("subcategoria_id") else subcat_ancora,
            "pote_id": str(desp["pote_id"]) if desp.get("pote_id") else None,
            "regra": str(desp.get("regra") or "Essencial").strip(),
            "membro_id": membro_id or None,
            "perfil_trabalho_id": perfil_id,
            "fonte_importacao": "manual",
        }
        if caixinha_id:
            payload_desp["subtipo"] = "Consumo Caixinha"
        lancamentos_despesa.append(payload_desp)
        novas_despesas_total += valor

    extras_in = metricas_extras if isinstance(metricas_extras, dict) else {}
    fechamento_diario: dict[str, Any] = {
        "perfil_trabalho_id": perfil_id,
        "membro_id": membro_id or None,
        "data_trabalho": data_iso,
        "km_rodados": _to_float_opt(extras_in.get("km_rodados")),
        "horas_trabalhadas": _to_float_opt(extras_in.get("horas_trabalhadas")),
        "qtd_corridas": _to_int_opt(extras_in.get("qtd_corridas")),
        "combustivel_litros": _to_float_opt(extras_in.get("combustivel_litros")),
        "observacao": str(observacao).strip() if observacao is not None and str(observacao).strip() else None,
    }

    receita_bruta = round(receita_recebida + receita_pendente, 2)
    novas_despesas_total = round(novas_despesas_total, 2)
    lucro_parcial = round(receita_bruta - novas_despesas_total, 2)

    return {
        "fechamento_diario": fechamento_diario,
        "lancamentos_receita": lancamentos_receita,
        "lancamentos_despesa": lancamentos_despesa,
        "resumo_preview": {
            "receita_bruta": receita_bruta,
            "receita_recebida": round(receita_recebida, 2),
            "receita_pendente": round(receita_pendente, 2),
            "novas_despesas_total": novas_despesas_total,
            "lucro_parcial": lucro_parcial,
        },
    }


# =============================================================================
# MOTOR DE MÉTRICAS MODULARES E LUCRO REAL (+/-)
# =============================================================================

def calcular_metricas_trabalho(
    receita_bruta: float,
    despesas_operacionais: float,
    *,
    campos_extras_config: Optional[dict[str, Any]] = None,
    km_rodados: Optional[float] = None,
    horas_trabalhadas: Optional[float] = None,
    qtd_corridas: Optional[int] = None,
    combustivel_litros: Optional[float] = None,
    gasto_combustivel: Optional[float] = None,
    dias_trabalhados: int = 1,
    dias_periodo: int = 1,
    km_acumulado_manutencao: Optional[float] = None,
    receita_recebida: Optional[float] = None,
    receita_pendente: Optional[float] = None,
) -> dict[str, Any]:
    """
    Calcula KPIs financeiros (incluindo Dia Negativo honesto) e métricas extras
    modulares. Respeita os toggles ativos em `campos_extras_config` sem apagar
    nem descartar os valores históricos armazenados.
    """
    cfg = normalizar_campos_extras_config(campos_extras_config)
    modulos_ativos = listar_modulos_extras_ativos(cfg)

    rec_bruta = round(max(0.0, _to_float(receita_bruta, 0.0)), 2)
    desp = round(max(0.0, _to_float(despesas_operacionais, 0.0)), 2)

    if receita_recebida is None and receita_pendente is None:
        rec_recebida = rec_bruta
        rec_pendente = 0.0
    else:
        rec_recebida = round(max(0.0, _to_float(receita_recebida, 0.0)), 2)
        rec_pendente = round(max(0.0, _to_float(receita_pendente, 0.0)), 2)
        if rec_bruta == 0.0 and (rec_recebida > 0.0 or rec_pendente > 0.0):
            rec_bruta = round(rec_recebida + rec_pendente, 2)

    lucro = round(rec_bruta - desp, 2)
    margem_pct = round((lucro / rec_bruta) * 100.0, 2) if rec_bruta > 0 else 0.0

    km = _to_float(km_rodados, 0.0) if km_rodados is not None else 0.0
    horas = _to_float(horas_trabalhadas, 0.0) if horas_trabalhadas is not None else 0.0
    corridas = max(0, int(qtd_corridas or 0)) if qtd_corridas is not None else 0
    litros = _to_float(combustivel_litros, 0.0) if combustivel_litros is not None else 0.0
    gasto_comb = _to_float(gasto_combustivel, 0.0) if gasto_combustivel is not None else 0.0

    historico = {
        "km_rodados": round(km, 2),
        "horas_trabalhadas": round(horas, 2),
        "qtd_corridas": corridas,
        "combustivel_litros": round(litros, 2),
    }

    extras: dict[str, Any] = {}

    # 1. KM Rodados -> R$/KM bruto e líquido
    if cfg["km_rodados"]:
        extras["km_rodados"] = {
            "ativo": True,
            "km_rodados": round(km, 2),
            "r_por_km_bruto": round(rec_bruta / km, 2) if km > 0 else 0.0,
            "r_por_km_liquido": round(lucro / km, 2) if km > 0 else 0.0,
        }

    # 2. Horas Trabalhadas -> R$/h e R$/min
    if cfg["horas_trabalhadas"]:
        minutos = horas * 60.0
        r_hora_bruto = round(rec_bruta / horas, 2) if horas > 0 else 0.0
        r_hora_liq = round(lucro / horas, 2) if horas > 0 else 0.0
        r_min_bruto = round(rec_bruta / minutos, 4) if minutos > 0 else 0.0
        r_min_liq = round(lucro / minutos, 4) if minutos > 0 else 0.0
        extras["horas_trabalhadas"] = {
            "ativo": True,
            "horas_trabalhadas": round(horas, 2),
            "r_por_hora": r_hora_liq,
            "r_por_hora_bruto": r_hora_bruto,
            "r_por_hora_liquido": r_hora_liq,
            "r_por_minuto": r_min_liq,
            "r_por_minuto_bruto": r_min_bruto,
            "r_por_minuto_liquido": r_min_liq,
        }

    # 3. Qtd Corridas -> Ticket Médio
    if cfg["qtd_corridas"]:
        extras["qtd_corridas"] = {
            "ativo": True,
            "qtd_corridas": corridas,
            "ticket_medio": round(rec_bruta / corridas, 2) if corridas > 0 else 0.0,
            "lucro_por_corrida": round(lucro / corridas, 2) if corridas > 0 else 0.0,
        }

    # 4. Meta Diária -> % progresso
    if cfg["meta_diaria"]:
        meta_d = cfg["meta_diaria_valor"]
        base_dias = max(1, int(dias_trabalhados or 1))
        meta_alvo = round(meta_d * base_dias, 2)
        prog_d = round((rec_bruta / meta_alvo) * 100.0, 2) if meta_alvo > 0 else 0.0
        extras["meta_diaria"] = {
            "ativo": True,
            "meta_diaria_valor": meta_d,
            "meta_periodo_valor": meta_alvo,
            "progresso_pct": prog_d,
            "atingiu_meta": meta_alvo > 0 and rec_bruta >= meta_alvo,
        }

    # 5. Meta Semanal -> % progresso
    if cfg["meta_semanal"]:
        meta_s = cfg["meta_semanal_valor"]
        prog_s = round((rec_bruta / meta_s) * 100.0, 2) if meta_s > 0 else 0.0
        extras["meta_semanal"] = {
            "ativo": True,
            "meta_semanal_valor": meta_s,
            "progresso_pct": prog_s,
            "atingiu_meta": meta_s > 0 and rec_bruta >= meta_s,
        }

    # 6. Aluguel de Veículo -> rateio no período e lucro após aluguel
    if cfg["aluguel_veiculo"]:
        val_alug = cfg["aluguel_veiculo_valor"]
        per = cfg["aluguel_veiculo_periodicidade"]
        n_dias = max(1, int(dias_periodo or 1))
        if per == "diario":
            rateio = val_alug * n_dias
        elif per == "mensal":
            rateio = (val_alug / 30.0) * n_dias
        else:  # semanal
            rateio = (val_alug / 7.0) * n_dias
        rateio = round(rateio, 2)
        extras["aluguel_veiculo"] = {
            "ativo": True,
            "valor": val_alug,
            "periodicidade": per,
            "rateado_periodo": rateio,
            "lucro_apos_aluguel": round(lucro - rateio, 2),
        }

    # 7. Manutenção por KM -> alerta troca de óleo/manutenção + reserva
    if cfg["manutencao_km"]:
        intervalo = cfg["manutencao_intervalo_km"]
        ultimo_km = cfg["manutencao_ultimo_km"]
        custo_km = cfg["manutencao_custo_por_km"]
        km_ref = _to_float(km_acumulado_manutencao, km) if km_acumulado_manutencao is not None else km
        km_desde = round(max(0.0, km_ref - ultimo_km) if ultimo_km > 0 and km_ref >= ultimo_km else km_ref, 2)
        km_restantes = round(intervalo - km_desde, 2) if intervalo > 0 else 0.0
        prog_manut = round((km_desde / intervalo) * 100.0, 2) if intervalo > 0 else 0.0
        alerta_manut = intervalo > 0 and (km_restantes <= 0 or prog_manut >= 90.0)
        reserva = round(km * custo_km, 2) if custo_km > 0 and km > 0 else 0.0
        extras["manutencao_km"] = {
            "ativo": True,
            "intervalo_km": intervalo,
            "km_desde_ultima": km_desde,
            "km_restantes": max(0.0, km_restantes),
            "progresso_pct": prog_manut,
            "alerta_manutencao": alerta_manut,
            "reserva_manutencao_km": reserva,
        }

    # 8. Consumo KM/L -> KM/L e custo combustível/KM
    if cfg["consumo_kml"]:
        kml = round(km / litros, 2) if (km > 0 and litros > 0) else 0.0
        if gasto_comb > 0 and km > 0:
            custo_comb_km = round(gasto_comb / km, 4)
        elif kml > 0 and cfg["preco_litro_referencia"] > 0:
            custo_comb_km = round(cfg["preco_litro_referencia"] / kml, 4)
        else:
            custo_comb_km = 0.0
        extras["consumo_kml"] = {
            "ativo": True,
            "km_rodados": round(km, 2),
            "combustivel_litros": round(litros, 2),
            "consumo_kml": kml,
            "custo_combustivel_por_km": custo_comb_km,
        }

    return {
        "receita_bruta": rec_bruta,
        "receita_recebida": rec_recebida,
        "receita_pendente": rec_pendente,
        "despesas_operacionais": desp,
        "lucro_liquido": lucro,
        "dia_negativo": lucro < 0,
        "margem_liquida_pct": margem_pct,
        "modulos_ativos": modulos_ativos,
        "historico": historico,
        "extras": extras,
    }


# =============================================================================
# AGREGADORES PUROS (PAINEL DO PERÍODO E RESUMO DO DASHBOARD)
# =============================================================================

def _eh_despesa_operacional_trabalho(lanc: dict[str, Any]) -> bool:
    """
    No Painel de Trabalho:
      - Despesas normais e "Consumo Caixinha" (DemBox) SÃO despesas operacionais reais.
      - "Provisionamento" de caixinha é EXCLUÍDO para evitar dupla contagem.
    """
    if str(lanc.get("tipo") or "").strip() != "Despesa":
        return False
    subtipo = str(lanc.get("subtipo") or "").strip().lower()
    if subtipo == "provisionamento":
        return False
    return True


def agregar_painel_trabalho_local(
    perfil: dict[str, Any],
    lancamentos: list[dict[str, Any]],
    fechamentos: list[dict[str, Any]],
    data_inicio: str,
    data_fim: str,
    fontes: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """
    Agrega o Painel do Trabalhador para um período `[data_inicio, data_fim]`
    em Python puro usando competência operacional (`COALESCE(data_trabalho, data)`).
    """
    di = normalizar_data_iso(data_inicio)
    df = normalizar_data_iso(data_fim)
    dt_ini = date.fromisoformat(di)
    dt_fim = date.fromisoformat(df)
    dias_periodo = max(1, (dt_fim - dt_ini).days + 1)

    perfil_id = str(perfil.get("id") or "")
    fontes_map = {str(f["id"]): f for f in (fontes or []) if isinstance(f, dict) and f.get("id")}

    rec_recebida = 0.0
    rec_pendente = 0.0
    desp_total = 0.0
    por_fonte_acc: dict[str, dict[str, Any]] = {}
    por_subcat_acc: dict[str, dict[str, Any]] = {}
    repasses_pendentes: list[dict[str, Any]] = []
    dias_acc: dict[str, dict[str, Any]] = {}

    for lanc in (lancamentos or []):
        if not isinstance(lanc, dict):
            continue
        if perfil_id and str(lanc.get("perfil_trabalho_id") or "") != perfil_id:
            continue

        data_comp_raw = lanc.get("data_trabalho") or lanc.get("data")
        if not data_comp_raw:
            continue
        try:
            data_comp = normalizar_data_iso(data_comp_raw)
        except ValueError:
            continue

        if not (di <= data_comp <= df):
            continue

        tipo = str(lanc.get("tipo") or "").strip()
        valor = round(_to_float(lanc.get("valor"), 0.0), 2)
        if valor <= 0:
            continue

        dia_slot = dias_acc.setdefault(
            data_comp,
            {
                "data": data_comp,
                "receita_bruta": 0.0,
                "receita_recebida": 0.0,
                "receita_pendente": 0.0,
                "despesas": 0.0,
                "lucro": 0.0,
                "tem_repasse_pendente": False,
            },
        )

        if tipo == "Receita":
            status = normalizar_status_receita(lanc.get("status"))
            if status == "Pendente":
                rec_pendente += valor
                dia_slot["receita_pendente"] = round(dia_slot["receita_pendente"] + valor, 2)
                dia_slot["tem_repasse_pendente"] = True
                fid = str(lanc.get("fonte_trabalho_id") or "")
                repasses_pendentes.append({
                    "lancamento_id": lanc.get("id"),
                    "descricao": lanc.get("descricao"),
                    "valor": valor,
                    "data_trabalho": data_comp,
                    "data_repasse_prevista": normalizar_data_iso(lanc.get("data") or data_comp),
                    "fonte_trabalho_id": fid or None,
                    "fonte_nome": (fontes_map.get(fid) or {}).get("nome") or lanc.get("fonte_nome") or "Sem fonte",
                    "conta_id": lanc.get("conta_id"),
                })
            else:
                rec_recebida += valor
                dia_slot["receita_recebida"] = round(dia_slot["receita_recebida"] + valor, 2)
            dia_slot["receita_bruta"] = round(dia_slot["receita_bruta"] + valor, 2)

            fid = str(lanc.get("fonte_trabalho_id") or "__sem_fonte__")
            f_info = fontes_map.get(fid) or {}
            f_slot = por_fonte_acc.setdefault(
                fid,
                {
                    "fonte_trabalho_id": None if fid == "__sem_fonte__" else fid,
                    "nome": f_info.get("nome") or lanc.get("fonte_nome") or "Outras fontes",
                    "cor": f_info.get("cor"),
                    "receita_bruta": 0.0,
                    "receita_recebida": 0.0,
                    "receita_pendente": 0.0,
                    "qtd_lancamentos": 0,
                },
            )
            f_slot["receita_bruta"] = round(f_slot["receita_bruta"] + valor, 2)
            if status == "Pendente":
                f_slot["receita_pendente"] = round(f_slot["receita_pendente"] + valor, 2)
            else:
                f_slot["receita_recebida"] = round(f_slot["receita_recebida"] + valor, 2)
            f_slot["qtd_lancamentos"] += 1

        elif _eh_despesa_operacional_trabalho(lanc):
            desp_total += valor
            dia_slot["despesas"] = round(dia_slot["despesas"] + valor, 2)

            sub_id = str(lanc.get("subcategoria_id") or "__sem_sub__")
            sub_rel = lanc.get("subcategorias") if isinstance(lanc.get("subcategorias"), dict) else {}
            sub_nome = lanc.get("subcategoria_nome") or sub_rel.get("nome") or "Geral"
            s_slot = por_subcat_acc.setdefault(
                sub_id,
                {
                    "subcategoria_id": None if sub_id == "__sem_sub__" else sub_id,
                    "nome": sub_nome,
                    "total": 0.0,
                    "qtd_lancamentos": 0,
                },
            )
            s_slot["total"] = round(s_slot["total"] + valor, 2)
            s_slot["qtd_lancamentos"] += 1

    # Agrega métricas extras históricas dos fechamentos no período
    total_km = 0.0
    total_horas = 0.0
    total_corridas = 0
    total_litros = 0.0
    dias_com_fechamento: set[str] = set()

    for fech in (fechamentos or []):
        if not isinstance(fech, dict):
            continue
        if perfil_id and str(fech.get("perfil_trabalho_id") or "") != perfil_id:
            continue
        d_raw = fech.get("data_trabalho")
        if not d_raw:
            continue
        try:
            d_iso = normalizar_data_iso(d_raw)
        except ValueError:
            continue
        if not (di <= d_iso <= df):
            continue
        dias_com_fechamento.add(d_iso)
        total_km += _to_float(fech.get("km_rodados"), 0.0)
        total_horas += _to_float(fech.get("horas_trabalhadas"), 0.0)
        total_corridas += max(0, int(fech.get("qtd_corridas") or 0))
        total_litros += _to_float(fech.get("combustivel_litros"), 0.0)

    serie_diaria: list[dict[str, Any]] = []
    for d_iso in sorted(dias_acc.keys()):
        slot = dias_acc[d_iso]
        slot["lucro"] = round(slot["receita_bruta"] - slot["despesas"], 2)
        slot["dia_negativo"] = slot["lucro"] < 0
        serie_diaria.append(slot)

    dias_trabalhados = max(len(dias_acc), len(dias_com_fechamento), 1)
    rec_bruta = round(rec_recebida + rec_pendente, 2)
    desp_total = round(desp_total, 2)

    metricas = calcular_metricas_trabalho(
        receita_bruta=rec_bruta,
        despesas_operacionais=desp_total,
        campos_extras_config=perfil.get("campos_extras_config"),
        km_rodados=total_km,
        horas_trabalhadas=total_horas,
        qtd_corridas=total_corridas,
        combustivel_litros=total_litros,
        dias_trabalhados=dias_trabalhados,
        dias_periodo=dias_periodo,
        receita_recebida=rec_recebida,
        receita_pendente=rec_pendente,
    )

    por_fonte = sorted(por_fonte_acc.values(), key=lambda x: x["receita_bruta"], reverse=True)
    por_subcategoria = sorted(por_subcat_acc.values(), key=lambda x: x["total"], reverse=True)
    repasses_pendentes.sort(key=lambda x: x["data_repasse_prevista"])

    return {
        "perfil": perfil,
        "periodo": {"data_inicio": di, "data_fim": df, "dias_periodo": dias_periodo},
        "kpis": {
            "receita_bruta": metricas["receita_bruta"],
            "receita_recebida": metricas["receita_recebida"],
            "receita_pendente": metricas["receita_pendente"],
            "despesas_operacionais": metricas["despesas_operacionais"],
            "lucro_liquido": metricas["lucro_liquido"],
            "dia_negativo": metricas["dia_negativo"],
            "margem_liquida_pct": metricas["margem_liquida_pct"],
            "dias_trabalhados": len(set(dias_acc.keys()) | dias_com_fechamento),
        },
        "metricas_extras": metricas["extras"],
        "modulos_ativos": metricas["modulos_ativos"],
        "historico_extras": metricas["historico"],
        "por_fonte": por_fonte,
        "por_subcategoria": por_subcategoria,
        "repasses_pendentes": repasses_pendentes,
        "serie_diaria": serie_diaria,
    }


def montar_resumo_trabalho_dashboard_local(
    perfis_ativos: Optional[list[dict[str, Any]]],
    lancamentos: Optional[list[dict[str, Any]]],
    data_inicio: str,
    data_fim: str,
) -> dict[str, Any]:
    """
    Monta o resumo leve para o Card Discreto no Dashboard.
    Isolamento CLT: quando não há perfis de trabalho ativos, retorna
    `tem_perfis = False` e lista vazia.
    """
    ativos = [p for p in (perfis_ativos or []) if isinstance(p, dict) and p.get("ativo") is not False]
    if not ativos:
        return {
            "tem_perfis": False,
            "perfis": [],
            "total_receita": 0.0,
            "total_despesa": 0.0,
            "total_lucro": 0.0,
            "total_pendente": 0.0,
        }

    di = normalizar_data_iso(data_inicio)
    df = normalizar_data_iso(data_fim)
    resumo_perfis: list[dict[str, Any]] = []
    tot_rec = 0.0
    tot_desp = 0.0
    tot_pend = 0.0

    for perfil in ativos:
        painel = agregar_painel_trabalho_local(perfil, lancamentos or [], [], di, df)
        k = painel["kpis"]
        tot_rec += k["receita_bruta"]
        tot_desp += k["despesas_operacionais"]
        tot_pend += k["receita_pendente"]
        resumo_perfis.append({
            "id": perfil.get("id"),
            "nome": perfil.get("nome"),
            "tipo": perfil.get("tipo"),
            "cor": perfil.get("cor"),
            "icone": perfil.get("icone"),
            "membro_id": perfil.get("membro_id"),
            "receita_bruta": k["receita_bruta"],
            "receita_recebida": k["receita_recebida"],
            "receita_pendente": k["receita_pendente"],
            "despesas_operacionais": k["despesas_operacionais"],
            "lucro_liquido": k["lucro_liquido"],
            "dia_negativo": k["dia_negativo"],
        })

    return {
        "tem_perfis": True,
        "perfis": resumo_perfis,
        "total_receita": round(tot_rec, 2),
        "total_despesa": round(tot_desp, 2),
        "total_lucro": round(tot_rec - tot_desp, 2),
        "total_pendente": round(tot_pend, 2),
    }
