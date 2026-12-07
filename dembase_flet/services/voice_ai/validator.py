"""
=============================================================================
DemBase v3 — services/voice_ai/validator.py
Validador determinístico e camada anti-alucinação para lançamentos por voz V2.
Python puro, ZERO dependências de Flet.
Suporta:
  - Validação unitária (`validar_e_normalizar_rascunho`) e em lote (`validar_e_normalizar_lote`)
  - Regra de Ouro de Subcategoria (apenas match estrito; jamais inventa ou casa fuzzy fraco)
  - Integração nativa com Perfis de Trabalho e Fontes/Apps (Card #3)
=============================================================================
"""
from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, datetime
from difflib import SequenceMatcher
from typing import Any, Optional

from core.trabalho import (
    calcular_data_repasse_prevista,
    detectar_perfil_trabalho_por_ancora,
)
from services.voice_ai.base import (
    VoiceBatchParseResult,
    VoiceParseResult,
    VoiceUserContext,
)

REGRAS_VALIDAS = ("Essencial", "Estilo de Vida", "Investimento")

REGRA_POR_POSICAO: dict[int, str] = {
    1: "Essencial",       # Contas Fixas
    2: "Essencial",       # Dia a Dia
    3: "Investimento",    # Metas
    4: "Estilo de Vida",  # Prazeres
    5: "Investimento",    # Evolução
    6: "Investimento",    # Liberdade
}

FORMAS_VALIDAS = ("Pix", "Débito", "Crédito", "Dinheiro", "Caixinha")

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)

_SOBA_MES_PASSADO_PATTERNS = (
    "sobra do mes passado",
    "sobra do mes anterior",
    "sobra mes passado",
    "sobra mes anterior",
    "competencia do mes passado",
    "competencia mes passado",
    "competencia do mes anterior",
    "referente ao mes passado",
    "referente ao mes anterior",
)

# Dicionário determinístico de reforço para auto-categorização de termos óbvios do cotidiano.
# Só seleciona uma categoria se ela realmente existir em `contexto.categorias` do usuário.
_KEYWORDS_CATEGORIA_MACRO: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        ("transporte", "mobilidade", "veiculo", "carro", "moto"),
        (
            "uber", "99", "99pop", "99 pop", "cabify", "indriver", "taxi",
            "posto", "gasolina", "etanol", "alcool", "diesel", "combustivel",
            "abastecimento", "abasteci", "pedagio", "estacionamento", "zona azul",
            "onibus", "metro", "bilhete unico", "passagem", "oficina",
            "troca de oleo", "borracharia", "lava jato", "lavajato",
        ),
    ),
    (
        ("alimentacao", "comida", "mercado", "supermercado"),
        (
            "mercado", "supermercado", "hipermercado", "atacadao", "assai",
            "carrefour", "pao de acucar", "ifood", "rappi", "padaria",
            "acougue", "hortifruti", "feira", "restaurante", "lanchonete",
            "lanche", "almoco", "jantar", "cafe", "pizzaria", "pizza",
            "hamburguer", "mcdonalds", "burger king", "acai", "marmita",
        ),
    ),
    (
        ("saude", "farmacia", "medico"),
        (
            "farmacia", "drogaria", "droga raia", "drogasil", "pague menos",
            "ultrafarma", "remedio", "medicamento", "consulta", "medico",
            "dentista", "exame", "laboratorio", "hospital", "clinica",
            "psicologo", "unimed", "plano de saude",
        ),
    ),
    (
        ("moradia", "casa", "habitacao"),
        (
            "aluguel", "condominio", "iptu", "energia", "conta de luz",
            "enel", "cpfl", "conta de agua", "sabesp", "internet",
            "vivo fibra", "comgas", "botijao de gas",
        ),
    ),
    (
        ("lazer", "entretenimento", "diversao"),
        (
            "cinema", "cinemark", "netflix", "spotify", "disney", "prime video",
            "steam", "playstation", "xbox", "ingresso", "show", "airbnb", "hotel",
        ),
    ),
    (
        ("educacao", "estudos", "cursos"),
        (
            "faculdade", "escola", "curso", "udemy", "alura", "livro",
            "livraria", "papelaria", "mensalidade escolar",
        ),
    ),
)


