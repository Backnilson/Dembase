"""
=============================================================================
DemBase v3 — core/demboxes_mobile_logic.py
Módulo puro e determinístico de regras de negócio, agrupamento em 3 seções,
métricas do Card Hero ("Total Guardado"), filtro de 4 abas, View Models dos
3 arquétipos de cards e Modo Privacidade (Olhinho) para a tela DemBoxes Mobile.

Sem dependência de Flet, sem chamadas de banco e sem estado global mutável.
Compatível com as 5 regras Anti-Gray-Box do Flet 1.0.1 (regras_dembase.md).
=============================================================================
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import math
from typing import Any, Iterable

try:
    from core import dembox_fatura as _DF
except Exception:  # pragma: no cover - fallback caso importado isoladamente
    _DF = None

try:
    from core.card_styles import (
        blend_hex as _blend_hex,
        normalize_hex_color as _normalize_hex_color,
        relative_luminance as _relative_luminance,
    )
except Exception:  # pragma: no cover - fallback isolado
    _blend_hex = None
    _normalize_hex_color = None
    _relative_luminance = None


# =============================================================================
# CONSTANTES CANÔNICAS E TOKENS DE DOMÍNIO
# =============================================================================
CENT: float = 0.005
PRIVACY_MASK: str = "R$ •••"

TABS_ORDEM: tuple[str, ...] = ("todos", "faturas", "mensais", "metas")
TAB_LABELS: dict[str, str] = {
    "todos": "Todos",
    "faturas": "Faturas",
    "mensais": "Mensais",
    "metas": "Metas",
}
DESKTOP_TAB_LABELS: dict[str, str] = {
    "todos": "Todos",
    "faturas": "Faturas",
    "mensais": "Mensais",
    "metas": "Metas & Dívidas",
}

SECTIONS_ORDEM: tuple[str, ...] = ("faturas", "mensais", "metas")
SECTION_TITLES: dict[str, str] = {
    "faturas": "Faturas de Cartão",
    "mensais": "Caixinhas Mensais",
    "metas": "Metas & Dívidas",
}
SECTION_ACCENTS: dict[str, tuple[str, str]] = {
    # (cor_dark, cor_light)
    "faturas": ("#F59E0B", "#D97706"),
    "mensais": ("#10B981", "#059669"),
    "metas": ("#A78BFA", "#6D28D9"),
}
HERO_BAR_COLORS: dict[str, tuple[str, str]] = {
    "faturas": ("#F59E0B", "#D97706"),
    "mensais": ("#10B981", "#059669"),
    "metas": ("#A78BFA", "#7C3AED"),
}

# Badges canônicas dos 6 Potes (regras_dembase.md §7.3 — NUNCA "6 Potes" / "Pote Vinculado")
FORBIDDEN_POTE_LABELS: frozenset[str] = frozenset(
    {"", "6 potes", "pote vinculado", "pote", "sem pote", "nenhum"}
)
CANONICAL_POTES_BY_POS: dict[int, tuple[str, str]] = {
    1: ("Contas Fixas", "#007AFF"),
    2: ("Dia a Dia", "#FF69B4"),
    3: ("Metas", "#800080"),
    4: ("Prazeres", "#FF7A00"),
    5: ("Evolução", "#FFD60A"),
    6: ("Liberdade", "#6C5CE7"),
}

_FATURA_TYPES: frozenset[str] = frozenset({"fatura", "faturas", "cartao", "cartão"})
_META_DIVIDA_TYPES: frozenset[str] = frozenset(
    {
        "divida",
        "dívida",
        "quitacao",
        "quitação",
        "meta",
        "metas",
        "objetivo",
        "acumulacao",
        "acumulação",
        "acumulativo",
    }
)
_EXPLICIT_DEBT_TYPES: frozenset[str] = frozenset({"divida", "dívida", "quitacao", "quitação"})
_EXPLICIT_META_TYPES: frozenset[str] = frozenset({"meta", "metas", "objetivo", "conquista"})


# =============================================================================
# DATACLASSES IMUTÁVEIS DE VIEW MODEL
# =============================================================================
@dataclass(frozen=True)
class CardActionItem:
    key: str
    label: str
    tone: str = "neutral"  # "primary" | "warning" | "info" | "purple" | "danger" | "neutral"
    enabled: bool = True


@dataclass(frozen=True)
class EligibleFaturaCardVM:
    cartao_id: str
    nome: str
    chip_label: str  # Ex.: "+ Nubank"
    cor: str
    raw: dict[str, Any]


@dataclass(frozen=True)
class HeroBarSegment:
    key: str          # "faturas" | "mensais" | "metas"
    label: str
    amount: float
    ratio: float      # Estritamente finito em [0.0, 1.0]
    flex: int         # Estritamente int >= 1 (regra Anti-Gray-Box #3)
    color_dark: str
    color_light: str


@dataclass(frozen=True)
class DemBoxesHeroVM:
    total_guardado: float
    total_guardado_text: str
    subtotal_faturas: float
    subtotal_faturas_text: str
    subtotal_mensais: float
    subtotal_mensais_text: str
    subtotal_metas: float
    subtotal_metas_text: str
    ativos_count: int
    ativos_label: str
    faturas_cobertas_count: int
    faturas_total_count: int
    coverage_pill_text: str
    coverage_pill_tone: str  # "success" | "warning" | "neutral"
    segments: tuple[HeroBarSegment, ...]
    ratio_faturas: float
    ratio_mensais: float
    ratio_metas: float
    eh_negativo: bool
    eh_zerado: bool
    # Campos completos para KPIs Desktop (sem truncamento)
    subtotal_faturas_full_text: str = "R$ 0,00"
    subtotal_mensais_full_text: str = "R$ 0,00"
    subtotal_metas_full_text: str = "R$ 0,00"
    falta_faturas_total: float = 0.0
    kpi_faturas_subtitle: str = "Sem faturas ativas"
    total_previsto_mensais: float = 0.0
    kpi_mensais_subtitle: str = "Previsto R$ 0,00"
    total_meta_metas: float = 0.0
    kpi_metas_subtitle: str = "Meta total R$ 0,00"


@dataclass(frozen=True)
class FaturaCardVM:
    id: str
    cartao_id: str
    nome: str
    cor: str
    icone: str
    subtitle: str
    guardado: float
    fatura: float
    falta: float
    guardado_text: str
    fatura_text: str
    de_fatura_text: str
    progress: float               # Estritamente clamped em [0.0, 1.0]
    is_covered: bool
    is_neutral: bool
    is_risk: bool
    fatura_paga: bool
    fatura_id: str | None
    vencimento: date | None
    dias_ate_vencimento: int | None
    status: str                   # "coberto" | "parcial" | "risco" | "aguardando" | "paga_com_saldo" | "neutro"
    status_badge_text: str        # Ex.: "● Coberto" | "Falta R$ 120,00" | "Falta R$ •••"
    status_badge_tone: str        # "success" | "warning" | "error" | "neutral"
    primary_action: str           # "pagar_fatura" | "guardar"
    primary_label: str            # "Pagar Fatura" | "+ Guardar"
    secondary_action: str         # "movimentar"
    secondary_label: str          # "Movimentar"
    movimentar_actions: tuple[CardActionItem, ...]
    menu_actions: tuple[CardActionItem, ...]
    reembolso_pendente: float
    reembolso_label: str | None
    raw: dict[str, Any]
    mobile_subtitle: str = ""


@dataclass(frozen=True)
class MensalCardVM:
    id: str
    nome: str
    cor: str
    icone: str
    frequencia_label: str
    pote_nome: str                # Nome canônico (NUNCA "6 Potes" ou "Pote Vinculado")
    conta_nome: str | None
    metadata_line: str            # Ex.: "Mensal · Dia a Dia · Santander"
    disponivel: float
    disponivel_text: str
    meta: float
    provisionado: float
    previsto: float
    pago: float
    cobertura: float
    provisao_agendada: float
    tem_provisao_pendente: bool
    saldo_anterior: float
    support_line: str             # Ex.: "Previsto R$ 167,54 · Pago R$ 146,21"
    badge_text: str               # Ex.: "Sobra R$ 86" | "100% livre" | "Estourado"
    badge_tone: str               # "success" | "warning" | "error" | "neutral"
    progress: float               # Estritamente clamped em [0.0, 1.0]
    primary_action: str           # "abastecer"
    primary_label: str            # "+ Abastecer"
    secondary_action: str         # "gastar"
    secondary_label: str          # "- Gastar"
    show_raio_x: bool
    raio_x_label: str
    menu_actions: tuple[CardActionItem, ...]
    raw: dict[str, Any]


@dataclass(frozen=True)
class MetaDividaCardVM:
    id: str
    nome: str
    cor: str
    icone: str
    is_debt: bool
    kind_label: str               # "Dívida" | "Meta"
    pote_nome: str                # Nome canônico (NUNCA "6 Potes" ou "Pote Vinculado")
    conta_nome: str | None
    metadata_line: str            # Ex.: "Dívida · Metas · Santander"
    em_caixa: float
    guardado: float
    guardado_text: str
    abatido: float
    meta: float
    meta_text: str
    falta: float
    progress: float               # Estritamente clamped em [0.0, 1.0]
    progress_pct: int
    is_completed: bool
    progress_subtitle: str        # Ex.: "0% · Faltam R$ 4.750,00" | "Meta atingida ✓"
    show_raio_x: bool
    show_parcelas: bool
    links_label: str              # "Raio-X · Parcelas ›" | "Raio-X ›"
    primary_action: str           # "guardar"
    primary_label: str            # "+ Guardar"
    secondary_action: str         # "movimentar"
    secondary_label: str          # "Movimentar"
    movimentar_actions: tuple[CardActionItem, ...]
    menu_actions: tuple[CardActionItem, ...]
    raw: dict[str, Any]


@dataclass(frozen=True)
class DemBoxSectionVM:
    key: str                      # "faturas" | "mensais" | "metas"
    title: str                    # "Faturas de Cartão" | "Caixinhas Mensais" | "Metas & Dívidas"
    count: int
    subtotal: float
    subtotal_text: str
    accent_dark: str
    accent_light: str
    cards: tuple[FaturaCardVM | MensalCardVM | MetaDividaCardVM, ...]
    eligible_cards: tuple[EligibleFaturaCardVM, ...] = ()
    show_eligible_strip: bool = False
    is_empty: bool = False
    subtotal_full_text: str = "R$ 0,00"


@dataclass(frozen=True)
class DemBoxesMobileSnapshot:
    tab_ativa: str
    privacidade: bool
    hero: DemBoxesHeroVM
    sections_by_key: dict[str, DemBoxSectionVM]
    visible_sections: tuple[DemBoxSectionVM, ...]
    fatura_cards: tuple[FaturaCardVM, ...]
    mensal_cards: tuple[MensalCardVM, ...]
    meta_cards: tuple[MetaDividaCardVM, ...]
    eligible_fatura_cards: tuple[EligibleFaturaCardVM, ...]
    tab_counts: dict[str, int]
    is_completely_empty: bool
    empty_state_title: str
    empty_state_subtitle: str


# =============================================================================
# HELPERS DE SANITIZAÇÃO, FORMATAÇÃO BRL E PRIVACIDADE (OLHINHO)
# =============================================================================
def _safe_float(val: Any, default: float = 0.0) -> float:
    """Converte para float finito seguro; retorna default se None/bool/NaN/Inf."""
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return num


def _safe_date(val: Any) -> date | None:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()[:10]
    if len(s) != 10:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def clamp_ratio(value: Any) -> float:
    """Garante razão finita estritamente em [0.0, 1.0] (Anti-Gray-Box ProgressBar)."""
    v = _safe_float(value, 0.0)
    if v <= 0.0:
        return 0.0
    if v >= 1.0:
        return 1.0
    return v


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
    Formata moeda BRL com centavos (padrão Stitch):
    - `2018.74` -> `"R$ 2.018,74"`
    - `-50.0`   -> `"-R$ 50,00"`
    - `0.0`     -> `"R$ 0,00"`
    - `privacidade=True` -> `"R$ •••"`
    """
    if privacidade:
        return PRIVACY_MASK
    v = _safe_float(valor, 0.0)
    if abs(v) < CENT:
        return "R$ 0,00"
    fmt = _fmt_ptbr_number(abs(v), decimals=2)
    if v < 0:
        return f"-R$ {fmt}"
    if signed:
        return f"+R$ {fmt}"
    return f"R$ {fmt}"


