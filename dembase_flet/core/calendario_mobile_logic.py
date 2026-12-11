"""
=============================================================================
DemBase v3 — core/calendario_mobile_logic.py
Módulo puro e determinístico de regras de negócio, formatação compacta,
agregação por filtros, Mapa de Calor AUVP (Dark & Light) e insights do
Calendário Financeiro Mobile.

Sem dependência de Flet, sem chamadas de banco e sem estado global mutável.
=============================================================================
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import math
from typing import Any, Iterable

try:
    from core.potes import eh_lancamento_investimento as _eh_lancamento_investimento_potes
except Exception:  # pragma: no cover - fallback caso importado isoladamente
    _eh_lancamento_investimento_potes = None


# =============================================================================
# CONSTANTES CANÔNICAS E TOKENS VISUAIS (STITCH DARK & LIGHT)
# =============================================================================
PRIVACY_MASK = "R$ •••"
PRIVACY_MASK_COMPACT = "•••"

FILTROS_ORDEM: tuple[str, ...] = (
    "entradas",
    "saidas",
    "investimentos",
    "cofrinhos",
)
FILTROS_PADRAO: frozenset[str] = frozenset(FILTROS_ORDEM)

MODOS_CALENDARIO: tuple[str, ...] = ("fluxo", "calor", "extrato")
MODOS_SALDO: tuple[str, ...] = ("movimento", "com_saldo")

DIAS_SEMANA_CURTOS: tuple[str, ...] = ("D", "S", "T", "Q", "Q", "S", "S")
DIAS_SEMANA_NOMES: tuple[str, ...] = (
    "Segunda",
    "Terça",
    "Quarta",
    "Quinta",
    "Sexta",
    "Sábado",
    "Domingo",
)
MESES_ABREV: tuple[str, ...] = (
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
MESES_NOMES: tuple[str, ...] = (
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

# Paleta oficial AUVP Heatmap (4 níveis de intensidade: 0=zero, 1=baixo, 2=médio, 3=alto)
HEATMAP_PALETTE_DARK: dict[int, dict[str, str]] = {
    0: {"bg": "#192130", "text": "#9CA3AF", "day_text": "#F3F4F6"},
    1: {"bg": "#2F1C24", "text": "#FFFFFF", "day_text": "#FFFFFF"},
    2: {"bg": "#5C232A", "text": "#FFFFFF", "day_text": "#FFFFFF"},
    3: {"bg": "#992B32", "text": "#FFFFFF", "day_text": "#FFFFFF"},
}

HEATMAP_PALETTE_LIGHT: dict[int, dict[str, str]] = {
    0: {"bg": "#F3F4F6", "text": "#637289", "day_text": "#0F172A"},
    1: {"bg": "#FEE2E2", "text": "#7F1D1D", "day_text": "#7F1D1D"},
    2: {"bg": "#FCA5A5", "text": "#7F1D1D", "day_text": "#7F1D1D"},
    3: {"bg": "#DC2626", "text": "#FFFFFF", "day_text": "#FFFFFF"},
}

# Prioridade de desempate para valor principal quando 2+ tipos ativos existem no mesmo dia
_PRIMARY_TIE_ORDER: dict[str, int] = {
    "saidas": 0,
    "entradas": 1,
    "investimentos": 2,
    "cofrinhos": 3,
}


# =============================================================================
# DATACLASSES IMUTÁVEIS DE RETORNO
# =============================================================================
@dataclass(frozen=True)
class CalendarGridCell:
    date: date
    iso: str
    day: int
    month: int
    year: int
    in_month: bool
    weekday_sun0: int  # 0=Domingo .. 6=Sábado


@dataclass(frozen=True)
class HeroSummary:
    modo_saldo: str                # "movimento" | "com_saldo"
    saldo_principal: float         # Valor em destaque no Card Hero
    saldo_movimento: float         # entradas - saidas
    saldo_base_contas: float       # Saldo base das contas usado no modo "com_saldo"
    entradas: float
    saidas: float
    guardado: float                # investimentos + aportes_cofrinhos
    investimentos: float
    aportes_cofrinhos: float
    percentual_comprometido: int   # Exibição inteira (ex.: 66 -> "66% comprometido")
    progress_ratio: float          # Estritamente clamped em [0.0, 1.0] e finito
    label_comprometido: str        # Ex.: "66% comprometido"
    eh_positivo: bool              # saldo_principal >= 0


@dataclass(frozen=True)
class DayCellSummary:
    iso: str
    date: date
    day: int
    in_month: bool
    total_entradas: float
    total_saidas: float
    total_investimentos: float
    total_cofrinhos: float
    saldo_dia: float               # Entradas - Saídas do dia (respeitando filtros ativos)
    primary_type: str | None       # "entradas" | "saidas" | "investimentos" | "cofrinhos" | None
    primary_value: float           # Valor numérico (+entradas, -saidas, +invest, +cofrinhos)
    primary_text: str              # Valor compacto sem "R$ " e sem "..."
    dot_types: tuple[str, ...]     # Vazio se <=1 tipo ativo; ordenado conforme FILTROS_ORDEM se >=2
    tem_fatura: bool
    fatura_em_aberto: bool
    faturas_count: int
    faturas_total: float
    qtd_lancamentos_filtrados: int
    heatmap_tier: int              # 0..3 (intensidade de gastos/saídas)
    heatmap_text: str              # Valor compacto de saída no Calor ou "-" se zero


@dataclass(frozen=True)
class MonthInsights:
    media_dia: float
    media_dia_text: str
    maior_gasto_date: date | None
    maior_gasto_iso: str | None
    maior_gasto_valor: float
    maior_gasto_text: str          # Ex.: "07/12 · 1,8k" ou "—" se zero
    dias_sem_gasto: int
    dias_sem_gasto_text: str       # Ex.: "22 dias"
    total_saidas_mes: float
    days_in_month: int


@dataclass(frozen=True)
class DayDetailItem:
    id: str
    date_iso: str
    title: str
    subtitle: str
    bucket: str                    # "entradas" | "saidas" | "investimentos" | "cofrinhos"
    kind: str                      # "fatura" | "entrada" | "saida" | "investimento" | "cofrinho"
    valor: float                   # Magnitude positiva
    valor_assinado: float          # +entrada, -saida/-fatura, +invest/+cofrinho
    valor_text: str                # Ex.: "+R$ 86,00", "-R$ 226,84", "R$ 72,21" ou "R$ •••"
    status: str
    is_fatura: bool
    raw: dict[str, Any]


@dataclass(frozen=True)
class SelectedDayDetail:
    date: date
    iso: str
    header_label: str              # Ex.: "07 Dez · Segunda"
    saldo_dia: float
    saldo_dia_text: str            # Ex.: "-R$ 1.760,78" ou "R$ •••"
    qtd_lancamentos: int
    qtd_label: str                 # Ex.: "4 lançamentos"
    items: list[DayDetailItem]
    faturas: list[dict[str, Any]]


@dataclass(frozen=True)
class UpcomingExpenseItem:
    id: str
    date: date
    iso: str                       # Data alvo para pular no calendário ao tocar
    date_badge: str                # Ex.: "15/12"
    title: str
    tag: str                       # "Prevista" | "Cartão"
    is_cartao: bool
    valor: float
    valor_text: str                # Ex.: "R$ 119,90" ou "R$ •••"
    categoria_nome: str
    raw: dict[str, Any]


@dataclass(frozen=True)
class UpcomingExpensesResult:
    all_items: list[UpcomingExpenseItem]
    compact_items: list[UpcomingExpenseItem]
    total_count: int
    total_valor: float


@dataclass(frozen=True)
class ExtratoDayGroup:
    date: date
    iso: str
    header_label: str
    saldo_dia: float
    saldo_dia_text: str
    items: list[DayDetailItem]


@dataclass(frozen=True)
class MobileCalendarSnapshot:
    ano: int
    mes: int
    modo_saldo: str
    filtros_ativos: frozenset[str]
    privacidade: bool
    hero: HeroSummary
    weeks: list[list[CalendarGridCell]]
    cells_by_iso: dict[str, DayCellSummary]
    insights: MonthInsights
    selected_day: SelectedDayDetail
    upcoming: UpcomingExpensesResult
    extrato: list[ExtratoDayGroup]


# =============================================================================
# HELPERS INTERNOS DE SANITIZAÇÃO E DATA
# =============================================================================
def _safe_float(val: Any, default: float = 0.0) -> float:
    """Converte para float finito seguro; retorna default se None/NaN/Inf/inválido."""
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return num


def clamp_ratio(value: Any) -> float:
    """Garante razão estritamente finita em [0.0, 1.0] (blindagem ProgressBar Flet 1.0.1)."""
    v = _safe_float(value, 0.0)
    if v <= 0.0:
        return 0.0
    if v >= 1.0:
        return 1.0
    return v


def normalize_modo_saldo(modo: str | None) -> str:
    """
    Normaliza o modo de saldo aceitando tanto o novo contrato ('movimento' | 'com_saldo')
    quanto o valor legado persistido no storage do DemBase ('isolado' -> 'movimento').
    """
    m = str(modo or "").strip().lower()
    if m == "com_saldo":
        return "com_saldo"
    return "movimento"


def modo_saldo_para_storage(modo: str | None) -> str:
    """Converte o modo de saldo mobile para o formato persistido em core/storage.py."""
    return "com_saldo" if normalize_modo_saldo(modo) == "com_saldo" else "isolado"


def normalize_filtros(filtros_ativos: Iterable[str] | None) -> frozenset[str]:
    """Normaliza o conjunto de filtros ativos para subconjunto válido de FILTROS_PADRAO."""
    if filtros_ativos is None:
        return FILTROS_PADRAO
    return frozenset(
        str(f).strip().lower()
        for f in filtros_ativos
        if str(f).strip().lower() in FILTROS_PADRAO
    )


def _parse_iso_date(val: date | datetime | str | None) -> date | None:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if not val:
        return None
    s = str(val).strip()[:10]
    if len(s) != 10:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def format_month_short(ano: int, mes: int) -> str:
    """Formata mês curto para a Top Bar mobile (ex.: 'Dez 2026')."""
    m = max(1, min(12, int(mes)))
    return f"{MESES_ABREV[m]} {int(ano)}"


def format_selected_day_header(d: date | str) -> str:
    """Formata cabeçalho curto do card Dia Selecionado (ex.: '07 Dez · Segunda')."""
    dt = _parse_iso_date(d)
    if dt is None:
        return str(d or "")
    return f"{dt.day:02d} {MESES_ABREV[dt.month]} · {DIAS_SEMANA_NOMES[dt.weekday()]}"


def format_day_month_badge(d: date | str) -> str:
    """Formata badge DD/MM para Próximas Despesas e Maior Gasto (ex.: '15/12')."""
    dt = _parse_iso_date(d)
    if dt is None:
        return ""
    return f"{dt.day:02d}/{dt.month:02d}"


# =============================================================================
# 1. FORMATAÇÃO COMPACTA DE CÉLULAS DO CALENDÁRIO (ZERO "R$ " E ZERO "...")
# =============================================================================
def _format_abbreviated_unit(scaled: float, suffix: str) -> str:
    """Formata magnitude abreviada (k/M) usando vírgula BR sem zeros supérfluos."""
    if scaled >= 100.0:
        return f"{int(round(scaled))}{suffix}"
    rounded = round(scaled, 1)
    if rounded >= 100.0:
        return f"{int(round(rounded))}{suffix}"
    txt = f"{rounded:.1f}".replace(".", ",")
    if txt.endswith(",0"):
        txt = txt[:-2]
    return f"{txt}{suffix}"


def format_compact_calendar_value(
    valor: float,
    signed: bool = True,
    *,
    zero_text: str = "",
) -> str:
    """
    Formata valores de forma ultra-enxuta para células pequenas do calendário mobile.
    - NUNCA inclui 'R$ ' e NUNCA trunca com '...'.
    - Zero (`abs(valor) < 0.005`) retorna `zero_text` (padrão `""` para Fluxo;
      chame com `zero_text="-"` no modo Calor).
    - Abaixo de 1.000: arredonda de forma limpa para inteiro (`12` -> `"+12"` / `"12"`,
      `-59` -> `"-59"`, `300` -> `"300"` / `"+300"`, `692` -> `"+692"`).
    - Entre 1.000 e 999.999: abrevia com `k` e vírgula brasileira (`-1846.78` -> `"-1,8k"`,
      `2605.08` -> `"+2,6k"`).
    - A partir de 1.000.000: abrevia com `M` e vírgula brasileira (`1200000` -> `"1,2M"`).
    """
    v = _safe_float(valor, 0.0)
    mag = abs(v)
    if mag < 0.005:
        return zero_text

    if signed:
        prefix = "-" if v < 0 else "+"
    else:
        prefix = ""

    if mag >= 1_000_000.0:
        body = _format_abbreviated_unit(mag / 1_000_000.0, "M")
    elif mag >= 999.5:
        k_val = mag / 1_000.0
        if round(k_val, 1) >= 1_000.0:
            body = _format_abbreviated_unit(mag / 1_000_000.0, "M")
        else:
            body = _format_abbreviated_unit(k_val, "k")
    elif mag < 0.5:
        # Valores fracionários positivos menores que R$ 0,50 (ex.: 0,40 -> "0,4")
        body = f"{mag:.1f}".replace(".", ",")
        if body == "0,0":
            body = "0,1"
    else:
        body = str(int(round(mag)))

    return f"{prefix}{body}"


def format_heatmap_cell_value(valor: float, *, privacidade: bool = False) -> str:
    """Formata o valor de gasto diário para célula do Mapa de Calor (sem 'R$', '-' quando 0)."""
    mag = abs(_safe_float(valor, 0.0))
    if mag < 0.005:
        return "-"
    if privacidade:
        return PRIVACY_MASK_COMPACT
    return format_compact_calendar_value(mag, signed=False, zero_text="-")


# =============================================================================
# 2. HELPERS DE MOEDA BRL E PRIVACIDADE (OLHINHO)
# =============================================================================
def _fmt_ptbr_number(mag: float, decimals: int = 2) -> str:
    if decimals <= 0:
        return f"{int(round(mag)):,}".replace(",", ".")
    return f"{mag:,.{decimals}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def format_brl_full(
    valor: float,
    *,
    signed: bool = False,
    privacidade: bool = False,
) -> str:
    """
    Formata BRL completo padrão Stitch:
    - `format_brl_full(1316.29, signed=True)` -> `"+R$ 1.316,29"`
    - `format_brl_full(-226.84, signed=True)` -> `"-R$ 226,84"`
    - `format_brl_full(82.28)`                -> `"R$ 82,28"`
    - `privacidade=True`                      -> `"R$ •••"`
    """
    if privacidade:
        return PRIVACY_MASK
    v = _safe_float(valor, 0.0)
    if abs(v) < 0.005:
        return "R$ 0,00"
    fmt = _fmt_ptbr_number(abs(v), decimals=2)
    if v < 0:
        return f"-R$ {fmt}"
    if signed:
        return f"+R$ {fmt}"
    return f"R$ {fmt}"


def format_brl_compact_int(
    valor: float,
    *,
    signed: bool = False,
    privacidade: bool = False,
) -> str:
    """
    Formata BRL inteiro compacto para o rodapé do Card Hero:
    - `format_brl_compact_int(3867.20)` -> `"R$ 3.867"`
    - `format_brl_compact_int(2550.80)` -> `"R$ 2.551"`
    - `format_brl_compact_int(614.00)`  -> `"R$ 614"`
    - `privacidade=True`                -> `"R$ •••"`
    """
    if privacidade:
        return PRIVACY_MASK
    v = _safe_float(valor, 0.0)
    if abs(v) < 0.005:
        return "R$ 0"
    fmt = _fmt_ptbr_number(abs(v), decimals=0)
    if v < 0:
        return f"-R$ {fmt}"
    if signed:
        return f"+R$ {fmt}"
    return f"R$ {fmt}"


def mask_if_private(texto: str, privacidade: bool, *, mask: str = PRIVACY_MASK) -> str:
    """Retorna máscara de privacidade quando `privacidade=True`."""
    return mask if privacidade else texto


# =============================================================================
# 3. CLASSIFICAÇÃO DE LANÇAMENTOS E FATURAS (4 BUCKETS + METADADOS)
# =============================================================================
def is_lancamento_cofrinho_aporte(lanc: dict[str, Any] | None) -> bool:
    """Identifica aporte/provisionamento em Cofrinho (DemBox), que entra em 'Guardado'."""
    if not isinstance(lanc, dict):
        return False
    if lanc.get("eh_aporte_cofrinho") is True:
        return True
    subtipo = str(lanc.get("subtipo") or "").strip().lower()
    return subtipo == "provisionamento"


def is_lancamento_cofrinho_consumo(lanc: dict[str, Any] | None) -> bool:
    """
    Identifica gasto/consumo interno de DemBox (neutro contabilmente para não
    gerar dupla contagem em Saídas ou inflar o Mapa de Calor).
    """
    if not isinstance(lanc, dict):
        return False
    subtipo = str(lanc.get("subtipo") or "").strip().lower()
    if subtipo == "provisionamento":
        return False
    if bool(lanc.get("neutro_caixinha")):
        return True
    if bool(lanc.get("caixinha_id")):
        return True
    forma = str(lanc.get("forma_movimentacao") or "").strip().lower()
    if "caixinha" in forma or subtipo == "consumo caixinha":
        return True
    return False


def is_lancamento_cofrinho(lanc: dict[str, Any] | None) -> bool:
    """Retorna True para qualquer evento de Cofrinho/DemBox (aporte ou consumo)."""
    return is_lancamento_cofrinho_aporte(lanc) or is_lancamento_cofrinho_consumo(lanc)


def is_lancamento_investimento(lanc: dict[str, Any] | None) -> bool:
    """
    Identifica aportes/investimentos (Pote 6 ou subtipo nativo investimento/aporte),
    respeitando a Regra de Ouro do DemBase (nunca comparando nomes fixos de pote).
    """
    if not isinstance(lanc, dict):
        return False
    if is_lancamento_cofrinho(lanc):
        return False
    if _eh_lancamento_investimento_potes is not None:
        return bool(_eh_lancamento_investimento_potes(lanc))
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
    return subtipo in ("investimento", "aporte")


def classify_lancamento_bucket(lanc: dict[str, Any] | None) -> str:
    """
    Classifica um lançamento em um dos 4 filtros combináveis do calendário:
      - "entradas"
      - "saidas"
      - "investimentos"
      - "cofrinhos"
    Retorna "transferencia" para transferências entre contas (neutras no fluxo).
    """
    if not isinstance(lanc, dict):
        return "saidas"
    tipo = str(lanc.get("tipo") or "").strip().lower()
    if tipo.startswith("rec"):
        return "entradas"
    if tipo.startswith("transf"):
        return "transferencia"
    if is_lancamento_cofrinho(lanc):
        return "cofrinhos"
    if is_lancamento_investimento(lanc):
        return "investimentos"
    return "saidas"


def resolve_fatura_effective_date(fatura: dict[str, Any] | None) -> str:
    """
    Regra DemBase: fatura paga cai na `data_pagamento`; fatura aberta/fechada
    cai na `data_vencimento`.
    """
    if not isinstance(fatura, dict):
        return ""
    status = str(fatura.get("status") or "").strip().lower()
    dt_pg = str(fatura.get("data_pagamento") or "").strip()[:10]
    if status == "paga" and len(dt_pg) == 10:
        return dt_pg
    return str(fatura.get("data_vencimento") or "").strip()[:10]


def is_fatura_em_aberto(fatura: dict[str, Any] | None) -> bool:
    """Retorna True se a fatura ainda está em aberto/fechada com saldo > R$ 0,01."""
    if not isinstance(fatura, dict):
        return False
    status = str(fatura.get("status") or "").strip().lower()
    val = _safe_float(fatura.get("valor_total"), 0.0)
    return status != "paga" and val > 0.01


def _extract_faturas_list(pacote_calendario: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(pacote_calendario, dict):
        return []
    fats = pacote_calendario.get("cartoes_faturas")
    if fats is None:
        fats = pacote_calendario.get("faturas_vencimentos")
    if not isinstance(fats, list):
        return []
    return [f for f in fats if isinstance(f, dict)]


def _extract_dias_list(pacote_calendario: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(pacote_calendario, dict):
        return []
    dias = pacote_calendario.get("dias")
    if not isinstance(dias, list):
        return []
    return [d for d in dias if isinstance(d, dict)]


def _dia_pertence_ao_mes(dia_info: dict[str, Any], ano: int | None, mes: int | None) -> bool:
    if ano is not None and mes is not None:
        dt = _parse_iso_date(dia_info.get("data"))
        if dt is not None:
            return dt.year == ano and dt.month == mes
    return bool(dia_info.get("no_periodo_filtro", dia_info.get("no_mes_atual", True)))


# =============================================================================
# 4. RESUMO HERO ("SALDO DO MÊS" + MOVIMENTO | COM SALDO + % COMPROMETIDO)
# =============================================================================
def compute_hero_summary(
    pacote_calendario: dict[str, Any] | None = None,
    *,
    modo_saldo: str = "movimento",
    entradas: float | None = None,
    saidas: float | None = None,
    guardado: float | None = None,
    saldo_contas: float | None = None,
    saldo_abertura: float | None = None,
    ano: int | None = None,
    mes: int | None = None,
) -> HeroSummary:
    """
    Calcula todos os números do Card Hero Mobile:
    - `modo_saldo`:
      - `"movimento"` (ou alias legado `"isolado"`): `saldo_principal = entradas - saidas`
      - `"com_saldo"`: `saldo_principal = saldo_base_contas + (entradas - saidas)`
        seguindo a regra DemBase (`saldo_abertura_mes` quando calculado em `com_saldo`,
        fallback para `saldo_contas_consolidado`).
    - `guardado`: `investimentos + aportes_cofrinhos` (DemBox provisionamento).
    - `percentual_comprometido`: inteiro para pílula (`"66% comprometido"`) e
      `progress_ratio` estritamente clamped em `[0.0, 1.0]` com guarda `math.isfinite`.
    """
    modo_norm = normalize_modo_saldo(modo_saldo)
    pac = pacote_calendario if isinstance(pacote_calendario, dict) else {}
    kpis = pac.get("kpis") if isinstance(pac.get("kpis"), dict) else {}

    ano_ref = ano if ano is not None else pac.get("ano")
    mes_ref = mes if mes is not None else pac.get("mes")
    try:
        ano_i = int(ano_ref) if ano_ref is not None else None
        mes_i = int(mes_ref) if mes_ref is not None else None
    except (TypeError, ValueError):
        ano_i, mes_i = None, None

    # Varredura nos dias do mês para apurar investimentos, aportes DemBox e fallback de totais
    rec_calc = 0.0
    desp_calc = 0.0
    inv_calc = 0.0
    aportes_cx_calc = 0.0
    for d_item in _extract_dias_list(pac):
        if not _dia_pertence_ao_mes(d_item, ano_i, mes_i):
            continue
        lancs = d_item.get("lancamentos") or []
        if lancs:
            for l_it in lancs:
                if not isinstance(l_it, dict):
                    continue
                val = _safe_float(l_it.get("valor"), 0.0)
                if val <= 0.0:
                    continue
                bucket = classify_lancamento_bucket(l_it)
                if bucket == "entradas":
                    rec_calc += val
                elif bucket == "investimentos":
                    inv_calc += val
                    desp_calc += val
                elif bucket == "cofrinhos":
                    if is_lancamento_cofrinho_aporte(l_it):
                        aportes_cx_calc += val
                        desp_calc += val
                    # Consumo DemBox é neutro contabilmente (não entra em saidas nem guardado)
                elif bucket == "saidas":
                    desp_calc += val
        else:
            rec_calc += max(0.0, _safe_float(d_item.get("total_receitas"), 0.0))
            desp_calc += max(0.0, _safe_float(d_item.get("total_despesas"), 0.0))
            inv_calc += max(0.0, _safe_float(d_item.get("total_investimentos"), 0.0))

    if entradas is not None:
        entradas_val = max(0.0, _safe_float(entradas, 0.0))
    elif "receitas_mes" in kpis and kpis.get("receitas_mes") is not None:
        entradas_val = max(0.0, _safe_float(kpis.get("receitas_mes"), 0.0))
    else:
        entradas_val = round(rec_calc, 2)

    if saidas is not None:
        saidas_val = max(0.0, _safe_float(saidas, 0.0))
    elif "despesas_mes" in kpis and kpis.get("despesas_mes") is not None:
        saidas_val = max(0.0, _safe_float(kpis.get("despesas_mes"), 0.0))
    else:
        saidas_val = round(desp_calc, 2)

    if "investimentos_mes" in kpis and kpis.get("investimentos_mes") is not None and inv_calc <= 0.005:
        inv_val = max(0.0, _safe_float(kpis.get("investimentos_mes"), 0.0))
    else:
        inv_val = round(inv_calc, 2)

    aportes_cx_val = round(aportes_cx_calc, 2)

    if guardado is not None:
        guardado_val = max(0.0, _safe_float(guardado, 0.0))
    else:
        guardado_val = round(inv_val + aportes_cx_val, 2)

    # Resolução do saldo base das contas para o modo "com_saldo"
    if saldo_abertura is not None:
        saldo_base = _safe_float(saldo_abertura, 0.0)
    elif saldo_contas is not None:
        saldo_base = _safe_float(saldo_contas, 0.0)
    else:
        pac_modo = str(pac.get("modo_saldo") or kpis.get("modo_saldo") or "").strip().lower()
        abertura_raw = pac.get("saldo_abertura_mes")
        if abertura_raw is None:
            abertura_raw = kpis.get("saldo_abertura_mes")
        if abertura_raw is None:
            abertura_raw = pac.get("saldo_base_inicial")
        if abertura_raw is None:
            abertura_raw = kpis.get("saldo_base_inicial")

        consolidado_raw = pac.get("saldo_contas_consolidado")
        if consolidado_raw is None:
            consolidado_raw = kpis.get("saldo_contas_consolidado")

        if pac_modo == "com_saldo" and abertura_raw is not None:
            saldo_base = _safe_float(abertura_raw, 0.0)
        elif consolidado_raw is not None:
            saldo_base = _safe_float(consolidado_raw, 0.0)
        elif abertura_raw is not None:
            saldo_base = _safe_float(abertura_raw, 0.0)
        else:
            saldo_base = 0.0

    saldo_mov = round(entradas_val - saidas_val, 2)
    saldo_principal = round(saldo_base + saldo_mov, 2) if modo_norm == "com_saldo" else saldo_mov

    # Comprometimento mensal (% e barra clamped [0.0, 1.0])
    base_comprometimento = (
        max(0.0, entradas_val + saldo_base) if modo_norm == "com_saldo" else entradas_val
    )
    if base_comprometimento > 0.005:
        raw_ratio = saidas_val / base_comprometimento
        pct_display = max(0, int(round(raw_ratio * 100.0)))
        progress_ratio = clamp_ratio(raw_ratio)
    elif saidas_val > 0.005:
        pct_display = 100
        progress_ratio = 1.0
    else:
        pct_display = 0
        progress_ratio = 0.0

    return HeroSummary(
        modo_saldo=modo_norm,
        saldo_principal=saldo_principal,
        saldo_movimento=saldo_mov,
        saldo_base_contas=round(saldo_base, 2),
        entradas=round(entradas_val, 2),
        saidas=round(saidas_val, 2),
        guardado=round(guardado_val, 2),
        investimentos=round(inv_val, 2),
        aportes_cofrinhos=round(aportes_cx_val, 2),
        percentual_comprometido=pct_display,
        progress_ratio=progress_ratio,
        label_comprometido=f"{pct_display}% comprometido",
        eh_positivo=(saldo_principal >= -0.005),
    )


# =============================================================================
# 5. GRADE MENSAL (DOMINGO A SÁBADO — 7 COLUNAS)
# =============================================================================
def build_month_grid(ano: int, mes: int) -> list[list[CalendarGridCell]]:
    """
    Constrói a grade mensal começando no Domingo (`D S T Q Q S S`), com semanas
    completas de 7 colunas incluindo dias anteriores/posteriores marcados com
    `in_month=False`.
    """
    a = int(ano)
    m = max(1, min(12, int(mes)))
    primeiro = date(a, m, 1)
    ultimo = date(a, m, calendar.monthrange(a, m)[1])

    # Python weekday(): Seg=0..Dom=6 -> Dom=0..Sab=6
    offset_dom = (primeiro.weekday() + 1) % 7
    grid_start = primeiro - timedelta(days=offset_dom)

    offset_sab = 6 - ((ultimo.weekday() + 1) % 7)
    grid_end = ultimo + timedelta(days=offset_sab)

    total_dias = (grid_end - grid_start).days + 1
    num_semanas = total_dias // 7

    semanas: list[list[CalendarGridCell]] = []
    for sem in range(num_semanas):
        linha: list[CalendarGridCell] = []
        for col in range(7):
            dt = grid_start + timedelta(days=sem * 7 + col)
            linha.append(
                CalendarGridCell(
                    date=dt,
                    iso=dt.isoformat(),
                    day=dt.day,
                    month=dt.month,
                    year=dt.year,
                    in_month=(dt.year == a and dt.month == m),
                    weekday_sun0=col,
                )
            )
        semanas.append(linha)
    return semanas


# =============================================================================
# 6. MAPA DE CALOR AUVP (4 NÍVEIS + TOKENS DARK/LIGHT) E 3 INSIGHTS DO MÊS
# =============================================================================
def get_heatmap_cell_style(tier: int, is_dark: bool = True) -> dict[str, str]:
    """
    Retorna os tokens de cor (`bg`, `text`, `day_text`) para o nível de intensidade
    `tier` (0=zero, 1=baixo, 2=médio, 3=alto) em Dark Mode ou Light Mode.
    """
    t = max(0, min(3, int(tier)))
    palette = HEATMAP_PALETTE_DARK if is_dark else HEATMAP_PALETTE_LIGHT
    return dict(palette[t])


def compute_heatmap_tiers(daily_spend: dict[str, float]) -> dict[str, int]:
    """
    Classifica o gasto diário (`saidas` por dia) em 4 níveis de intensidade:
      - 0: gasto zero (`<= 0.005`)
      - 1: gasto baixo (`0 < ratio <= 1/3`)
      - 2: gasto médio (`1/3 < ratio <= 2/3`)
      - 3: gasto alto (`ratio > 2/3`)
    relativo ao maior gasto diário do conjunto.
    """
    sanitized: dict[str, float] = {
        str(k): max(0.0, _safe_float(v, 0.0))
        for k, v in (daily_spend or {}).items()
    }
    max_spend = max((v for v in sanitized.values() if v > 0.005), default=0.0)
    tiers: dict[str, int] = {}
    for iso, val in sanitized.items():
        if val <= 0.005 or max_spend <= 0.005:
            tiers[iso] = 0
        else:
            ratio = val / max_spend
            if ratio <= (1.0 / 3.0) + 1e-9:
                tiers[iso] = 1
            elif ratio <= (2.0 / 3.0) + 1e-9:
                tiers[iso] = 2
            else:
                tiers[iso] = 3
    return tiers


def compute_month_insights(
    daily_spend: dict[str, float],
    ano: int,
    mes: int,
    *,
    privacidade: bool = False,
) -> MonthInsights:
    """
    Calcula os 3 insights do rodapé do calendário para `(ano, mes)`:
      1. `MÉDIA / DIA`: total de saídas do mês / dias no mês.
      2. `MAIOR GASTO`: `DD/MM · 1,8k` (ou `"—"` em mês sem gastos; `"R$ •••"` se privacidade).
      3. `DIAS SEM GASTO`: contagem de dias do mês com gasto zero (`"22 dias"`).
    """
    a = int(ano)
    m = max(1, min(12, int(mes)))
    days_in_month = calendar.monthrange(a, m)[1]

    total_saidas = 0.0
    dias_sem_gasto = 0
    maior_val = 0.0
    maior_dt: date | None = None

    for dia in range(1, days_in_month + 1):
        dt = date(a, m, dia)
        iso = dt.isoformat()
        gasto = max(0.0, _safe_float((daily_spend or {}).get(iso, 0.0), 0.0))
        total_saidas += gasto
        if gasto <= 0.005:
            dias_sem_gasto += 1
        elif gasto > maior_val + 1e-9:
            maior_val = gasto
            maior_dt = dt

    total_saidas = round(total_saidas, 2)
    media_dia = round(total_saidas / days_in_month, 2) if days_in_month > 0 else 0.0
    media_dia_text = format_brl_full(media_dia, signed=False, privacidade=privacidade)

    if maior_dt is not None and maior_val > 0.005:
        maior_iso: str | None = maior_dt.isoformat()
        if privacidade:
            maior_text = PRIVACY_MASK
        else:
            compact_max = format_compact_calendar_value(maior_val, signed=False)
            maior_text = f"{maior_dt.day:02d}/{maior_dt.month:02d} · {compact_max}"
    else:
        maior_iso = None
        maior_text = "—"

    dias_sem_text = f"{dias_sem_gasto} {'dia' if dias_sem_gasto == 1 else 'dias'}"

    return MonthInsights(
        media_dia=media_dia,
        media_dia_text=media_dia_text,
        maior_gasto_date=maior_dt,
        maior_gasto_iso=maior_iso,
        maior_gasto_valor=round(maior_val, 2),
        maior_gasto_text=maior_text,
        dias_sem_gasto=dias_sem_gasto,
        dias_sem_gasto_text=dias_sem_text,
        total_saidas_mes=total_saidas,
        days_in_month=days_in_month,
    )


# =============================================================================
# 7. AGREGAÇÃO DE CÉLULAS DO CALENDÁRIO (MODOS FLUXO & CALOR + 4 FILTROS)
# =============================================================================
def _index_faturas_by_iso(
    pacote_calendario: dict[str, Any] | None,
) -> dict[str, list[dict[str, Any]]]:
    mapa: dict[str, list[dict[str, Any]]] = {}
    for fat in _extract_faturas_list(pacote_calendario):
        iso = resolve_fatura_effective_date(fat)
        if len(iso) == 10:
            mapa.setdefault(iso, []).append(fat)
    return mapa


def _index_dias_by_iso(
    pacote_calendario: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    mapa: dict[str, dict[str, Any]] = {}
    for d_it in _extract_dias_list(pacote_calendario):
        iso = str(d_it.get("data") or "").strip()[:10]
        if len(iso) == 10:
            mapa[iso] = d_it
    return mapa


def _compute_day_bucket_totals(
    dia_info: dict[str, Any] | None,
) -> tuple[dict[str, float], int]:
    """
    Calcula totais por bucket (`entradas`, `saidas`, `investimentos`, `cofrinhos`)
    para um dia a partir de `dia_info['lancamentos']` (com fallback para os campos
    agregados do dia quando `lancamentos` não está presente).
    """
    totals = {
        "entradas": 0.0,
        "saidas": 0.0,
        "investimentos": 0.0,
        "cofrinhos": 0.0,
    }
    if not isinstance(dia_info, dict):
        return totals, 0

    lancs = dia_info.get("lancamentos")
    if isinstance(lancs, list) and lancs:
        qtd = 0
        for l_it in lancs:
            if not isinstance(l_it, dict):
                continue
            val = max(0.0, _safe_float(l_it.get("valor"), 0.0))
            if val <= 0.0:
                continue
            bucket = classify_lancamento_bucket(l_it)
            if bucket in totals:
                totals[bucket] += val
                qtd += 1
        return {k: round(v, 2) for k, v in totals.items()}, qtd

    # Fallback para payload sumarizado sem lista detalhada de lançamentos
    rec = max(0.0, _safe_float(dia_info.get("total_receitas"), 0.0))
    inv = max(0.0, _safe_float(dia_info.get("total_investimentos"), 0.0))
    if "total_despesas_consumo" in dia_info and dia_info.get("total_despesas_consumo") is not None:
        saidas = max(0.0, _safe_float(dia_info.get("total_despesas_consumo"), 0.0))
    else:
        desp_tot = max(0.0, _safe_float(dia_info.get("total_despesas"), 0.0))
        saidas = max(0.0, desp_tot - inv)
    cofr = max(0.0, _safe_float(dia_info.get("total_cofrinhos"), 0.0))

    totals["entradas"] = round(rec, 2)
    totals["saidas"] = round(saidas, 2)
    totals["investimentos"] = round(inv, 2)
    totals["cofrinhos"] = round(cofr, 2)
    qtd_fb = int(_safe_float(dia_info.get("qtd_lancamentos"), 0))
    return totals, qtd_fb


def _faturas_nao_representadas_no_dia(
    dia_info: dict[str, Any] | None,
    fats_dia: list[dict[str, Any]],
) -> float:
    """
    Retorna a soma de `valor_total` de faturas do dia que ainda não estão
    representadas em `dia_info['lancamentos']` nem em `despesas_cartao`
    (evita dupla contagem com payloads reais do Supabase e mantém consistência
    com fixtures enxutos que fornecem apenas `cartoes_faturas`).
    """
    if not fats_dia:
        return 0.0
    di = dia_info if isinstance(dia_info, dict) else {}
    if _safe_float(di.get("despesas_cartao"), 0.0) > 0.005:
        return 0.0
    lancs = di.get("lancamentos") or []
    fids = {str(l.get("fatura_id")) for l in lancs if isinstance(l, dict) and l.get("fatura_id")}
    cids = {str(l.get("cartao_id")) for l in lancs if isinstance(l, dict) and l.get("cartao_id")}

    extra = 0.0
    for fat in fats_dia:
        val = max(0.0, _safe_float(fat.get("valor_total"), 0.0))
        if val <= 0.01:
            continue
        fid = str(fat.get("id") or "")
        cid = str(fat.get("cartao_id") or "")
        if (fid and fid in fids) or (cid and cid in cids):
            continue
        extra += val
    return round(extra, 2)


def aggregate_calendar_days(
    pacote_calendario: dict[str, Any] | None,
    ano: int,
    mes: int,
    *,
    filtros_ativos: Iterable[str] | None = None,
    privacidade: bool = False,
) -> tuple[dict[str, DayCellSummary], dict[str, float]]:
    """
    Agrega todas as células da grade mensal aplicando:
    - Os 4 filtros combináveis (`entradas`, `saidas`, `investimentos`, `cofrinhos`).
    - Regra de Fluxo:
      * 1 tipo ativo presente -> valor compacto colorido (com sinal para entradas/saídas,
        sem sinal para investimentos/cofrinhos) e sem pontinhos.
      * 2+ tipos ativos presentes -> valor principal de maior relevância + lista
        ordenada de pontinhos (`FILTROS_ORDEM`).
    - Regra de Calor AUVP: tiers `0..3` baseados exclusivamente nas saídas de consumo
      dos dias dentro do mês (`in_month=True`).
    Retorna `(cells_by_iso, daily_spend_in_month)`.
    """
    active = normalize_filtros(filtros_ativos)
    weeks = build_month_grid(ano, mes)
    dias_idx = _index_dias_by_iso(pacote_calendario)
    fats_idx = _index_faturas_by_iso(pacote_calendario)

    # Passo 1: coletar totais por dia para calcular tiers do heatmap sobre o mês ativo
    raw_totals_by_iso: dict[str, dict[str, float]] = {}
    daily_spend_in_month: dict[str, float] = {}

    for week in weeks:
        for cell in week:
            dia_info = dias_idx.get(cell.iso)
            fats_dia = fats_idx.get(cell.iso) or []
            totals, _ = _compute_day_bucket_totals(dia_info)
            extra_fat = _faturas_nao_representadas_no_dia(dia_info, fats_dia)
            if extra_fat > 0.005:
                totals["saidas"] = round(totals["saidas"] + extra_fat, 2)
            raw_totals_by_iso[cell.iso] = totals
            if cell.in_month:
                daily_spend_in_month[cell.iso] = totals["saidas"]

    heatmap_tiers = compute_heatmap_tiers(daily_spend_in_month)

    # Passo 2: montar DayCellSummary final para cada célula da grade
    cells_by_iso: dict[str, DayCellSummary] = {}
    for week in weeks:
        for cell in week:
            iso = cell.iso
            dia_info = dias_idx.get(iso)
            totals = raw_totals_by_iso[iso]
            fats_dia = fats_idx.get(iso) or []

            present_active = [
                bucket
                for bucket in FILTROS_ORDEM
                if bucket in active and totals[bucket] > 0.005
            ]

            primary_type: str | None = None
            primary_value = 0.0
            primary_text = ""
            dot_types: tuple[str, ...] = ()

            if len(present_active) == 1:
                primary_type = present_active[0]
            elif len(present_active) >= 2:
                primary_type = max(
                    present_active,
                    key=lambda b: (totals[b], -_PRIMARY_TIE_ORDER[b]),
                )
                dot_types = tuple(present_active)

            if primary_type is not None:
                mag = totals[primary_type]
                if primary_type == "entradas":
                    primary_value = round(mag, 2)
                    primary_text = (
                        PRIVACY_MASK_COMPACT
                        if privacidade
                        else format_compact_calendar_value(mag, signed=True)
                    )
                elif primary_type == "saidas":
                    primary_value = round(-mag, 2)
                    primary_text = (
                        PRIVACY_MASK_COMPACT
                        if privacidade
                        else format_compact_calendar_value(-mag, signed=True)
                    )
                else:
                    # investimentos e cofrinhos exibem magnitude sem sinal (ex.: "300", "74", "58")
                    primary_value = round(mag, 2)
                    primary_text = (
                        PRIVACY_MASK_COMPACT
                        if privacidade
                        else format_compact_calendar_value(mag, signed=False)
                    )

            ent_filt = totals["entradas"] if "entradas" in active else 0.0
            sai_filt = totals["saidas"] if "saidas" in active else 0.0
            saldo_dia = round(ent_filt - sai_filt, 2)

            # Contagem de lançamentos filtrados do dia
            lancs_dia = (dia_info.get("lancamentos") or []) if isinstance(dia_info, dict) else []
            if lancs_dia:
                qtd_filt = sum(
                    1
                    for l_it in lancs_dia
                    if isinstance(l_it, dict)
                    and _safe_float(l_it.get("valor"), 0.0) > 0.005
                    and classify_lancamento_bucket(l_it) in active
                )
            else:
                qtd_filt = len(present_active)

            tem_fat = len(fats_dia) > 0
            fat_aberta = any(is_fatura_em_aberto(f) for f in fats_dia)
            fat_total = round(sum(max(0.0, _safe_float(f.get("valor_total"), 0.0)) for f in fats_dia), 2)

            tier = heatmap_tiers.get(iso, 0) if cell.in_month else 0
            hm_text = (
                format_heatmap_cell_value(totals["saidas"], privacidade=privacidade)
                if cell.in_month
                else ""
            )

            cells_by_iso[iso] = DayCellSummary(
                iso=iso,
                date=cell.date,
                day=cell.day,
                in_month=cell.in_month,
                total_entradas=totals["entradas"],
                total_saidas=totals["saidas"],
                total_investimentos=totals["investimentos"],
                total_cofrinhos=totals["cofrinhos"],
                saldo_dia=saldo_dia,
                primary_type=primary_type,
                primary_value=primary_value,
                primary_text=primary_text,
                dot_types=dot_types,
                tem_fatura=tem_fat,
                fatura_em_aberto=fat_aberta,
                faturas_count=len(fats_dia),
                faturas_total=fat_total,
                qtd_lancamentos_filtrados=qtd_filt,
                heatmap_tier=tier,
                heatmap_text=hm_text,
            )

    return cells_by_iso, daily_spend_in_month


# =============================================================================
# 8. CARD "DIA SELECIONADO" E MODO "EXTRATO" (RESPEITANDO OS 4 FILTROS)
# =============================================================================
def _build_detail_item_from_lancamento(
    lanc: dict[str, Any],
    date_iso: str,
    *,
    privacidade: bool = False,
) -> DayDetailItem | None:
    val = max(0.0, _safe_float(lanc.get("valor"), 0.0))
    if val <= 0.005:
        return None

    bucket = classify_lancamento_bucket(lanc)
    if bucket not in FILTROS_PADRAO:
        return None

    cat_obj = lanc.get("categorias") if isinstance(lanc.get("categorias"), dict) else {}
    cta_obj = lanc.get("contas") if isinstance(lanc.get("contas"), dict) else {}
    cat_nome = str(lanc.get("categoria_nome") or cat_obj.get("nome") or "").strip()
    cta_nome = str(lanc.get("conta_nome") or lanc.get("cartao_nome") or cta_obj.get("nome") or "").strip()
    desc = str(lanc.get("descricao") or "").strip()
    status = str(lanc.get("status") or "Pago").strip()

    if bucket == "entradas":
        kind = "entrada"
        title = desc or cat_nome or "Entrada"
        subtitle = cta_nome or cat_nome or "Receita"
        val_ass = round(val, 2)
        val_txt = format_brl_full(val, signed=True, privacidade=privacidade)
    elif bucket == "investimentos":
        kind = "investimento"
        title = desc or cat_nome or "Investimento"
        subtitle = cta_nome or "Investimento"
        val_ass = round(val, 2)
        val_txt = format_brl_full(val, signed=False, privacidade=privacidade)
    elif bucket == "cofrinhos":
        kind = "cofrinho"
        cx_nome = str(
            lanc.get("caixinha_nome")
            or ((lanc.get("caixinhas_teto") or {}).get("nome") if isinstance(lanc.get("caixinhas_teto"), dict) else "")
            or ""
        ).strip()
        eh_aporte = is_lancamento_cofrinho_aporte(lanc)
        if desc:
            title = desc
        elif cx_nome:
            title = f"Aporte {cx_nome}" if eh_aporte else cx_nome
        else:
            title = "Aporte DemBox" if eh_aporte else "DemBox"
        subtitle = f"Cofrinho · {cx_nome}" if cx_nome and cx_nome.lower() not in title.lower() else "Cofrinho"
        val_ass = round(val, 2)
        val_txt = format_brl_full(val, signed=False, privacidade=privacidade)
    else:
        kind = "saida"
        title = desc or cat_nome or "Despesa"
        subtitle = cta_nome or cat_nome or status
        val_ass = round(-val, 2)
        val_txt = format_brl_full(-val, signed=True, privacidade=privacidade)

    item_id = str(lanc.get("id") or f"{date_iso}:{kind}:{title}:{val:.2f}")
    return DayDetailItem(
        id=item_id,
        date_iso=date_iso,
        title=title,
        subtitle=subtitle,
        bucket=bucket,
        kind=kind,
        valor=round(val, 2),
        valor_assinado=val_ass,
        valor_text=val_txt,
        status=status,
        is_fatura=False,
        raw=lanc,
    )


def _build_detail_item_from_fatura(
    fatura: dict[str, Any],
    date_iso: str,
    *,
    privacidade: bool = False,
) -> DayDetailItem | None:
    val = max(0.0, _safe_float(fatura.get("valor_total"), 0.0))
    if val <= 0.01:
        return None
    cartao_nome = str(fatura.get("cartao_nome") or "Cartão").strip()
    title = cartao_nome if cartao_nome.lower().startswith("fatura") else f"Fatura {cartao_nome}"
    st_raw = str(fatura.get("status") or "aberta").strip().lower()
    st_label = "Paga" if st_raw == "paga" else ("Fechada" if st_raw == "fechada" else "Aberta")
    subtitle = f"Vencimento · {st_label}"
    item_id = str(fatura.get("id") or f"fatura:{fatura.get('cartao_id') or cartao_nome}:{date_iso}")
    return DayDetailItem(
        id=item_id,
        date_iso=date_iso,
        title=title,
        subtitle=subtitle,
        bucket="saidas",
        kind="fatura",
        valor=round(val, 2),
        valor_assinado=round(-val, 2),
        valor_text=format_brl_full(-val, signed=True, privacidade=privacidade),
        status=st_label,
        is_fatura=True,
        raw=fatura,
    )


def build_day_detail(
    pacote_calendario: dict[str, Any] | None,
    selected_date: date | str,
    *,
    filtros_ativos: Iterable[str] | None = None,
    privacidade: bool = False,
    consolidar_faturas: bool = True,
) -> SelectedDayDetail:
    """
    Constrói o modelo completo do Card 'Dia Selecionado' respeitando os 4 filtros
    combináveis e o modo de privacidade.
    """
    dt = _parse_iso_date(selected_date) or date.today()
    iso = dt.isoformat()
    active = normalize_filtros(filtros_ativos)

    dias_idx = _index_dias_by_iso(pacote_calendario)
    fats_idx = _index_faturas_by_iso(pacote_calendario)

    dia_info = dias_idx.get(iso) or {}
    faturas_dia = fats_idx.get(iso) or []
    lancs_dia = [l for l in (dia_info.get("lancamentos") or []) if isinstance(l, dict)]

    # Mapeia cartoes/faturas presentes neste dia para evitar dupla contagem com compras de crédito
    fatura_ids_dia = {str(f.get("id")) for f in faturas_dia if f.get("id")}
    cartao_ids_fatura_dia = {
        str(f.get("cartao_id"))
        for f in faturas_dia
        if f.get("cartao_id") and _safe_float(f.get("valor_total"), 0.0) > 0.01
    }

    items: list[DayDetailItem] = []

    if consolidar_faturas and "saidas" in active:
        for fat in faturas_dia:
            fat_item = _build_detail_item_from_fatura(fat, iso, privacidade=privacidade)
            if fat_item is not None:
                items.append(fat_item)

    for lanc in lancs_dia:
        bucket = classify_lancamento_bucket(lanc)
        if bucket not in active:
            continue
        if consolidar_faturas and bucket == "saidas":
            l_fid = str(lanc.get("fatura_id") or "")
            l_cid = str(lanc.get("cartao_id") or "")
            if (l_fid and l_fid in fatura_ids_dia) or (l_cid and l_cid in cartao_ids_fatura_dia):
                # Já representado pela linha consolidada da fatura do cartão neste dia
                continue
        it = _build_detail_item_from_lancamento(lanc, iso, privacidade=privacidade)
        if it is not None:
            items.append(it)

    # Ordenação visual limpa: faturas -> saídas -> cofrinhos -> investimentos -> entradas (maior valor primeiro)
    kind_order = {"fatura": 0, "saida": 1, "cofrinho": 2, "investimento": 3, "entrada": 4}
    items.sort(key=lambda x: (kind_order.get(x.kind, 9), -x.valor, x.title.lower()))

    # Saldo líquido do dia considerando os itens ativos (entradas - saídas)
    ent_dia = sum(it.valor for it in items if it.bucket == "entradas")
    sai_dia = sum(it.valor for it in items if it.bucket == "saidas")
    saldo_dia = round(ent_dia - sai_dia, 2)
    saldo_txt = format_brl_full(saldo_dia, signed=(abs(saldo_dia) >= 0.005), privacidade=privacidade)

    qtd = len(items)
    qtd_label = f"{qtd} {'lançamento' if qtd == 1 else 'lançamentos'}"

    return SelectedDayDetail(
        date=dt,
        iso=iso,
        header_label=format_selected_day_header(dt),
        saldo_dia=saldo_dia,
        saldo_dia_text=saldo_txt,
        qtd_lancamentos=qtd,
        qtd_label=qtd_label,
        items=items,
        faturas=list(faturas_dia),
    )


def build_month_extrato(
    pacote_calendario: dict[str, Any] | None,
    *,
    ano: int | None = None,
    mes: int | None = None,
    filtros_ativos: Iterable[str] | None = None,
    privacidade: bool = False,
    ascending: bool = True,
    consolidar_faturas: bool = True,
) -> list[ExtratoDayGroup]:
    """
    Monta o modo 'Extrato' cronológico agrupado por data para todos os dias do mês
    que possuam ao menos um lançamento/fatura compatível com os 4 filtros ativos.
    """
    pac = pacote_calendario if isinstance(pacote_calendario, dict) else {}
    a = int(ano if ano is not None else (pac.get("ano") or date.today().year))
    m = max(1, min(12, int(mes if mes is not None else (pac.get("mes") or date.today().month))))

    dias_idx = _index_dias_by_iso(pac)
    fats_idx = _index_faturas_by_iso(pac)

    candidate_isos: set[str] = set()
    prefix = f"{a:04d}-{m:02d}-"
    for iso in dias_idx:
        if iso.startswith(prefix):
            candidate_isos.add(iso)
    for iso in fats_idx:
        if iso.startswith(prefix):
            candidate_isos.add(iso)

    grupos: list[ExtratoDayGroup] = []
    for iso in sorted(candidate_isos, reverse=not ascending):
        detail = build_day_detail(
            pac,
            iso,
            filtros_ativos=filtros_ativos,
            privacidade=privacidade,
            consolidar_faturas=consolidar_faturas,
        )
        if not detail.items:
            continue
        grupos.append(
            ExtratoDayGroup(
                date=detail.date,
                iso=detail.iso,
                header_label=detail.header_label,
                saldo_dia=detail.saldo_dia,
                saldo_dia_text=detail.saldo_dia_text,
                items=detail.items,
            )
        )
    return grupos


# =============================================================================
# 9. MINI-CARD "PRÓXIMAS DESPESAS" (PREVISTAS + FATURAS EM ABERTO)
# =============================================================================
def build_upcoming_expenses(
    pacote_calendario: dict[str, Any] | None,
    *,
    ano: int | None = None,
    mes: int | None = None,
    reference_date: date | str | None = None,
    compact_limit: int = 4,
    privacidade: bool = False,
) -> UpcomingExpensesResult:
    """
    Unifica contas pendentes/previstas (`Prevista`) e faturas de cartão em aberto
    (`Cartão`) a partir de `reference_date` até o fim do mês ativo, ordenadas
    crescentemente por data.
    Cada item carrega sua `date` / `iso` alvo para selecionar o dia ao tocar.
    """
    pac = pacote_calendario if isinstance(pacote_calendario, dict) else {}
    a = int(ano if ano is not None else (pac.get("ano") or date.today().year))
    m = max(1, min(12, int(mes if mes is not None else (pac.get("mes") or date.today().month))))
    ref_dt = _parse_iso_date(reference_date) or date.today()
    limit = max(1, int(compact_limit))

    collected: list[UpcomingExpenseItem] = []
    seen_keys: set[tuple[bool, str, str]] = set()

    # 1) Despesas previstas / pendentes fora do cartão e não-neutras
    for d_it in _extract_dias_list(pac):
        dt_dia = _parse_iso_date(d_it.get("data"))
        if dt_dia is None or dt_dia.year != a or dt_dia.month != m:
            continue
        if dt_dia < ref_dt:
            continue
        iso = dt_dia.isoformat()

        for lanc in (d_it.get("lancamentos") or []):
            if not isinstance(lanc, dict):
                continue
            tipo = str(lanc.get("tipo") or "").strip().lower()
            if not tipo.startswith("desp"):
                continue
            status = str(lanc.get("status") or "").strip().lower()
            if status == "pago":
                continue
            if lanc.get("cartao_id") or lanc.get("fatura_id"):
                continue
            if is_lancamento_cofrinho_consumo(lanc) or is_lancamento_investimento(lanc):
                continue

            val = max(0.0, _safe_float(lanc.get("valor"), 0.0))
            if val <= 0.005:
                continue

            cat_obj = lanc.get("categorias") if isinstance(lanc.get("categorias"), dict) else {}
            cat_nome = str(lanc.get("categoria_nome") or cat_obj.get("nome") or "").strip()
            title = str(lanc.get("descricao") or cat_nome or "Conta Prevista").strip()
            item_id = str(lanc.get("id") or f"prev:{iso}:{title}:{val:.2f}")
            dedup_key = (False, item_id, iso)
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            collected.append(
                UpcomingExpenseItem(
                    id=item_id,
                    date=dt_dia,
                    iso=iso,
                    date_badge=format_day_month_badge(dt_dia),
                    title=title,
                    tag="Prevista",
                    is_cartao=False,
                    valor=round(val, 2),
                    valor_text=format_brl_full(val, signed=False, privacidade=privacidade),
                    categoria_nome=cat_nome,
                    raw=lanc,
                )
            )

    # 2) Faturas de cartão de crédito em aberto vencendo no mês a partir de ref_dt
    for fat in _extract_faturas_list(pac):
        if not is_fatura_em_aberto(fat):
            continue
        iso_fat = resolve_fatura_effective_date(fat)
        dt_fat = _parse_iso_date(iso_fat)
        if dt_fat is None or dt_fat.year != a or dt_fat.month != m:
            continue
        if dt_fat < ref_dt:
            continue

        val = max(0.0, _safe_float(fat.get("valor_total"), 0.0))
        if val <= 0.01:
            continue

        cartao_nome = str(fat.get("cartao_nome") or "Cartão").strip()
        title = cartao_nome if cartao_nome.lower().startswith("fatura") else f"Fatura {cartao_nome}"
        item_id = str(fat.get("id") or f"fat:{fat.get('cartao_id') or cartao_nome}:{iso_fat}")
        dedup_key = (True, item_id, iso_fat)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        collected.append(
            UpcomingExpenseItem(
                id=item_id,
                date=dt_fat,
                iso=iso_fat,
                date_badge=format_day_month_badge(dt_fat),
                title=title,
                tag="Cartão",
                is_cartao=True,
                valor=round(val, 2),
                valor_text=format_brl_full(val, signed=False, privacidade=privacidade),
                categoria_nome="Cartão de Crédito",
                raw=fat,
            )
        )

    collected.sort(key=lambda it: (it.iso, 1 if it.is_cartao else 0, -it.valor, it.title.lower()))
    total_val = round(sum(it.valor for it in collected), 2)

    return UpcomingExpensesResult(
        all_items=collected,
        compact_items=collected[:limit],
        total_count=len(collected),
        total_valor=total_val,
    )


# =============================================================================
# 10. SNAPSHOT CONSOLIDADO DA TELA MOBILE (CONVENIÊNCIA PARA A UI)
# =============================================================================
def resolve_default_selected_date(ano: int, mes: int, today_date: date | None = None) -> date:
    """
    Seleciona hoje se o mês exibido for o mês corrente; caso contrário seleciona o dia 1.
    """
    hoje_d = today_date or date.today()
    a = int(ano)
    m = max(1, min(12, int(mes)))
    if hoje_d.year == a and hoje_d.month == m:
        return hoje_d
    return date(a, m, 1)


def build_mobile_calendar_snapshot(
    pacote_calendario: dict[str, Any] | None,
    ano: int,
    mes: int,
    *,
    selected_date: date | str | None = None,
    modo_saldo: str = "movimento",
    filtros_ativos: Iterable[str] | None = None,
    privacidade: bool = False,
    reference_date: date | str | None = None,
    compact_upcoming_limit: int = 4,
    saldo_contas: float | None = None,
) -> MobileCalendarSnapshot:
    """
    Calcula em uma única chamada pura todo o modelo de visualização da tela Mobile
    'Calendário Financeiro' (Hero + Grade + Calor + 3 Insights + Dia Selecionado
    + Próximas Despesas + Extrato).
    """
    a = int(ano)
    m = max(1, min(12, int(mes)))
    modo_norm = normalize_modo_saldo(modo_saldo)
    filtros_norm = normalize_filtros(filtros_ativos)
    ref_dt = _parse_iso_date(reference_date) or date.today()

    sel_dt = _parse_iso_date(selected_date)
    if sel_dt is None or sel_dt.year != a or sel_dt.month != m:
        sel_dt = resolve_default_selected_date(a, m, today_date=ref_dt)

    hero = compute_hero_summary(
        pacote_calendario,
        modo_saldo=modo_norm,
        saldo_contas=saldo_contas,
        ano=a,
        mes=m,
    )
    weeks = build_month_grid(a, m)
    cells_by_iso, daily_spend = aggregate_calendar_days(
        pacote_calendario,
        a,
        m,
        filtros_ativos=filtros_norm,
        privacidade=privacidade,
    )
    insights = compute_month_insights(daily_spend, a, m, privacidade=privacidade)
    selected_day = build_day_detail(
        pacote_calendario,
        sel_dt,
        filtros_ativos=filtros_norm,
        privacidade=privacidade,
    )
    upcoming = build_upcoming_expenses(
        pacote_calendario,
        ano=a,
        mes=m,
        reference_date=ref_dt,
        compact_limit=compact_upcoming_limit,
        privacidade=privacidade,
    )
    extrato = build_month_extrato(
        pacote_calendario,
        ano=a,
        mes=m,
        filtros_ativos=filtros_norm,
        privacidade=privacidade,
    )

    return MobileCalendarSnapshot(
        ano=a,
        mes=m,
        modo_saldo=modo_norm,
        filtros_ativos=filtros_norm,
        privacidade=bool(privacidade),
        hero=hero,
        weeks=weeks,
        cells_by_iso=cells_by_iso,
        insights=insights,
        selected_day=selected_day,
        upcoming=upcoming,
        extrato=extrato,
    )


__all__ = [
    "PRIVACY_MASK",
    "PRIVACY_MASK_COMPACT",
    "FILTROS_ORDEM",
    "FILTROS_PADRAO",
    "MODOS_CALENDARIO",
    "MODOS_SALDO",
    "DIAS_SEMANA_CURTOS",
    "DIAS_SEMANA_NOMES",
    "MESES_ABREV",
    "MESES_NOMES",
    "HEATMAP_PALETTE_DARK",
    "HEATMAP_PALETTE_LIGHT",
    "CalendarGridCell",
    "HeroSummary",
    "DayCellSummary",
    "MonthInsights",
    "DayDetailItem",
    "SelectedDayDetail",
    "UpcomingExpenseItem",
    "UpcomingExpensesResult",
    "ExtratoDayGroup",
    "MobileCalendarSnapshot",
    "clamp_ratio",
    "normalize_modo_saldo",
    "modo_saldo_para_storage",
    "normalize_filtros",
    "format_month_short",
    "format_selected_day_header",
    "format_day_month_badge",
    "format_compact_calendar_value",
    "format_heatmap_cell_value",
    "format_brl_full",
    "format_brl_compact_int",
    "mask_if_private",
    "is_lancamento_cofrinho_aporte",
    "is_lancamento_cofrinho_consumo",
    "is_lancamento_cofrinho",
    "is_lancamento_investimento",
    "classify_lancamento_bucket",
    "resolve_fatura_effective_date",
    "is_fatura_em_aberto",
    "compute_hero_summary",
    "build_month_grid",
    "get_heatmap_cell_style",
    "compute_heatmap_tiers",
    "compute_month_insights",
    "aggregate_calendar_days",
    "build_day_detail",
    "build_month_extrato",
    "build_upcoming_expenses",
    "resolve_default_selected_date",
    "build_mobile_calendar_snapshot",
]