def _inferir_categoria_por_palavras_chave(
    descricao: str,
    categorias: list[dict[str, Any]],
    filtro_fn=None,
) -> Optional[dict[str, Any]]:
    """
    Infere deterministicamente a categoria macro existente do usuário para termos/marcas
    óbvios do cotidiano (ex.: Uber -> Transporte, mercado/iFood -> Alimentação,
    farmácia -> Saúde). Nunca inventa categorias fora da lista real do usuário.
    """
    desc_n = _norm(descricao)
    if not desc_n or not categorias:
        return None
    for nomes_cat_alvo, termos in _KEYWORDS_CATEGORIA_MACRO:
        encontrou = False
        for termo in termos:
            if re.search(rf"(?<![a-z0-9]){re.escape(termo)}(?![a-z0-9])", desc_n):
                encontrou = True
                break
        if not encontrou:
            continue
        for nome_alvo in nomes_cat_alvo:
            cat_match = _resolver_entidade(
                None,
                nome_alvo,
                categorias,
                filtro_fn=filtro_fn,
                limiar_fuzzy=0.82,
            )
            if cat_match is not None and (filtro_fn is None or filtro_fn(cat_match)):
                return cat_match
    return None


def _norm(texto: Any) -> str:
    if texto is None:
        return ""
    s = unicodedata.normalize("NFKD", str(texto))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).lower().strip()


def _parece_uuid(valor: Any) -> bool:
    if not isinstance(valor, str):
        return False
    return bool(_UUID_RE.match(valor.strip()))


def _parse_data_iso(valor: Any, fallback: date) -> date:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    if not valor:
        return fallback
    s = str(valor).strip()
    if not s:
        return fallback
    if len(s) >= 10 and s[4:5] == "-" and s[7:8] == "-":
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            pass
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    return fallback


def _parse_competencia_iso(valor: Any) -> Optional[str]:
    """Normaliza competência para ISO YYYY-MM-01 ou None."""
    if not valor:
        return None
    if isinstance(valor, datetime):
        return date(valor.year, valor.month, 1).isoformat()
    if isinstance(valor, date):
        return date(valor.year, valor.month, 1).isoformat()
    s = str(valor).strip()
    m = re.match(r"^(\d{4})-(\d{2})(?:-(\d{2}))?$", s)
    if m:
        ano, mes = int(m.group(1)), int(m.group(2))
        if 1 <= mes <= 12:
            return f"{ano:04d}-{mes:02d}-01"
    return None


def _primeiro_dia_mes_anterior(ref: date) -> str:
    if ref.month == 1:
        return date(ref.year - 1, 12, 1).isoformat()
    return date(ref.year, ref.month - 1, 1).isoformat()


_MAX_VALOR_LANCAMENTO = 1_000_000_000.0
_MAX_PARCELAS = 240
_MAX_DESCRICAO_CHARS = 180
_MAX_ITENS_LOTE = 25


def _parse_valor(valor: Any) -> Optional[float]:
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        v = float(valor)
        if math.isnan(v) or math.isinf(v) or v <= 0 or v > _MAX_VALOR_LANCAMENTO:
            return None
        return round(v, 2)
    s = str(valor).strip()
    if not s:
        return None
    s = re.sub(r"[rR]\$\s*", "", s).strip()
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        v = float(s)
        if math.isnan(v) or math.isinf(v) or v <= 0 or v > _MAX_VALOR_LANCAMENTO:
            return None
        return round(v, 2)
    except ValueError:
        return None


def _normalizar_tipo(valor: Any) -> str:
    n = _norm(valor)
    if n.startswith("rec") or n in ("entrada", "ganho", "salario", "rendimento"):
        return "Receita"
    return "Despesa"


def _normalizar_forma(valor: Any) -> Optional[str]:
    n = _norm(valor)
    if not n:
        return None
    if "pix" in n:
        return "Pix"
    if "deb" in n:
        return "Débito"
    if "cred" in n or "cartao" in n or "parcel" in n:
        return "Crédito"
    if "dinheir" in n or "especie" in n or "cash" in n:
        return "Dinheiro"
    if "caixinha" in n or "dembox" in n or "box" in n or "envelope" in n:
        return "Caixinha"
    return None


def _normalizar_regra(valor: Any) -> Optional[str]:
    n = _norm(valor)
    if not n:
        return None
    if "essenc" in n:
        return "Essencial"
    if "estilo" in n or "prazer" in n or "lazer" in n:
        return "Estilo de Vida"
    if "invest" in n or "liberdad" in n or "meta" in n or "evolu" in n:
        return "Investimento"
    return None


def _normalizar_status(valor: Any) -> Optional[str]:
    n = _norm(valor)
    if not n:
        return None
    if n in ("pago", "paga", "recebido", "recebida", "efetivado", "quitado", "true"):
        return "Pago"
    if n in ("pendente", "aberto", "aberta", "agendado", "agendada", "a pagar", "a receber", "false"):
        return "Pendente"
    return None