def format_brl_compact(
    valor: float,
    *,
    signed: bool = False,
    privacidade: bool = False,
) -> str:
    """
    Formata moeda BRL inteira compacta para subtotais do Hero, seções e badges:
    - `615.0`   -> `"R$ 615"`
    - `1403.79` -> `"R$ 1.404"`
    - `0.0`     -> `"R$ 0"`
    - `privacidade=True` -> `"R$ •••"`
    """
    if privacidade:
        return PRIVACY_MASK
    v = _safe_float(valor, 0.0)
    if abs(v) < CENT:
        return "R$ 0"
    fmt = _fmt_ptbr_number(abs(v), decimals=0)
    if v < 0:
        return f"-R$ {fmt}"
    if signed:
        return f"+R$ {fmt}"
    return f"R$ {fmt}"


def _format_brl_smart(valor: float, *, privacidade: bool = False) -> str:
    """Omite ',00' quando inteiro (ex.: R$ 1.150 / R$ 0), preserva centavos quando houver."""
    if privacidade:
        return PRIVACY_MASK
    v = _safe_float(valor, 0.0)
    if abs(v) < CENT:
        return "R$ 0"
    if abs(v - round(v)) < CENT:
        return format_brl_compact(v, privacidade=False)
    return format_brl_full(v, privacidade=False)


def mask_currency(texto: str, privacidade: bool) -> str:
    """Substitui texto monetário por `R$ •••` quando `privacidade=True`."""
    return PRIVACY_MASK if privacidade else texto


# =============================================================================
# HELPERS DE CONTRASTE SEGURO POR LUMINÂNCIA (CHIPS "CRIAR P/ FATURA" E ÍCONES)
# =============================================================================
_DARK_CHIP_SURFACE = "#141B26"
_LIGHT_CHIP_SURFACE = "#FFFFFF"


def _hex_to_rgb_safe(hex_color: str) -> tuple[int, int, int]:
    norm = _normalize_hex_color(hex_color) if callable(_normalize_hex_color) else None
    if not norm:
        s = str(hex_color or "").strip()
        if s.startswith("#") and len(s) == 7:
            try:
                return int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)
            except ValueError:
                pass
        return (139, 92, 246)
    return int(norm[1:3], 16), int(norm[3:5], 16), int(norm[5:7], 16)


def _norm_hex_fallback(cor_hex: str | None, fallback: str = "#8B5CF6") -> str:
    if callable(_normalize_hex_color):
        norm = _normalize_hex_color(cor_hex)
        if norm:
            return norm
    s = str(cor_hex or "").strip()
    if s.startswith("#") and len(s) == 7:
        try:
            int(s[1:], 16)
            return s.upper()
        except ValueError:
            pass
    return fallback


def _luminance_safe(hex_color: str) -> float:
    if callable(_relative_luminance):
        return float(_relative_luminance(hex_color))
    r, g, b = _hex_to_rgb_safe(hex_color)
    def _lin(v: int) -> float:
        c = max(0.0, min(1.0, v / 255.0))
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _blend_safe(hex_a: str, hex_b: str, weight_b: float) -> str:
    if callable(_blend_hex):
        return str(_blend_hex(hex_a, hex_b, weight_b))
    ra, ga, ba = _hex_to_rgb_safe(hex_a)
    rb, gb, bb = _hex_to_rgb_safe(hex_b)
    wb = max(0.0, min(1.0, float(weight_b)))
    wa = 1.0 - wb
    return (
        f"#{int(round(ra * wa + rb * wb)):02X}"
        f"{int(round(ga * wa + gb * wb)):02X}"
        f"{int(round(ba * wa + bb * wb)):02X}"
    )


def contrast_ratio(hex_a: str, hex_b: str) -> float:
    """Calcula a razão de contraste WCAG 2.1 entre duas cores hex (1.0 a 21.0)."""
    la = _luminance_safe(_norm_hex_fallback(hex_a))
    lb = _luminance_safe(_norm_hex_fallback(hex_b))
    hi, lo = (la, lb) if la >= lb else (lb, la)
    return (hi + 0.05) / (lo + 0.05)


