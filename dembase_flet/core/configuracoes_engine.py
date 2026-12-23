"""
=============================================================================
DemBase v3 — core/configuracoes_engine.py
Motor puro (ZERO imports de Flet) da tela `Configurações` (Fase 3):
  - Contrato de estado (`ConfiguracoesState`)
  - Resolução de deep-links / aliases para as 4 seções consolidadas
  - Recálculo dinâmico dos 6 Potes + Resumo do Rail (fonte única: core/potes.py)
  - Filtro em tempo real e contagem de Categorias & Subcategorias
  - Helpers de Aparência & Tema e Widgets da Tela Inicial
  - Verificação da trava de segurança do Modo Demo / Vitrine
=============================================================================
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable
import unicodedata

from core import potes as P

# =============================================================================
# CONSTANTES & METADADOS DAS 4 SEÇÕES
# =============================================================================
SECOES_VALIDAS: tuple[str, ...] = ("metas", "categorias", "aparencia", "conta")
SECAO_PADRAO: str = "metas"

PRESETS_PCT_GUARDAR: tuple[float, ...] = (0.0, 20.0, 30.0, 50.0, 70.0, 100.0)
LIMITE_SUBCATEGORIAS_VISIVEIS: int = 6
POTES_AUTO_POSICOES: tuple[int, ...] = (1, 3, 5)
POSICAO_PARA_NOME_AUTO: dict[int, str] = {
    1: "Contas Fixas",
    3: "Metas",
    5: "Evolução",
}

SECOES_MENU: tuple[dict[str, str], ...] = (
    {"id": "metas",      "titulo": "Metas (6 Potes)",    "subtitulo": "Motor dinâmico mensal"},
    {"id": "categorias", "titulo": "Categorias",         "subtitulo": "Árvore e subcategorias"},
    {"id": "aparencia",  "titulo": "Aparência & Início", "subtitulo": "Tema e gráficos da Home"},
    {"id": "conta",      "titulo": "Conta & Sistema",    "subtitulo": "Perfil e modo vitrine"},
)

TEMAS_OPCOES: tuple[dict[str, str], ...] = (
    {"chave": "system", "titulo": "Acompanhar Sistema", "subtitulo": "Ajusta ao aparelho",        "badge": "Sistema ativo"},
    {"chave": "dark",   "titulo": "Modo Escuro",        "subtitulo": "Visual noturno confortável", "badge": "Modo Escuro ativo"},
    {"chave": "light",  "titulo": "Modo Claro",         "subtitulo": "Para ambientes iluminados",  "badge": "Modo Claro ativo"},
)

_MESES_NOMES_PT: tuple[str, ...] = (
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
)

_MESES_CURTOS_PT: tuple[str, ...] = (
    "Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
    "Jul", "Ago", "Set", "Out", "Nov", "Dez",
)

_ALIASES_SECAO: dict[str, str] = {
    "metas": "metas",
    "potes": "metas",
    "pote": "metas",
    "6potes": "metas",
    "6_potes": "metas",
    "categorias": "categorias",
    "categoria": "categorias",
    "subcategorias": "categorias",
    "aparencia": "aparencia",
    "tema": "aparencia",
    "temas": "aparencia",
    "graficos": "aparencia",
    "grafico": "aparencia",
    "dashboard": "aparencia",
    "widgets": "aparencia",
    "inicio": "aparencia",
    "perfil": "conta",
    "demo": "conta",
    "vitrine": "conta",
    "demonstracao": "conta",
    "conta": "conta",
    "sistema": "conta",
}


def _norm(texto: str | None) -> str:
    s = str(texto or "").strip().lower()
    return "".join(
        ch for ch in unicodedata.normalize("NFD", s)
        if unicodedata.category(ch) != "Mn"
    )


# =============================================================================
# DEEP-LINKS & ALIASES
# =============================================================================
def resolver_secao_config(aba: str | None) -> str:
    """
    Mapeia nomes legados ou aliases de query string para uma das 4 seções:
    'metas', 'categorias', 'aparencia', 'conta'.
    """
    chave = _norm(aba)
    return _ALIASES_SECAO.get(chave, SECAO_PADRAO)


def extrair_secao_de_rota(rota: str | None = None, match: Any = None) -> tuple[str, bool]:
    """
    Extrai `aba` ou `secao` de `match.query` ou da query string de `rota`.
    Retorna `(secao_resolvida, teve_query_explicita)`.
    """
    valor_raw: str | None = None
    if match is not None:
        query = getattr(match, "query", None)
        if isinstance(query, dict):
            valor_raw = query.get("aba") or query.get("secao")
        elif query is not None and hasattr(query, "get"):
            valor_raw = query.get("aba") or query.get("secao")

    if not valor_raw and rota and "?" in str(rota):
        try:
            q_part = str(rota).split("?", 1)[1]
            for kv in q_part.split("&"):
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    if k.strip().lower() in ("aba", "secao") and v.strip():
                        valor_raw = v.strip()
                        break
        except Exception:
            pass

    if valor_raw is not None and str(valor_raw).strip():
        return resolver_secao_config(str(valor_raw)), True
    return SECAO_PADRAO, False


# =============================================================================
# CONTRATO DE ESTADO (ConfiguracoesState)
# =============================================================================
@dataclass
class ConfiguracoesState:
    secao_ativa: str = SECAO_PADRAO
    mes_metas: tuple[int, int] = field(default_factory=lambda: (date.today().year, date.today().month))
    simular_receita: bool = False
    receita_simulada: Decimal | float | None = None
    busca_categoria: str = ""
    potes_manuais: set[str] = field(default_factory=set)
    valores_manuais_potes: dict[int, float] = field(default_factory=dict)
    dia_a_dia_teto_manual: float | None = None
    pct_investimento: float = 50.0
    categorias_expandidas: set[str] = field(default_factory=set)
    menu_interno_recolhido: bool = False


def avancar_mes_metas(state: ConfiguracoesState, delta: int) -> tuple[int, int]:
    """Avança ou retrocede `state.mes_metas` em `delta` meses."""
    ano, mes = state.mes_metas
    total = int(ano) * 12 + (int(mes) - 1) + int(delta)
    novo_ano = total // 12
    novo_mes = (total % 12) + 1
    state.mes_metas = (novo_ano, novo_mes)
    return state.mes_metas


def obter_intervalo_mes_pt(ano: int, mes: int) -> tuple[str, str, str]:
    """Retorna `(data_ini_iso, data_fim_iso, texto_intervalo_br)`."""
    a = int(ano)
    m = max(1, min(12, int(mes)))
    ult = calendar.monthrange(a, m)[1]
    di = f"{a:04d}-{m:02d}-01"
    df = f"{a:04d}-{m:02d}-{ult:02d}"
    return di, df, f"01/{m:02d} a {ult:02d}/{m:02d}/{a:04d}"


def formatar_mes_ano_pt(ano: int, mes: int) -> str:
    m = max(1, min(12, int(mes)))
    return f"{_MESES_NOMES_PT[m - 1]} / {int(ano)}"


def formatar_mes_curto_ano_pt(ano: int, mes: int) -> str:
    m = max(1, min(12, int(mes)))
    return f"{_MESES_CURTOS_PT[m - 1]}/{int(ano)}"


def parse_valor_moeda_br(texto: str | None) -> float:
    bruto = str(texto or "").replace("R$", "").replace(" ", "").strip()
    if not bruto:
        return 0.0
    if "," in bruto:
        bruto = bruto.replace(".", "").replace(",", ".")
    try:
        return round(max(0.0, float(bruto)), 2)
    except ValueError:
        return 0.0


def formatar_percentual_br(valor: Decimal | float, casas_max: int = 2) -> str:
    val = round(float(valor or 0.0), casas_max)
    if abs(val - round(val)) < 0.005:
        return f"{int(round(val))}%"
    if casas_max >= 2 and abs(val * 10 - round(val * 10)) < 0.05:
        return f"{val:.1f}%".replace(".", ",")
    return f"{val:.{casas_max}f}%".replace(".", ",")


def sincronizar_estado_dinamico_mes(
    state: ConfiguracoesState,
    *,
    pct_investimento: float = 50.0,
    dia_a_dia_teto_manual: float | None = None,
    modos_potes: dict | None = None,
) -> None:
    """Popula `ConfiguracoesState` a partir dos dados persistidos do mês."""
    state.pct_investimento = round(max(0.0, min(100.0, float(pct_investimento))), 1)
    state.dia_a_dia_teto_manual = (
        round(max(0.0, float(dia_a_dia_teto_manual)), 2)
        if dia_a_dia_teto_manual is not None
        else None
    )
    state.potes_manuais.clear()
    state.valores_manuais_potes.clear()
    if isinstance(modos_potes, dict):
        for pos in POTES_AUTO_POSICOES:
            cfg = modos_potes.get(str(pos))
            if isinstance(cfg, dict) and str(cfg.get("modo") or "") == "manual":
                nome_auto = POSICAO_PARA_NOME_AUTO[pos]
                state.potes_manuais.add(nome_auto)
                state.valores_manuais_potes[pos] = round(max(0.0, float(cfg.get("valor") or 0.0)), 2)


def construir_modos_potes(state: ConfiguracoesState, gastos_reais: dict[int, float] | None = None) -> dict[str, dict]:
    """Constrói o dicionário `modos_potes` esperado por `core.potes` e `potes_service`."""
    gastos = gastos_reais or {}
    modos: dict[str, dict] = {}
    for pos in POTES_AUTO_POSICOES:
        nome_auto = POSICAO_PARA_NOME_AUTO[pos]
        if nome_auto in state.potes_manuais:
            val = state.valores_manuais_potes.get(pos, float(gastos.get(pos, 0.0) or 0.0))
            modos[str(pos)] = {"modo": "manual", "valor": round(max(0.0, float(val)), 2)}
    return modos


def alternar_pote_auto(state: ConfiguracoesState, posicao: int, auto_on: bool, gasto_real: float = 0.0) -> None:
    if posicao not in POSICAO_PARA_NOME_AUTO:
        return
    nome_auto = POSICAO_PARA_NOME_AUTO[posicao]
    if auto_on:
        state.potes_manuais.discard(nome_auto)
    else:
        state.potes_manuais.add(nome_auto)
        if posicao not in state.valores_manuais_potes:
            state.valores_manuais_potes[posicao] = round(max(0.0, float(gasto_real or 0.0)), 2)


def definir_valor_manual_pote(state: ConfiguracoesState, posicao: int, valor: float) -> None:
    if posicao not in POSICAO_PARA_NOME_AUTO:
        return
    nome_auto = POSICAO_PARA_NOME_AUTO[posicao]
    state.potes_manuais.add(nome_auto)
    state.valores_manuais_potes[posicao] = round(max(0.0, float(valor or 0.0)), 2)


def definir_dia_a_dia_manual(state: ConfiguracoesState, valor: float) -> None:
    state.dia_a_dia_teto_manual = round(max(0.0, float(valor or 0.0)), 2)


def usar_mes_anterior_dia_a_dia(state: ConfiguracoesState, gasto_mes_anterior: float) -> float:
    """Restaura Dia a Dia para a base do mês anterior (limpa override manual)."""
    state.dia_a_dia_teto_manual = None
    return round(max(0.0, float(gasto_mes_anterior or 0.0)), 2)


def definir_pct_guardar(state: ConfiguracoesState, pct: float) -> float:
    val = round(max(0.0, min(100.0, float(pct or 0.0))), 1)
    state.pct_investimento = val
    return val


def alternar_simulacao_receita(
    state: ConfiguracoesState,
    ativo: bool,
    receita_real_fallback: Decimal | float = 0.0,
) -> None:
    state.simular_receita = bool(ativo)
    if state.simular_receita:
        if state.receita_simulada is None:
            state.receita_simulada = Decimal(str(round(max(0.0, float(receita_real_fallback or 0.0)), 2)))
    else:
        state.receita_simulada = None


def definir_receita_simulada(state: ConfiguracoesState, valor: Decimal | float | str) -> Decimal:
    if isinstance(valor, str):
        dec = Decimal(str(parse_valor_moeda_br(valor)))
    else:
        dec = Decimal(str(round(max(0.0, float(valor or 0.0)), 2)))
    state.receita_simulada = dec
    return dec


def restaurar_modo_auto_padrao(state: ConfiguracoesState, pct_padrao: float = 50.0) -> None:
    """Restaura todos os potes para Modo Auto, limpa Dia a Dia manual e volta slider para 50%."""
    state.potes_manuais.clear()
    state.valores_manuais_potes.clear()
    state.dia_a_dia_teto_manual = None
    state.pct_investimento = round(max(0.0, min(100.0, float(pct_padrao))), 1)


def _normalizar_percentuais_100(por_pos: dict[int, dict]) -> list[Decimal]:
    raw = [max(0.0, float(por_pos[pos]["percentual"])) for pos in range(1, 7)]
    soma = sum(raw)
    if soma > 0:
        norm = [
            Decimal(str((v / soma) * 100.0)).quantize(P.CENTAVO, rounding=ROUND_HALF_UP)
            for v in raw
        ]
    else:
        norm = [Decimal(str(d["percentual"])).quantize(P.CENTAVO) for d in P.POTES_PADRAO]
    diff = P.TOTAL_PERCENTUAL - sum(norm, Decimal("0"))
    if diff != Decimal("0") and norm:
        idx_maior = max(range(6), key=lambda i: norm[i])
        norm[idx_maior] = (norm[idx_maior] + diff).quantize(P.CENTAVO)
    return norm


def recalcular_metas_snapshot(
    state: ConfiguracoesState,
    potes: Iterable[Any],
    contexto_mes: dict | None,
    *,
    piso_custos_fixos: float = 1150.0,
    renda_referencia: Decimal | float = Decimal("0"),
) -> dict:
    """
    Calcula o snapshot completo de Metas (6 Potes) e o Resumo do Rail
    em tempo real usando `core.potes.calcular_arquitetura_unificada_potes`.
    """
    ctx = contexto_mes or {}
    gastos = ctx.get("gastos") or {}
    gastos_ant = ctx.get("gastos_mes_anterior") or {}
    qtd = ctx.get("qtd") or {}

    renda_real = float(ctx.get("renda") or 0.0)
    if state.simular_receita and state.receita_simulada is not None:
        receita_base = max(0.0, float(state.receita_simulada))
        fonte_renda = "simulada"
    elif renda_real > 0:
        receita_base = round(renda_real, 2)
        fonte_renda = "real"
    elif float(renda_referencia or 0.0) > 0:
        receita_base = round(float(renda_referencia), 2)
        fonte_renda = "referencia"
    else:
        receita_base = 5000.00
        fonte_renda = "padrao"

    potes_por_pos: dict[int, Any] = {}
    for p in potes:
        pos = int(getattr(p, "posicao", None) or (p.get("posicao") if isinstance(p, dict) else 0) or 0)
        if 1 <= pos <= 6:
            potes_por_pos[pos] = p

    potes_in = []
    for pos in range(1, 7):
        p = potes_por_pos.get(pos)
        padrao = P.POTES_PADRAO[pos - 1]
        pid = getattr(p, "id", None) or (p.get("id") if isinstance(p, dict) else "") or f"pote-{pos}"
        pnome = getattr(p, "nome", None) or (p.get("nome") if isinstance(p, dict) else "") or padrao["nome"]
        pcor = getattr(p, "cor", None) or (p.get("cor") if isinstance(p, dict) else "") or padrao["cor"]
        ppct = float(getattr(p, "percentual", None) or (p.get("percentual") if isinstance(p, dict) else 0) or padrao["percentual"])
        potes_in.append({
            "id": pid,
            "posicao": pos,
            "nome": pnome,
            "cor": pcor,
            "percentual": ppct,
            "gasto": float(gastos.get(pos, 0.0) or 0.0),
            "gasto_mes_anterior": float(gastos_ant.get(pos, 0.0) or 0.0),
            "qtd_transacoes": int(qtd.get(pos, 0) or 0),
        })

    modos_potes = construir_modos_potes(state, gastos)
    arch = P.calcular_arquitetura_unificada_potes(
        receitas=receita_base,
        potes=potes_in,
        piso_custos_fixos=piso_custos_fixos,
        slider_pct_investimento=state.pct_investimento,
        protecao_fluxo=None,
        travar_pelo_teto_seguro=False,
        gastos_mes_anterior=gastos_ant,
        media_3m_dia_a_dia=float(ctx.get("media_3m_dia_a_dia") or 0.0),
        dia_a_dia_teto_manual=state.dia_a_dia_teto_manual,
        modos_potes=modos_potes,
        eh_mes_fechado=False,
    )

    por_pos = {p["posicao"]: p for p in arch["potes"]}
    cl = arch["caixa_livre"]
    compromissos_total = round(
        por_pos[1]["previsto"] + por_pos[2]["previsto"] + por_pos[3]["previsto"] + por_pos[5]["previsto"],
        2,
    )
    compromissos_pct = round((compromissos_total / receita_base) * 100.0, 1) if receita_base > 0 else 0.0

    ano, mes = state.mes_metas
    return {
        "arch": arch,
        "por_pos": por_pos,
        "receita_base": receita_base,
        "receita_real": round(renda_real, 2),
        "fonte_renda": fonte_renda,
        "compromissos_total": compromissos_total,
        "compromissos_pct": compromissos_pct,
        "retido_colchao": round(float(arch.get("retido_outros_potes") or 0.0), 2),
        "caixa_livre": round(float(cl.get("sobra_mes") or 0.0), 2),
        "pct_guardar": float(cl.get("pct_slider_investimento") or state.pct_investimento),
        "pct_prazeres": float(cl.get("pct_slider_livre") or (100.0 - state.pct_investimento)),
        "liberdade": por_pos[6],
        "prazeres": por_pos[4],
        "caixa_livre_detalhes": cl,
        "soma_percentuais": float(arch.get("soma_percentuais") or 100.0),
        "percentuais_salvar": _normalizar_percentuais_100(por_pos),
        "eh_mes_fechado": bool(ctx.get("eh_mes_fechado", False)),
        "resumo_rail": {
            "titulo": f"Resumo · {formatar_mes_curto_ano_pt(ano, mes)}",
            "badge": "Histórico" if ctx.get("eh_mes_fechado") else "Motor Ativo",
            "receita_base": receita_base,
            "compromissos_pct": compromissos_pct,
            "caixa_livre": round(float(cl.get("sobra_mes") or 0.0), 2),
        },
    }


# =============================================================================
# CATEGORIAS: FILTRO EM TEMPO REAL & CONTAGEM
# =============================================================================
def filtrar_categorias_e_subcategorias(
    categorias: list[dict] | None,
    subcategorias: list[dict] | None,
    termo: str = "",
) -> dict:
    """
    Filtra categorias e subcategorias em memória (case-insensitive e sem acentos)
    e retorna itens estruturados + contadores dinâmicos.
    """
    cats = list(categorias or [])
    subs = list(subcategorias or [])
    q = _norm(termo)

    subs_por_cat: dict[str, list[dict]] = {}
    for s in subs:
        cid = str(s.get("categoria_id") or "")
        subs_por_cat.setdefault(cid, []).append(s)

    itens: list[dict] = []
    total_subs_filtradas = 0
    for cat in cats:
        cid = str(cat.get("id") or "")
        nome_cat = str(cat.get("nome") or "Sem Nome")
        subs_cat = subs_por_cat.get(cid, [])

        if not q:
            subs_visiveis = subs_cat
        else:
            cat_bate = q in _norm(nome_cat)
            subs_bateram = [s for s in subs_cat if q in _norm(s.get("nome"))]
            if cat_bate:
                subs_visiveis = subs_cat
            elif subs_bateram:
                subs_visiveis = subs_bateram
            else:
                continue

        total_subs_filtradas += len(subs_visiveis)
        itens.append({
            "categoria": cat,
            "subcategorias": subs_visiveis,
        })

    n_cats = len(itens)
    rot_cat = "categoria" if n_cats == 1 else "categorias"
    rot_sub = "subcategoria" if total_subs_filtradas == 1 else "subcategorias"
    return {
        "itens": itens,
        "total_categorias": n_cats,
        "total_subcategorias": total_subs_filtradas,
        "total_geral_categorias": len(cats),
        "total_geral_subcategorias": len(subs),
        "badge_texto": f"{n_cats} {rot_cat} · {total_subs_filtradas} {rot_sub}",
    }


def _simular_linhas_chips(
    nomes: list[str],
    *,
    max_unidades_linha: int = 66,
    overhead_chip: int = 11,
    extra_final: int = 0,
) -> int:
    """Estima quantas linhas os chips (e eventual pílula extra no final) ocupam."""
    custos = [min(max_unidades_linha, len(str(n or "").strip()) + overhead_chip) for n in nomes]
    if extra_final > 0:
        custos.append(extra_final)
    if not custos:
        return 0
    linhas = 1
    usado = 0
    for custo in custos:
        if usado == 0:
            usado = custo
        elif usado + 1 + custo <= max_unidades_linha:
            usado += 1 + custo
        else:
            linhas += 1
            usado = custo
    return linhas


def particionar_subcategorias_visiveis(
    subcategorias: list[dict] | None,
    *,
    expandida: bool = False,
    tem_busca: bool = False,
    limite: int = LIMITE_SUBCATEGORIAS_VISIVEIS,
    max_linhas: int = 2,
    max_unidades_linha: int = 66,
) -> tuple[list[dict], int]:
    """
    Limita as subcategorias exibidas no estado padrão de um card de categoria
    para caberem em `max_linhas` linhas uniformes (respeitando tanto `limite`
    quanto a largura estimada dos nomes, reservando espaço para '+N ver mais').
    Quando há busca ativa (`tem_busca=True`) ou o card está expandido, exibe todas.
    Retorna `(subcategorias_visiveis, qtd_ocultas)`.
    """
    lista = list(subcategorias or [])
    lim = max(1, int(limite))
    if tem_busca or expandida or not lista:
        return lista, 0

    nomes = [str(s.get("nome") or "") for s in lista]
    if len(lista) <= lim and _simular_linhas_chips(nomes, max_unidades_linha=max_unidades_linha) <= max_linhas:
        return lista, 0

    # Escolhe a maior quantidade (<= min(lim, len(lista)-1)) que cabe em `max_linhas` junto com '+N ver mais'
    max_candidato = min(lim, len(lista) - 1)
    melhor_k = 1
    for k in range(max_candidato, 0, -1):
        linhas_com_botao = _simular_linhas_chips(
            nomes[:k],
            max_unidades_linha=max_unidades_linha,
            extra_final=16,
        )
        if linhas_com_botao <= max_linhas:
            melhor_k = k
            break

    return lista[:melhor_k], len(lista) - melhor_k


def alternar_categoria_expandida(state: ConfiguracoesState, cat_id: str) -> bool:
    """Alterna o estado expandido/recolhido de um card de categoria e retorna o novo valor."""
    cid = str(cat_id or "")
    if not cid:
        return False
    if cid in state.categorias_expandidas:
        state.categorias_expandidas.discard(cid)
        return False
    state.categorias_expandidas.add(cid)
    return True


def distribuir_cards_duas_colunas(
    itens: list[Any],
    peso_fn=None,
) -> tuple[list[Any], list[Any]]:
    """
    Distribui itens em duas colunas independentes (estilo masonry) balanceando
    pelo peso visual (ex: número de subcategorias visíveis) para evitar espaços
    vazios desproporcionais entre cards altos e baixos.
    """
    col_esq: list[Any] = []
    col_dir: list[Any] = []
    peso_esq = 0
    peso_dir = 0
    for item in itens:
        p = int(peso_fn(item)) if callable(peso_fn) else 1
        if peso_esq <= peso_dir:
            col_esq.append(item)
            peso_esq += max(1, p)
        else:
            col_dir.append(item)
            peso_dir += max(1, p)
    return col_esq, col_dir


# =============================================================================
# APARÊNCIA & WIDGETS
# =============================================================================
def obter_badge_tema_ativo(preferencia: str | None) -> str:
    pref = str(preferencia or "dark").strip().lower()
    for op in TEMAS_OPCOES:
        if op["chave"] == pref:
            return op["badge"]
    return "Modo Escuro ativo"


def contar_widgets_ativos(catalogo: list[dict], ativos_ids: Iterable[str]) -> tuple[int, int, str]:
    total = len(catalogo)
    ativos_set = set(ativos_ids or [])
    ativos = sum(1 for item in catalogo if item.get("id") in ativos_set)
    return ativos, total, f"{ativos} de {total} ativos"


# =============================================================================
# TRAVA DE SEGURANÇA DO MODO DEMO
# =============================================================================
def verificar_permissao_modo_demo(uid: str | None, email: str | None) -> tuple[bool, str]:
    """
    Verifica sem efeitos colaterais se o usuário atual tem permissão para
    executar ações do Modo Demo / Vitrine (restrito a teste@dembase.com).
    """
    if not uid:
        return False, "Usuário não autenticado."
    try:
        from services.demo_generator import SecurityDemoError, validar_seguranca_demo
        validar_seguranca_demo(str(uid), str(email or ""))
        return True, "Conta de testes autorizada (teste@dembase.com)."
    except SecurityDemoError as ex:
        from core import security as _sec
        return False, _sec.mensagem_erro_amigavel(ex, fallback="Operação restrita à conta de demonstração.")
    except Exception as ex:
        from core import security as _sec
        return False, _sec.mensagem_erro_amigavel(ex, fallback="Não foi possível validar a permissão do Modo Demo.")