def _inferir_regra_do_pote(pote: Optional[dict[str, Any]]) -> Optional[str]:
    if not isinstance(pote, dict):
        return None
    pos = pote.get("posicao")
    if pos is not None:
        try:
            pos_int = int(pos)
            if pos_int in REGRA_POR_POSICAO:
                return REGRA_POR_POSICAO[pos_int]
        except (TypeError, ValueError):
            pass
    nome_n = _norm(pote.get("nome"))
    if any(k in nome_n for k in ("fix", "dia a dia", "essenc", "morad", "aliment", "saud")):
        return "Essencial"
    if any(k in nome_n for k in ("prazer", "estilo", "lazer", "vida", "desejo")):
        return "Estilo de Vida"
    if any(k in nome_n for k in ("meta", "evolu", "liberdad", "invest", "reserva", "futuro")):
        return "Investimento"
    return None


def _resolver_entidade(
    candidato_id: Any,
    candidato_nome: Any,
    itens: list[dict[str, Any]],
    *,
    campo_nome: str = "nome",
    filtro_fn=None,
    limiar_fuzzy: float = 0.72,
    permitir_substring: bool = True,
) -> Optional[dict[str, Any]]:
    """
    Resolve uma entidade estritamente contra a lista real do usuário.
    1. Se `candidato_id` for um ID existente na lista -> retorna imediatamente.
    2. Se `candidato_id` parecer UUID desconhecido -> descarta (anti-alucinação).
    3. Caso contrário, tenta match exato / substring (opcional) / fuzzy por nome.
    """
    if not itens:
        return None

    elegiveis = [it for it in itens if isinstance(it, dict) and it.get("id")]
    if filtro_fn is not None:
        filtrados = [it for it in elegiveis if filtro_fn(it)]
        if filtrados:
            elegiveis = filtrados

    by_id = {str(it["id"]).strip().lower(): it for it in elegiveis}

    raw_id = str(candidato_id).strip() if candidato_id is not None else ""
    if raw_id:
        match_id = by_id.get(raw_id.lower())
        if match_id is not None:
            return match_id

    nomes_busca: list[str] = []
    if candidato_nome and not _parece_uuid(str(candidato_nome)):
        n_nome = _norm(candidato_nome)
        if n_nome:
            nomes_busca.append(n_nome)
    if raw_id and not _parece_uuid(raw_id):
        n_id = _norm(raw_id)
        if n_id and n_id not in nomes_busca:
            nomes_busca.append(n_id)

    if not nomes_busca:
        return None

    for busca in nomes_busca:
        # 2a. Match exato normalizado
        for it in elegiveis:
            nome_item = _norm(it.get(campo_nome) or it.get("apelido") or "")
            if nome_item and nome_item == busca:
                return it

        # 2b. Match por substring segura (desativável para subcategorias — Regra de Ouro)
        if permitir_substring:
            melhor_sub: Optional[tuple[float, dict[str, Any]]] = None
            for it in elegiveis:
                nome_item = _norm(it.get(campo_nome) or it.get("apelido") or "")
                if not nome_item:
                    continue
                if len(busca) >= 3 and (busca in nome_item or nome_item in busca):
                    ratio = SequenceMatcher(None, busca, nome_item).ratio()
                    score = 0.80 + (ratio * 0.19)
                    if melhor_sub is None or score > melhor_sub[0]:
                        melhor_sub = (score, it)
            if melhor_sub is not None:
                return melhor_sub[1]

        # 2c. Match fuzzy com limiar configurável
        melhor_fuzzy: Optional[tuple[float, dict[str, Any]]] = None
        for it in elegiveis:
            nome_item = _norm(it.get(campo_nome) or it.get("apelido") or "")
            if not nome_item:
                continue
            score = SequenceMatcher(None, busca, nome_item).ratio()
            if score >= limiar_fuzzy and (melhor_fuzzy is None or score > melhor_fuzzy[0]):
                melhor_fuzzy = (score, it)
        if melhor_fuzzy is not None:
            return melhor_fuzzy[1]

    return None