def resolve_safe_chip_colors(
    cor_hex: str | None,
    *,
    is_dark: bool = True,
) -> dict[str, str]:
    """
    Calcula cores garantidamente legíveis (WCAG AA >= 4.5:1) para chips
    'Criar p/ fatura:' e badges coloridos em Dark Mode e Light Mode.

    Retorna dict no formato oficial Flet 1.0.1 (`#RRGGBB` e `#RRGGBB,0.xx`):
      - `fg`: cor do texto/ícone com contraste seguro contra a superfície
      - `bg`: fundo translúcido suave
      - `border`: borda sutil visível
      - `accent`: cor base segura para uso em tint/ícone
    """
    base = _norm_hex_fallback(cor_hex, fallback="#8B5CF6")
    r, g, b = _hex_to_rgb_safe(base)
    lum = _luminance_safe(base)
    spread = max(r, g, b) - min(r, g, b)
    eh_acromatico = spread < 26

    if is_dark:
        # Cartões pretos / grafite muito escuros (ex.: Samsung #000000 / #111827)
        if eh_acromatico and max(r, g, b) < 95:
            fg = "#CBD5E1"
            accent = "#94A3B8"
            return {
                "fg": fg,
                "bg": f"{accent},0.18",
                "border": f"{accent},0.36",
                "accent": fg,
            }

        fg = base
        for step in (0.18, 0.32, 0.46, 0.60, 0.72, 0.82):
            if contrast_ratio(fg, _DARK_CHIP_SURFACE) >= 5.2:
                break
            fg = _blend_safe(base, "#FFFFFF", step)
        if contrast_ratio(fg, _DARK_CHIP_SURFACE) < 5.0:
            fg = "#CBD5E1"

        accent_bg = fg if lum < 0.08 else base
        return {
            "fg": fg,
            "bg": f"{accent_bg},0.16",
            "border": f"{accent_bg},0.34",
            "accent": fg if lum < 0.08 else base,
        }

    # Light Mode (superfície #FFFFFF)
    if eh_acromatico and min(r, g, b) > 195:
        # Cores brancas / cinza quase invisíveis no claro
        fg = "#334155"
        accent = "#64748B"
        return {
            "fg": fg,
            "bg": f"{accent},0.12",
            "border": f"{accent},0.28",
            "accent": fg,
        }

    if eh_acromatico and max(r, g, b) < 95:
        # Cartões pretos / grafite escuros no Light Mode -> chip cinza-ardósia elegante
        fg = "#1E293B"
        accent = "#475569"
        return {
            "fg": fg,
            "bg": f"{accent},0.10",
            "border": f"{accent},0.26",
            "accent": fg,
        }

    fg = base
    for step in (0.18, 0.32, 0.46, 0.60, 0.72, 0.82):
        if contrast_ratio(fg, _LIGHT_CHIP_SURFACE) >= 4.8:
            break
        fg = _blend_safe(base, "#0F172A", step)
    if contrast_ratio(fg, _LIGHT_CHIP_SURFACE) < 4.5:
        fg = "#1E293B"

    accent_bg = fg if lum > 0.55 else base
    return {
        "fg": fg,
        "bg": f"{accent_bg},0.11",
        "border": f"{accent_bg},0.26",
        "accent": fg if lum > 0.55 else base,
    }


def resolve_safe_accent_color(cor_hex: str | None, *, is_dark: bool = True) -> str:
    """Retorna uma cor hex (#RRGGBB) segura para ícone/gradiente sem desaparecer no fundo."""
    return resolve_safe_chip_colors(cor_hex, is_dark=is_dark)["accent"]


# =============================================================================
# NORMALIZAÇÃO DE ABAS E RESOLUÇÃO CANÔNICA DE POTES / CONTAS
# =============================================================================
def normalize_tab(tab: str | None) -> str:
    """Normaliza a aba ativa para uma das 4 abas canônicas: todos | faturas | mensais | metas."""
    t = str(tab or "todos").strip().lower()
    if t in ("fatura", "faturas", "cartao", "cartões", "cartoes"):
        return "faturas"
    if t in ("mensal", "mensais", "provisao", "provisão", "provisao_mensal", "provisoes"):
        return "mensais"
    if t in ("meta", "metas", "divida", "dívida", "dividas", "dívidas", "quitacao", "quitação"):
        return "metas"
    return "todos"


