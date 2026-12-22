"""
=============================================================================
DemBase v3 — core/relatorios_engine.py
Motor puro (sem Flet e sem I/O) para a tela unificada Relatórios & Auditoria.

Responsabilidades:
  - Estado canônico de filtros (`RelatoriosFilterState`)
  - Presets de período (`mes`, `30d`, `6m`) e atalhos 1-clique
    (`receitas`, `despesas`, `pendentes`, `maiores_gastos`)
  - Ponte de contexto (`ReportContext` URL query e `relatorio_filtro_inicial`
    de sessão — compatível com Dashboard e Fase 2 Análises)
  - Classificação contábil rigorosa alinhada às regras DemBase
    (Transferências, DemBoxes/Caixinhas, Empréstimos/Reembolsos, Cartões/Faturas)
  - Filtragem instantânea, ordenação, agrupamento diário, métricas do recorte,
    resumo de seleção em lote e consolidação de Cartões & Parcelas.
=============================================================================
"""
from __future__ import annotations

import calendar
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Optional

# =============================================================================
# CONSTANTES DE DOMÍNIO
# =============================================================================
VIEW_MODES_VALIDOS = ("extrato_geral", "saldo_por_banco", "cartoes_parcelas")
PRESETS_VALIDOS = ("receitas", "despesas", "pendentes", "maiores_gastos")
ORDENACOES_VALIDAS = ("data_desc", "data_asc", "valor_desc", "valor_asc")
PERIODO_PRESETS_VALIDOS = ("mes", "30d", "6m", "custom")
STATUS_FILTROS_VALIDOS = ("todos", "pago", "pendente")
TIPOS_FILTROS_VALIDOS = ("receita", "despesa", "transferencia", "emprestimo")