def _resolver_subcategoria_estrita(
    candidato_id: Any,
    candidato_nome: Any,
    subcategorias: list[dict[str, Any]],
    *,
    cat_id_atual: Optional[str],
) -> Optional[dict[str, Any]]:
    """
    Regra de Ouro Anti-Alucinação de Subcategoria:
      - Só aceita ID exato existente no catálogo, nome exato normalizado,
        ou match estrito >= 0.90 (pequeno typo/plural) DENTRO da categoria pai.
      - Termos desconhecidos (ex.: 'drogaria' quando não existe) retornam None.
    """
    if not subcategorias:
        return None

    elegiveis = [s for s in subcategorias if isinstance(s, dict) and s.get("id")]
    if cat_id_atual:
        cat_lower = cat_id_atual.strip().lower()
        elegiveis = [
            s for s in elegiveis
            if not str(s.get("categoria_id") or "").strip()
            or str(s.get("categoria_id")).strip().lower() == cat_lower
        ]
        if not elegiveis:
            return None

    return _resolver_entidade(
        candidato_id,
        candidato_nome,
        elegiveis,
        limiar_fuzzy=0.90,
        permitir_substring=False,
    )


def _detectar_fonte_na_descricao(
    descricao: str,
    fontes_ativas: list[dict[str, Any]],
) -> Optional[dict[str, Any]]:
    """Detecta nome de fonte/app (ex.: iFood, Uber, 99) na descrição do item."""
    desc_n = _norm(descricao)
    if not desc_n or not fontes_ativas:
        return None
    for f in fontes_ativas:
        nome_n = _norm(f.get("nome"))
        if len(nome_n) < 2:
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(nome_n)}(?![a-z0-9])", desc_n):
            return f
    return None


def _mencionou_sobra_mes_anterior(texto: str) -> bool:
    n = _norm(texto)
    if not n:
        return False
    return any(pat in n for pat in _SOBA_MES_PASSADO_PATTERNS)


