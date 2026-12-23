"""
=============================================================================
DemBase v3 — core/potes.py
Motor Dinâmico dos 6 POTES financeiros, Destinação do Caixa Livre,
GPS de Aportes (Anti-Negativo) e Radar de Renda Extra (lógica pura).

  * Novo Motor Dinâmico dos 6 Potes (Modos Inteligentes por Pote):
    1. Contas Fixas (pos 1): Auto-Ajustável (Zero Retenção) — acompanha o total
       real do mês (Pago + Pendente/Fatura). Manual opcional no modal.
    2. Dia a Dia (pos 2): Base Mês Anterior (Com Colchão) — inicia com o gasto
       real do mês anterior (fallback média 3m ou editável) e retém sobra.
    3. Metas (pos 3) e Evolução (pos 5): Auto-Ajustáveis (Zero Retenção).
    4. Prazeres (pos 4) & Liberdade (pos 6): Divisão Dinâmica da Sobra do Mês
       pelo slider '% Guardar'.
       REGRA DE ISOLAMENTO ABSOLUTO: se Prazeres estourar o teto do mês,
       NENHUM outro pote (especialmente Liberdade) é descontado ou recalculado.
    5. Blindagem contra Sobra Falsa (Teto Seguro / Pior Dia).
=============================================================================
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from typing import Iterable, Any

# =============================================================================
# CONSTANTES
# =============================================================================
QTD_POTES = 6
TOTAL_PERCENTUAL = Decimal("100")
CENTAVO = Decimal("0.01")
NOME_MAX = 40
PISO_CUSTOS_FIXOS_PADRAO = Decimal("1150.00")

POTES_PADRAO = [
    {"posicao": 1, "nome": "Contas Fixas", "percentual": Decimal("35"), "cor": "#007AFF"},
    {"posicao": 2, "nome": "Dia a Dia",    "percentual": Decimal("15"), "cor": "#FF69B4"},
    {"posicao": 3, "nome": "Metas",        "percentual": Decimal("10"), "cor": "#800080"},
    {"posicao": 4, "nome": "Prazeres",     "percentual": Decimal("20"), "cor": "#FF7A00"},
    {"posicao": 5, "nome": "Evolução",     "percentual": Decimal("5"),  "cor": "#FFD60A"},
    {"posicao": 6, "nome": "Liberdade",    "percentual": Decimal("15"), "cor": "#6C5CE7"},
]

REGRAS_VALIDAS = {"Essencial", "Estilo de Vida", "Investimento"}

REGRA_POR_POSICAO = {
    1: "Essencial",       # Contas Fixas
    2: "Essencial",       # Dia a Dia
    3: "Investimento",    # Metas
    4: "Estilo de Vida",  # Prazeres
    5: "Investimento",    # Evolução
    6: "Investimento",    # Liberdade
}

REGRA_POR_ID = {
    "2df4dd2f-4353-42cc-a5c9-8983085a5301": "Essencial",       # Contas Fixas
    "da6e1d2b-c611-481d-b48d-065cc5d584b4": "Essencial",       # Dia a Dia
    "986da9e8-3042-4562-b1df-c1f5cf0138b9": "Investimento",    # Metas
    "c82b0736-fb01-419f-8155-923ebfec82b2": "Estilo de Vida",  # Prazeres
    "1f1f7449-d985-4c2a-b807-0570a5526614": "Investimento",    # Evolução
    "34a47be1-9879-46bd-96b1-4082703bf388": "Investimento",    # Liberdade
}


def _regra_por_nome(nome: str) -> str:
    n = (nome or "").lower().strip()
    if any(k in n for k in ("fix", "dia a dia", "confort", "semi", "essenc", "morad", "aliment", "saud", "transp")):
        return "Essencial"
    if any(k in n for k in ("prazer", "estilo", "lazer", "vida", "desejo", "restaur", "divers", "livre")):
        return "Estilo de Vida"
    if any(k in n for k in ("meta", "evolu", "conhec", "estud", "liberdad", "invest", "poupanc", "futuro", "reserva", "educac")):
        return "Investimento"
    return "Essencial"


def obter_regra_pote(pote_ref: str | int | None, potes: list | None = None) -> str:
    """
    Retorna o valor válido do enum regra_financeira ('Essencial', 'Estilo de Vida', 'Investimento')
    a partir de um pote_id (UUID), posição (1-6), nome do pote ou da própria regra já existente.
    Garante que NUNCA um UUID ou string inválida seja gravado na coluna `regra`.
    """
    if not pote_ref:
        return "Essencial"

    texto = str(pote_ref).strip()
    if texto in REGRAS_VALIDAS:
        return texto

    # Se já é um ID canônico padrão
    if texto.lower() in REGRA_POR_ID:
        return REGRA_POR_ID[texto.lower()]

    # Se uma lista de potes foi informada (ou cache), busca correspondência por id, posição ou nome
    if potes:
        for p in potes:
            pid = str(getattr(p, "id", None) or (p.get("id") if isinstance(p, dict) else "") or "")
            pos = getattr(p, "posicao", None) or (p.get("posicao") if isinstance(p, dict) else None)
            pnome = str(getattr(p, "nome", None) or (p.get("nome") if isinstance(p, dict) else "") or "")
            if pid and pid.lower() == texto.lower():
                if pos is not None:
                    try:
                        pos_int = int(pos)
                        if pos_int in REGRA_POR_POSICAO:
                            return REGRA_POR_POSICAO[pos_int]
                    except (ValueError, TypeError):
                        pass
                return _regra_por_nome(pnome)
            if pnome and pnome.lower() == texto.lower():
                if pos is not None:
                    try:
                        pos_int = int(pos)
                        if pos_int in REGRA_POR_POSICAO:
                            return REGRA_POR_POSICAO[pos_int]
                    except (ValueError, TypeError):
                        pass
                return _regra_por_nome(pnome)
            if pos is not None and str(pos) == texto:
                try:
                    return REGRA_POR_POSICAO.get(int(pos), "Essencial")
                except (ValueError, TypeError):
                    pass

    return _regra_por_nome(texto)


# =============================================================================
# REGRA DE OURO: IDENTIFICAÇÃO DO POTE 6 (INVESTIMENTO/APORTE) POR posicao == 6
# =============================================================================
_MESES_ABREV_PT = ("", "Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez")
_MESES_NOMES_PT = (
    "", "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
)


def obter_posicao_pote(pote_ref: Any, potes: Iterable | None = None) -> int | None:
    """Resolve a posição numérica (1..6) de um pote a partir do objeto, dict, posição ou UUID."""
    if pote_ref is None:
        return None
    if isinstance(pote_ref, int) and not isinstance(pote_ref, bool):
        return pote_ref if 1 <= pote_ref <= 6 else None
    if isinstance(pote_ref, dict):
        pos = pote_ref.get("posicao")
        if pos is not None:
            try:
                return int(pos)
            except (TypeError, ValueError):
                pass
        pote_ref = pote_ref.get("id")
    elif hasattr(pote_ref, "posicao"):
        try:
            return int(getattr(pote_ref, "posicao"))
        except (TypeError, ValueError):
            pass

    ref_str = str(pote_ref or "").strip().lower()
    if not ref_str:
        return None
    if ref_str.isdigit():
        val = int(ref_str)
        return val if 1 <= val <= 6 else None

    if potes:
        for p in potes:
            pid = str(getattr(p, "id", None) or (p.get("id") if isinstance(p, dict) else "") or "").strip().lower()
            if pid and pid == ref_str:
                pos = getattr(p, "posicao", None) if not isinstance(p, dict) else p.get("posicao")
                if pos is not None:
                    try:
                        return int(pos)
                    except (TypeError, ValueError):
                        return None
    return None


def eh_pote_investimento(pote_ref: Any, potes: Iterable | None = None) -> bool:
    """
    Regra de Ouro: identifica o pote de investimento EXCLUSIVAMENTE por `posicao == 6`
    (NUNCA comparando strings fixas como 'Liberdade').
    """
    return obter_posicao_pote(pote_ref, potes) == 6


def obter_pote_investimento(potes: Iterable | None) -> Any | None:
    """Retorna o pote de `posicao == 6` na lista fornecida (NUNCA por nome fixo)."""
    if not potes:
        return None
    for p in potes:
        pos = getattr(p, "posicao", None) if not isinstance(p, dict) else p.get("posicao")
        try:
            if pos is not None and int(pos) == 6:
                return p
        except (TypeError, ValueError):
            continue
    return None


def eh_lancamento_investimento(lanc: dict | None, potes: Iterable | None = None) -> bool:
    """
    Identifica se um lançamento representa um aporte/investimento (Pote 6 ou subtipo nativo
    de investimento/aporte), sem depender do nome customizado do pote.
    """
    if not isinstance(lanc, dict):
        return False
    if lanc.get("neutro_caixinha"):
        return False
    tipo = str(lanc.get("tipo") or "").strip().lower()
    if tipo and not tipo.startswith("desp"):
        return False
    if lanc.get("eh_investimento") is True:
        return True
    pos_raw = lanc.get("pote_posicao")
    if pos_raw is not None:
        try:
            if int(pos_raw) == 6:
                return True
        except (TypeError, ValueError):
            pass
    subtipo = str(lanc.get("subtipo") or "").strip().lower()
    if subtipo in ("investimento", "aporte"):
        return True
    if lanc.get("pote_id") and potes:
        return eh_pote_investimento(lanc.get("pote_id"), potes)
    return False


def mes_anterior_de(ref_date: date) -> tuple[int, int]:
    """Retorna (ano, mes) do mês imediatamente anterior a `ref_date`."""
    if ref_date.month == 1:
        return ref_date.year - 1, 12
    return ref_date.year, ref_date.month - 1


def calcular_mes_competencia(
    data_lanc: date,
    modo: str,
    mes_custom: int | None = None,
    ano_custom: int | None = None,
) -> date | None:
    """
    Converte a escolha do seletor de competência em `competencia_mes` (date | None):
    - 'este_mes' -> None (padrão retrocompatível no banco = mesmo mês de `data`)
    - 'mes_anterior' -> 1º dia do mês anterior a `data_lanc`
    - 'outro_mes' -> 1º dia do (ano_custom, mes_custom); se coincidir com `data_lanc`, retorna None.
    """
    m = str(modo or "este_mes").strip().lower()
    if m == "mes_anterior":
        ano_a, mes_a = mes_anterior_de(data_lanc)
        return date(ano_a, mes_a, 1)
    if m == "outro_mes" and mes_custom and ano_custom:
        mc = max(1, min(12, int(mes_custom)))
        ac = int(ano_custom)
        if ac == data_lanc.year and mc == data_lanc.month:
            return None
        return date(ac, mc, 1)
    return None


def descrever_competencia_pote6(data_lanc: date, competencia_mes: date | None) -> str:
    """Micro-legenda humana de 1 linha explicando o efeito bancário vs. orçamentário."""
    dia_mm = f"{data_lanc.day:02d}/{data_lanc.month:02d}"
    mes_atual_lbl = f"{_MESES_ABREV_PT[data_lanc.month]}/{data_lanc.year}"
    if competencia_mes is None or (competencia_mes.year == data_lanc.year and competencia_mes.month == data_lanc.month):
        return f"Sai do banco em {dia_mm} e entra na sua meta de guardar de {mes_atual_lbl}."
    comp_lbl = f"{_MESES_ABREV_PT[competencia_mes.month]}/{competencia_mes.year}"
    ano_ant, mes_ant = mes_anterior_de(data_lanc)
    if competencia_mes.year == ano_ant and competencia_mes.month == mes_ant:
        return (
            f"Sai do banco em {dia_mm}, mas abate da sobra de {comp_lbl} — "
            f"sem consumir seu Caixa Livre nem a meta de {mes_atual_lbl}."
        )
    return (
        f"Sai do banco em {dia_mm}, mas entra na competência e na meta de guardar de {comp_lbl} "
        f"(sem afetar o Caixa Livre de {mes_atual_lbl})."
    )


# =============================================================================
# EXCEÇÕES / MODELOS
# =============================================================================
class ErroPotes(ValueError):
    """Erro de regra de negócio dos potes. `erros` guarda todas as mensagens."""

    def __init__(self, erros: list[str]):
        self.erros = erros
        super().__init__(" | ".join(erros))


@dataclass(frozen=True)
class Pote:
    id: str
    posicao: int
    nome: str
    percentual: Decimal
    cor: str = "#94A3B8"


# =============================================================================
# CONVERSÕES
# =============================================================================
def para_decimal(valor, default: Decimal | None = None) -> Decimal:
    """Converte int/float/str (aceita '1.234,56' e 'R$') para Decimal finito."""
    if isinstance(valor, bool):
        if default is not None:
            return default
        raise ErroPotes(["Valor numérico inválido."])
    if isinstance(valor, Decimal):
        if not valor.is_finite():
            if default is not None:
                return default
            raise ErroPotes(["Valor numérico deve ser finito."])
        return valor
    if valor is None:
        if default is not None:
            return default
        raise ErroPotes(["Valor numérico ausente."])
    if isinstance(valor, (int, float)):
        import math as _math
        if isinstance(valor, float) and not _math.isfinite(valor):
            if default is not None:
                return default
            raise ErroPotes(["Valor numérico deve ser finito."])
        return Decimal(str(valor))
    texto = str(valor).replace("R$", "").replace("%", "").strip()
    if not texto:
        if default is not None:
            return default
        raise ErroPotes(["Valor numérico vazio."])
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        dec = Decimal(texto)
        if not dec.is_finite():
            if default is not None:
                return default
            raise ErroPotes(["Valor numérico deve ser finito."])
        return dec
    except InvalidOperation:
        if default is not None:
            return default
        raise ErroPotes([f"Valor numérico inválido: '{valor}'."])


def potes_de_registros(registros: Iterable[dict]) -> list[Pote]:
    """Converte as linhas da tabela `potes` em objetos Pote ordenados."""
    potes = [
        Pote(
            id=str(r["id"]),
            posicao=int(r["posicao"]),
            nome=str(r["nome"]),
            percentual=para_decimal(r["percentual"]),
            cor=r.get("cor") or "#94A3B8",
        )
        for r in registros
    ]
    return sorted(potes, key=lambda p: p.posicao)


# =============================================================================
# VALIDAÇÃO
# =============================================================================
def soma_percentuais(percentuais: Iterable) -> Decimal:
    return sum((para_decimal(p, Decimal("0")) for p in percentuais), Decimal("0"))


def validar_configuracao(itens: list[dict]) -> list[str]:
    """
    Valida a configuração dos potes. Cada item: {"nome": str, "percentual": num}.
    Retorna a lista de erros (vazia = válida). Regras:
      - exatamente 6 potes; nomes preenchidos (<= 40) e únicos;
      - cada percentual entre 0 e 100;
      - soma dos percentuais estritamente igual a 100.
    """
    erros: list[str] = []

    if len(itens) != QTD_POTES:
        erros.append(f"São necessários exatamente {QTD_POTES} potes (recebidos: {len(itens)}).")

    nomes_vistos: set[str] = set()
    percentuais: list[Decimal] = []
    for item in itens:
        nome = str(item.get("nome", "")).strip()
        if not nome:
            erros.append("Todos os potes precisam de um nome.")
        elif len(nome) > NOME_MAX:
            erros.append(f"O nome '{nome[:12]}…' excede {NOME_MAX} caracteres.")
        elif nome.lower() in nomes_vistos:
            erros.append(f"Nome de pote duplicado: '{nome}'.")
        nomes_vistos.add(nome.lower())

        try:
            perc = para_decimal(item.get("percentual"))
        except ErroPotes:
            erros.append(f"Percentual inválido no pote '{nome or '?'}'.")
            continue
        if not perc.is_finite() or perc < 0 or perc > TOTAL_PERCENTUAL:
            erros.append(f"O percentual de '{nome or '?'}' deve estar entre 0 e 100.")
            continue
        percentuais.append(perc)

    soma = sum(percentuais, Decimal("0"))
    if abs(soma - TOTAL_PERCENTUAL) > Decimal("0.05"):
        erros.append(f"A soma dos percentuais deve ser exatamente 100% (atual: {soma.normalize():f}%).")

    return erros


def exigir_configuracao_valida(itens: list[dict]) -> None:
    erros = validar_configuracao(itens)
    if erros:
        raise ErroPotes(erros)


# =============================================================================
# DISTRIBUIÇÃO DE RECEITA
# =============================================================================
def distribuir_valor(valor_total, potes: list[Pote]) -> list[dict]:
    """
    Distribui `valor_total` entre os potes proporcionalmente ao percentual,
    em centavos, pelo método do MAIOR RESTO (Hamilton). A soma das parcelas é
    sempre exatamente igual ao total (sem perda de centavos).

    Retorna: [{"pote_id", "percentual", "valor"}] na ordem dos potes.
    """
    total = para_decimal(valor_total).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    if total <= 0:
        raise ErroPotes(["O valor da receita deve ser maior que zero."])

    exigir_configuracao_valida([{"nome": p.nome, "percentual": p.percentual} for p in potes])

    total_centavos = int((total / CENTAVO).to_integral_value())

    # Parte inteira de centavos + resto fracionário de cada pote
    base: list[int] = []
    restos: list[Decimal] = []
    for p in potes:
        bruto = Decimal(total_centavos) * p.percentual / TOTAL_PERCENTUAL
        inteiro = int(bruto.to_integral_value(rounding="ROUND_FLOOR"))
        base.append(inteiro)
        restos.append(bruto - inteiro)

    sobra = total_centavos - sum(base)
    # Maior resto recebe +1 centavo; empate resolvido pela posição do pote
    ordem = sorted(range(len(potes)), key=lambda i: (-restos[i], potes[i].posicao))
    for i in ordem[:sobra]:
        base[i] += 1

    resultado = [
        {
            "pote_id": p.id,
            "percentual": float(p.percentual),
            "valor": float((Decimal(c) * CENTAVO).quantize(CENTAVO)),
        }
        for p, c in zip(potes, base)
    ]

    # Rede de segurança: invariante da distribuição
    soma = sum((Decimal(str(r["valor"])) for r in resultado), Decimal("0"))
    if soma != total:
        raise ErroPotes([f"Falha interna na distribuição: soma {soma} difere de {total}."])
    return resultado


def calcular_previsto_por_renda(renda, potes: list[Pote]) -> dict[str, Decimal]:
    """Valor planejado de cada pote (R$) sobre a renda de referência."""
    total = para_decimal(renda, Decimal("0"))
    if total <= 0:
        return {p.id: Decimal("0.00") for p in potes}
    return {p.id: (total * p.percentual / TOTAL_PERCENTUAL).quantize(CENTAVO, rounding=ROUND_HALF_UP) for p in potes}


# =============================================================================
# NOVO MOTOR DINÂMICO DOS 6 POTES + CAIXA LIVRE
# =============================================================================
MODOS_AUTO_POSICOES = (1, 3, 5)
DIAS_APORTE_PREFERIDOS_PADRAO = [5, 20, 30]


def _extrair_dados_pote(p: Any, pos_default: int) -> dict:
    if isinstance(p, dict):
        pct_cfg = p.get("percentual_configurado")
        if pct_cfg is None:
            pct_cfg = p.get("percentual")
        return {
            "id": str(p.get("id") or f"pote-{pos_default}"),
            "posicao": int(p.get("posicao") or pos_default),
            "nome": str(p.get("nome") or f"Pote {pos_default}"),
            "cor": str(p.get("cor") or "#94A3B8"),
            "percentual": float(p.get("percentual") or 0.0),
            "percentual_configurado": float(pct_cfg or 0.0),
            "gasto": float(p.get("gasto") or 0.0),
            "gasto_mes_anterior": float(p.get("gasto_mes_anterior") or 0.0),
            "media_3m": float(p.get("media_3m") or 0.0),
            "qtd_transacoes": int(p.get("qtd_transacoes") or 0),
            "modo_pote": str(p.get("modo_pote") or ""),
        }
    pct_val = float(getattr(p, "percentual", 0.0))
    return {
        "id": str(getattr(p, "id", None) or f"pote-{pos_default}"),
        "posicao": int(getattr(p, "posicao", pos_default)),
        "nome": str(getattr(p, "nome", f"Pote {pos_default}")),
        "cor": str(getattr(p, "cor", "#94A3B8")),
        "percentual": pct_val,
        "percentual_configurado": pct_val,
        "gasto": float(getattr(p, "gasto", 0.0)),
        "gasto_mes_anterior": float(getattr(p, "gasto_mes_anterior", 0.0)),
        "media_3m": float(getattr(p, "media_3m", 0.0)),
        "qtd_transacoes": int(getattr(p, "qtd_transacoes", 0)),
        "modo_pote": str(getattr(p, "modo_pote", "")),
    }


def _resolver_override_manual(modos_potes: dict | None, pos: int) -> float | None:
    if not isinstance(modos_potes, dict):
        return None
    item = modos_potes.get(str(pos))
    if item is None:
        item = modos_potes.get(pos)
    if isinstance(item, dict) and str(item.get("modo") or "").lower() == "manual":
        val = item.get("valor")
        if val is not None:
            try:
                return round(max(0.0, float(val)), 2)
            except (TypeError, ValueError):
                return None
    return None


def calcular_arquitetura_unificada_potes(
    receitas: float,
    potes: list[dict | Pote],
    piso_custos_fixos: float = 1150.0,
    slider_pct_investimento: float = 50.0,
    protecao_fluxo: dict | None = None,
    travar_pelo_teto_seguro: bool = True,
    potes_liberados: Iterable[int] | None = None,
    gastos_mes_anterior: dict[int | str, float] | None = None,
    media_3m_dia_a_dia: float = 0.0,
    dia_a_dia_teto_manual: float | None = None,
    modos_potes: dict | None = None,
    eh_mes_fechado: bool = False,
    plano_ondas: dict | None = None,
) -> dict:
    """
    Novo Motor Dinâmico dos 6 Potes e Destinação do Caixa Livre:
    1. Contas Fixas (pos 1), Metas (pos 3), Evolução (pos 5):
       Modo Auto-Ajustável (Zero Retenção) por padrão — limite acompanha o gasto real
       do mês (Pago + Pendente/Fatura). Opcionalmente destravável para valor manual.
    2. Dia a Dia (pos 2):
       Modo Base Mês Anterior (Com Colchão) — inicia pelo gasto real do mês anterior
       (fallback: média 3m ou percentual salvo), retém saldo disponível e aceita
       override manual rápido no mês.
    3. Prazeres (pos 4) & Liberdade (pos 6):
       Sobra = max(0, Receitas - (Compromissos P1 + P2 + P3 + P5)).
       Liberdade recebe X% da Sobra (slider '% Guardar') e Prazeres recebe (100 - X)%.
    4. REGRA DE ISOLAMENTO ABSOLUTO (INVIOLÁVEL):
       Se Prazeres estourar o limite do mês, NENHUM outro pote (especialmente Liberdade)
       tem seu limite alterado ou descontado. Apenas sinaliza excedente em Prazeres.
    5. Blindagem pelo Pior Dia (Teto Seguro):
       Limita apenas o disponível para gastar hoje em Prazeres quando ativa; preserva
       integralmente a meta de Liberdade.
    6. Meses passados fechados (`eh_mes_fechado=True`): preservam o histórico salvo.
    """
    rec = round(max(0.0, float(receitas or 0.0)), 2)
    piso_fix = round(max(0.0, float(piso_custos_fixos if piso_custos_fixos is not None else 1150.0)), 2)
    s_inv = round(max(0.0, min(100.0, float(slider_pct_investimento if slider_pct_investimento is not None else 50.0))), 1)
    s_livre = round(100.0 - s_inv, 1)

    # Organiza os 6 potes por posição (1..6)
    mapa_potes: dict[int, dict] = {}
    if potes:
        for p in potes:
            dados = _extrair_dados_pote(p, len(mapa_potes) + 1)
            mapa_potes[dados["posicao"]] = dados

    padrao_por_pos = {d["posicao"]: d for d in POTES_PADRAO}
    for pos in range(1, 7):
        if pos not in mapa_potes:
            d_pad = padrao_por_pos[pos]
            mapa_potes[pos] = {
                "id": f"pote-padrao-{pos}",
                "posicao": pos,
                "nome": d_pad["nome"],
                "cor": d_pad["cor"],
                "percentual": float(d_pad["percentual"]),
                "percentual_configurado": float(d_pad["percentual"]),
                "gasto": 0.0,
                "gasto_mes_anterior": 0.0,
                "media_3m": 0.0,
                "qtd_transacoes": 0,
                "modo_pote": "",
            }

    # Resolve gastos do mês anterior por posição (parâmetro explícito tem prioridade sobre campo do pote)
    gastos_ant: dict[int, float] = {}
    for pos in range(1, 7):
        val_ant = None
        if isinstance(gastos_mes_anterior, dict):
            val_ant = gastos_mes_anterior.get(pos)
            if val_ant is None:
                val_ant = gastos_mes_anterior.get(str(pos))
        if val_ant is None:
            val_ant = mapa_potes[pos].get("gasto_mes_anterior", 0.0)
        gastos_ant[pos] = round(max(0.0, float(val_ant or 0.0)), 2)

    p1, p2, p3, p4, p5, p6 = (mapa_potes[k] for k in range(1, 7))
    g1, g2, g3, g4, g5, g6 = (round(float(mapa_potes[k]["gasto"] or 0.0), 2) for k in range(1, 7))
    gasto_total = round(g1 + g2 + g3 + g4 + g5 + g6, 2)

    media3m_p2 = round(max(0.0, float(media_3m_dia_a_dia or p2.get("media_3m") or 0.0)), 2)
    liberados = {int(x) for x in (potes_liberados or [])} & {1, 2, 3, 5}
    liberado_valor = {1: 0.0, 2: 0.0, 3: 0.0, 5: 0.0}
    bonus4 = 0.0
    bonus6 = 0.0
    exc1 = exc2 = exc3 = exc5 = 0.0
    excedente_prioritarios = 0.0
    deficit_prioritarios = 0.0

    if eh_mes_fechado:
        # ── Meses passados (já encerrados): regra unificada sem travas legadas
        # Contas Fixas (1), Dia a Dia (2), Metas (3), Evolução (5): Auto-Ajustáveis (0 retido)
        # Liberdade (6): Alocado = Já Guardado no mês (nunca infla Prazeres nem cria meta fantasma)
        # Prazeres (4): Absorve a sobra ou estouro/déficit real do mês (único pote que pode ficar negativo)
        modo1, lim1 = "auto", max(0.0, g1)
        modo2, lim2 = "auto", max(0.0, g2)
        modo3, lim3 = "auto", max(0.0, g3)
        modo5, lim5 = "auto", max(0.0, g5)

        comprometido = round(lim1 + lim2 + lim3 + lim5, 2)
        sobra_mes = max(0.0, round(rec - comprometido, 2))
        teto_caixa_livre = sobra_mes

        modo6 = "fechado"
        lim6 = g6
        modo4 = "fechado"
        deficit_prioritarios = max(0.0, round((comprometido + lim6) - rec, 2))
        lim4 = max(0.0, round(rec - (comprometido + lim6), 2))
    else:
        # ── 1. Potes Prioritários Auto-Ajustáveis: Contas Fixas (1), Metas (3), Evolução (5)
        # Regra Contábil Inviolável: os 4 prioritários nunca ficam negativos (lim >= gasto).
        manual_1 = _resolver_override_manual(modos_potes, 1)
        if manual_1 is not None:
            modo1, lim1 = "manual", round(max(manual_1, g1), 2)
            exc1 = max(0.0, round(g1 - manual_1, 2))
        else:
            modo1, lim1 = "auto", max(0.0, g1)

        manual_3 = _resolver_override_manual(modos_potes, 3)
        if manual_3 is not None:
            modo3, lim3 = "manual", round(max(manual_3, g3), 2)
            exc3 = max(0.0, round(g3 - manual_3, 2))
        else:
            modo3, lim3 = "auto", max(0.0, g3)

        manual_5 = _resolver_override_manual(modos_potes, 5)
        if manual_5 is not None:
            modo5, lim5 = "manual", round(max(manual_5, g5), 2)
            exc5 = max(0.0, round(g5 - manual_5, 2))
        else:
            modo5, lim5 = "auto", max(0.0, g5)

        # ── 2. Dia a Dia (pos 2) — Base Mês Anterior (Com Colchão) ou Manual Rápido
        # Se o gasto real ultrapassar o teto base, expande automaticamente para max(teto_base, g2)
        # (absorvendo a diferença da sobra/Prazeres sem deixar Dia a Dia negativo).
        manual_2 = (
            round(max(0.0, float(dia_a_dia_teto_manual)), 2)
            if dia_a_dia_teto_manual is not None
            else _resolver_override_manual(modos_potes, 2)
        )
        if manual_2 is not None:
            modo2, teto_base_2 = "manual", manual_2
        elif gastos_ant[2] > 0:
            modo2, teto_base_2 = "base_anterior", gastos_ant[2]
        elif media3m_p2 > 0:
            modo2, teto_base_2 = "media_3m", media3m_p2
        elif rec > 0:
            modo2, teto_base_2 = "percentual", round(rec * (max(0.0, min(100.0, p2["percentual_configurado"])) / 100.0), 2)
        else:
            modo2, teto_base_2 = "base_anterior", 0.0
        lim2 = round(max(teto_base_2, g2), 2)
        exc2 = max(0.0, round(g2 - teto_base_2, 2))

        excedente_prioritarios = round(exc1 + exc2 + exc3 + exc5, 2)

        # Suporte opcional caso o usuário libere explicitamente sobra de um pote retido/manual (ex.: Dia a Dia)
        limites_map = {1: lim1, 2: lim2, 3: lim3, 5: lim5}
        gastos_map = {1: g1, 2: g2, 3: g3, 5: g5}
        for pos_k in (1, 2, 3, 5):
            if pos_k in liberados and limites_map[pos_k] - gastos_map[pos_k] > 0.005:
                liberado_valor[pos_k] = round(limites_map[pos_k] - gastos_map[pos_k], 2)
                limites_map[pos_k] = gastos_map[pos_k]
        lim1, lim2, lim3, lim5 = limites_map[1], limites_map[2], limites_map[3], limites_map[5]

        # ── 3. Sobra do Mês (Caixa Livre Total)
        # Sobra = Receitas - (Contas Fixas + Teto Dia a Dia + Metas + Evolução), mínimo R$ 0,00.
        # Nota: Prazeres (g4) NUNCA entra aqui (Regra de Isolamento Absoluto)!
        comprometido = round(lim1 + lim2 + lim3 + lim5, 2)
        sobra_mes = max(0.0, round(rec - comprometido, 2))
        teto_caixa_livre = sobra_mes

        # ── 4. Divisão Dinâmica da Sobra: Liberdade (X%) & Prazeres (Restante)
        # REGRA INVIOLÁVEL: alocado em Liberdade NUNCA é menor que o valor JÁ GUARDADO no mês (g6).
        # Quando os 4 prioritários (+ já guardado em P6) excedem a receita, o déficit é puxado
        # automaticamente de Prazeres (P4) — único pote que absorve o negativo.
        modo4 = "sobra"
        modo6 = "sobra"
        meta_slider_lib = round(sobra_mes * (s_inv / 100.0), 2)
        lim6 = round(max(meta_slider_lib, g6), 2)
        deficit_prioritarios = max(0.0, round((comprometido + lim6) - rec, 2))
        lim4 = max(0.0, round(rec - (comprometido + lim6), 2))

        bonus_total_lib = round(sum(liberado_valor.values()), 2)
        if bonus_total_lib > 0.005:
            bonus6 = round(bonus_total_lib * (s_inv / 100.0), 2)
            bonus4 = round(bonus_total_lib - bonus6, 2)

    # Porcentagens como consequência dos valores reais sobre a receita do mês
    if rec > 0:
        pcts_raw = [
            round((lim1 / rec) * 100.0, 2),
            round((lim2 / rec) * 100.0, 2),
            round((lim3 / rec) * 100.0, 2),
            round((lim4 / rec) * 100.0, 2),
            round((lim5 / rec) * 100.0, 2),
            round((lim6 / rec) * 100.0, 2),
        ]
        soma_lims = round(lim1 + lim2 + lim3 + lim4 + lim5 + lim6, 2)
        if abs(soma_lims - rec) <= 0.02:
            diff_pct = round(100.0 - sum(pcts_raw), 2)
            if abs(diff_pct) <= 0.06 and diff_pct != 0:
                idx_maior = max(range(6), key=lambda i: pcts_raw[i])
                pcts_raw[idx_maior] = round(pcts_raw[idx_maior] + diff_pct, 2)
        pct1, pct2, pct3, pct4, pct5, pct6 = pcts_raw
        pct_caixa_livre = round((sobra_mes / rec) * 100.0, 2)
    else:
        pct1 = pct2 = pct3 = pct4 = pct5 = pct6 = 0.0
        pct_caixa_livre = 0.0

    # Retenções reais (Potes Auto têm retido = 0.00 garantido!)
    retido1 = max(0.0, round(lim1 - g1, 2))
    retido2 = max(0.0, round(lim2 - g2, 2))
    retido3 = max(0.0, round(lim3 - g3, 2))
    retido5 = max(0.0, round(lim5 - g5, 2))
    retido_total = round(retido1 + retido2 + retido3 + retido5, 2)

    # ── 5. REGRA DE ISOLAMENTO + AUTO-AJUSTE EM PRAZERES (INVIOLÁVEL) ────────
    # Os 4 potes prioritários (P1, P2, P3, P5) nunca ficam negativos.
    # Qualquer déficit de cobertura dos prioritários (ou estouro direto de P4)
    # é absorvido exclusivamente por Prazeres (P4); Liberdade (P6) permanece intacta.
    auto_ajuste_ativo = bool(deficit_prioritarios > 0.005 or excedente_prioritarios > 0.005)
    restante4 = round(lim4 - g4 - deficit_prioritarios, 2)
    excedido4 = max(0.0, round((g4 + deficit_prioritarios) - lim4, 2))
    disp4_proj = max(0.0, restante4)

    restante6 = round(lim6 - g6, 2)
    disp6_proj = max(0.0, restante6)
    sobra_livre_real = round(disp4_proj + disp6_proj, 2)

    # ── 6. Blindagem pelo Pior Dia (Teto Seguro) ─────────────────────────────
    # Em meses passados já encerrados, não faz sentido travar pelo "Pior Dia" futuro.
    if eh_mes_fechado:
        menor_saldo = sobra_livre_real
        data_gargalo = None
        prox_entrada_dt = None
        prox_entrada_val = 0.0
        fica_negativo = False
        dt_gargalo = None
        disp6_efetivo = disp6_proj
        disp4_efetivo = disp4_proj
        teto_seguro = disp4_efetivo
        valor_aguardando_blindagem = 0.0
        sobra_falsa = 0.0
        tem_armadilha = False
        retido_ondas_hoje = 0.0
        texto_trava_ondas = "✅ Próximas ondas cobertas · sobra 100% livre"
        origem_trava = "mes_fechado"
        cobertura_ponte_total = 0.0
    else:
        pf = protecao_fluxo if isinstance(protecao_fluxo, dict) else {}
        tem_pf = bool(pf and ("teto_seguro_gasto" in pf or "menor_saldo_futuro" in pf))
        menor_saldo = round(float(pf.get("menor_saldo_futuro", sobra_livre_real) or 0.0), 2) if tem_pf else sobra_livre_real
        data_gargalo = pf.get("data_gargalo") if tem_pf else None
        prox_entrada_dt = pf.get("proxima_entrada_data") if tem_pf else None
        prox_entrada_val = round(float(pf.get("proxima_entrada_valor", 0.0) or 0.0), 2) if tem_pf else 0.0

        res_teto = calcular_teto_seguro_gastavel(
            sobra_projetada=sobra_livre_real,
            menor_saldo_futuro=menor_saldo,
            pct_investimento=s_inv,
            travar_pelo_pior_dia=travar_pelo_teto_seguro,
            plano_ondas=plano_ondas,
        )
        fica_negativo = res_teto["fica_negativo_no_meio"]
        dt_gargalo = data_gargalo

        # Liberdade é SAGRADA (nunca reduzida pelo Pior Dia nem por estouro de Prazeres)
        disp6_efetivo = disp6_proj
        tem_ondas_ativas = bool(isinstance(plano_ondas, dict) and plano_ondas.get("tem_receitas"))
        if tem_ondas_ativas:
            from services.ondas_service import unificar_trava_pior_dia

            res_unif = unificar_trava_pior_dia(
                protecao_fluxo=pf if tem_pf else None,
                plano_ondas=plano_ondas,
                sobra_disponivel_bruta=disp4_proj,
                travar_ativo=bool(travar_pelo_teto_seguro),
            )
            disp4_efetivo = res_unif["sobra_disponivel_liquida"]
            retido_ondas_hoje = res_unif["retido_proximas_ondas_hoje"]
            texto_trava_ondas = res_unif["texto_trava_caixa_livre"]
            origem_trava = res_unif["origem_trava"]
            cobertura_ponte_total = res_unif["cobertura_dembox_ponte_total"]
        else:
            retido_ondas_hoje = 0.0
            texto_trava_ondas = "✅ Próximas ondas cobertas · sobra 100% livre"
            cobertura_ponte_total = 0.0
            if not travar_pelo_teto_seguro:
                disp4_efetivo = disp4_proj
                origem_trava = "desativada"
            elif tem_pf:
                disp4_efetivo = round(max(0.0, min(disp4_proj, menor_saldo)), 2)
                origem_trava = "pior_dia" if disp4_efetivo + 0.005 < disp4_proj else "livre"
            else:
                disp4_efetivo = disp4_proj
                origem_trava = "livre"

        teto_seguro = disp4_efetivo
        valor_aguardando_blindagem = round(max(0.0, disp4_proj - disp4_efetivo), 2)
        sobra_falsa = valor_aguardando_blindagem
        tem_armadilha = bool(valor_aguardando_blindagem > 0.005 or fica_negativo)

    # ── 7. Montagem dos 6 Potes Consolidados ─────────────────────────────────
    potes_resultado = [
        {
            "id": p1["id"],
            "posicao": 1,
            "nome": p1["nome"],
            "cor": p1["cor"],
            "percentual": pct1,
            "percentual_configurado": p1["percentual_configurado"],
            "previsto": lim1,
            "gasto": g1,
            "gasto_mes_anterior": gastos_ant[1],
            "qtd_transacoes": p1["qtd_transacoes"],
            "restante": round(lim1 - g1, 2),
            "modo_pote": modo1,
            "tipo_comportamento": "auto_ajustavel" if modo1 == "auto" else "retido_intocavel",
            "disponivel_retido": retido1,
            "excedente_coberto": exc1,
            "liberavel": bool(modo1 == "manual" and retido1 > 0.005),
            "liberado": bool(liberado_valor[1] > 0 or 1 in liberados),
            "liberado_valor": liberado_valor[1],
            "piso_configurado": piso_fix,
        },
        {
            "id": p2["id"],
            "posicao": 2,
            "nome": p2["nome"],
            "cor": p2["cor"],
            "percentual": pct2,
            "percentual_configurado": p2["percentual_configurado"],
            "previsto": lim2,
            "gasto": g2,
            "gasto_mes_anterior": gastos_ant[2],
            "media_3m": media3m_p2,
            "qtd_transacoes": p2["qtd_transacoes"],
            "restante": round(lim2 - g2, 2),
            "modo_pote": modo2,
            "tipo_comportamento": "auto_ajustavel" if modo2 == "auto" else "base_mes_anterior",
            "disponivel_retido": retido2,
            "excedente_coberto": exc2,
            "liberavel": bool(retido2 > 0.005 and not eh_mes_fechado),
            "liberado": bool(liberado_valor[2] > 0 or 2 in liberados),
            "liberado_valor": liberado_valor[2],
            "editavel_rapido": not eh_mes_fechado,
        },
        {
            "id": p3["id"],
            "posicao": 3,
            "nome": p3["nome"],
            "cor": p3["cor"],
            "percentual": pct3,
            "percentual_configurado": p3["percentual_configurado"],
            "previsto": lim3,
            "gasto": g3,
            "gasto_mes_anterior": gastos_ant[3],
            "qtd_transacoes": p3["qtd_transacoes"],
            "restante": round(lim3 - g3, 2),
            "modo_pote": modo3,
            "tipo_comportamento": "auto_ajustavel" if modo3 == "auto" else "retido_intocavel",
            "disponivel_retido": retido3,
            "excedente_coberto": exc3,
            "liberavel": bool(modo3 == "manual" and retido3 > 0.005),
            "liberado": bool(liberado_valor[3] > 0 or 3 in liberados),
            "liberado_valor": liberado_valor[3],
        },
        {
            "id": p4["id"],
            "posicao": 4,
            "nome": p4["nome"],
            "cor": p4["cor"],
            "percentual": pct4,
            "percentual_configurado": p4["percentual_configurado"],
            "previsto": lim4,
            "gasto": g4,
            "gasto_mes_anterior": gastos_ant[4],
            "qtd_transacoes": p4["qtd_transacoes"],
            "restante": restante4,
            "excedido_valor": excedido4,
            "excedido": bool(excedido4 > 0.005),
            "deficit_coberto_por_prazeres": deficit_prioritarios,
            "excedente_prioritarios": excedente_prioritarios,
            "auto_ajuste_ativo": auto_ajuste_ativo,
            "modo_pote": modo4,
            "tipo_comportamento": "caixa_livre_prazeres",
            "disponivel_efetivo": disp4_efetivo,
            "bonus_liberado": bonus4,
        },
        {
            "id": p5["id"],
            "posicao": 5,
            "nome": p5["nome"],
            "cor": p5["cor"],
            "percentual": pct5,
            "percentual_configurado": p5["percentual_configurado"],
            "previsto": lim5,
            "gasto": g5,
            "gasto_mes_anterior": gastos_ant[5],
            "qtd_transacoes": p5["qtd_transacoes"],
            "restante": round(lim5 - g5, 2),
            "modo_pote": modo5,
            "tipo_comportamento": "auto_ajustavel" if modo5 == "auto" else "retido_intocavel",
            "disponivel_retido": retido5,
            "excedente_coberto": exc5,
            "liberavel": bool(modo5 == "manual" and retido5 > 0.005),
            "liberado": bool(liberado_valor[5] > 0 or 5 in liberados),
            "liberado_valor": liberado_valor[5],
        },
        {
            "id": p6["id"],
            "posicao": 6,
            "nome": p6["nome"],
            "cor": p6["cor"],
            "percentual": pct6,
            "percentual_configurado": p6["percentual_configurado"],
            "previsto": lim6,
            "gasto": g6,
            "gasto_mes_anterior": gastos_ant[6],
            "qtd_transacoes": p6["qtd_transacoes"],
            "restante": restante6,
            "modo_pote": modo6,
            "tipo_comportamento": "caixa_livre_investimento",
            "disponivel_efetivo": disp6_efetivo,
            "bonus_liberado": bonus6,
        },
    ]

    soma_pct = round(sum(p["percentual"] for p in potes_resultado), 2)

    return {
        "receitas": rec,
        "despesas_totais": gasto_total,
        "saldo": round(rec - gasto_total, 2),
        "potes": potes_resultado,
        "soma_percentuais": soma_pct,
        "piso_custos_fixos": piso_fix,
        "retido_outros_potes": retido_total,
        "deficit_coberto_por_prazeres": deficit_prioritarios,
        "excedente_prioritarios": excedente_prioritarios,
        "auto_ajuste_ativo": auto_ajuste_ativo,
        "eh_mes_fechado": bool(eh_mes_fechado),
        "gastos_mes_anterior": gastos_ant,
        "caixa_livre": {
            "teto_orcamento": teto_caixa_livre,
            "sobra_mes": sobra_mes,
            "pct_orcamento": pct_caixa_livre,
            "pct_slider_investimento": s_inv,
            "pct_slider_livre": s_livre,
            "sobra_livre_projetada": sobra_livre_real,
            "sobra_livre_disponivel": round(disp4_efetivo + disp6_efetivo, 2),
            "prazeres_nome": p4["nome"],
            "prazeres_teto": lim4,
            "prazeres_gasto": g4,
            "prazeres_restante": restante4,
            "prazeres_excedido": excedido4,
            "prazeres_gasto_mes_anterior": gastos_ant[4],
            "prazeres_restante_projetado": disp4_proj,
            "prazeres_disponivel_hoje": disp4_efetivo,
            "deficit_coberto_por_prazeres": deficit_prioritarios,
            "excedente_prioritarios": excedente_prioritarios,
            "auto_ajuste_ativo": auto_ajuste_ativo,
            "liberdade_nome": p6["nome"],
            "liberdade_teto": lim6,
            "liberdade_gasto": g6,
            "liberdade_restante_projetado": disp6_proj,
            "liberdade_disponivel_hoje": disp6_efetivo,
            "dia_a_dia_base_anterior": gastos_ant[2],
            "valor_aguardando_blindagem": valor_aguardando_blindagem,
        },
        "blindagem": {
            "menor_saldo_futuro": menor_saldo,
            "teto_seguro_gasto": teto_seguro,
            "sobra_falsa_travada": sobra_falsa,
            "valor_aguardando_blindagem": valor_aguardando_blindagem,
            "tem_armadilha_fluxo": tem_armadilha,
            "fica_negativo_no_meio": fica_negativo,
            "data_gargalo": dt_gargalo,
            "proxima_entrada_data": prox_entrada_dt,
            "proxima_entrada_valor": prox_entrada_val,
            "travar_pelo_teto_seguro": bool(travar_pelo_teto_seguro),
            "retido_proximas_ondas_hoje": retido_ondas_hoje,
            "cobertura_dembox_ponte_total": cobertura_ponte_total,
            "origem_trava": origem_trava,
            "texto_trava_caixa_livre": texto_trava_ondas,
        },
    }


# =============================================================================
# GPS DE APORTES (CRONOGRAMA INTELIGENTE ANTI-NEGATIVO)
# =============================================================================
def _fmt_data_curta(iso: str) -> str:
    try:
        p = str(iso)[:10].split("-")
        return f"{p[2]}/{p[1]}"
    except Exception:
        return str(iso)[:10]


def calcular_cronograma_aportes(
    falta_guardar: float,
    receitas_periodo: list[dict] | None = None,
    dias_fluxo: list[dict] | None = None,
    acumulados_por_dia: dict[str, dict] | None = None,
    mes: int | None = None,
    ano: int | None = None,
    dias_preferidos: list[int] | None = None,
    data_referencia: str | None = None,
) -> dict:
    """
    Cruza quanto falta guardar em Liberdade no mês com as datas de receita previstas
    (ou dias preferidos configurados) e distribui os aportes com validação ANTI-NEGATIVO
    sobre o fluxo de caixa diário:
      Para cada data candidata t_i, a soma acumulada de aportes até t_i nunca excede
      min_{d >= t_i} saldo_acum[d], deslocando automaticamente o peso para datas mais
      folgadas sem jamais deixar a conta negativa antes da próxima entrada.
    """
    alvo = round(max(0.0, float(falta_guardar or 0.0)), 2)
    if alvo <= 0.005:
        return {
            "falta_guardar": 0.0,
            "total_alocado": 0.0,
            "valor_sem_folga_fluxo": 0.0,
            "meta_batida": True,
            "deslocado_por_fluxo": False,
            "origem": "concluido",
            "parcelas": [],
        }

    # Determina janela do mês e data de referência
    hoje_dt = date.today()
    m_use = int(mes or hoje_dt.month)
    a_use = int(ano or hoje_dt.year)
    ult_dia = calendar.monthrange(a_use, m_use)[1]
    d_ini = date(a_use, m_use, 1)
    d_fim = date(a_use, m_use, ult_dia)

    if data_referencia:
        try:
            dt_ref = date.fromisoformat(str(data_referencia)[:10])
        except Exception:
            dt_ref = hoje_dt if (d_ini <= hoje_dt <= d_fim) else d_ini
    else:
        dt_ref = hoje_dt if (d_ini <= hoje_dt <= d_fim) else d_ini

    # 1. Coleta datas candidatas com receita prevista no mês
    entradas_por_data: dict[str, dict] = {}

    for rec_item in (receitas_periodo or []):
        if not isinstance(rec_item, dict):
            continue
        val_r = float(rec_item.get("valor") or 0.0)
        if val_r <= 0.005:
            continue
        dt_s = str(rec_item.get("data_vencimento") or rec_item.get("data") or "")[:10]
        if len(dt_s) != 10:
            continue
        try:
            dt_obj = date.fromisoformat(dt_s)
        except Exception:
            continue
        if not (d_ini <= dt_obj <= d_fim):
            continue
        if dt_s not in entradas_por_data:
            entradas_por_data[dt_s] = {"valor": 0.0, "descricoes": []}
        entradas_por_data[dt_s]["valor"] = round(entradas_por_data[dt_s]["valor"] + val_r, 2)
        desc = str(rec_item.get("descricao") or "").strip()
        if desc and desc not in entradas_por_data[dt_s]["descricoes"]:
            entradas_por_data[dt_s]["descricoes"].append(desc)

    # Fallback para dias_fluxo (caso receitas_periodo não tenha sido passado)
    if not entradas_por_data and dias_fluxo:
        for d_it in dias_fluxo:
            if not isinstance(d_it, dict):
                continue
            val_r = float(d_it.get("total_receitas") or 0.0)
            if val_r <= 0.005:
                continue
            dt_s = str(d_it.get("data") or "")[:10]
            if len(dt_s) != 10:
                continue
            try:
                dt_obj = date.fromisoformat(dt_s)
            except Exception:
                continue
            if not (d_ini <= dt_obj <= d_fim):
                continue
            entradas_por_data[dt_s] = {"valor": round(val_r, 2), "descricoes": ["Entrada prevista"]}

    origem = "receitas"
    datas_candidatas: list[str] = []

    if entradas_por_data:
        todas_ord = sorted(entradas_por_data.keys())
        futuras = [d for d in todas_ord if d >= dt_ref.isoformat()]
        datas_candidatas = futuras if futuras else [todas_ord[-1]]
    else:
        origem = "dias_preferidos"
        dias_pref = [
            max(1, min(ult_dia, int(x)))
            for x in (dias_preferidos or DIAS_APORTE_PREFERIDOS_PADRAO)
            if str(x).strip().isdigit()
        ]
        dias_pref = sorted(set(dias_pref)) or [5, 20, min(30, ult_dia)]
        todas_pref = [date(a_use, m_use, d).isoformat() for d in dias_pref]
        futuras = [d for d in todas_pref if d >= dt_ref.isoformat()]
        datas_candidatas = futuras if futuras else [dt_ref.isoformat()]

    # 2. Constrói série diária de saldo acumulado para validação anti-negativo
    saldo_diario: dict[str, float] = {}
    if isinstance(acumulados_por_dia, dict) and acumulados_por_dia:
        for k_iso, info in acumulados_por_dia.items():
            if isinstance(info, dict) and "saldo_acum" in info:
                saldo_diario[str(k_iso)[:10]] = round(float(info["saldo_acum"] or 0.0), 2)
    elif dias_fluxo:
        # Reconstrói saldo acumulado simples se só dias_fluxo foi informado
        mapa_f = {str(d.get("data") or "")[:10]: d for d in dias_fluxo if isinstance(d, dict)}
        acum = 0.0
        cur = d_ini
        while cur <= d_fim:
            iso = cur.isoformat()
            d_it = mapa_f.get(iso) or {}
            acum = round(acum + float(d_it.get("total_receitas") or 0.0) - float(d_it.get("total_despesas") or 0.0), 2)
            saldo_diario[iso] = acum
            cur += timedelta(days=1)

    tem_fluxo = bool(saldo_diario)
    chaves_fluxo_ord = sorted(saldo_diario.keys())

    # Para cada data candidata t_i, cap_cum[i] = max(0, min_{d >= t_i} saldo_diario[d])
    cap_cum: list[float] = []
    if tem_fluxo:
        for dt_c in datas_candidatas:
            saldos_apos = [saldo_diario[k] for k in chaves_fluxo_ord if k >= dt_c]
            if saldos_apos:
                cap_cum.append(round(max(0.0, min(saldos_apos)), 2))
            else:
                cap_cum.append(alvo)
    else:
        cap_cum = [alvo for _ in datas_candidatas]

    # 3. Distribuição equilibrada com deslocamento automático anti-negativo
    k = len(datas_candidatas)
    alocado_acum = 0.0
    deslocado_geral = False
    parcelas: list[dict] = []

    for i, dt_c in enumerate(datas_candidatas):
        restante = round(alvo - alocado_acum, 2)
        if restante <= 0.005:
            break
        datas_rest = k - i
        alvo_igual = restante if datas_rest == 1 else round(restante / datas_rest, 2)
        teto_seguro_i = round(max(0.0, cap_cum[i] - alocado_acum), 2)
        val_i = round(min(alvo_igual, teto_seguro_i), 2) if tem_fluxo else alvo_igual

        foi_deslocado = bool(tem_fluxo and val_i + 0.01 < alvo_igual)
        if foi_deslocado:
            deslocado_geral = True

        if val_i > 0.005:
            alocado_acum = round(alocado_acum + val_i, 2)
            ent_info = entradas_por_data.get(dt_c) or {}
            desc_orig = ", ".join(ent_info.get("descricoes") or []) or (
                "Dia preferido" if origem == "dias_preferidos" else "Entrada prevista"
            )
            parcelas.append({
                "data": dt_c,
                "data_curta": _fmt_data_curta(dt_c),
                "valor": val_i,
                "receita_dia": round(float(ent_info.get("valor") or 0.0), 2),
                "folga_segura": teto_seguro_i,
                "descricao_origem": desc_orig,
                "deslocado": foi_deslocado,
            })

    # Segunda passada: se sobrou valor e ainda existe folga segura nas datas mais tardias (ex.: última data)
    sobra_alocar = round(alvo - alocado_acum, 2)
    if sobra_alocar > 0.005 and tem_fluxo and cap_cum and cap_cum[-1] > alocado_acum + 0.005:
        extra_seguro = round(min(sobra_alocar, cap_cum[-1] - alocado_acum), 2)
        if extra_seguro > 0.005:
            dt_ult = datas_candidatas[-1]
            if parcelas and parcelas[-1]["data"] == dt_ult:
                parcelas[-1]["valor"] = round(parcelas[-1]["valor"] + extra_seguro, 2)
                parcelas[-1]["deslocado"] = True
            else:
                ent_info = entradas_por_data.get(dt_ult) or {}
                desc_orig = ", ".join(ent_info.get("descricoes") or []) or "Entrada prevista"
                parcelas.append({
                    "data": dt_ult,
                    "data_curta": _fmt_data_curta(dt_ult),
                    "valor": extra_seguro,
                    "receita_dia": round(float(ent_info.get("valor") or 0.0), 2),
                    "folga_segura": round(max(0.0, cap_cum[-1] - alocado_acum), 2),
                    "descricao_origem": desc_orig,
                    "deslocado": True,
                })
            alocado_acum = round(alocado_acum + extra_seguro, 2)
            deslocado_geral = True

    valor_sem_folga = round(max(0.0, alvo - alocado_acum), 2)
    return {
        "falta_guardar": alvo,
        "total_alocado": alocado_acum,
        "valor_sem_folga_fluxo": valor_sem_folga,
        "meta_batida": False,
        "deslocado_por_fluxo": deslocado_geral,
        "origem": origem,
        "parcelas": parcelas,
    }


# =============================================================================
# RADAR DE RENDA EXTRA (SUGESTÃO RÁPIDA DE APORTE)
# =============================================================================
_TERMOS_IGNORAR_EXTRA = (
    "resgate",
    "reajuste de fatura",
    "ajuste de fatura",
    "ajuste de saldo",
    "transfer",
    "salário clt",
    "salario clt",
    "salário previsto",
    "salario previsto",
    "vale transporte",
)


def detectar_rendas_extras(
    receitas_periodo: list[dict] | None,
    pct_sugestao: float = 20.0,
    ids_dispensados: Iterable[str] | None = None,
) -> list[dict]:
    """
    Identifica receitas avulsas/extras no período (fora de receitas recorrentes/salário fixo)
    que ainda não foram dispensadas, gerando sugestões rápidas de aporte para Liberdade.
    """
    if not receitas_periodo:
        return []

    pct = round(max(0.0, min(100.0, float(pct_sugestao if pct_sugestao is not None else 20.0))), 1)
    if pct <= 0:
        pct = 20.0
    dispensados = {str(x).strip() for x in (ids_dispensados or []) if str(x).strip()}

    extras: list[dict] = []
    for r in receitas_periodo:
        if not isinstance(r, dict):
            continue
        rid = str(r.get("id") or "").strip()
        if rid and rid in dispensados:
            continue

        val = round(float(r.get("valor") or 0.0), 2)
        if val <= 0.005:
            continue

        # Receita recorrente/fixa não é renda extra avulsa
        tipo_rec = str(r.get("tipo_recorrencia") or "unica").strip().lower()
        if tipo_rec not in ("", "unica", "avulsa", "extra"):
            continue
        if r.get("recorrente_id"):
            continue

        desc = str(r.get("descricao") or "").strip()
        desc_low = desc.lower()
        subtipo_low = str(r.get("subtipo") or "").strip().lower()
        if any(t in desc_low for t in _TERMOS_IGNORAR_EXTRA) or "resgate" in subtipo_low or "transfer" in subtipo_low:
            continue

        dt_s = str(r.get("data_vencimento") or r.get("data") or "")[:10]
        val_sug = round(val * (pct / 100.0), 2)
        if val_sug <= 0.005:
            continue

        extras.append({
            "id": rid or f"{dt_s}:{val:.2f}:{desc}",
            "data": dt_s,
            "data_curta": _fmt_data_curta(dt_s),
            "descricao": desc or "Receita Extra",
            "valor": val,
            "pct_sugestao": pct,
            "valor_sugerido": val_sug,
        })

    # Mais recentes primeiro
    extras.sort(key=lambda x: (x["data"], x["valor"]), reverse=True)
    return extras



def calcular_teto_seguro_gastavel(
    sobra_projetada: float,
    menor_saldo_futuro: float,
    pct_investimento: float = 50.0,
    travar_pelo_pior_dia: bool = True,
    plano_ondas: dict | None = None,
) -> dict:
    """
    FONTE UNICA DE VERDADE para o Teto Seguro Gastavel (DemBase v3).
    Responde rigorosamente a pergunta:
    'Qual e o valor maximo que o usuario pode GASTAR a partir de hoje sem ficar no vermelho
    no pior dia do mes, respeitando a sua decisao de poupar?'

    Principios Obrigatorios:
    1. A parcela de investimento (slider Guardar) NUNCA entra no Teto Seguro.
       O dinheiro para guardar e sagrado - se o usuario definiu investir 70%, o Teto Seguro
       so pode contemplar os 30% restantes.
    2. Continua respeitando o menor saldo projetado (gargalo). Se o menor saldo projetado for MENOR
       que a parte gastavel do Caixa Livre, o Teto Seguro e limitado pelo gargalo.
       O usuario nunca pode gastar mais do que o gargalo permite.
    3. O valor do Teto Seguro nunca pode ser negativo (minimo R$ 0,00).
    4. O valor do Teto Seguro nunca pode ser maior que a parte gastavel do Caixa Livre.
    5. Se a opcao 'Travar pelo Pior Dia' estiver desativada (toggle), o Teto Seguro reflete
       apenas a parte gastavel do Caixa Livre (sem a trava do gargalo).
    6. Reatividade instantanea com o slider de investimento (0% a 100%).
    7. Fonte unica de verdade centralizada para todas as telas (banner do calendario, tooltip, Raio-X, dashboard).
    """
    sobra = max(0.0, float(sobra_projetada or 0.0))
    menor_s = float(menor_saldo_futuro if menor_saldo_futuro is not None else sobra)
    pct_inv = round(max(0.0, min(100.0, float(pct_investimento if pct_investimento is not None else 50.0))), 1)
    pct_gastavel = round(100.0 - pct_inv, 1)

    valor_investir = round(sobra * (pct_inv / 100.0), 2)
    valor_gastavel = round(sobra * (pct_gastavel / 100.0), 2)

    retido_ondas_hoje = 0.0
    texto_trava_ondas = "✅ Próximas ondas cobertas · sobra 100% livre"
    tem_ondas_ativas = bool(isinstance(plano_ondas, dict) and plano_ondas.get("tem_receitas"))

    if tem_ondas_ativas:
        from services.ondas_service import unificar_trava_pior_dia

        res_unif = unificar_trava_pior_dia(
            protecao_fluxo={"menor_saldo_futuro": menor_s},
            plano_ondas=plano_ondas,
            sobra_disponivel_bruta=valor_gastavel,
            travar_ativo=bool(travar_pelo_pior_dia),
        )
        teto_gastavel = res_unif["sobra_disponivel_liquida"]
        retido_ondas_hoje = res_unif["retido_proximas_ondas_hoje"]
        texto_trava_ondas = res_unif["texto_trava_caixa_livre"]
    elif not travar_pelo_pior_dia:
        teto_gastavel = valor_gastavel
    else:
        # Gargalo limita os gastos, mas nunca ultrapassa a parte de prazeres/gastavel nem fica negativo
        teto_gastavel = round(max(0.0, min(menor_s, valor_gastavel)), 2)

    sobra_falsa = round(max(0.0, sobra - teto_gastavel), 2)
    sobra_falsa_gastavel = round(max(0.0, valor_gastavel - teto_gastavel), 2)
    tem_armadilha = bool(sobra_falsa > 0.005 or menor_s < -0.005)
    fica_negativo = bool(menor_s < -0.005)

    return {
        "sobra_projetada": sobra,
        "menor_saldo_futuro": menor_s,
        "pct_investimento": pct_inv,
        "pct_gastavel": pct_gastavel,
        "valor_investir": valor_investir,
        "valor_gastavel": valor_gastavel,
        "teto_seguro_gasto": teto_gastavel,
        "sobra_falsa_travada": sobra_falsa,
        "tem_armadilha_fluxo": tem_armadilha,
        "fica_negativo_no_meio": fica_negativo,
        "travar_pelo_pior_dia": travar_pelo_pior_dia,
        "retido_proximas_ondas_hoje": retido_ondas_hoje,
        "texto_trava_caixa_livre": texto_trava_ondas,
        "rotulo": "Teto Seguro p/ Gastar",
        "subtexto": f"Já descontado o que você reservou para investir ({pct_inv:g}%)",
    }

