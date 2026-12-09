"""
=============================================================================
DemBase v3 — core/card_styles.py
Módulo puro de estilos visuais de cartões de crédito:
- Presets calibrados (8 gradientes premium)
- Auto-sugestão inteligente por nome do banco/cartão (case e acento-insensível)
- Cálculo WCAG de luminância relativa média e trava automática de contraste
- Resolução de gradiente com fallback elegante para cartões legados
- Catálogo limpo de bandeiras (labels e wordmarks)

Sem dependências de Flet ou Supabase — 100% testável isoladamente.
=============================================================================
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional


# -----------------------------------------------------------------------------
# Bandeiras suportadas (labels e wordmarks limpos)
# -----------------------------------------------------------------------------
BANDEIRAS_CARTAO: list[dict[str, str]] = [
    {"id": "mastercard", "label": "Mastercard", "wordmark": "Mastercard"},
    {"id": "visa", "label": "Visa", "wordmark": "VISA"},
    {"id": "elo", "label": "Elo", "wordmark": "Elo"},
    {"id": "amex", "label": "American Express", "wordmark": "AMEX"},
    {"id": "outro", "label": "Outro", "wordmark": ""},
]

_BANDEIRAS_MAP: dict[str, dict[str, str]] = {
    item["id"]: item for item in BANDEIRAS_CARTAO
}
_BANDEIRAS_MAP["hipercard"] = {
    "id": "hipercard",
    "label": "Hipercard",
    "wordmark": "Hipercard",
}

BANDEIRA_LABELS: dict[str, str] = {
    k: v["label"] for k, v in _BANDEIRAS_MAP.items()
}

BANDEIRA_WORDMARKS: dict[str, str] = {
    k: v["wordmark"] for k, v in _BANDEIRAS_MAP.items()
}


def get_bandeira_info(bandeira: Optional[str]) -> dict[str, str]:
    """Retorna metadados ({id, label, wordmark}) para a bandeira informada."""
    chave = (bandeira or "").strip().lower()
    if chave in ("master", "mastercard"):
        chave = "mastercard"
    elif chave in ("american express", "american_express", "amex"):
        chave = "amex"
    elif chave in ("hiper", "hipercard"):
        chave = "hipercard"
    elif chave in ("outra", "outros", ""):
        chave = "outro"
    return dict(_BANDEIRAS_MAP.get(chave, _BANDEIRAS_MAP["outro"]))


def get_bandeira_wordmark(bandeira: Optional[str]) -> str:
    """Retorna o wordmark minimalista da bandeira para o topo do cartão físico."""
    return get_bandeira_info(bandeira)["wordmark"]


# -----------------------------------------------------------------------------
# 8 Presets calibrados de estilo visual para o cartão físico
# -----------------------------------------------------------------------------
CARD_STYLE_PRESETS: list[dict] = [
    {
        "id": "ultravioleta",
        "nome": "Ultravioleta",
        "cor_primaria": "#2E1065",
        "cor_secundaria": "#5B21B6",
        "cor_terciaria": None,
        "colors": ["#2E1065", "#5B21B6"],
    },
    {
        "id": "carmim",
        "nome": "Carmim",
        "cor_primaria": "#3F0A0E",
        "cor_secundaria": "#88131A",
        "cor_terciaria": None,
        "colors": ["#3F0A0E", "#88131A"],
    },
    {
        "id": "marinho_cobre",
        "nome": "Marinho & Cobre",
        "cor_primaria": "#172554",
        "cor_secundaria": "#7C2D12",
        "cor_terciaria": None,
        "colors": ["#172554", "#7C2D12"],
    },
    {
        "id": "grafite_laranja",
        "nome": "Grafite Laranja",
        "cor_primaria": "#1C1917",
        "cor_secundaria": "#9A3412",
        "cor_terciaria": None,
        "colors": ["#1C1917", "#9A3412"],
    },
    {
        "id": "azul_royal",
        "nome": "Azul Royal",
        "cor_primaria": "#0B1B3D",
        "cor_secundaria": "#1D4ED8",
        "cor_terciaria": None,
        "colors": ["#0B1B3D", "#1D4ED8"],
    },
    {
        "id": "carbono_black",
        "nome": "Carbono Black",
        "cor_primaria": "#0F172A",
        "cor_secundaria": "#1E293B",
        "cor_terciaria": None,
        "colors": ["#0F172A", "#1E293B"],
    },
    {
        "id": "esmeralda_dembase",
        "nome": "Esmeralda DemBase",
        "cor_primaria": "#064E3B",
        "cor_secundaria": "#059669",
        "cor_terciaria": None,
        "colors": ["#064E3B", "#059669"],
    },
    {
        "id": "dourado_black",
        "nome": "Dourado Black",
        "cor_primaria": "#1C1917",
        "cor_secundaria": "#92400E",
        "cor_terciaria": None,
        "colors": ["#1C1917", "#92400E"],
    },
]

CARD_STYLE_PRESETS_BY_ID: dict[str, dict] = {
    p["id"]: p for p in CARD_STYLE_PRESETS
}

DEFAULT_CARD_PRESET: dict = CARD_STYLE_PRESETS_BY_ID["carbono_black"]

# Paleta curada para a aba "Personalizar (2 a 3 cores)" no modal de cartão
CURATED_CUSTOM_COLORS: list[str] = [
    "#0F172A",
    "#1E293B",
    "#2E1065",
    "#5B21B6",
    "#450A0A",
    "#991B1B",
    "#172554",
    "#1D4ED8",
    "#064E3B",
    "#059669",
    "#18181B",
    "#C2410C",
    "#92400E",
    "#D97706",
    "#0F766E",
    "#BE185D",
    "#F8FAFC",
    "#FEF08A",
]


# -----------------------------------------------------------------------------
# Normalização e utilitários de cor hexadecimal
# -----------------------------------------------------------------------------
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def normalize_hex_color(value: Optional[str]) -> Optional[str]:
    """Normaliza uma cor hex para '#RRGGBB' em maiúsculas, ou None se inválida."""
    if not value or not isinstance(value, str):
        return None
    s = value.strip()
    m = _HEX_RE.match(s)
    if not m:
        return None
    digits = m.group(1)
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    return f"#{digits.upper()}"


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    norm = normalize_hex_color(hex_color)
    if not norm:
        return (15, 23, 42)  # fallback #0F172A
    return (
        int(norm[1:3], 16),
        int(norm[3:5], 16),
        int(norm[5:7], 16),
    )


def blend_hex(color_a: str, color_b: str, weight_b: float = 0.45) -> str:
    """Mistura duas cores hex (weight_b em [0.0, 1.0] define o peso de color_b)."""
    ra, ga, ba = _hex_to_rgb(color_a)
    rb, gb, bb = _hex_to_rgb(color_b)
    wb = max(0.0, min(1.0, float(weight_b)))
    wa = 1.0 - wb
    nr = max(0, min(255, int(round(ra * wa + rb * wb))))
    ng = max(0, min(255, int(round(ga * wa + gb * wb))))
    nb = max(0, min(255, int(round(ba * wa + bb * wb))))
    return f"#{nr:02X}{ng:02X}{nb:02X}"


def darken_hex(hex_color: str, factor: float = 0.35) -> str:
    """Escurece uma cor hex mantendo matiz agradável para fallback de gradiente legado."""
    r, g, b = _hex_to_rgb(hex_color)
    f = max(0.0, min(1.0, 1.0 - float(factor)))
    nr = max(0, min(255, int(round(r * f))))
    ng = max(0, min(255, int(round(g * f))))
    nb = max(0, min(255, int(round(b * f))))
    return f"#{nr:02X}{ng:02X}{nb:02X}"


# -----------------------------------------------------------------------------
# Auto-sugestão inteligente por nome do cartão/banco
# -----------------------------------------------------------------------------
def _normalize_text(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    sem_acento = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", sem_acento).strip().lower()


_SUGGESTION_RULES: list[tuple[str, str]] = [
    (r"\bnubank\b|\bnu\s*bank\b", "ultravioleta"),
    (r"\bsantander\b", "carmim"),
    (r"\bsamsung\b", "carbono_black"),
    (r"\bitau\b|\bpersonnalite\b", "marinho_cobre"),
    (r"\binter\b|\bbanco\s+inter\b", "grafite_laranja"),
    (r"\bmercadopago\b|\bmercado\s+pago\b", "azul_royal"),
    (r"\bc6\b|\bc6\s*bank\b|\bbtg\b", "carbono_black"),
]


def suggest_card_preset(nome: str) -> Optional[dict]:
    """
    Retorna um preset sugerido (cópia do dict) com base no nome digitado
    (case-insensitive e acento-insensível), ou None se não houver correspondência.
    """
    if not nome or not isinstance(nome, str):
        return None
    norm = _normalize_text(nome)
    if not norm:
        return None

    for pattern, preset_id in _SUGGESTION_RULES:
        if re.search(pattern, norm):
            preset = CARD_STYLE_PRESETS_BY_ID[preset_id]
            return {**preset, "colors": list(preset["colors"])}
    return None


# -----------------------------------------------------------------------------
# Luminância relativa WCAG e trava automática de contraste
# -----------------------------------------------------------------------------
LUMINANCE_LIGHT_THRESHOLD: float = 0.55


def _linearize_channel(c_8bit: int) -> float:
    c = max(0.0, min(1.0, c_8bit / 255.0))
    if c <= 0.03928:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    """Calcula a luminância relativa WCAG 2.1 (0.0 = preto, 1.0 = branco)."""
    r, g, b = _hex_to_rgb(hex_color)
    return (
        0.2126 * _linearize_channel(r)
        + 0.7152 * _linearize_channel(g)
        + 0.0722 * _linearize_channel(b)
    )


def get_card_foreground_colors(colors: list[str]) -> dict:
    """
    Calcula a luminância relativa média WCAG das cores do gradiente do cartão e
    retorna a paleta de primeiro plano com contraste automático garantido:
    - Luminância média < 0.55 (fundo escuro) -> texto branco (#FFFFFF / #E2E8F0) e trilhas claras translúcidas
    - Luminância média >= 0.55 (fundo claro) -> texto escuro (#0F172A / #334155) e trilhas escuras translúcidas
    """
    valid = [c for c in (normalize_hex_color(x) for x in (colors or [])) if c]
    if not valid:
        valid = list(DEFAULT_CARD_PRESET["colors"])

    avg_lum = sum(relative_luminance(c) for c in valid) / len(valid)
    is_light = avg_lum >= LUMINANCE_LIGHT_THRESHOLD

    if is_light:
        return {
            "is_light": True,
            "luminance": round(avg_lum, 4),
            "primary": "#0F172A",
            "secondary": "#334155",
            "muted": "#475569",
            "track": "#0F172A,0.16",
            "track_bg": "#0F172A,0.16",
            "track_fill": "#0F172A",
            "progress": "#0F172A",
            "pill_bg": "#0F172A,0.10",
            "pill_border": "#0F172A,0.18",
            "border": "#0F172A,0.14",
            "card_border": "#0F172A,0.14",
            "chip_bg": "#0F172A,0.14",
            "chip_border": "#0F172A,0.28",
            "icon": "#0F172A",
        }

    return {
        "is_light": False,
        "luminance": round(avg_lum, 4),
        "primary": "#FFFFFF",
        "secondary": "#E2E8F0",
        "muted": "#CBD5E1",
        "track": "#FFFFFF,0.22",
        "track_bg": "#FFFFFF,0.22",
        "track_fill": "#FFFFFF",
        "progress": "#FFFFFF",
        "pill_bg": "#FFFFFF,0.14",
        "pill_border": "#FFFFFF,0.22",
        "border": "#FFFFFF,0.16",
        "card_border": "#FFFFFF,0.16",
        "chip_bg": "#FFFFFF,0.18",
        "chip_border": "#FFFFFF,0.32",
        "icon": "#FFFFFF",
    }


# -----------------------------------------------------------------------------
# Resolução de gradiente com fallback fosco/escuro para dados legados
# -----------------------------------------------------------------------------
_MATTE_DARK_BASE: str = "#0F172A"


def _build_matte_dark_gradient(single_color: str) -> list[str]:
    """
    Gera um gradiente fosco escuro [base_escura, acento_fosco] misturando a cor
    legada com #0F172A (escurecendo/dessaturando ~45%-72%), evitando cores
    chapadas berrantes em cartões antigos.
    """
    base_escura = blend_hex(single_color, _MATTE_DARK_BASE, 0.72)
    acento_fosco = blend_hex(single_color, _MATTE_DARK_BASE, 0.45)
    return [base_escura, acento_fosco]


def resolve_card_gradient_colors(cartao: Optional[dict]) -> list[str]:
    """
    Resolve a lista de 2 ou 3 cores hex para o LinearGradient do cartão físico:
    1. Se `cor_primaria` e `cor_secundaria` existirem (e opcionalmente `cor_terciaria`),
       retorna [cor_primaria, cor_secundaria(, cor_terciaria)].
    2. Se for cartão legado (sem `cor_secundaria`), tenta primeiro `suggest_card_preset(nome)`
       para aplicar o gradiente fosco escuro calibrado do banco.
    3. Caso contrário, se houver `cor_primaria` ou `cor` legada, mistura com `#0F172A`
       para produzir acabamento fosco escuro (nunca cor chapada berrante).
    4. Sem nenhuma cor válida: fallback Carbono Black ['#0F172A', '#1E293B'].
    """
    if not isinstance(cartao, dict):
        return list(DEFAULT_CARD_PRESET["colors"])

    c1 = normalize_hex_color(cartao.get("cor_primaria"))
    c2 = normalize_hex_color(cartao.get("cor_secundaria"))
    c3 = normalize_hex_color(cartao.get("cor_terciaria"))

    if c1 and c2:
        return [c1, c2, c3] if c3 else [c1, c2]

    suggested = suggest_card_preset(str(cartao.get("nome") or ""))
    if suggested:
        return list(suggested["colors"])

    single = c1 or normalize_hex_color(cartao.get("cor"))
    if single:
        return _build_matte_dark_gradient(single)

    return list(DEFAULT_CARD_PRESET["colors"])


# -----------------------------------------------------------------------------
# Badges de contas bancárias (cores suaves no formato Flet 1.0.1 "#RRGGBB,0.xx")
# -----------------------------------------------------------------------------
_BANK_BADGE_RULES: list[tuple[str, dict[str, str]]] = [
    (r"\bsantander\b", {"icon": "#EF4444", "bg": "#991B1B,0.16"}),
    (r"\bitau\b|\bpersonnalite\b|\buniclass\b", {"icon": "#F59E0B", "bg": "#EA580C,0.14"}),
    (r"\bmercadopago\b|\bmercado\s+pago\b", {"icon": "#3B82F6", "bg": "#3B82F6,0.14"}),
    (r"\bnubank\b|\bnu\s*bank\b", {"icon": "#A855F7", "bg": "#A855F7,0.14"}),
    (r"\binter\b|\bbanco\s+inter\b", {"icon": "#F97316", "bg": "#F97316,0.14"}),
]

_DEFAULT_BANK_BADGE: dict[str, str] = {"icon": "#10B981", "bg": "#10B981,0.14"}


def get_bank_badge_colors(
    nome_conta: Optional[str],
    cor_fallback: Optional[str] = None,
) -> dict[str, str]:
    """
    Retorna `{"icon": "#RRGGBB", "bg": "#RRGGBB,0.xx"}` (formato oficial Flet 1.0.1,
    sem literais hex de 8 dígitos) para o badge de ícone de cada conta bancária.
    Regras de banco (ex.: Santander -> vermelho/bordô) têm prioridade sobre cor_fallback.
    """
    norm = _normalize_text(nome_conta or "")
    if norm:
        for pattern, badge in _BANK_BADGE_RULES:
            if re.search(pattern, norm):
                return dict(badge)

    fb = normalize_hex_color(cor_fallback)
    if fb:
        return {"icon": fb, "bg": f"{fb},0.14"}

    return dict(_DEFAULT_BANK_BADGE)


def sanitize_ultimos_digitos(value: Optional[str]) -> Optional[str]:
    """Extrai até 4 dígitos numéricos para `ultimos_digitos`, ou None se vazio."""
    if value is None:
        return None
    digits = re.sub(r"\D+", "", str(value))
    if not digits:
        return None
    return digits[-4:]


# -----------------------------------------------------------------------------
# Contas Bancárias — Presets, Auto-sugestão e Acabamento Suave (Dark & Light)
# -----------------------------------------------------------------------------
ACCOUNT_COLOR_PRESETS: list[dict] = [
    {"id": "neutro", "nome": "Neutro (Sem cor)", "hex": None},
    {"id": "vermelho", "nome": "Vermelho (Santander)", "hex": "#EF4444"},
    {"id": "ambar", "nome": "Âmbar (Itaú)", "hex": "#F59E0B"},
    {"id": "azul", "nome": "Azul (MercadoPago)", "hex": "#3B82F6"},
    {"id": "roxo", "nome": "Roxo (Nubank)", "hex": "#A855F7"},
    {"id": "laranja", "nome": "Laranja (Inter)", "hex": "#F97316"},
    {"id": "esmeralda", "nome": "Esmeralda (DemBase)", "hex": "#10B981"},
    {"id": "indigo", "nome": "Índigo", "hex": "#6366F1"},
    {"id": "rosa", "nome": "Rosa", "hex": "#EC4899"},
    {"id": "grafite", "nome": "Grafite", "hex": "#64748B"},
]

_ACCOUNT_SUGGESTION_RULES: list[tuple[str, str]] = [
    (r"\bsantander\b", "#EF4444"),
    (r"\bitau\b|\bpersonnalite\b|\buniclass\b", "#F59E0B"),
    (r"\bmercadopago\b|\bmercado\s+pago\b", "#3B82F6"),
    (r"\bnubank\b|\bnu\s*bank\b", "#A855F7"),
    (r"\binter\b|\bbanco\s+inter\b", "#F97316"),
    (r"\bbradesco\b", "#DC2626"),
    (r"\bbanco\s+do\s+brasil\b", "#EAB308"),
    (r"\bcaixa\b", "#2563EB"),
    (r"\bc6\b|\bc6\s*bank\b|\bbtg\b", "#64748B"),
]


def suggest_account_color(nome: Optional[str]) -> Optional[str]:
    """
    Sugere automaticamente a cor hex suave de uma conta bancária a partir do nome
    (case-insensitive e acento-insensível), ou None se não corresponder a nenhum banco.
    """
    if not nome or not isinstance(nome, str):
        return None
    norm = _normalize_text(nome)
    if not norm:
        return None
    for pattern, hex_cor in _ACCOUNT_SUGGESTION_RULES:
        if re.search(pattern, norm):
            return hex_cor
    return None


def get_account_card_style(
    conta_ou_nome: Optional[dict | str],
    *,
    cor: Optional[str] = None,
    is_dark: bool = True,
) -> dict:
    """
    Calcula o acabamento visual suave (Dark "Glow Suave" / Light "Pastel Bem Fraquinho")
    para um card de Conta Bancária, no formato oficial Flet 1.0.1 `"#RRGGBB,0.xx"`.

    Regras:
    - `cor == "neutro"` (case-insensitive) -> card neutro explícito;
    - `cor` hex válida -> usa a cor escolhida;
    - `cor` ausente/None/vazio (legado) -> tenta `suggest_account_color(nome)`;
      se não casar com nenhum banco conhecido, cai no card neutro.
    """
    if isinstance(conta_ou_nome, dict):
        nome = conta_ou_nome.get("nome")
        cor_raw = cor if cor is not None else conta_ou_nome.get("cor")
    else:
        nome = str(conta_ou_nome) if conta_ou_nome is not None else None
        cor_raw = cor

    def _neutral_style() -> dict:
        return {
            "is_neutral": True,
            "base_color": None,
            "gradient_colors": None,
            "gradient_stops": None,
            "surface": "#141B26" if is_dark else "#FFFFFF",
            "border_color": "#FFFFFF,0.08" if is_dark else "#0F172A,0.08",
            "icon_bg": "#64748B,0.16",
            "icon_color": "#94A3B8" if is_dark else "#475569",
        }

    if isinstance(cor_raw, str) and cor_raw.strip().lower() == "neutro":
        return _neutral_style()

    hex_cor = normalize_hex_color(cor_raw) if isinstance(cor_raw, str) and cor_raw.strip() else None
    if not hex_cor and (cor_raw is None or (isinstance(cor_raw, str) and not cor_raw.strip())):
        hex_cor = suggest_account_color(nome)

    if not hex_cor:
        return _neutral_style()

    if is_dark:
        return {
            "is_neutral": False,
            "base_color": hex_cor,
            "gradient_colors": [f"{hex_cor},0.13", "#141B26", "#141B26"],
            "gradient_stops": [0.0, 0.48, 1.0],
            "surface": "#141B26",
            "border_color": f"{hex_cor},0.20",
            "icon_bg": f"{hex_cor},0.18",
            "icon_color": hex_cor,
        }

    return {
        "is_neutral": False,
        "base_color": hex_cor,
        "gradient_colors": [f"{hex_cor},0.09", "#FFFFFF", "#FFFFFF"],
        "gradient_stops": [0.0, 0.48, 1.0],
        "surface": "#FFFFFF",
        "border_color": f"{hex_cor},0.20",
        "icon_bg": f"{hex_cor},0.14",
        "icon_color": hex_cor,
    }