def validar_e_normalizar_rascunho(
    raw: dict[str, Any],
    contexto: VoiceUserContext,
    *,
    transcricao: Optional[str] = None,
    provedor: str = "gemini",
) -> VoiceParseResult:
    """
    Valida e normaliza a saída bruta da IA contra o `VoiceUserContext` real.
    - Bloqueia qualquer UUID alucinado.
    - Aplica Regra de Ouro de Subcategoria (somente match estrito >= 0.90).
    - Aplica regras oficiais do DemBase (Despesa, Parcelado, DemBox, Receita, Pote 6, Trabalho Card #3).
    - Retorna `VoiceParseResult` com `campos_faltantes` em português claro.
    """
    raw = raw if isinstance(raw, dict) else {}
    texto_transcrito = str(
        transcricao if transcricao is not None else (raw.get("transcricao") or "")
    ).strip()

    avisos: list[str] = []
    raw_avisos = raw.get("avisos")
    if isinstance(raw_avisos, list):
        for a in raw_avisos:
            s = str(a).strip()
            if s and s not in avisos:
                avisos.append(s)

    if raw.get("multiplos_lancamentos") and not isinstance(raw.get("lancamentos"), list):
        aviso_mult = (
            "Identifiquei mais de um lançamento no áudio. Extraí apenas o principal — "
            "grave um lançamento por vez para maior precisão."
        )
        if not any("um lançamento" in a.lower() or "mais de um" in a.lower() for a in avisos):
            avisos.append(aviso_mult)

    data_ref = _parse_data_iso(contexto.data_referencia, date.today())
    data_lanc = _parse_data_iso(raw.get("data"), data_ref)
    data_trabalho_raw = raw.get("data_trabalho")

    tipo = _normalizar_tipo(raw.get("tipo"))
    desc_limpa = re.sub(r"[\x00-\x1f\x7f]+", " ", str(raw.get("descricao") or ""))
    descricao = re.sub(r"\s+", " ", desc_limpa).strip()[:_MAX_DESCRICAO_CHARS]
    valor = _parse_valor(raw.get("valor"))
    forma = _normalizar_forma(raw.get("forma_movimentacao"))
    status_bruto = _normalizar_status(raw.get("status"))

    try:
        total_parcelas = min(_MAX_PARCELAS, max(1, int(raw.get("total_parcelas") or 1)))
    except (TypeError, ValueError):
        total_parcelas = 1

    # --- Resolução anti-alucinação de todas as entidades ---
    conta = _resolver_entidade(
        raw.get("conta_id"),
        raw.get("conta_nome"),
        contexto.contas,
    )
    cartao = _resolver_entidade(
        raw.get("cartao_id"),
        raw.get("cartao_nome"),
        contexto.cartoes,
    )
    caixinha = _resolver_entidade(
        raw.get("caixinha_id"),
        raw.get("caixinha_nome") or raw.get("dembox_nome"),
        contexto.caixinhas,
    )

    # Categorias filtradas pelo tipo (quando o registro possui campo `tipo`)
    def _cat_mesmo_tipo(cat: dict[str, Any]) -> bool:
        t_cat = _norm(cat.get("tipo"))
        if not t_cat:
            return True
        if tipo == "Receita":
            return t_cat.startswith("rec")
        return t_cat.startswith("desp")

    categoria = _resolver_entidade(
        raw.get("categoria_id"),
        raw.get("categoria_nome"),
        contexto.categorias,
        filtro_fn=_cat_mesmo_tipo,
    )
    if categoria is not None and not _cat_mesmo_tipo(categoria):
        categoria = None

    # Fallback determinístico de Categoria macro pela memória recente (match exato de descrição)
    if categoria is None and descricao and contexto.historico_recente:
        desc_n = _norm(descricao)
        for h in contexto.historico_recente:
            if not isinstance(h, dict):
                continue
            if _norm(h.get("descricao") or h.get("d")) == desc_n and h.get("categoria_id"):
                cat_mem = _resolver_entidade(
                    h.get("categoria_id"), None, contexto.categorias, filtro_fn=_cat_mesmo_tipo
                )
                if cat_mem is not None and _cat_mesmo_tipo(cat_mem):
                    categoria = cat_mem
                    break

    # Fallback determinístico reforçado por termos/marcas óbvios (Uber -> Transporte, etc.)
    # Atua apenas quando a IA não enviou categoria_id/categoria_nome (preserva anti-alucinação).
    if (
        categoria is None
        and tipo == "Despesa"
        and descricao
        and not raw.get("categoria_id")
        and not raw.get("categoria_nome")
    ):
        categoria = _inferir_categoria_por_palavras_chave(
            descricao,
            contexto.categorias,
            filtro_fn=_cat_mesmo_tipo,
        )

    # Subcategoria: REGRA DE OURO (apenas match estrito >= 0.90 dentro da categoria pai)
    cat_id_atual = str(categoria["id"]) if categoria else None
    subcategoria = _resolver_subcategoria_estrita(
        raw.get("subcategoria_id"),
        raw.get("subcategoria_nome"),
        contexto.subcategorias,
        cat_id_atual=cat_id_atual,
    )
    if subcategoria is not None:
        sub_cat_id = str(subcategoria.get("categoria_id") or "").strip()
        if cat_id_atual and sub_cat_id and sub_cat_id.lower() != cat_id_atual.lower():
            subcategoria = None
        elif not cat_id_atual and sub_cat_id:
            cat_pai = _resolver_entidade(sub_cat_id, None, contexto.categorias, filtro_fn=_cat_mesmo_tipo)
            if cat_pai is not None and _cat_mesmo_tipo(cat_pai):
                categoria = cat_pai
                cat_id_atual = str(cat_pai["id"])
            else:
                subcategoria = None

    # --- Integração nativa com Perfis de Trabalho & Fontes/Apps (Card #3) ---
    perfis_ativos = [
        p for p in (contexto.perfis_trabalho or [])
        if isinstance(p, dict) and p.get("id") and p.get("ativo") is not False
    ]
    fontes_ativas = [
        f for f in (contexto.fontes_trabalho or [])
        if isinstance(f, dict) and f.get("id") and f.get("ativo") is not False
    ]

    fonte_trabalho = _resolver_entidade(
        raw.get("fonte_trabalho_id"),
        raw.get("fonte_trabalho_nome"),
        fontes_ativas,
        limiar_fuzzy=0.80,
    )
    if fonte_trabalho is None and tipo == "Receita" and fontes_ativas:
        fonte_trabalho = _detectar_fonte_na_descricao(descricao, fontes_ativas)

    perfil_trabalho = _resolver_entidade(
        raw.get("perfil_trabalho_id"),
        raw.get("perfil_trabalho_nome"),
        perfis_ativos,
        limiar_fuzzy=0.78,
    )
    if perfil_trabalho is None and fonte_trabalho is not None and fonte_trabalho.get("perfil_trabalho_id"):
        perfil_trabalho = _resolver_entidade(
            fonte_trabalho.get("perfil_trabalho_id"), None, perfis_ativos
        )

    # Garante coerência entre fonte e perfil (fonte pertence ao perfil)
    if fonte_trabalho is not None and perfil_trabalho is not None:
        f_pt = str(fonte_trabalho.get("perfil_trabalho_id") or "").strip().lower()
        p_id = str(perfil_trabalho.get("id") or "").strip().lower()
        if f_pt and f_pt != p_id:
            fonte_trabalho = None

    # Despesa não usa fonte_trabalho_id (fontes são canais de ganho)
    if tipo != "Receita":
        fonte_trabalho = None

    # Se perfil de trabalho foi identificado, herda categoria/subcategoria âncora quando ausentes
    if perfil_trabalho is not None:
        if categoria is None and perfil_trabalho.get("categoria_ancora_id"):
            cat_anc = _resolver_entidade(
                perfil_trabalho.get("categoria_ancora_id"),
                None,
                contexto.categorias,
            )
            if cat_anc is not None:
                categoria = cat_anc
                cat_id_atual = str(cat_anc["id"])
        if subcategoria is None and perfil_trabalho.get("subcategoria_ancora_id"):
            sub_anc = _resolver_subcategoria_estrita(
                perfil_trabalho.get("subcategoria_ancora_id"),
                None,
                contexto.subcategorias,
                cat_id_atual=cat_id_atual,
            )
            if sub_anc is not None:
                subcategoria = sub_anc

    # Detecção automática pela âncora caso ainda não tenha perfil_trabalho
    if perfil_trabalho is None and categoria is not None:
        perfil_trabalho = detectar_perfil_trabalho_por_ancora(
            perfis_ativos,
            str(categoria["id"]),
            str(subcategoria["id"]) if subcategoria else None,
        )

    pote = _resolver_entidade(
        raw.get("pote_id"),
        raw.get("pote_nome"),
        contexto.potes,
    )
    if pote is None and raw.get("pote_posicao") is not None:
        try:
            pos_alvo = int(raw["pote_posicao"])
            for p in contexto.potes:
                if isinstance(p, dict) and p.get("id") and int(p.get("posicao") or 0) == pos_alvo:
                    pote = p
                    break
        except (TypeError, ValueError):
            pass

    membro = _resolver_entidade(
        raw.get("membro_id"),
        raw.get("membro_nome"),
        contexto.membros,
    )
    if membro is None and perfil_trabalho is not None and perfil_trabalho.get("membro_id"):
        membro = _resolver_entidade(perfil_trabalho.get("membro_id"), None, contexto.membros)

    regra = _normalizar_regra(raw.get("regra"))
    competencia_mes: Optional[str] = None
    status = status_bruto
    data_trabalho_iso: Optional[str] = None

    # --- Regras por cenário ---
    if tipo == "Receita":
        regra = None
        pote = None
        cartao = None
        caixinha = None
        total_parcelas = 1
        competencia_mes = None
        if forma in ("Crédito", "Caixinha") or forma is None:
            forma = "Pix"

        # Herda conta padrão da fonte ou do perfil de trabalho se não informada
        if conta is None and fonte_trabalho is not None and fonte_trabalho.get("conta_padrao_id"):
            conta = _resolver_entidade(fonte_trabalho.get("conta_padrao_id"), None, contexto.contas)
        if conta is None and perfil_trabalho is not None and perfil_trabalho.get("conta_padrao_id"):
            conta = _resolver_entidade(perfil_trabalho.get("conta_padrao_id"), None, contexto.contas)

        # Competência vs Caixa para Receita de Perfil de Trabalho com prazo de repasse
        if perfil_trabalho is not None:
            dt_trab = _parse_data_iso(data_trabalho_raw, data_lanc)
            data_trabalho_iso = dt_trab.isoformat()
            prazo_dias = int(fonte_trabalho.get("prazo_repasse_dias") or 0) if fonte_trabalho else 0
            if prazo_dias > 0:
                if status is None:
                    status = "Pendente"
                if status == "Pendente" and data_lanc <= dt_trab:
                    data_lanc = date.fromisoformat(
                        calcular_data_repasse_prevista(data_trabalho_iso, prazo_dias)
                    )
        if status is None:
            status = "Pendente" if data_lanc > data_ref else "Pago"
    else:
        if caixinha is not None and forma in (None, "Caixinha"):
            forma = "Caixinha"
        elif total_parcelas > 1 and forma is None:
            forma = "Crédito"
        elif cartao is not None and forma is None:
            forma = "Crédito"

        if forma == "Caixinha":
            cartao = None
            total_parcelas = 1
            status = "Pago"
            if caixinha is not None:
                if pote is None and caixinha.get("pote_id"):
                    pote = _resolver_entidade(caixinha.get("pote_id"), None, contexto.potes)
                if categoria is None and caixinha.get("categoria_id"):
                    cat_box = _resolver_entidade(
                        caixinha.get("categoria_id"),
                        None,
                        contexto.categorias,
                        filtro_fn=_cat_mesmo_tipo,
                    )
                    if cat_box is not None and _cat_mesmo_tipo(cat_box):
                        categoria = cat_box
                        cat_id_atual = str(cat_box["id"])
                if subcategoria is None and caixinha.get("subcategoria_id"):
                    sub_box = _resolver_subcategoria_estrita(
                        caixinha.get("subcategoria_id"),
                        None,
                        contexto.subcategorias,
                        cat_id_atual=cat_id_atual,
                    )
                    if sub_box is not None:
                        subcategoria = sub_box
                if conta is None and caixinha.get("conta_id"):
                    conta = _resolver_entidade(caixinha.get("conta_id"), None, contexto.contas)
                if membro is None and caixinha.get("membro_id"):
                    membro = _resolver_entidade(caixinha.get("membro_id"), None, contexto.membros)
                # Re-detecta perfil de trabalho se categoria veio da caixinha
                if perfil_trabalho is None and categoria is not None:
                    perfil_trabalho = detectar_perfil_trabalho_por_ancora(
                        perfis_ativos,
                        str(categoria["id"]),
                        str(subcategoria["id"]) if subcategoria else None,
                    )
        elif forma == "Crédito":
            conta = None
            caixinha = None
            status = "Pendente"
        else:
            cartao = None
            caixinha = None
            total_parcelas = 1
            if status is None:
                status = "Pendente" if data_lanc > data_ref else "Pago"

        if perfil_trabalho is not None:
            dt_trab = _parse_data_iso(data_trabalho_raw, data_lanc)
            data_trabalho_iso = dt_trab.isoformat()

        # Inferência de regra a partir do Pote (se existir)
        if pote is not None:
            regra_pote = _inferir_regra_do_pote(pote)
            if regra_pote:
                regra = regra_pote
        elif regra is None and categoria is not None and categoria.get("pote_id"):
            pote_cat = _resolver_entidade(categoria.get("pote_id"), None, contexto.potes)
            if pote_cat is not None:
                pote = pote_cat
                regra = _inferir_regra_do_pote(pote_cat)

        # Pote 6 (Investimento) — SEMPRE identificado por posicao == 6 (NUNCA pelo nome!)
        pote_posicao = int(pote.get("posicao") or 0) if pote is not None else None
        if pote_posicao == 6:
            sobra_anterior = bool(raw.get("sobra_mes_anterior")) or _mencionou_sobra_mes_anterior(
                texto_transcrito
            )
            if sobra_anterior:
                competencia_mes = _primeiro_dia_mes_anterior(data_ref)
            else:
                competencia_mes = _parse_competencia_iso(raw.get("competencia_mes"))
        else:
            competencia_mes = None

    pote_posicao_final = int(pote.get("posicao") or 0) if pote is not None else None

    # --- Validação de campos obrigatórios (`campos_faltantes`) ---
    campos_faltantes: list[str] = []

    if valor is None or valor <= 0:
        campos_faltantes.append("Falta definir o valor")
    if not descricao:
        campos_faltantes.append("Falta definir a descrição")
    if categoria is None:
        campos_faltantes.append("Falta definir a categoria")

    if tipo == "Receita":
        if conta is None:
            campos_faltantes.append("Falta definir a conta")
    else:
        if forma is None:
            campos_faltantes.append("Falta definir a forma de pagamento")
        elif forma == "Crédito":
            if cartao is None:
                campos_faltantes.append("Falta definir o cartão de crédito")
        elif forma == "Caixinha":
            if caixinha is None:
                campos_faltantes.append("Falta definir o DemBox")
        else:
            if conta is None:
                campos_faltantes.append("Falta definir a conta")

        if pote is None and contexto.potes:
            campos_faltantes.append("Falta definir o pote")
        if regra is None:
            campos_faltantes.append("Falta definir a regra")

    labels: dict[str, Any] = {
        "conta_nome": conta.get("nome") if conta else None,
        "cartao_nome": cartao.get("nome") if cartao else None,
        "caixinha_nome": caixinha.get("nome") if caixinha else None,
        "categoria_nome": categoria.get("nome") if categoria else None,
        "subcategoria_nome": subcategoria.get("nome") if subcategoria else None,
        "pote_nome": pote.get("nome") if pote else None,
        "pote_posicao": pote_posicao_final,
        "membro_nome": membro.get("nome") if membro else None,
        "perfil_trabalho_nome": perfil_trabalho.get("nome") if perfil_trabalho else None,
        "perfil_trabalho_tipo": perfil_trabalho.get("tipo") if perfil_trabalho else None,
        "perfil_trabalho_cor": perfil_trabalho.get("cor") if perfil_trabalho else None,
        "fonte_trabalho_nome": fonte_trabalho.get("nome") if fonte_trabalho else None,
        "fonte_trabalho_cor": fonte_trabalho.get("cor") if fonte_trabalho else None,
    }

    dados_estruturados: dict[str, Any] = {
        "tipo": tipo,
        "descricao": descricao,
        "valor": valor,
        "data": data_lanc.isoformat(),
        "data_trabalho": data_trabalho_iso,
        "forma_movimentacao": forma,
        "conta_id": str(conta["id"]) if conta else None,
        "cartao_id": str(cartao["id"]) if cartao else None,
        "caixinha_id": str(caixinha["id"]) if caixinha else None,
        "categoria_id": str(categoria["id"]) if categoria else None,
        "subcategoria_id": str(subcategoria["id"]) if subcategoria else None,
        "pote_id": str(pote["id"]) if pote else None,
        "regra": regra,
        "membro_id": str(membro["id"]) if membro else None,
        "perfil_trabalho_id": str(perfil_trabalho["id"]) if perfil_trabalho else None,
        "perfil_trabalho_nome": perfil_trabalho.get("nome") if perfil_trabalho else None,
        "fonte_trabalho_id": str(fonte_trabalho["id"]) if fonte_trabalho else None,
        "fonte_trabalho_nome": fonte_trabalho.get("nome") if fonte_trabalho else None,
        "total_parcelas": total_parcelas,
        "competencia_mes": competencia_mes,
        "status": status or "Pago",
        "_labels": labels,
    }

    return VoiceParseResult(
        transcricao=texto_transcrito,
        dados_estruturados=dados_estruturados,
        campos_faltantes=campos_faltantes,
        avisos=avisos,
        completo=(len(campos_faltantes) == 0),
        provedor=provedor,
    )