def _build_lookup_map(items: Iterable[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    mapa: dict[str, dict[str, Any]] = {}
    for it in items or []:
        if isinstance(it, dict) and it.get("id") is not None:
            mapa[str(it["id"])] = it
    return mapa


def _is_valid_pote_name(name: Any) -> bool:
    s = str(name or "").strip()
    if not s:
        return False
    return s.lower() not in FORBIDDEN_POTE_LABELS


def resolve_canonical_pote_name(
    box: dict[str, Any],
    potes_map: dict[str, dict[str, Any]] | None = None,
) -> str:
    """
    Resolve o nome oficial do Pote vinculado ao DemBox (regras_dembase.md §7.3).
    GARANTIA: NUNCA retorna '6 Potes' nem 'Pote Vinculado'.
    """
    pote_obj = box.get("potes")
    if isinstance(pote_obj, dict) and _is_valid_pote_name(pote_obj.get("nome")):
        return str(pote_obj["nome"]).strip()

    for key in ("pote_nome", "pote"):
        cand = box.get(key)
        if isinstance(cand, dict) and _is_valid_pote_name(cand.get("nome")):
            return str(cand["nome"]).strip()
        if isinstance(cand, str) and _is_valid_pote_name(cand):
            return cand.strip()

    pote_id = str(box.get("pote_id") or "").strip()
    if pote_id and potes_map and pote_id in potes_map:
        p_ref = potes_map[pote_id]
        if _is_valid_pote_name(p_ref.get("nome")):
            return str(p_ref["nome"]).strip()
        pos_ref = p_ref.get("posicao")
        if pos_ref is not None:
            try:
                pos_i = int(pos_ref)
                if pos_i in CANONICAL_POTES_BY_POS:
                    return CANONICAL_POTES_BY_POS[pos_i][0]
            except (TypeError, ValueError):
                pass

    pos_raw = (
        pote_obj.get("posicao")
        if isinstance(pote_obj, dict) and pote_obj.get("posicao") is not None
        else box.get("pote_posicao")
    )
    if pos_raw is not None:
        try:
            pos_i = int(pos_raw)
            if pos_i in CANONICAL_POTES_BY_POS:
                return CANONICAL_POTES_BY_POS[pos_i][0]
        except (TypeError, ValueError):
            pass

    # Fallback semântico determinístico usando nomes canônicos dos 6 Potes
    nome_l = str(box.get("nome") or "").lower()
    if classify_dembox_group(box) == "metas":
        if any(k in nome_l for k in ("reserva", "emerg", "invest", "futuro", "liberdade")):
            return CANONICAL_POTES_BY_POS[6][0]
        return CANONICAL_POTES_BY_POS[3][0]
    if any(k in nome_l for k in ("aluguel", "condom", "luz", "energia", "agua", "água", "internet", "morad")):
        return CANONICAL_POTES_BY_POS[1][0]
    if any(k in nome_l for k in ("moto", "carro", "combust", "mercado", "aliment", "feira", "ipva", "manuten", "seguro")):
        return CANONICAL_POTES_BY_POS[2][0]
    if any(k in nome_l for k in ("lazer", "prazer", "viagem", "restaur", "festa")):
        return CANONICAL_POTES_BY_POS[4][0]
    if any(k in nome_l for k in ("curso", "livro", "faculdade", "estudo", "educa")):
        return CANONICAL_POTES_BY_POS[5][0]
    if any(k in nome_l for k in ("reserva", "emerg", "invest", "futuro")):
        return CANONICAL_POTES_BY_POS[6][0]
    return CANONICAL_POTES_BY_POS[2][0]


def _resolve_conta_name(
    box: dict[str, Any],
    contas_map: dict[str, dict[str, Any]] | None = None,
) -> str | None:
    conta_obj = box.get("contas")
    if isinstance(conta_obj, dict):
        nome = str(conta_obj.get("nome") or "").strip()
        if nome:
            return nome
    for key in ("conta_nome", "conta"):
        cand = box.get(key)
        if isinstance(cand, dict):
            nome = str(cand.get("nome") or "").strip()
            if nome:
                return nome
        elif isinstance(cand, str) and cand.strip():
            return cand.strip()
    conta_id = str(box.get("conta_id") or "").strip()
    if conta_id and contas_map and conta_id in contas_map:
        nome = str(contas_map[conta_id].get("nome") or "").strip()
        if nome:
            return nome
    return None


# =============================================================================
# 1. AGRUPAMENTO E CLASSIFICAÇÃO (3 SEÇÕES, ZERO BOXES PERDIDOS)
# =============================================================================
def classify_dembox_group(box: dict[str, Any]) -> str:
    """
    Classifica qualquer DemBox em exatamente um dos 3 grupos canônicos:
      - "faturas" ("Faturas de Cartão")
      - "mensais" ("Caixinhas Mensais")
      - "metas"   ("Metas & Dívidas")

    Garante que NENHUM DemBox existente seja descartado ou perdido.
    """
    if not isinstance(box, dict):
        return "mensais"

    tipo_box = str(box.get("tipo_box") or "").strip().lower()
    tipo = str(box.get("tipo") or "").strip().lower()
    modalidade = str(box.get("modalidade") or "").strip().lower()

    if (
        tipo_box in _FATURA_TYPES
        or tipo in _FATURA_TYPES
        or modalidade in _FATURA_TYPES
        or bool(box.get("cartao_id"))
        or (box.get("situacao") is not None and (
            (_DF is not None and isinstance(box.get("situacao"), _DF.SituacaoBox))
            or (isinstance(box.get("situacao"), dict) and "fatura" in box["situacao"])
        ))
    ):
        return "faturas"

    if modalidade in _META_DIVIDA_TYPES or tipo in _META_DIVIDA_TYPES:
        return "metas"

    return "mensais"


def is_debt_box(box: dict[str, Any]) -> bool:
    """
    Identifica se um DemBox do grupo 'metas' é uma Dívida/Quitação (vs Meta pura).
    """
    if not isinstance(box, dict):
        return False
    if isinstance(box.get("eh_divida"), bool):
        return box["eh_divida"]
    tipo = str(box.get("tipo") or "").strip().lower()
    modalidade = str(box.get("modalidade") or "").strip().lower()
    if tipo in _EXPLICIT_META_TYPES or modalidade in _EXPLICIT_META_TYPES:
        return False
    if tipo in _EXPLICIT_DEBT_TYPES:
        return True
    if modalidade in _EXPLICIT_DEBT_TYPES:
        nome_l = str(box.get("nome") or "").lower()
        # No schema atual, caixinhas de objetivo também podem gravar modalidade="divida";
        # diferencia pelo nome apenas quando explicitamente objetivo/meta/viagem sem menção a dívida.
        eh_pal_meta = any(k in nome_l for k in ("objetivo", "conquista", "viagem", "meta ", "reserva"))
        eh_pal_div = any(k in nome_l for k in ("dívida", "divida", "acordo", "empréstimo", "emprestimo", "quitar", "chefe", "financiamento"))
        if eh_pal_meta and not eh_pal_div:
            return False
        return True
    nome_l = str(box.get("nome") or "").lower()
    return any(k in nome_l for k in ("dívida", "divida", "acordo", "empréstimo", "emprestimo", "quitar"))


def _is_box_active(box: dict[str, Any]) -> bool:
    if not isinstance(box, dict):
        return False
    if box.get("ativo") is False:
        return False
    return True


def _is_fatura_box_hidden(box: dict[str, Any]) -> bool:
    sit = box.get("situacao")
    if sit is None:
        return bool(box.get("ocultar", False))
    if isinstance(sit, dict):
        return bool(sit.get("ocultar", False))
    return bool(getattr(sit, "ocultar", False))


def group_demboxes(
    caixinhas: Iterable[dict[str, Any]] | None = None,
    boxes_fatura: Iterable[dict[str, Any]] | None = None,
    *,
    filtrar_faturas_ocultas: bool = True,
) -> dict[str, list[dict[str, Any]]]:
    """
    Agrupa todos os DemBoxes ativos em 3 listas sem duplicação e sem perda:
      {"faturas": [...], "mensais": [...], "metas": [...]}
    Aceita tanto listas separadas (`caixinhas` + `boxes_fatura`) quanto uma
    lista única mista passada em `caixinhas`.
    """
    grupos: dict[str, list[dict[str, Any]]] = {"faturas": [], "mensais": [], "metas": []}
    vistos: set[tuple[str, str]] = set()

    def _adicionar(item: dict[str, Any], forcar_grupo: str | None = None) -> None:
        if not _is_box_active(item):
            return
        grupo = forcar_grupo or classify_dembox_group(item)
        if grupo == "faturas" and filtrar_faturas_ocultas and _is_fatura_box_hidden(item):
            return
        raw_id = item.get("id")
        if raw_id is not None and str(raw_id).strip():
            chave = (grupo, str(raw_id).strip())
            if chave in vistos:
                return
            vistos.add(chave)
        grupos[grupo].append(item)

    for bf in boxes_fatura or []:
        if isinstance(bf, dict):
            _adicionar(bf, forcar_grupo="faturas")

    for cx in caixinhas or []:
        if isinstance(cx, dict):
            _adicionar(cx)

    return grupos


# =============================================================================
# 2. CARTÕES ELEGÍVEIS PARA A TIRINHA "Criar p/ fatura:"
# =============================================================================
def compute_eligible_fatura_cards(
    cartoes: Iterable[dict[str, Any]] | None = None,
    boxes_fatura: Iterable[dict[str, Any]] | None = None,
    *,
    cartoes_sem_box: Iterable[dict[str, Any]] | None = None,
) -> tuple[EligibleFaturaCardVM, ...]:
    """
    Retorna os cartões de crédito ativos que ainda NÃO possuem DemBox Fatura,
    alimentando a tirinha compacta `'Criar p/ fatura:'`.
    """
    if cartoes_sem_box is not None:
        elegiveis_raw = [c for c in cartoes_sem_box if isinstance(c, dict) and c.get("ativo", True)]
    else:
        com_box: set[str] = set()
        for b in boxes_fatura or []:
            if not isinstance(b, dict) or b.get("ativo") is False:
                continue
            if classify_dembox_group(b) == "faturas" and b.get("cartao_id") is not None:
                com_box.add(str(b["cartao_id"]).strip())
        elegiveis_raw = [
            c
            for c in (cartoes or [])
            if isinstance(c, dict)
            and c.get("ativo", True)
            and c.get("id") is not None
            and str(c["id"]).strip() not in com_box
        ]

    resultado: list[EligibleFaturaCardVM] = []
    vistos: set[str] = set()
    for c in elegiveis_raw:
        cid = str(c.get("id") or "").strip()
        if cid and cid in vistos:
            continue
        if cid:
            vistos.add(cid)
        nome = str(c.get("nome") or "Cartão").strip() or "Cartão"
        cor = str(c.get("cor") or "#8B5CF6").strip() or "#8B5CF6"
        resultado.append(
            EligibleFaturaCardVM(
                cartao_id=cid,
                nome=nome,
                chip_label=f"+ {nome}",
                cor=cor,
                raw=c,
            )
        )
    return tuple(resultado)


# =============================================================================
# 3. VIEW MODELS DOS 3 ARQUÉTIPOS DE CARDS
# =============================================================================
def _extrair_situacao_fatura(box: dict[str, Any], hoje: date) -> dict[str, Any]:
    """Normaliza dados de situação de um DemBox Fatura a partir de SituacaoBox, dict ou campos diretos."""
    sit = box.get("situacao")
    if sit is None and _DF is not None and ("faturas" in box or "movimentos" in box):
        sit = _DF.calcular_situacao(box.get("faturas") or [], box.get("movimentos") or [], hoje=hoje)

    def _get_attr(obj: Any, attr: str, default: Any = None) -> Any:
        if obj is None:
            return default
        if isinstance(obj, dict):
            return obj.get(attr, default)
        return getattr(obj, attr, default)

    if sit is not None:
        guardado = round(_safe_float(_get_attr(sit, "guardado"), 0.0), 2)
        fatura = round(max(0.0, _safe_float(_get_attr(sit, "fatura"), 0.0)), 2)
        falta_raw = _get_attr(sit, "falta")
        falta = round(max(0.0, fatura - guardado), 2) if falta_raw is None else round(max(0.0, _safe_float(falta_raw, 0.0)), 2)
        venc = _safe_date(_get_attr(sit, "vencimento"))
        dias_raw = _get_attr(sit, "dias_ate_vencimento")
        dias = int(dias_raw) if isinstance(dias_raw, (int, float)) and not isinstance(dias_raw, bool) else ((venc - hoje).days if venc else None)
        fatura_paga = bool(_get_attr(sit, "fatura_paga", False))
        fatura_id = _get_attr(sit, "fatura_id")
        status = str(_get_attr(sit, "status") or "").strip().lower()
        reemb_pend = round(max(0.0, _safe_float(_get_attr(sit, "reembolso_pendente"), 0.0)), 2)
        reemb_pessoas = tuple(str(p).strip() for p in (_get_attr(sit, "reembolso_pessoas") or ()) if str(p or "").strip())
    else:
        guardado_raw = box.get("guardado")
        if guardado_raw is None:
            guardado_raw = box.get("saldo_disponivel")
        if guardado_raw is None:
            guardado_raw = box.get("saldo_atual")
        guardado = round(_safe_float(guardado_raw, 0.0), 2)

        fatura_raw = box.get("fatura")
        if fatura_raw is None:
            fatura_raw = box.get("valor_fatura")
        if fatura_raw is None:
            fatura_raw = box.get("valor_meta")
        fatura = round(max(0.0, _safe_float(fatura_raw, 0.0)), 2)
        falta = round(max(0.0, fatura - guardado), 2)
        venc = _safe_date(box.get("vencimento") or box.get("data_vencimento"))
        dias_raw = box.get("dias_ate_vencimento")
        dias = int(dias_raw) if isinstance(dias_raw, (int, float)) and not isinstance(dias_raw, bool) else ((venc - hoje).days if venc else None)
        fatura_paga = bool(box.get("fatura_paga", False))
        fatura_id = box.get("fatura_id")
        status = str(box.get("status") or "").strip().lower()
        reemb_pend = round(max(0.0, _safe_float(box.get("reembolso_pendente"), 0.0)), 2)
        reemb_pessoas = tuple(str(p).strip() for p in (box.get("reembolso_pessoas") or ()) if str(p or "").strip())

    # Resolve status canônico caso não informado
    if not status:
        if fatura <= CENT:
            status = "paga_com_saldo" if (fatura_paga and guardado > CENT) else "neutro"
        elif guardado + CENT >= fatura:
            status = "coberto"
        elif dias is not None and dias <= 3:
            status = "risco"
        elif guardado <= CENT:
            status = "aguardando"
        else:
            status = "parcial"

    return {
        "guardado": guardado,
        "fatura": fatura,
        "falta": falta,
        "vencimento": venc,
        "dias": dias,
        "fatura_paga": fatura_paga,
        "fatura_id": str(fatura_id) if fatura_id else None,
        "status": status,
        "reembolso_pendente": reemb_pend,
        "reembolso_pessoas": reemb_pessoas,
    }


def _format_fatura_subtitle(vencimento: date | None, dias: int | None, fatura_paga: bool) -> str:
    if vencimento is not None:
        dd_mm = f"{vencimento.day:02d}/{vencimento.month:02d}"
        if dias is None:
            return f"Fatura · Vence em {dd_mm}"
        if dias > 0:
            return f"Fatura · Vence em {dias}d ({dd_mm})"
        if dias == 0:
            return f"Fatura · Vence hoje ({dd_mm})"
        return f"Fatura · Venceu há {abs(dias)}d ({dd_mm})"
    if dias is not None:
        if dias > 0:
            return f"Fatura · Vence em {dias}d"
        if dias == 0:
            return "Fatura · Vence hoje"
        return f"Fatura · Venceu há {abs(dias)}d"
    if fatura_paga:
        return "Fatura · Quitada"
    return "Fatura · Sem vencimento"


def _format_fatura_mobile_subtitle(vencimento: date | None, dias: int | None, fatura_paga: bool) -> str:
    """Formato compacto para Mobile garantindo 100% da data visível sem truncamento."""
    if vencimento is not None:
        dd_mm = f"{vencimento.day:02d}/{vencimento.month:02d}"
        if dias is None:
            return f"Vence {dd_mm}"
        if dias > 0:
            return f"Vence {dd_mm} · em {dias}d"
        if dias == 0:
            return f"Vence {dd_mm} · hoje"
        return f"Venceu {dd_mm} · há {abs(dias)}d"
    if dias is not None:
        if dias > 0:
            return f"Vence em {dias}d"
        if dias == 0:
            return "Vence hoje"
        return f"Venceu há {abs(dias)}d"
    if fatura_paga:
        return "Fatura quitada"
    return "Sem vencimento"


def build_fatura_card_vm(
    box: dict[str, Any],
    *,
    privacidade: bool = False,
    hoje: date | None = None,
) -> FaturaCardVM:
    """Constrói o View Model do Card Fatura de Cartão."""
    hoje_ref = hoje or date.today()
    s = _extrair_situacao_fatura(box, hoje_ref)

    cartao_obj = box.get("cartoes") if isinstance(box.get("cartoes"), dict) else {}
    nome_raw = cartao_obj.get("nome") or box.get("cartao_nome") or box.get("nome") or "Cartão"
    nome = str(nome_raw).strip() or "Cartão"
    cor = str(cartao_obj.get("cor") or box.get("cor") or "#3B82F6").strip() or "#3B82F6"
    icone = str(cartao_obj.get("icone") or box.get("icone") or "credit_card").strip() or "credit_card"

    guardado: float = s["guardado"]
    fatura: float = s["fatura"]
    falta: float = s["falta"]
    venc: date | None = s["vencimento"]
    dias: int | None = s["dias"]
    fatura_paga: bool = s["fatura_paga"]
    status: str = s["status"]

    is_neutral = fatura <= CENT
    is_covered = (not is_neutral and guardado + CENT >= fatura) or (is_neutral and fatura_paga)
    is_risk = (not is_neutral) and (not is_covered) and (dias is not None and dias <= 3)

    if is_neutral:
        progress = 1.0 if fatura_paga else 0.0
    else:
        progress = clamp_ratio(guardado / fatura)

    guardado_text = format_brl_full(guardado, privacidade=privacidade)
    fatura_text = format_brl_full(fatura, privacidade=privacidade)
    if is_neutral:
        de_fatura_text = "Fatura paga" if fatura_paga else "Sem fatura aberta"
    else:
        de_fatura_text = f"de {fatura_text}"

    # Badge de status
    if not is_neutral and is_covered:
        status_badge_text = "● Coberto"
        status_badge_tone = "success"
    elif is_neutral and fatura_paga:
        status_badge_text = "● Coberto"
        status_badge_tone = "success"
    elif is_neutral:
        status_badge_text = "Sem fatura"
        status_badge_tone = "neutral"
    else:
        falta_fmt = format_brl_full(falta, privacidade=privacidade)
        status_badge_text = f"Falta {falta_fmt}"
        status_badge_tone = "warning"

    # Botão primário dinâmico: "Pagar Fatura" quando guardado >= fatura > 0, senão "+ Guardar"
    if (not is_neutral) and (guardado + CENT >= fatura):
        primary_action = "pagar_fatura"
        primary_label = "Pagar Fatura"
    else:
        primary_action = "guardar"
        primary_label = "+ Guardar"

    # Menu rápido "Movimentar ⌄" — preserva todas as 4 ações legadas
    movimentar_actions = (
        CardActionItem("guardar", "+ Guardar", "primary", enabled=True),
        CardActionItem("retirar", "↩ Retirar", "warning", enabled=(guardado > CENT)),
        CardActionItem("mover", "⇄ Mover p/ outro Box", "info", enabled=(guardado > CENT)),
        CardActionItem("pagar_fatura", "Pagar Fatura", "purple", enabled=(not is_neutral)),
    )

    # Menu •••
    menu_actions = (
        CardActionItem("editar", "Editar", "neutral", enabled=True),
        CardActionItem("historico", "Histórico", "info", enabled=True),
        CardActionItem("excluir", "Excluir", "danger", enabled=True),
    )

    # Reembolso pendente opcional (Regra Híbrida Conservadora)
    reemb_val: float = s["reembolso_pendente"]
    reemb_pessoas: tuple[str, ...] = s["reembolso_pessoas"]
    reemb_label: str | None = None
    if not is_neutral and reemb_val > CENT:
        reemb_fmt = format_brl_full(reemb_val, privacidade=privacidade)
        if len(reemb_pessoas) == 1:
            reemb_label = f"↩ +{reemb_fmt} a voltar ({reemb_pessoas[0]})"
        elif len(reemb_pessoas) > 1:
            reemb_label = f"↩ +{reemb_fmt} a voltar · {len(reemb_pessoas)} pessoas"
        else:
            reemb_label = f"↩ +{reemb_fmt} a voltar"

    return FaturaCardVM(
        id=str(box.get("id") or ""),
        cartao_id=str(box.get("cartao_id") or cartao_obj.get("id") or ""),
        nome=nome,
        cor=cor,
        icone=icone,
        subtitle=_format_fatura_subtitle(venc, dias, fatura_paga),
        guardado=guardado,
        fatura=fatura,
        falta=falta,
        guardado_text=guardado_text,
        fatura_text=fatura_text,
        de_fatura_text=de_fatura_text,
        progress=progress,
        is_covered=is_covered,
        is_neutral=is_neutral,
        is_risk=is_risk,
        fatura_paga=fatura_paga,
        fatura_id=s["fatura_id"],
        vencimento=venc,
        dias_ate_vencimento=dias,
        status=status,
        status_badge_text=status_badge_text,
        status_badge_tone=status_badge_tone,
        primary_action=primary_action,
        primary_label=primary_label,
        secondary_action="movimentar",
        secondary_label="Movimentar",
        movimentar_actions=movimentar_actions,
        menu_actions=menu_actions,
        reembolso_pendente=reemb_val,
        reembolso_label=reemb_label,
        raw=box,
        mobile_subtitle=_format_fatura_mobile_subtitle(venc, dias, fatura_paga),
    )


def build_mensal_card_vm(
    box: dict[str, Any],
    *,
    potes_map: dict[str, dict[str, Any]] | None = None,
    contas_map: dict[str, dict[str, Any]] | None = None,
    privacidade: bool = False,
) -> MensalCardVM:
    """Constrói o View Model do Card Caixinha Mensal (Provisão Mensal)."""
    nome = str(box.get("nome") or "DemBox").strip() or "DemBox"
    cor = str(box.get("cor") or "#10B981").strip() or "#10B981"
    icone = str(box.get("icone") or "inventory_2").strip() or "inventory_2"

    freq_raw = str(box.get("frequencia") or "").strip()
    if freq_raw:
        frequencia_label = freq_raw
    else:
        frequencia_label = "Mensal" if box.get("recorrente", True) else "Ciclo único"

    pote_nome = resolve_canonical_pote_name(box, potes_map=potes_map)
    conta_nome = _resolve_conta_name(box, contas_map=contas_map)

    meta_parts = [frequencia_label, pote_nome]
    if conta_nome:
        meta_parts.append(conta_nome)
    metadata_line = " · ".join(meta_parts)

    disp_raw = box.get("saldo_disponivel")
    if disp_raw is None:
        disp_raw = box.get("saldo_atual")
    if disp_raw is None:
        disp_raw = box.get("guardado")
    disponivel = round(_safe_float(disp_raw, 0.0), 2)

    meta = round(max(0.0, _safe_float(box.get("valor_meta"), 0.0)), 2)
    prov_per = round(max(0.0, _safe_float(box.get("valor_provisionado_periodo"), 0.0)), 2)
    provisionado = prov_per if prov_per > CENT else meta

    prev_raw = box.get("valor_previsto")
    if prev_raw is None:
        prev_raw = box.get("total_previsto")
    previsto = round(max(0.0, _safe_float(prev_raw, 0.0)), 2)

    pago_raw = box.get("valor_consumido")
    if pago_raw is None:
        pago_raw = box.get("total_gasto")
    pago = round(max(0.0, _safe_float(pago_raw, 0.0)), 2)

    cobertura = (
        round(_safe_float(box.get("cobertura"), 0.0), 2)
        if box.get("cobertura") is not None
        else round(disponivel - previsto, 2)
    )

    provisoes_pend = box.get("provisoes_pendentes") or []
    prov_agendada = round(max(0.0, _safe_float(box.get("provisao_agendada"), 0.0)), 2)
    if prov_agendada <= CENT and isinstance(provisoes_pend, list):
        prov_agendada = round(
            sum(max(0.0, _safe_float(p.get("valor"), 0.0)) for p in provisoes_pend if isinstance(p, dict)),
            2,
        )
    tem_provisao_pendente = bool(prov_agendada > CENT and provisoes_pend)
    saldo_anterior = round(max(0.0, _safe_float(box.get("saldo_anterior"), 0.0)), 2)

    disponivel_text = format_brl_full(disponivel, privacidade=privacidade)

    # Linha de apoio: "Previsto ... · Pago ..." quando há previsto; senão "Provisionado ... · Pago ..."
    if previsto > CENT:
        support_line = (
            f"Previsto {format_brl_full(previsto, privacidade=privacidade)}"
            f" · Pago {format_brl_full(pago, privacidade=privacidade)}"
        )
    else:
        base_prov = provisionado if provisionado > CENT else max(0.0, disponivel + pago)
        support_line = (
            f"Provisionado {_format_brl_smart(base_prov, privacidade=privacidade)}"
            f" · Pago {_format_brl_smart(pago, privacidade=privacidade)}"
        )

    # Progresso estritamente clamped em [0.0, 1.0]
    if disponivel <= CENT:
        progress = 0.0
    else:
        denom = provisionado if provisionado > CENT else (disponivel + pago)
        progress = clamp_ratio(disponivel / denom) if denom > CENT else 1.0

    # Badge compacta: "Estourado" | "Sobra R$ X" | "Falta R$ X" | "100% livre" | "X% livre" | "Sem saldo"
    if disponivel < -CENT:
        badge_text = "Estourado"
        badge_tone = "error"
    elif previsto > CENT:
        if cobertura >= -CENT:
            sobra = max(0.0, cobertura)
            badge_text = f"Sobra {format_brl_compact(sobra, privacidade=privacidade)}"
            badge_tone = "success"
        else:
            badge_text = f"Falta {format_brl_compact(abs(cobertura), privacidade=privacidade)}"
            badge_tone = "warning"
    elif disponivel <= CENT:
        if pago > CENT and provisionado > CENT and pago + CENT >= provisionado:
            badge_text = "100% usado"
            badge_tone = "neutral"
        else:
            badge_text = "Sem saldo"
            badge_tone = "warning"
    else:
        if pago <= CENT:
            badge_text = "100% livre"
            badge_tone = "success"
        else:
            pct_livre = int(round(progress * 100.0))
            badge_text = f"{pct_livre}% livre"
            badge_tone = "success" if pct_livre >= 50 else ("warning" if pct_livre >= 20 else "error")

    menu_actions = (
        CardActionItem("mover", "Mover p/ outro Box", "info", enabled=(disponivel > CENT)),
        CardActionItem("editar", "Editar", "neutral", enabled=True),
        CardActionItem("excluir", "Excluir", "danger", enabled=True),
    )

    return MensalCardVM(
        id=str(box.get("id") or ""),
        nome=nome,
        cor=cor,
        icone=icone,
        frequencia_label=frequencia_label,
        pote_nome=pote_nome,
        conta_nome=conta_nome,
        metadata_line=metadata_line,
        disponivel=disponivel,
        disponivel_text=disponivel_text,
        meta=meta,
        provisionado=provisionado,
        previsto=previsto,
        pago=pago,
        cobertura=cobertura,
        provisao_agendada=prov_agendada,
        tem_provisao_pendente=tem_provisao_pendente,
        saldo_anterior=saldo_anterior,
        support_line=support_line,
        badge_text=badge_text,
        badge_tone=badge_tone,
        progress=progress,
        primary_action="abastecer",
        primary_label="+ Abastecer",
        secondary_action="gastar",
        secondary_label="- Gastar",
        show_raio_x=True,
        raio_x_label="Raio-X ›",
        menu_actions=menu_actions,
        raw=box,
    )


def build_meta_divida_card_vm(
    box: dict[str, Any],
    *,
    potes_map: dict[str, dict[str, Any]] | None = None,
    contas_map: dict[str, dict[str, Any]] | None = None,
    privacidade: bool = False,
) -> MetaDividaCardVM:
    """Constrói o View Model do Card Meta / Dívida Acumulativa."""
    nome = str(box.get("nome") or "DemBox").strip() or "DemBox"
    debt = is_debt_box(box)
    kind_label = "Dívida" if debt else "Meta"
    cor = str(box.get("cor") or ("#F59E0B" if debt else "#A855F7")).strip() or "#F59E0B"
    icone = str(box.get("icone") or ("person" if debt else "flag")).strip() or "flag"

    pote_nome = resolve_canonical_pote_name(box, potes_map=potes_map)
    conta_nome = _resolve_conta_name(box, contas_map=contas_map)

    meta_parts = [kind_label, pote_nome]
    if conta_nome:
        meta_parts.append(conta_nome)
    metadata_line = " · ".join(meta_parts)

    # Saldo em caixa (compõe o Total Guardado do Hero)
    caixa_raw = box.get("saldo_atual")
    if caixa_raw is None:
        caixa_raw = box.get("saldo_disponivel")
    if caixa_raw is None:
        caixa_raw = box.get("guardado")
    if caixa_raw is None:
        caixa_raw = box.get("total_guardado")
    em_caixa = round(_safe_float(caixa_raw, 0.0), 2)

    # Valor acumulado para barra de progresso contra a meta
    guardado_raw = box.get("total_guardado")
    if guardado_raw is None:
        guardado_raw = box.get("guardado")
    if guardado_raw is None:
        guardado_raw = em_caixa
    guardado = round(_safe_float(guardado_raw, 0.0), 2)

    abatido_raw = box.get("total_abatido")
    if abatido_raw is None:
        abatido_raw = box.get("valor_abatido")
    if abatido_raw is None:
        abatido_raw = box.get("total_gasto")
    abatido = round(max(0.0, _safe_float(abatido_raw, 0.0)), 2)

    meta = round(max(0.0, _safe_float(box.get("valor_meta"), 0.0)), 2)
    falta = round(max(0.0, meta - max(0.0, guardado)), 2)

    if meta > CENT:
        progress = clamp_ratio(guardado / meta)
    else:
        progress = 1.0 if guardado > CENT else 0.0
    progress_pct = int(round(progress * 100.0))
    is_completed = meta > CENT and falta <= CENT

    guardado_text = format_brl_full(guardado, privacidade=privacidade)
    meta_text = format_brl_full(meta, privacidade=privacidade)

    if is_completed:
        progress_subtitle = "Meta atingida ✓"
    elif meta > CENT:
        falta_fmt = format_brl_full(falta, privacidade=privacidade)
        progress_subtitle = f"{progress_pct}% · Faltam {falta_fmt}"
    else:
        progress_subtitle = f"{progress_pct}% acumulado"

    # Link de Parcelas quando é dívida ou possui plano/cronograma de parcelas
    show_parcelas = bool(
        debt
        or box.get("tem_parcelas")
        or box.get("cronograma")
        or box.get("provisoes_pendentes")
        or _safe_float(box.get("total_parcelas"), 0.0) > 0
    )
    links_label = "Raio-X · Parcelas ›" if show_parcelas else "Raio-X ›"

    # Menu rápido "Movimentar ⌄": ✓ Abater (para dívidas), ↩ Retirar, ⇄ Mover p/ outro Box
    movs: list[CardActionItem] = []
    if debt:
        movs.append(CardActionItem("abater", "✓ Abater", "info", enabled=True))
    movs.append(CardActionItem("retirar", "↩ Retirar", "warning", enabled=(em_caixa > CENT)))
    movs.append(CardActionItem("mover", "⇄ Mover p/ outro Box", "info", enabled=(em_caixa > CENT)))

    menu_actions = (
        CardActionItem("editar", "Editar", "neutral", enabled=True),
        CardActionItem("excluir", "Excluir", "danger", enabled=True),
    )

    return MetaDividaCardVM(
        id=str(box.get("id") or ""),
        nome=nome,
        cor=cor,
        icone=icone,
        is_debt=debt,
        kind_label=kind_label,
        pote_nome=pote_nome,
        conta_nome=conta_nome,
        metadata_line=metadata_line,
        em_caixa=em_caixa,
        guardado=guardado,
        guardado_text=guardado_text,
        abatido=abatido,
        meta=meta,
        meta_text=meta_text,
        falta=falta,
        progress=progress,
        progress_pct=progress_pct,
        is_completed=is_completed,
        progress_subtitle=progress_subtitle,
        show_raio_x=True,
        show_parcelas=show_parcelas,
        links_label=links_label,
        primary_action="guardar",
        primary_label="+ Guardar",
        secondary_action="movimentar",
        secondary_label="Movimentar",
        movimentar_actions=tuple(movs),
        menu_actions=menu_actions,
        raw=box,
    )


# =============================================================================
# 4. HERO CARD "TOTAL GUARDADO" (MÉTRICAS, COBERTURA E BARRA SEGMENTADA)
# =============================================================================
def compute_hero_metrics(
    fatura_cards: Iterable[FaturaCardVM],
    mensal_cards: Iterable[MensalCardVM],
    meta_cards: Iterable[MetaDividaCardVM],
    *,
    privacidade: bool = False,
) -> DemBoxesHeroVM:
    """
    Calcula todas as métricas do Hero Card "Total Guardado":
    - `total_guardado` exato e subtotais por seção (`faturas`, `mensais`, `metas`).
    - Pílula dinâmica de cobertura das faturas (`"{n} faturas cobertas ✓"`,
      `"{x} de {y} faturas cobertas"`, ou fallback quando 0 faturas).
    - Segmentos proporcionais com pesos inteiros seguros (`isinstance(flex, int) and flex >= 1`,
      omitindo segmentos zerados, sem `ZeroDivisionError`).
    - Seguro em estados extremos (`saldo == 0.0`, `saldo < 0.0`, `saldo > 0.0`).
    """
    fats = list(fatura_cards)
    mens = list(mensal_cards)
    mets = list(meta_cards)

    sub_faturas = round(sum(_safe_float(c.guardado, 0.0) for c in fats), 2)
    sub_mensais = round(sum(_safe_float(c.disponivel, 0.0) for c in mens), 2)
    sub_metas = round(sum(_safe_float(c.em_caixa, 0.0) for c in mets), 2)
    total_guardado = round(sub_faturas + sub_mensais + sub_metas, 2)

    ativos_count = len(fats) + len(mens) + len(mets)
    ativos_label = "1 box ativo" if ativos_count == 1 else f"{ativos_count} boxes ativos"

    # Cobertura de faturas
    faturas_relevantes = [c for c in fats if (c.fatura > CENT or c.fatura_paga)]
    faturas_total_count = len(faturas_relevantes)
    faturas_cobertas_count = sum(1 for c in faturas_relevantes if c.is_covered)

    if faturas_total_count == 0:
        coverage_pill_text = "Sem faturas ativas"
        coverage_pill_tone = "neutral"
    elif faturas_cobertas_count == faturas_total_count:
        if faturas_total_count == 1:
            coverage_pill_text = "1 fatura coberta ✓"
        else:
            coverage_pill_text = f"{faturas_cobertas_count} faturas cobertas ✓"
        coverage_pill_tone = "success"
    else:
        if faturas_total_count == 1:
            coverage_pill_text = f"{faturas_cobertas_count} de 1 fatura coberta"
        else:
            coverage_pill_text = f"{faturas_cobertas_count} de {faturas_total_count} faturas cobertas"
        coverage_pill_tone = "warning"

    # Barra segmentada (somente parcelas positivas; pesos inteiros >= 1; zero divisões por zero)
    pos_fat = max(0.0, sub_faturas)
    pos_men = max(0.0, sub_mensais)
    pos_met = max(0.0, sub_metas)
    pos_total = round(pos_fat + pos_men + pos_met, 2)

    segments_list: list[HeroBarSegment] = []
    if pos_total > CENT:
        ratio_fat = clamp_ratio(pos_fat / pos_total)
        ratio_men = clamp_ratio(pos_men / pos_total)
        ratio_met = clamp_ratio(pos_met / pos_total)
        for key, label, amount, ratio in (
            ("faturas", "Faturas", pos_fat, ratio_fat),
            ("mensais", "Mensais", pos_men, ratio_men),
            ("metas", "Metas / Dívidas", pos_met, ratio_met),
        ):
            if amount > CENT:
                flex = max(1, int(round(ratio * 1000.0)))
                c_dark, c_light = HERO_BAR_COLORS[key]
                segments_list.append(
                    HeroBarSegment(
                        key=key,
                        label=label,
                        amount=round(amount, 2),
                        ratio=ratio,
                        flex=flex,
                        color_dark=c_dark,
                        color_light=c_light,
                    )
                )
    else:
        ratio_fat = 0.0
        ratio_men = 0.0
        ratio_met = 0.0

    # Subtítulos ricos para KPIs Desktop (sem truncamento)
    falta_faturas_total = round(
        sum(max(0.0, _safe_float(c.falta, 0.0)) for c in fats if not c.is_neutral),
        2,
    )
    if faturas_total_count == 0:
        kpi_faturas_subtitle = "Sem faturas ativas"
    elif faturas_cobertas_count == faturas_total_count:
        suf = "fatura coberta" if faturas_total_count == 1 else "faturas cobertas"
        kpi_faturas_subtitle = f"{faturas_cobertas_count} de {faturas_total_count} {suf} ✓"
    else:
        kpi_faturas_subtitle = f"Falta {format_brl_full(falta_faturas_total, privacidade=privacidade)}"

    total_previsto_mensais = round(
        sum(
            (c.previsto if c.previsto > CENT else (c.provisionado if c.provisionado > CENT else c.meta))
            for c in mens
        ),
        2,
    )
    kpi_mensais_subtitle = f"Previsto {format_brl_full(total_previsto_mensais, privacidade=privacidade)}"

    total_meta_metas = round(sum(max(0.0, _safe_float(c.meta, 0.0)) for c in mets), 2)
    kpi_metas_subtitle = f"Meta total {format_brl_full(total_meta_metas, privacidade=privacidade)}"

    return DemBoxesHeroVM(
        total_guardado=total_guardado,
        total_guardado_text=format_brl_full(total_guardado, privacidade=privacidade),
        subtotal_faturas=sub_faturas,
        subtotal_faturas_text=format_brl_compact(sub_faturas, privacidade=privacidade),
        subtotal_mensais=sub_mensais,
        subtotal_mensais_text=format_brl_compact(sub_mensais, privacidade=privacidade),
        subtotal_metas=sub_metas,
        subtotal_metas_text=format_brl_compact(sub_metas, privacidade=privacidade),
        ativos_count=ativos_count,
        ativos_label=ativos_label,
        faturas_cobertas_count=faturas_cobertas_count,
        faturas_total_count=faturas_total_count,
        coverage_pill_text=coverage_pill_text,
        coverage_pill_tone=coverage_pill_tone,
        segments=tuple(segments_list),
        ratio_faturas=ratio_fat,
        ratio_mensais=ratio_men,
        ratio_metas=ratio_met,
        eh_negativo=(total_guardado < -CENT),
        eh_zerado=(abs(total_guardado) < CENT),
        subtotal_faturas_full_text=format_brl_full(sub_faturas, privacidade=privacidade),
        subtotal_mensais_full_text=format_brl_full(sub_mensais, privacidade=privacidade),
        subtotal_metas_full_text=format_brl_full(sub_metas, privacidade=privacidade),
        falta_faturas_total=falta_faturas_total,
        kpi_faturas_subtitle=kpi_faturas_subtitle,
        total_previsto_mensais=total_previsto_mensais,
        kpi_mensais_subtitle=kpi_mensais_subtitle,
        total_meta_metas=total_meta_metas,
        kpi_metas_subtitle=kpi_metas_subtitle,
    )


# =============================================================================
# 5. FILTRO DE 4 ABAS E VISIBILIDADE DAS SEÇÕES
# =============================================================================
def filter_visible_sections(
    sections_by_key: dict[str, DemBoxSectionVM],
    tab_ativa: str = "todos",
) -> tuple[DemBoxSectionVM, ...]:
    """
    Aplica a regra de visibilidade das 4 abas:
    - `"todos"`: retorna seções na ordem (`faturas`, `mensais`, `metas`), ocultando
      automaticamente seções vazias EXCETO `faturas` quando há cartões elegíveis
      para a tirinha `"Criar p/ fatura:"`.
    - Abas individuais (`"faturas"`, `"mensais"`, `"metas"`): filtra estritamente
      para a categoria selecionada (retornando vazia se não houver itens nem tirinha).
    """
    tab = normalize_tab(tab_ativa)
    if tab == "todos":
        chaves = SECTIONS_ORDEM
    else:
        chaves = (tab,)

    visiveis: list[DemBoxSectionVM] = []
    for k in chaves:
        sec = sections_by_key.get(k)
        if sec is None:
            continue
        if sec.count > 0 or sec.show_eligible_strip:
            visiveis.append(sec)
    return tuple(visiveis)


def _empty_state_copy(tab: str) -> tuple[str, str]:
    if tab == "faturas":
        return (
            "Nenhuma Fatura de Cartão ativa",
            "Cadastre um cartão ou crie um DemBox Fatura para reservar o valor da fatura.",
        )
    if tab == "mensais":
        return (
            "Nenhuma Caixinha Mensal cadastrada",
            "Crie um DemBox mensal para controlar gastos do mês como Aluguel, Moto ou Mercado.",
        )
    if tab == "metas":
        return (
            "Nenhuma Meta ou Dívida cadastrada",
            "Crie um DemBox acumulativo para quitar dívidas ou alcançar objetivos sem zerar na virada do mês.",
        )
    return (
        "Nenhum DemBox criado ainda",
        "Toque em '+ Novo Box' para separar provisões mensais, faturas de cartão ou metas.",
    )


# =============================================================================
# 6. ORQUESTRADOR PRINCIPAL DO SNAPSHOT MOBILE
# =============================================================================
def build_demboxes_mobile_snapshot(
    caixinhas: Iterable[dict[str, Any]] | None = None,
    *,
    boxes_fatura: Iterable[dict[str, Any]] | None = None,
    cartoes: Iterable[dict[str, Any]] | None = None,
    cartoes_sem_box: Iterable[dict[str, Any]] | None = None,
    potes: Iterable[dict[str, Any]] | None = None,
    contas: Iterable[dict[str, Any]] | None = None,
    tab_ativa: str = "todos",
    privacidade: bool = False,
    hoje: date | None = None,
    filtrar_faturas_ocultas: bool = True,
) -> DemBoxesMobileSnapshot:
    """
    Constrói o snapshot completo, imutável e determinístico da tela DemBoxes Mobile.

    Aceita tanto os retornos diretos do Supabase (`obter_resumo_caixinhas()["caixinhas"]`,
    `listar_boxes_fatura()`, `listar_cartoes_sem_box_fatura()`) quanto listas unificadas
    ou mocks simples em testes unitários.
    """
    hoje_ref = hoje or date.today()
    tab_norm = normalize_tab(tab_ativa)
    potes_map = _build_lookup_map(potes)
    contas_map = _build_lookup_map(contas)

    # Lista completa de boxes de fatura (incluindo ocultos) para não sugerir duplicatas na tirinha
    todos_fatura_para_elegiveis: list[dict[str, Any]] = []
    for b in boxes_fatura or []:
        if isinstance(b, dict):
            todos_fatura_para_elegiveis.append(b)
    for c in caixinhas or []:
        if isinstance(c, dict) and classify_dembox_group(c) == "faturas":
            todos_fatura_para_elegiveis.append(c)

    grupos = group_demboxes(
        caixinhas=caixinhas,
        boxes_fatura=boxes_fatura,
        filtrar_faturas_ocultas=filtrar_faturas_ocultas,
    )

    fatura_cards = tuple(
        build_fatura_card_vm(b, privacidade=privacidade, hoje=hoje_ref)
        for b in grupos["faturas"]
    )
    mensal_cards = tuple(
        build_mensal_card_vm(b, potes_map=potes_map, contas_map=contas_map, privacidade=privacidade)
        for b in grupos["mensais"]
    )
    meta_cards = tuple(
        build_meta_divida_card_vm(b, potes_map=potes_map, contas_map=contas_map, privacidade=privacidade)
        for b in grupos["metas"]
    )

    eligible_cards = compute_eligible_fatura_cards(
        cartoes=cartoes,
        boxes_fatura=todos_fatura_para_elegiveis,
        cartoes_sem_box=cartoes_sem_box,
    )

    hero = compute_hero_metrics(
        fatura_cards=fatura_cards,
        mensal_cards=mensal_cards,
        meta_cards=meta_cards,
        privacidade=privacidade,
    )

    sec_faturas = DemBoxSectionVM(
        key="faturas",
        title=SECTION_TITLES["faturas"],
        count=len(fatura_cards),
        subtotal=hero.subtotal_faturas,
        subtotal_text=hero.subtotal_faturas_text,
        accent_dark=SECTION_ACCENTS["faturas"][0],
        accent_light=SECTION_ACCENTS["faturas"][1],
        cards=fatura_cards,
        eligible_cards=eligible_cards,
        show_eligible_strip=(len(eligible_cards) > 0),
        is_empty=(len(fatura_cards) == 0 and len(eligible_cards) == 0),
        subtotal_full_text=hero.subtotal_faturas_full_text,
    )
    sec_mensais = DemBoxSectionVM(
        key="mensais",
        title=SECTION_TITLES["mensais"],
        count=len(mensal_cards),
        subtotal=hero.subtotal_mensais,
        subtotal_text=hero.subtotal_mensais_text,
        accent_dark=SECTION_ACCENTS["mensais"][0],
        accent_light=SECTION_ACCENTS["mensais"][1],
        cards=mensal_cards,
        eligible_cards=(),
        show_eligible_strip=False,
        is_empty=(len(mensal_cards) == 0),
        subtotal_full_text=hero.subtotal_mensais_full_text,
    )
    sec_metas = DemBoxSectionVM(
        key="metas",
        title=SECTION_TITLES["metas"],
        count=len(meta_cards),
        subtotal=hero.subtotal_metas,
        subtotal_text=hero.subtotal_metas_text,
        accent_dark=SECTION_ACCENTS["metas"][0],
        accent_light=SECTION_ACCENTS["metas"][1],
        cards=meta_cards,
        eligible_cards=(),
        show_eligible_strip=False,
        is_empty=(len(meta_cards) == 0),
        subtotal_full_text=hero.subtotal_metas_full_text,
    )

    sections_by_key: dict[str, DemBoxSectionVM] = {
        "faturas": sec_faturas,
        "mensais": sec_mensais,
        "metas": sec_metas,
    }
    visible_sections = filter_visible_sections(sections_by_key, tab_ativa=tab_norm)

    tab_counts = {
        "todos": hero.ativos_count,
        "faturas": len(fatura_cards),
        "mensais": len(mensal_cards),
        "metas": len(meta_cards),
    }

    empty_title, empty_subtitle = _empty_state_copy(tab_norm)

    return DemBoxesMobileSnapshot(
        tab_ativa=tab_norm,
        privacidade=bool(privacidade),
        hero=hero,
        sections_by_key=sections_by_key,
        visible_sections=visible_sections,
        fatura_cards=fatura_cards,
        mensal_cards=mensal_cards,
        meta_cards=meta_cards,
        eligible_fatura_cards=eligible_cards,
        tab_counts=tab_counts,
        is_completely_empty=(len(visible_sections) == 0),
        empty_state_title=empty_title,
        empty_state_subtitle=empty_subtitle,
    )