_MESES_NOMES_PT = (
    "",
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

_MESES_CURTOS_PT = (
    "",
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
# HELPERS INTERNOS DE NORMALIZAÇÃO E DATAS
# =============================================================================
def _primeiro_dia_mes(ref: Optional[date] = None) -> date:
    d = ref or date.today()
    return date(d.year, d.month, 1)


def _ultimo_dia_mes(ref: Optional[date] = None) -> date:
    d = ref or date.today()
    ultimo = calendar.monthrange(d.year, d.month)[1]
    return date(d.year, d.month, ultimo)


def _subtrair_meses_inicio(ref: date, meses_atras: int) -> date:
    """Retorna o 1º dia do mês correspondente a `meses_atras` meses antes de `ref`."""
    total_meses = (ref.year * 12 + (ref.month - 1)) - max(0, int(meses_atras))
    ano = total_meses // 12
    mes = (total_meses % 12) + 1
    return date(ano, mes, 1)


def normalizar_texto_busca(texto: Any) -> str:
    """Remove acentos, espaços excedentes e converte para minúsculas."""
    if texto is None:
        return ""
    s = " ".join(str(texto).strip().split())
    if not s:
        return ""
    decomposed = unicodedata.normalize("NFD", s)
    sem_acentos = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return sem_acentos.casefold()


def _parse_date(valor: Any) -> Optional[date]:
    if valor is None or valor == "":
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    txt = str(valor).strip()
    if not txt:
        return None
    try:
        return datetime.strptime(txt[:10], "%Y-%m-%d").date()
    except ValueError:
        pass
    try:
        return datetime.strptime(txt[:10], "%d/%m/%Y").date()
    except ValueError:
        return None


def _to_float(valor: Any) -> float:
    if valor is None or valor == "":
        return 0.0
    if isinstance(valor, (int, float)):
        return float(valor)
    txt = str(valor).replace("R$", "").strip()
    if not txt:
        return 0.0
    if "," in txt and "." in txt:
        txt = txt.replace(".", "").replace(",", ".")
    elif "," in txt:
        txt = txt.replace(",", ".")
    try:
        return float(txt)
    except (TypeError, ValueError):
        return 0.0


def _normalizar_tipo_state(valor: Any) -> Optional[str]:
    if not valor:
        return None
    n = normalizar_texto_busca(valor)
    if n in ("todos", "all", ""):
        return None
    if n.startswith("rec") or n == "entrada":
        return "receita"
    if n.startswith("desp") or n == "saida":
        return "despesa"
    if n.startswith("trans"):
        return "transferencia"
    if n.startswith("emp") or n.startswith("reemb"):
        return "emprestimo"
    return None


def _normalizar_status_state(valor: Any) -> str:
    if not valor:
        return "todos"
    n = normalizar_texto_busca(valor)
    if n in ("pago", "pagos", "liquidado", "recebido"):
        return "pago"
    if n in ("pendente", "pendentes", "agendado", "aberto", "atrasado"):
        return "pendente"
    return "todos"


def formatar_data_cabecalho_pt(d: date, curto: bool = False) -> str:
    """Formata data para cabeçalho de grupo diário: '12 de Dezembro, 2026' (ou '12 de Dez, 2026')."""
    mes_lbl = _MESES_CURTOS_PT[d.month] if curto else _MESES_NOMES_PT[d.month]
    return f"{d.day:02d} de {mes_lbl}, {d.year}"


def formatar_periodo_curto_br(data_inicio: date, data_fim: date) -> str:
    """Formata o intervalo do seletor: '01/12 a 31/12' (inclui ano se anos diferirem)."""
    if data_inicio.year != data_fim.year:
        return f"{data_inicio.strftime('%d/%m/%Y')} a {data_fim.strftime('%d/%m/%Y')}"
    return f"{data_inicio.strftime('%d/%m')} a {data_fim.strftime('%d/%m')}"


# =============================================================================
# ESTADO CANÔNICO DE FILTROS (SDD §3)
# =============================================================================
@dataclass
class RelatoriosFilterState:
    """Estado unificado de filtros da tela Relatórios & Auditoria."""

    view_mode: str = "extrato_geral"
    preset_ativo: Optional[str] = None
    busca_texto: str = ""
    data_inicio: date = field(default_factory=_primeiro_dia_mes)
    data_fim: date = field(default_factory=_ultimo_dia_mes)
    conta_cartao_id: Optional[str] = None
    tipo: Optional[str] = None
    categoria_id: Optional[str] = None
    pote_id: Optional[str] = None
    status: str = "todos"
    incluir_transferencias_demboxes: bool = False
    ordenacao: str = "data_desc"
    selecionados_ids: set[str] = field(default_factory=set)
    periodo_preset: Optional[str] = "mes"
    # Campos opcionais adicionais para ponte completa com ReportContext / Análises
    categoria_nome_filtro: Optional[str] = None
    subcategoria_id: Optional[str] = None
    regra: Optional[str] = None
    forma: Optional[str] = None
    caixinha_id: Optional[str] = None
    fatura_id: Optional[str] = None

    def __post_init__(self) -> None:
        if self.view_mode not in VIEW_MODES_VALIDOS:
            self.view_mode = "extrato_geral"
        if self.preset_ativo not in PRESETS_VALIDOS:
            self.preset_ativo = None
        self.busca_texto = str(self.busca_texto or "")
        if isinstance(self.data_inicio, str):
            self.data_inicio = _parse_date(self.data_inicio) or _primeiro_dia_mes()
        if isinstance(self.data_fim, str):
            self.data_fim = _parse_date(self.data_fim) or _ultimo_dia_mes()
        if self.data_fim < self.data_inicio:
            self.data_inicio, self.data_fim = self.data_fim, self.data_inicio
        if self.conta_cartao_id is not None:
            cid = str(self.conta_cartao_id).strip()
            self.conta_cartao_id = None if (not cid or cid.lower() == "todos") else cid
        self.tipo = _normalizar_tipo_state(self.tipo)
        if self.categoria_id is not None:
            cat = str(self.categoria_id).strip()
            self.categoria_id = None if (not cat or cat.lower() in ("todas", "todos")) else cat
        if self.pote_id is not None:
            pid = str(self.pote_id).strip()
            self.pote_id = None if (not pid or pid.lower() in ("todos", "todas")) else pid
        self.status = _normalizar_status_state(self.status)
        self.incluir_transferencias_demboxes = bool(self.incluir_transferencias_demboxes)
        if self.ordenacao not in ORDENACOES_VALIDAS:
            self.ordenacao = "data_desc"
        self.selecionados_ids = {str(x) for x in (self.selecionados_ids or set()) if str(x).strip()}
        if self.periodo_preset not in PERIODO_PRESETS_VALIDOS:
            self.periodo_preset = "custom"


def _clonar_estado(state: RelatoriosFilterState, **alteracoes: Any) -> RelatoriosFilterState:
    if "selecionados_ids" not in alteracoes:
        alteracoes["selecionados_ids"] = set(state.selecionados_ids)
    else:
        alteracoes["selecionados_ids"] = {
            str(x) for x in (alteracoes["selecionados_ids"] or set()) if str(x).strip()
        }
    return replace(state, **alteracoes)


# =============================================================================
# CONSTRUTORES, PRESETS E ADAPTERS DE CONTEXTO
# =============================================================================
def criar_estado_padrao(referencia: Optional[date] = None) -> RelatoriosFilterState:
    """Cria estado padrão para o mês civil da data de referência (hoje se omitida)."""
    ref = referencia or date.today()
    return RelatoriosFilterState(
        view_mode="extrato_geral",
        preset_ativo=None,
        busca_texto="",
        data_inicio=_primeiro_dia_mes(ref),
        data_fim=_ultimo_dia_mes(ref),
        conta_cartao_id=None,
        tipo=None,
        categoria_id=None,
        pote_id=None,
        status="todos",
        incluir_transferencias_demboxes=False,
        ordenacao="data_desc",
        selecionados_ids=set(),
        periodo_preset="mes",
    )


def estado_de_report_context(
    ctx: Any = None,
    filtro_inicial: Optional[dict] = None,
    referencia: Optional[date] = None,
) -> RelatoriosFilterState:
    """
    Constrói `RelatoriosFilterState` a partir de:
      1. `ReportContext` (ou dict equivalente vindo de query string `/relatorios?...`)
      2. `filtro_inicial` (dict de sessão `relatorio_filtro_inicial` usado pelo Dashboard e Fase 2 Análises)

    Se ambos forem informados, `filtro_inicial` complementa/sobrescreve apenas os campos preenchidos.
    """
    ref = referencia or date.today()
    state = criar_estado_padrao(ref)

    if ctx is not None:
        def _get(attr: str, *aliases: str) -> Any:
            if isinstance(ctx, dict):
                for k in (attr, *aliases):
                    if k in ctx and ctx[k] is not None:
                        return ctx[k]
                return None
            for k in (attr, *aliases):
                val = getattr(ctx, k, None)
                if val is not None:
                    return val
            return None

        d_ini = _parse_date(_get("data_inicio", "ini"))
        d_fim = _parse_date(_get("data_fim", "fim"))
        if d_ini and d_fim:
            if d_fim < d_ini:
                d_ini, d_fim = d_fim, d_ini
            eh_mes_ref = (d_ini == _primeiro_dia_mes(ref) and d_fim == _ultimo_dia_mes(ref))
            state = _clonar_estado(
                state,
                data_inicio=d_ini,
                data_fim=d_fim,
                periodo_preset="mes" if eh_mes_ref else "custom",
            )
        elif d_ini:
            state = _clonar_estado(state, data_inicio=d_ini, data_fim=d_ini, periodo_preset="custom")

        tipo_ctx = _normalizar_tipo_state(_get("tipo"))
        conta_cartao = _get("cartao_id", "cartao") or _get("conta_id", "conta")
        categoria_id = _get("categoria_id", "cat")
        subcategoria_id = _get("subcategoria_id", "sub")
        pote_id = _get("pote_id", "pote")
        caixinha_id = _get("caixinha_id", "box")
        fatura_id = _get("fatura_id", "fat")
        regra = _get("regra", "regra_5030")
        forma = _get("forma")
        status_ctx = _normalizar_status_state(_get("status"))
        busca_ctx = str(_get("busca", "q") or "").strip()
        tratamento_box = str(_get("tratamento_box", "trat_box") or "").strip().lower()

        incluir_internos = bool(
            tipo_ctx == "transferencia"
            or caixinha_id
            or tratamento_box in ("apenas_box", "mostrar_todos")
        )

        preset_raw = _get("preset", "preset_ativo")
        preset_norm = normalizar_texto_busca(preset_raw) if preset_raw else ""
        preset_ctx: Optional[str] = preset_norm if preset_norm in PRESETS_VALIDOS else None
        ordenacao_ctx = state.ordenacao

        if preset_ctx == "receitas" and tipo_ctx is None:
            tipo_ctx = "receita"
        elif preset_ctx == "despesas" and tipo_ctx is None:
            tipo_ctx = "despesa"
        elif preset_ctx == "pendentes" and status_ctx == "todos":
            status_ctx = "pendente"
        elif preset_ctx == "maiores_gastos":
            if tipo_ctx is None:
                tipo_ctx = "despesa"
            ordenacao_ctx = "valor_desc"
        elif preset_ctx is None:
            if tipo_ctx == "receita" and status_ctx == "todos":
                preset_ctx = "receitas"
            elif tipo_ctx == "despesa" and status_ctx == "todos":
                preset_ctx = "despesas"
            elif status_ctx == "pendente" and tipo_ctx is None:
                preset_ctx = "pendentes"

        view_mode_ctx = str(_get("view_mode", "view") or "extrato_geral").strip().lower()
        if view_mode_ctx not in VIEW_MODES_VALIDOS:
            view_mode_ctx = "extrato_geral"

        state = _clonar_estado(
            state,
            view_mode=view_mode_ctx,
            preset_ativo=preset_ctx,
            ordenacao=ordenacao_ctx,
            busca_texto=busca_ctx,
            conta_cartao_id=str(conta_cartao).strip() if conta_cartao else None,
            tipo=tipo_ctx,
            categoria_id=str(categoria_id).strip() if categoria_id else None,
            subcategoria_id=str(subcategoria_id).strip() if subcategoria_id else None,
            pote_id=str(pote_id).strip() if pote_id else None,
            caixinha_id=str(caixinha_id).strip() if caixinha_id else None,
            fatura_id=str(fatura_id).strip() if fatura_id else None,
            regra=str(regra).strip() if regra else None,
            forma=str(forma).strip() if forma else None,
            status=status_ctx,
            incluir_transferencias_demboxes=incluir_internos,
        )

    if isinstance(filtro_inicial, dict) and filtro_inicial:
        updates: dict[str, Any] = {}

        mes_raw = filtro_inicial.get("mes")
        ano_raw = filtro_inicial.get("ano")
        if mes_raw is not None or ano_raw is not None:
            try:
                ano_v = int(ano_raw) if ano_raw is not None else ref.year
                if mes_raw is not None:
                    mes_v = max(1, min(12, int(mes_raw)))
                    d_ini = date(ano_v, mes_v, 1)
                    d_fim = _ultimo_dia_mes(d_ini)
                    eh_mes_ref = (d_ini == _primeiro_dia_mes(ref) and d_fim == _ultimo_dia_mes(ref))
                    updates["data_inicio"] = d_ini
                    updates["data_fim"] = d_fim
                    updates["periodo_preset"] = "mes" if eh_mes_ref else "custom"
                else:
                    updates["data_inicio"] = date(ano_v, 1, 1)
                    updates["data_fim"] = date(ano_v, 12, 31)
                    updates["periodo_preset"] = "custom"
            except (TypeError, ValueError):
                pass

        if filtro_inicial.get("data_inicio") and filtro_inicial.get("data_fim"):
            d_i = _parse_date(filtro_inicial.get("data_inicio"))
            d_f = _parse_date(filtro_inicial.get("data_fim"))
            if d_i and d_f:
                updates["data_inicio"] = d_i
                updates["data_fim"] = d_f
                updates["periodo_preset"] = "custom"

        if filtro_inicial.get("tipo"):
            t_norm = _normalizar_tipo_state(filtro_inicial.get("tipo"))
            updates["tipo"] = t_norm
            if t_norm == "receita":
                updates["preset_ativo"] = "receitas"
            elif t_norm == "despesa":
                updates["preset_ativo"] = "despesas"
            elif t_norm == "transferencia":
                updates["incluir_transferencias_demboxes"] = True

        cat_id = str(filtro_inicial.get("categoria_id") or "").strip()
        cat_nome = str(filtro_inicial.get("categoria") or "").strip()
        if cat_id:
            updates["categoria_id"] = cat_id
            if cat_nome and cat_nome != cat_id:
                updates["categoria_nome_filtro"] = cat_nome
        elif cat_nome:
            updates["categoria_nome_filtro"] = cat_nome

        if filtro_inicial.get("pote_id"):
            updates["pote_id"] = str(filtro_inicial.get("pote_id")).strip()
        if filtro_inicial.get("conta_cartao_id") or filtro_inicial.get("conta_id") or filtro_inicial.get("cartao_id"):
            updates["conta_cartao_id"] = str(
                filtro_inicial.get("conta_cartao_id")
                or filtro_inicial.get("cartao_id")
                or filtro_inicial.get("conta_id")
            ).strip()
        if filtro_inicial.get("status"):
            st_norm = _normalizar_status_state(filtro_inicial.get("status"))
            updates["status"] = st_norm
            if st_norm == "pendente" and not updates.get("tipo") and state.tipo is None:
                updates["preset_ativo"] = "pendentes"
        if filtro_inicial.get("busca") or filtro_inicial.get("busca_texto"):
            updates["busca_texto"] = str(
                filtro_inicial.get("busca_texto") or filtro_inicial.get("busca") or ""
            ).strip()

        if filtro_inicial.get("subcategoria_id"):
            updates["subcategoria_id"] = str(filtro_inicial.get("subcategoria_id")).strip()

        view_fi = filtro_inicial.get("view_mode") or filtro_inicial.get("view")
        if view_fi:
            view_fi_norm = str(view_fi).strip().lower()
            if view_fi_norm in VIEW_MODES_VALIDOS:
                updates["view_mode"] = view_fi_norm

        preset_fi = filtro_inicial.get("preset") or filtro_inicial.get("preset_ativo")
        if preset_fi:
            preset_fi_norm = normalizar_texto_busca(preset_fi)
            if preset_fi_norm in PRESETS_VALIDOS:
                updates["preset_ativo"] = preset_fi_norm
                if preset_fi_norm == "receitas" and not updates.get("tipo"):
                    updates["tipo"] = "receita"
                elif preset_fi_norm == "despesas" and not updates.get("tipo"):
                    updates["tipo"] = "despesa"
                elif preset_fi_norm == "pendentes" and not updates.get("status"):
                    updates["status"] = "pendente"
                elif preset_fi_norm == "maiores_gastos":
                    if not updates.get("tipo"):
                        updates["tipo"] = "despesa"
                    updates["ordenacao"] = "valor_desc"

        if updates:
            state = _clonar_estado(state, **updates)

    return state


def aplicar_preset_periodo(
    state: RelatoriosFilterState,
    preset: str,
    referencia: Optional[date] = None,
) -> RelatoriosFilterState:
    """
    Aplica preset de período ao estado sem mutar o original:
      - 'mes': 1º ao último dia do mês de `referencia`
      - '30d': últimos 30 dias corridos (`referencia - 29 dias` até `referencia`)
      - '6m': últimos 6 meses civis (1º dia de 5 meses atrás até último dia do mês de `referencia`)
    """
    ref = referencia or date.today()
    chave = normalizar_texto_busca(preset)

    if chave in ("mes", "mes_atual"):
        d_ini = _primeiro_dia_mes(ref)
        d_fim = _ultimo_dia_mes(ref)
        p_code = "mes"
    elif chave in ("30d", "ultimos_30d", "30dias"):
        d_fim = ref
        d_ini = ref - timedelta(days=29)
        p_code = "30d"
    elif chave in ("6m", "6meses", "ultimos_6m"):
        d_ini = _subtrair_meses_inicio(ref, 5)
        d_fim = _ultimo_dia_mes(ref)
        p_code = "6m"
    else:
        return _clonar_estado(state, periodo_preset="custom")

    return _clonar_estado(
        state,
        data_inicio=d_ini,
        data_fim=d_fim,
        periodo_preset=p_code,
        selecionados_ids=set(),
    )


def alternar_preset(state: RelatoriosFilterState, preset: str) -> RelatoriosFilterState:
    """
    Alterna um atalho de 1 clique (`receitas`, `despesas`, `pendentes`, `maiores_gastos`).
    - Se o preset já estiver ativo, desativa (`preset_ativo=None`) e reverte apenas os
      filtros aplicados por ele para os padrões gerais.
    - Se for outro preset, reverte o preset anterior (evitando filtros conflitantes)
      e ativa o novo preset no modo `extrato_geral`.
    """
    chave = normalizar_texto_busca(preset)
    if chave not in PRESETS_VALIDOS:
        return _clonar_estado(state)

    tipo_atual = state.tipo
    status_atual = state.status
    ordenacao_atual = state.ordenacao

    # Reverte efeito do preset anteriormente ativo
    anterior = state.preset_ativo
    if anterior in ("receitas", "despesas"):
        tipo_atual = None
    elif anterior == "pendentes":
        status_atual = "todos"
    elif anterior == "maiores_gastos":
        tipo_atual = None
        ordenacao_atual = "data_desc"

    # Toggle-off se clicou no mesmo preset já ativo
    if anterior == chave:
        return _clonar_estado(
            state,
            preset_ativo=None,
            tipo=tipo_atual,
            status=status_atual,
            ordenacao=ordenacao_atual,
            selecionados_ids=set(),
        )

    # Ativa novo preset sempre na visão Extrato Geral
    if chave == "receitas":
        return _clonar_estado(
            state,
            view_mode="extrato_geral",
            preset_ativo="receitas",
            tipo="receita",
            status=status_atual,
            ordenacao=ordenacao_atual,
            selecionados_ids=set(),
        )
    if chave == "despesas":
        return _clonar_estado(
            state,
            view_mode="extrato_geral",
            preset_ativo="despesas",
            tipo="despesa",
            status=status_atual,
            ordenacao=ordenacao_atual,
            selecionados_ids=set(),
        )
    if chave == "pendentes":
        return _clonar_estado(
            state,
            view_mode="extrato_geral",
            preset_ativo="pendentes",
            tipo=tipo_atual,
            status="pendente",
            ordenacao=ordenacao_atual,
            selecionados_ids=set(),
        )
    # maiores_gastos
    return _clonar_estado(
        state,
        view_mode="extrato_geral",
        preset_ativo="maiores_gastos",
        tipo="despesa",
        status=status_atual,
        ordenacao="valor_desc",
        selecionados_ids=set(),
    )


def limpar_filtros(
    state: RelatoriosFilterState,
    referencia: Optional[date] = None,
    preservar_view_mode: bool = False,
) -> RelatoriosFilterState:
    """
    Limpa todos os filtros, busca, preset, ordenação e seleção para o padrão do mês atual.
    Por padrão retorna para `view_mode="extrato_geral"` (ou preserva o atual se `preservar_view_mode=True`).
    """
    padrao = criar_estado_padrao(referencia)
    if preservar_view_mode and state.view_mode in VIEW_MODES_VALIDOS:
        return _clonar_estado(padrao, view_mode=state.view_mode)
    return padrao


# =============================================================================
# CLASSIFICAÇÃO CONTÁBIL (REGRAS OFICIAIS DEMBASE)
# =============================================================================
def eh_transferencia(item: dict) -> bool:
    """Identifica transferências entre contas do usuário."""
    if not isinstance(item, dict):
        return False
    tipo_norm = normalizar_texto_busca(item.get("tipo"))
    if tipo_norm.startswith("transfer"):
        return True
    forma_norm = normalizar_texto_busca(item.get("forma_movimentacao"))
    if "transfer" in forma_norm:
        return True
    return False


def eh_movimento_interno_dembox(item: dict) -> bool:
    """
    Identifica consumo interno de DemBox/Caixinha já provisionada (neutro no orçamento).
    IMPORTANTE: `subtipo == 'Provisionamento'` é saída real de caixa/potes e retorna `False`.
    """
    if not isinstance(item, dict):
        return False
    subtipo_norm = normalizar_texto_busca(item.get("subtipo"))
    if subtipo_norm == "provisionamento":
        return False
    if bool(item.get("neutro_caixinha")):
        return True
    if subtipo_norm == "consumo caixinha":
        return True
    forma_norm = normalizar_texto_busca(item.get("forma_movimentacao"))
    if forma_norm == "caixinha" and bool(str(item.get("caixinha_id") or "").strip()):
        return True
    return False


def eh_emprestimo(item: dict) -> bool:
    """Identifica empréstimos concedidos (`is_emprestimo`) ou reembolsos vinculados (`is_reembolso`)."""
    if not isinstance(item, dict):
        return False
    if bool(item.get("is_emprestimo")) or bool(item.get("is_reembolso")):
        return True
    tipo_norm = normalizar_texto_busca(item.get("tipo"))
    if tipo_norm in ("emprestimo", "reembolso"):
        return True
    return False


def eh_cartao_fatura(item: dict) -> bool:
    """Identifica lançamentos vinculados a cartão de crédito ou fatura (não liquidáveis avulsamente)."""
    if not isinstance(item, dict):
        return False
    return bool(
        str(item.get("cartao_id") or "").strip()
        or str(item.get("fatura_id") or "").strip()
    )


def data_competencia_item(item: dict) -> Optional[date]:
    """
    Resolve a data efetiva de competência conforme `fn_data_competencia_orcamento`
    do Supabase (`migrations/038` & `051`):
      - Despesa: `competencia_mes` -> `data_vencimento` -> `fatura_data_vencimento` -> `data`
      - Demais tipos: `data_vencimento` -> `data`
    """
    if not isinstance(item, dict):
        return None
    tipo_norm = normalizar_texto_busca(item.get("tipo"))
    if tipo_norm.startswith("desp"):
        for campo in ("competencia_mes", "data_vencimento", "fatura_data_vencimento", "data"):
            dt = _parse_date(item.get(campo))
            if dt is not None:
                return dt
        return None
    for campo in ("data_vencimento", "data"):
        dt = _parse_date(item.get(campo))
        if dt is not None:
            return dt
    return None


def valor_assinado_item(item: dict, conta_id_filtro: Optional[str] = None) -> float:
    """
    Retorna o valor com sinal contábil do lançamento:
      - Receita: `+valor`
      - Despesa: `-valor`
      - Transferência:
          * Sem filtro de conta específica -> `0.0` (movimentação neutra entre contas próprias)
          * Com `conta_id_filtro` igual a `destino_id` (e diferente de `conta_id`) -> `+valor`
          * Com `conta_id_filtro` igual a `conta_id` (e diferente de `destino_id`) -> `-valor`
      - Consumo interno de DemBox (`eh_movimento_interno_dembox`) -> `0.0` (evita dupla contagem)
    """
    if not isinstance(item, dict):
        return 0.0
    val_raw = round(_to_float(item.get("valor")), 2)
    val = abs(val_raw)
    if val == 0.0:
        return 0.0

    if eh_transferencia(item):
        if conta_id_filtro:
            alvo = str(conta_id_filtro).strip().lower()
            orig = str(item.get("conta_id") or "").strip().lower()
            dest = str(item.get("destino_id") or "").strip().lower()
            if dest == alvo and orig != alvo:
                return val
            if orig == alvo and dest != alvo:
                return -val
        return 0.0

    if eh_movimento_interno_dembox(item):
        return 0.0

    tipo_norm = normalizar_texto_busca(item.get("tipo"))
    if tipo_norm.startswith("rec") or tipo_norm == "entrada":
        return val
    if tipo_norm.startswith("desp") or tipo_norm == "saida":
        return -val_raw
    return 0.0


def _valor_fluxo_real_item(item: dict) -> float:
    """
    Retorna o impacto real no orçamento/fluxo do recorte (idêntico a `get_relatorio_lancamentos`
    em `migrations/051`):
      - Exclui transferências e consumos internos de DemBox (`0.0`)
      - Exclui `is_emprestimo` (despesa) e `is_reembolso` (receita) dos totais pessoais (`0.0`)
      - Mantém `Provisionamento` de DemBox e parcelas de cartão em `Metas` (Pote 3) normalmente.
    """
    if not isinstance(item, dict):
        return 0.0
    if eh_transferencia(item) or eh_movimento_interno_dembox(item):
        return 0.0
    val_raw = round(_to_float(item.get("valor")), 2)
    val = abs(val_raw)
    if val == 0.0:
        return 0.0
    tipo_norm = normalizar_texto_busca(item.get("tipo"))
    if tipo_norm.startswith("rec") or tipo_norm == "entrada":
        if bool(item.get("is_reembolso")):
            return 0.0
        return val
    if tipo_norm.startswith("desp") or tipo_norm == "saida":
        if bool(item.get("is_emprestimo")):
            return 0.0
        return -val_raw
    return 0.0


# =============================================================================
# MOTOR DE FILTRAGEM, ORDENAÇÃO E AGRUPAMENTO
# =============================================================================
def _match_busca_texto(item: dict, termo_norm: str) -> bool:
    if not termo_norm:
        return True
    campos_texto = (
        item.get("descricao"),
        item.get("categoria_nome"),
        item.get("subcategoria_nome"),
        item.get("conta_nome"),
        item.get("destino_nome"),
        item.get("cartao_nome"),
        item.get("pote_nome"),
        item.get("caixinha_nome"),
        item.get("emprestimo_pessoa"),
        item.get("subtipo"),
        item.get("forma_movimentacao"),
        item.get("observacao"),
        item.get("observacoes"),
    )
    for campo in campos_texto:
        if campo and termo_norm in normalizar_texto_busca(campo):
            return True

    tags = item.get("tags")
    if isinstance(tags, (list, tuple, set)):
        for tag in tags:
            if tag and termo_norm in normalizar_texto_busca(tag):
                return True
    elif tags and termo_norm in normalizar_texto_busca(tags):
        return True

    return False


def _match_item_filtros(
    item: dict,
    state: RelatoriosFilterState,
    *,
    ignorar_status: bool = False,
) -> bool:
    if not isinstance(item, dict):
        return False

    # 1. Filtro de período (data efetiva de competência)
    dt_item = data_competencia_item(item)
    if dt_item is not None:
        if dt_item < state.data_inicio or dt_item > state.data_fim:
            return False

    # 2. Regra do toggle Transferências / DemBoxes
    is_transf = eh_transferencia(item)
    is_dembox_int = eh_movimento_interno_dembox(item)

    if not state.incluir_transferencias_demboxes:
        # Se o usuário filtrou explicitamente tipo="transferencia", permite transferências passarem
        if is_transf and state.tipo != "transferencia":
            return False
        # Se o usuário filtrou explicitamente por uma caixinha específica, permite visualizá-la
        if is_dembox_int and not state.caixinha_id:
            return False

    # 3. Tipo
    if state.tipo:
        tipo_norm = normalizar_texto_busca(item.get("tipo"))
        if state.tipo == "receita":
            if not (tipo_norm.startswith("rec") or tipo_norm == "entrada") or is_transf:
                return False
        elif state.tipo == "despesa":
            if not (tipo_norm.startswith("desp") or tipo_norm == "saida") or is_transf:
                return False
        elif state.tipo == "transferencia":
            if not is_transf:
                return False
        elif state.tipo == "emprestimo":
            if not eh_emprestimo(item):
                return False

    # 4. Conta / Cartão
    if state.conta_cartao_id:
        alvo = state.conta_cartao_id.lower()
        candidatos = {
            str(item.get("conta_id") or "").strip().lower(),
            str(item.get("destino_id") or "").strip().lower(),
            str(item.get("cartao_id") or "").strip().lower(),
        }
        candidatos.discard("")
        if alvo not in candidatos:
            return False

    # 5. Categoria (por ID ou fallback por nome quando vindo de relatorio_filtro_inicial)
    if state.categoria_id:
        item_cat_id = str(item.get("categoria_id") or "").strip().lower()
        if item_cat_id != state.categoria_id.lower():
            # Fallback se categoria_nome_filtro também foi informado e item não possui UUID
            if state.categoria_nome_filtro:
                if normalizar_texto_busca(item.get("categoria_nome")) != normalizar_texto_busca(
                    state.categoria_nome_filtro
                ):
                    return False
            else:
                return False
    elif state.categoria_nome_filtro:
        if normalizar_texto_busca(item.get("categoria_nome")) != normalizar_texto_busca(
            state.categoria_nome_filtro
        ):
            return False

    # 6. Subcategoria (opcional, ponte ReportContext)
    if state.subcategoria_id:
        if str(item.get("subcategoria_id") or "").strip().lower() != state.subcategoria_id.lower():
            return False

    # 7. Pote Financeiro
    if state.pote_id:
        item_pote = str(item.get("pote_id") or "").strip().lower()
        if item_pote != state.pote_id.lower():
            return False

    # 8. Filtros opcionais de ponte (regra, forma, caixinha_id, fatura_id)
    if state.regra:
        if normalizar_texto_busca(item.get("regra")) != normalizar_texto_busca(state.regra):
            return False
    if state.forma:
        if normalizar_texto_busca(item.get("forma_movimentacao")) != normalizar_texto_busca(state.forma):
            return False
    if state.caixinha_id:
        if str(item.get("caixinha_id") or "").strip().lower() != state.caixinha_id.lower():
            return False
    if state.fatura_id:
        if str(item.get("fatura_id") or "").strip().lower() != state.fatura_id.lower():
            return False

    # 9. Status (Pago / Pendente)
    if not ignorar_status and state.status != "todos":
        st_item = _normalizar_status_state(item.get("status"))
        if st_item != state.status:
            return False

    # 10. Busca textual instantânea (case- e accent-insensitive)
    if state.busca_texto.strip():
        termo_norm = normalizar_texto_busca(state.busca_texto)
        if not _match_busca_texto(item, termo_norm):
            return False

    return True


def filtrar_lancamentos(
    lancamentos: list[dict],
    state: RelatoriosFilterState,
) -> list[dict]:
    """Filtra a lista de lançamentos aplicando todos os critérios ativos de `state`."""
    if not lancamentos:
        return []
    return [item for item in lancamentos if _match_item_filtros(item, state)]


def ordenar_lancamentos(lancamentos: list[dict], ordenacao: str = "data_desc") -> list[dict]:
    """
    Ordena lançamentos sem mutar a lista original:
      - `data_desc`: mais recentes primeiro (data competência desc, data desc, hora desc)
      - `data_asc`: mais antigos primeiro
      - `valor_desc`: maior valor absoluto primeiro (desempate por data desc)
      - `valor_asc`: menor valor absoluto primeiro (desempate por data desc)
    """
    if not lancamentos:
        return []
    ordem = ordenacao if ordenacao in ORDENACOES_VALIDAS else "data_desc"
    itens = list(lancamentos)

    def _data_ord(item: dict) -> int:
        dt = data_competencia_item(item) or _parse_date(item.get("data"))
        return dt.toordinal() if dt else 0

    def _hora_ord(item: dict) -> int:
        try:
            return int(item.get("hora") or 0)
        except (TypeError, ValueError):
            return 0

    def _valor_abs(item: dict) -> float:
        return abs(round(_to_float(item.get("valor")), 2))

    if ordem == "data_desc":
        itens.sort(key=lambda it: (-_data_ord(it), -_hora_ord(it), -_valor_abs(it), str(it.get("id") or "")))
    elif ordem == "data_asc":
        itens.sort(key=lambda it: (_data_ord(it), _hora_ord(it), -_valor_abs(it), str(it.get("id") or "")))
    elif ordem == "valor_desc":
        itens.sort(key=lambda it: (-_valor_abs(it), -_data_ord(it), -_hora_ord(it), str(it.get("id") or "")))
    elif ordem == "valor_asc":
        itens.sort(key=lambda it: (_valor_abs(it), -_data_ord(it), -_hora_ord(it), str(it.get("id") or "")))

    return itens


def agrupar_por_data(
    lancamentos: list[dict],
    ordenacao: str = "data_desc",
) -> list[dict]:
    """
    Agrupa lançamentos por data quando `ordenacao` for temporal (`data_desc` | `data_asc`).
    Quando `ordenacao` for por valor (`valor_desc` | `valor_asc`), retorna um único grupo
    plano com `agrupado=False` para nunca quebrar a ordenação por valor.

    Estrutura de cada grupo:
      {
        "agrupado": bool,
        "data_iso": str | None,         # 'YYYY-MM-DD' ou None quando plano
        "titulo": str,                  # '12 de Dezembro, 2026' ou 'Ordenado por maior/menor valor'
        "titulo_curto": str,            # '12 de Dez, 2026'
        "saldo_dia": float,             # fluxo real líquido do grupo
        "itens": list[dict],
      }
    """
    if not lancamentos:
        return []

    ordem = ordenacao if ordenacao in ORDENACOES_VALIDAS else "data_desc"
    ordenados = ordenar_lancamentos(lancamentos, ordem)

    if ordem in ("valor_desc", "valor_asc"):
        saldo_total = round(sum(_valor_fluxo_real_item(it) for it in ordenados), 2)
        rotulo = "Ordenado por maior valor" if ordem == "valor_desc" else "Ordenado por menor valor"
        return [
            {
                "agrupado": False,
                "data_iso": None,
                "titulo": rotulo,
                "titulo_curto": rotulo,
                "saldo_dia": saldo_total,
                "itens": ordenados,
            }
        ]

    grupos_ordem: list[str] = []
    grupos_mapa: dict[str, dict[str, Any]] = {}

    for item in ordenados:
        dt = data_competencia_item(item) or _parse_date(item.get("data"))
        if dt is not None:
            chave = dt.isoformat()
            titulo = formatar_data_cabecalho_pt(dt, curto=False)
            titulo_curto = formatar_data_cabecalho_pt(dt, curto=True)
        else:
            chave = "sem-data"
            titulo = "Sem data"
            titulo_curto = "Sem data"

        if chave not in grupos_mapa:
            grupos_ordem.append(chave)
            grupos_mapa[chave] = {
                "agrupado": True,
                "data_iso": chave if chave != "sem-data" else None,
                "titulo": titulo,
                "titulo_curto": titulo_curto,
                "saldo_dia": 0.0,
                "itens": [],
            }

        grp = grupos_mapa[chave]
        grp["itens"].append(item)
        grp["saldo_dia"] = round(grp["saldo_dia"] + _valor_fluxo_real_item(item), 2)

    return [grupos_mapa[k] for k in grupos_ordem]


# =============================================================================
# MÉTRICAS DO RECORTE, CONTADORES E SELEÇÃO EM LOTE
# =============================================================================
def calcular_metricas_recorte(
    lancamentos_filtrados: list[dict],
    incluir_transferencias_demboxes: bool = False,
) -> dict:
    """
    Calcula os 4 KPIs da faixa de métricas do recorte filtrado.

    REGRA CONTÁBIL CRÍTICA (DemBase):
      - Transferências entre contas e consumos internos de DemBox (`neutro_caixinha` /
        `Consumo Caixinha`) NUNCA inflam `total_entradas` nem `total_saidas` mesmo quando
        visíveis na listagem (`incluir_transferencias_demboxes=True`).
      - `is_emprestimo` (saída) e `is_reembolso` (entrada) não inflam receita/despesa pessoal,
        espelhando exatamente `get_relatorio_lancamentos` (`migrations/051`).
      - `Provisionamento` de DemBox e parcelas de cartão em `Metas` (Pote 3) contam normalmente.
    """
    _ = incluir_transferencias_demboxes  # preservado na assinatura; invariante vale sempre
    total_entradas = 0.0
    total_saidas = 0.0
    qtd = 0

    for item in lancamentos_filtrados or []:
        if not isinstance(item, dict):
            continue
        qtd += 1
        fluxo = _valor_fluxo_real_item(item)
        if fluxo > 0:
            total_entradas = round(total_entradas + fluxo, 2)
        elif fluxo < 0:
            total_saidas = round(total_saidas + abs(fluxo), 2)

    saldo = round(total_entradas - total_saidas, 2)
    return {
        "quantidade": qtd,
        "total_entradas": round(total_entradas, 2),
        "total_saidas": round(total_saidas, 2),
        "saldo_recorte": saldo,
    }


def contar_pendentes_periodo(
    lancamentos_periodo: list[dict],
    state: RelatoriosFilterState,
) -> int:
    """
    Conta lançamentos com status 'Pendente' no recorte atual (respeitando período,
    conta/cartão, busca, categoria, pote e toggle Transferências/DemBoxes, mas
    ignorando o filtro de status para manter o badge do atalho `Pendentes [N]` fiel).
    """
    if not lancamentos_periodo:
        return 0
    total = 0
    for item in lancamentos_periodo:
        if not _match_item_filtros(item, state, ignorar_status=True):
            continue
        if _normalizar_status_state(item.get("status")) == "pendente":
            total += 1
    return total


def calcular_resumo_selecao(
    lancamentos: list[dict],
    selecionados_ids: set[str] | Iterable[str],
    conta_id_filtro: Optional[str] = None,
) -> dict:
    """
    Consolida a barra flutuante de ações em lote:
      - `quantidade`: total de lançamentos válidos atualmente selecionados
      - `soma_liquida`: soma assinada (`+Receita`, `-Despesa`, `0` para transferências/DemBox neutro)
      - `ids_validos`: conjunto de IDs presentes em `lancamentos`
      - `elegiveis_pago`: IDs selecionados que podem ser marcados como Pago individualmente
      - `ignorados_cartao`: IDs selecionados vinculados a cartão/fatura (protegidos pela regra de fatura)
    """
    sel_norm = {str(x).strip() for x in (selecionados_ids or set()) if str(x).strip()}
    if not sel_norm or not lancamentos:
        return {
            "quantidade": 0,
            "soma_liquida": 0.0,
            "ids_validos": set(),
            "elegiveis_pago": [],
            "ignorados_cartao": [],
        }

    ids_validos: set[str] = set()
    elegiveis_pago: list[str] = []
    ignorados_cartao: list[str] = []
    soma_liquida = 0.0

    for item in lancamentos:
        if not isinstance(item, dict):
            continue
        lid = str(item.get("id") or "").strip()
        if not lid or lid not in sel_norm or lid in ids_validos:
            continue
        ids_validos.add(lid)
        soma_liquida = round(soma_liquida + valor_assinado_item(item, conta_id_filtro=conta_id_filtro), 2)
        if eh_cartao_fatura(item):
            ignorados_cartao.append(lid)
        else:
            elegiveis_pago.append(lid)

    return {
        "quantidade": len(ids_validos),
        "soma_liquida": round(soma_liquida, 2),
        "ids_validos": ids_validos,
        "elegiveis_pago": elegiveis_pago,
        "ignorados_cartao": ignorados_cartao,
    }


def contar_filtros_avancados_ativos(state: RelatoriosFilterState) -> int:
    """
    Conta filtros avançados ativos (para o badge numérico no botão de funil Mobile):
    período diferente de 'mes', categoria, pote, status != 'todos', tipo, ordenação != 'data_desc',
    toggle Transferências/DemBoxes ligado, ou filtros extras de contexto.
    """
    ativos = 0
    if state.periodo_preset and state.periodo_preset != "mes":
        ativos += 1
    if state.categoria_id or state.categoria_nome_filtro:
        ativos += 1
    if state.pote_id:
        ativos += 1
    if state.status != "todos":
        ativos += 1
    if state.tipo:
        ativos += 1
    if state.ordenacao != "data_desc":
        ativos += 1
    if state.incluir_transferencias_demboxes:
        ativos += 1
    if state.subcategoria_id:
        ativos += 1
    if state.regra:
        ativos += 1
    if state.forma:
        ativos += 1
    if state.caixinha_id:
        ativos += 1
    if state.fatura_id:
        ativos += 1
    return ativos


# =============================================================================
# CONSOLIDAÇÃO DA VISÃO "CARTÕES & PARCELAS"
# =============================================================================
def resumo_cartoes_parcelas(
    cartoes: list[dict],
    faturas: list[dict],
    lancamentos: list[dict],
) -> dict:
    """
    Agrega dados para a visão embutida `Cartões & Parcelas`:
      - `total_faturas`: soma das faturas do recorte (ou compras de cartão se `faturas` vazio)
      - `total_a_vista`: soma das compras de cartão à vista (`total_parcelas <= 1`)
      - `total_parcelado`: soma das parcelas de compras parceladas (`total_parcelas > 1`)
      - `pct_a_vista`, `pct_parcelado`: percentuais (0..100, 1 casa decimal)
      - `parcelamentos_ativos`: lista detalhada das compras parceladas no período
      - `por_cartao`: lista consolidada por cartão com limite, fatura e mix à vista/parcelado
    """
    cartoes_lista = [c for c in (cartoes or []) if isinstance(c, dict)]
    faturas_lista = [f for f in (faturas or []) if isinstance(f, dict)]
    lancs_lista = [l for l in (lancamentos or []) if isinstance(l, dict)]

    # Mapeia faturas por cartao_id
    faturas_por_cartao: dict[str, list[dict]] = {}
    for fat in faturas_lista:
        cid = str(fat.get("cartao_id") or "").strip()
        if cid:
            faturas_por_cartao.setdefault(cid, []).append(fat)

    # Filtra apenas compras/despesas de cartão (exclui transferências/neutros)
    lancs_cartao: list[dict] = []
    for item in lancs_lista:
        if not eh_cartao_fatura(item):
            continue
        if eh_transferencia(item) or eh_movimento_interno_dembox(item):
            continue
        lancs_cartao.append(item)

    total_a_vista = 0.0
    total_parcelado = 0.0
    parcelamentos_ativos: list[dict] = []
    acc_por_cartao: dict[str, dict[str, Any]] = {}

    for item in lancs_cartao:
        cid = str(item.get("cartao_id") or "").strip()
        val = round(_to_float(item.get("valor")), 2)
        try:
            tot_p = max(1, int(item.get("total_parcelas") or 1))
        except (TypeError, ValueError):
            tot_p = 1
        try:
            p_atual = max(1, int(item.get("parcela_atual") or 1))
        except (TypeError, ValueError):
            p_atual = 1

        if cid:
            bucket = acc_por_cartao.setdefault(
                cid,
                {
                    "nome": str(item.get("cartao_nome") or "Cartão"),
                    "cor": str(item.get("cartao_cor") or "#F59E0B"),
                    "total_a_vista": 0.0,
                    "total_parcelado": 0.0,
                    "qtd_lancamentos": 0,
                    "qtd_parcelados": 0,
                },
            )
            bucket["qtd_lancamentos"] += 1

        if tot_p > 1:
            total_parcelado = round(total_parcelado + val, 2)
            if cid:
                acc_por_cartao[cid]["total_parcelado"] = round(acc_por_cartao[cid]["total_parcelado"] + val, 2)
                acc_por_cartao[cid]["qtd_parcelados"] += 1
            restantes = max(0, tot_p - p_atual)
            dt_comp = data_competencia_item(item)
            parcelamentos_ativos.append(
                {
                    "id": item.get("id"),
                    "descricao": str(item.get("descricao") or "Compra parcelada"),
                    "cartao_id": cid or None,
                    "cartao_nome": str(item.get("cartao_nome") or "Cartão"),
                    "cartao_cor": str(item.get("cartao_cor") or "#F59E0B"),
                    "categoria_nome": str(item.get("categoria_nome") or "Sem Categoria"),
                    "pote_nome": str(item.get("pote_nome") or ""),
                    "pote_posicao": item.get("pote_posicao"),
                    "parcela_atual": p_atual,
                    "total_parcelas": tot_p,
                    "parcelas_restantes": restantes,
                    "valor_parcela": val,
                    "valor_restante_estimado": round(val * restantes, 2),
                    "data": dt_comp.isoformat() if dt_comp else str(item.get("data") or "")[:10],
                    "status": str(item.get("status") or "Pendente"),
                }
            )
        else:
            total_a_vista = round(total_a_vista + val, 2)
            if cid:
                acc_por_cartao[cid]["total_a_vista"] = round(acc_por_cartao[cid]["total_a_vista"] + val, 2)

    parcelamentos_ativos.sort(
        key=lambda p: (-float(p["valor_parcela"]), -int(p["parcelas_restantes"]), str(p["descricao"]).casefold())
    )

    soma_compras = round(total_a_vista + total_parcelado, 2)
    if soma_compras > 0:
        pct_a_vista = round((total_a_vista / soma_compras) * 100.0, 1)
        pct_parcelado = round(100.0 - pct_a_vista, 1)
    else:
        pct_a_vista = 0.0
        pct_parcelado = 0.0

    # Consolida por cartão (preserva todos os cartões cadastrados + eventuais cartões só presentes em lançamentos)
    por_cartao: list[dict] = []
    vistos: set[str] = set()

    for c in cartoes_lista:
        cid = str(c.get("id") or "").strip()
        if not cid:
            continue
        vistos.add(cid)
        acc = acc_por_cartao.get(cid, {})
        fats = faturas_por_cartao.get(cid, [])

        limite_total = max(0.0, round(_to_float(c.get("limite_total")), 2))
        limite_disp_raw = c.get("limite_disponivel")
        if fats:
            total_fatura_c = round(
                sum(max(0.0, _to_float(f.get("valor_total"))) for f in fats), 2
            )
            fatura_ref = fats[0]
            status_fatura = str(fatura_ref.get("status") or "Aberta")
            fatura_id = fatura_ref.get("id")
            fatura_venc = str(fatura_ref.get("data_vencimento") or "")[:10] or None
        else:
            total_fatura_c = round(
                float(acc.get("total_a_vista", 0.0)) + float(acc.get("total_parcelado", 0.0)), 2
            )
            status_fatura = "Aberta" if total_fatura_c > 0 else "Sem fatura"
            fatura_id = None
            fatura_venc = None

        if limite_disp_raw is not None:
            limite_disp = max(0.0, round(_to_float(limite_disp_raw), 2))
            limite_usado = max(0.0, round(limite_total - limite_disp, 2))
        else:
            limite_usado = total_fatura_c
            limite_disp = max(0.0, round(limite_total - limite_usado, 2))

        pct_lim = round((limite_usado / limite_total) * 100.0, 1) if limite_total > 0 else 0.0

        por_cartao.append(
            {
                "id": cid,
                "nome": str(c.get("nome") or acc.get("nome") or "Cartão"),
                "bandeira": str(c.get("bandeira") or ""),
                "cor": str(c.get("cor") or acc.get("cor") or "#F59E0B"),
                "limite_total": limite_total,
                "limite_disponivel": limite_disp,
                "limite_usado": limite_usado,
                "percentual_limite": min(100.0, max(0.0, pct_lim)),
                "dia_fechamento": c.get("dia_fechamento"),
                "dia_vencimento": c.get("dia_vencimento"),
                "total_fatura": total_fatura_c,
                "total_a_vista": round(float(acc.get("total_a_vista", 0.0)), 2),
                "total_parcelado": round(float(acc.get("total_parcelado", 0.0)), 2),
                "qtd_lancamentos": int(acc.get("qtd_lancamentos", 0)),
                "qtd_parcelados": int(acc.get("qtd_parcelados", 0)),
                "status_fatura": status_fatura,
                "fatura_id": fatura_id,
                "fatura_vencimento": fatura_venc,
            }
        )

    for cid, acc in acc_por_cartao.items():
        if cid in vistos:
            continue
        tot_c = round(float(acc["total_a_vista"]) + float(acc["total_parcelado"]), 2)
        por_cartao.append(
            {
                "id": cid,
                "nome": acc["nome"],
                "bandeira": "",
                "cor": acc["cor"],
                "limite_total": 0.0,
                "limite_disponivel": 0.0,
                "limite_usado": tot_c,
                "percentual_limite": 0.0,
                "dia_fechamento": None,
                "dia_vencimento": None,
                "total_fatura": tot_c,
                "total_a_vista": round(float(acc["total_a_vista"]), 2),
                "total_parcelado": round(float(acc["total_parcelado"]), 2),
                "qtd_lancamentos": int(acc["qtd_lancamentos"]),
                "qtd_parcelados": int(acc["qtd_parcelados"]),
                "status_fatura": "Aberta" if tot_c > 0 else "Sem fatura",
                "fatura_id": None,
                "fatura_vencimento": None,
            }
        )

    por_cartao.sort(key=lambda c: (-float(c["total_fatura"]), str(c["nome"]).casefold()))

    if faturas_lista:
        total_faturas = round(sum(max(0.0, _to_float(f.get("valor_total"))) for f in faturas_lista), 2)
    else:
        total_faturas = soma_compras

    return {
        "total_faturas": total_faturas,
        "total_a_vista": round(total_a_vista, 2),
        "total_parcelado": round(total_parcelado, 2),
        "pct_a_vista": pct_a_vista,
        "pct_parcelado": pct_parcelado,
        "parcelamentos_ativos": parcelamentos_ativos,
        "por_cartao": por_cartao,
    }