def validar_e_normalizar_lote(
    raw: dict[str, Any],
    contexto: VoiceUserContext,
    *,
    transcricao: Optional[str] = None,
    provedor: str = "gemini",
    latencia_ms: int = 0,
) -> VoiceBatchParseResult:
    """
    Valida e normaliza uma resposta V2 em lote (`raw["lancamentos"]`) ou
    legada (objeto único) retornando `VoiceBatchParseResult`.
    """
    raw = raw if isinstance(raw, dict) else {}
    texto_transcrito = str(
        transcricao if transcricao is not None else (raw.get("transcricao") or "")
    ).strip()

    avisos_lote: list[str] = []
    if isinstance(raw.get("avisos"), list):
        for a in raw["avisos"]:
            s = str(a).strip()
            if s and s not in avisos_lote:
                avisos_lote.append(s)

    brutos = raw.get("lancamentos")
    if isinstance(brutos, list):
        lista_itens_raw = [it for it in brutos if isinstance(it, dict)][:_MAX_ITENS_LOTE]
    else:
        lista_itens_raw = [raw]

    itens_validados: list[VoiceParseResult] = []
    for item_raw in lista_itens_raw:
        item_res = validar_e_normalizar_rascunho(
            item_raw,
            contexto,
            transcricao=texto_transcrito,
            provedor=provedor,
        )
        itens_validados.append(item_res)

    return VoiceBatchParseResult(
        transcricao=texto_transcrito,
        itens=itens_validados,
        avisos=avisos_lote,
        provedor=provedor,
        latencia_ms=max(0, int(latencia_ms or 0)),
    )


def rascunho_para_prefill(dados_estruturados: dict[str, Any]) -> dict[str, Any]:
    """
    Converte `dados_estruturados` canônico do rascunho de voz para o dicionário
    `prefill` aceito por `abrir_lancamento_async` / `LancamentoFormState`.
    """
    d = dados_estruturados if isinstance(dados_estruturados, dict) else {}
    return {
        "tipo": d.get("tipo") or "Despesa",
        "descricao": d.get("descricao") or "",
        "valor": d.get("valor"),
        "data": d.get("data"),
        "data_trabalho": d.get("data_trabalho"),
        "forma_movimentacao": d.get("forma_movimentacao"),
        "conta_id": d.get("conta_id"),
        "cartao_id": d.get("cartao_id"),
        "caixinha_id": d.get("caixinha_id"),
        "categoria_id": d.get("categoria_id"),
        "subcategoria_id": d.get("subcategoria_id"),
        "pote_id": d.get("pote_id"),
        "regra": d.get("regra"),
        "membro_id": d.get("membro_id"),
        "perfil_trabalho_id": d.get("perfil_trabalho_id"),
        "perfil_trabalho_nome": d.get("perfil_trabalho_nome"),
        "fonte_trabalho_id": d.get("fonte_trabalho_id"),
        "fonte_trabalho_nome": d.get("fonte_trabalho_nome"),
        "total_parcelas": int(d.get("total_parcelas") or 1),
        "competencia_mes": d.get("competencia_mes"),
        "status": d.get("status") or "Pago",
    }
