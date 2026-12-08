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
        "cor_primaria": "#450A0A",
        "cor_secundaria": "#991B1B",
        "cor_terciaria": None,
        "colors": ["#450A0A", "#991B1B"],
    },
    {
        "id": "marinho_cobre",
        "nome": "Marinho & Cobre",
        "cor_primaria": "#172554",
        "cor_secundaria": "#9A3412",
        "cor_terciaria": None,
        "colors": ["#172554", "#9A3412"],
    },
    {
        "id": "grafite_laranja",
        "nome": "Grafite Laranja",
        "cor_primaria": "#18181B",
        "cor_secundaria": "#C2410C",
        "cor_terciaria": None,
        "colors": ["#18181B", "#C2410C"],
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
    (r"\bitau\b|\bpersonnalite\b", "marinho_cobre"),
    (r"\binter\b|\bbanco\s+inter\b", "grafite_laranja"),
    (r"\bmercadopago\b|\bmercado\s+pago\b|\bsamsung\b", "azul_royal"),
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
# Resolução de gradiente com fallback para dados legados
# -----------------------------------------------------------------------------
def resolve_card_gradient_colors(cartao: Optional[dict]) -> list[str]:
    """
    Resolve a lista de 2 ou 3 cores hex para o LinearGradient do cartão físico:
    1. Se `cor_primaria` e `cor_secundaria` existirem (e opcionalmente `cor_terciaria`),
       retorna [cor_primaria, cor_secundaria(, cor_terciaria)].
    2. Se apenas `cor_primaria` existir, gera [darken_hex(cor_primaria), cor_primaria].
    3. Fallback legado: se o cartão antigo tiver apenas `cor`, gera [darken_hex(cor), cor].
    4. Sem nenhuma cor válida: fallback Carbono Black ['#0F172A', '#1E293B'].
    """
    if not isinstance(cartao, dict):
        return list(DEFAULT_CARD_PRESET["colors"])

    c1 = normalize_hex_color(cartao.get("cor_primaria"))
    c2 = normalize_hex_color(cartao.get("cor_secundaria"))
    c3 = normalize_hex_color(cartao.get("cor_terciaria"))

    if c1 and c2:
        return [c1, c2, c3] if c3 else [c1, c2]

    if c1:
        return [darken_hex(c1, 0.35), c1]

    legacy = normalize_hex_color(cartao.get("cor"))
    if legacy:
        return [darken_hex(legacy, 0.35), legacy]

    return list(DEFAULT_CARD_PRESET["colors"])


def sanitize_ultimos_digitos(value: Optional[str]) -> Optional[str]:
    """Extrai até 4 dígitos numéricos para `ultimos_digitos`, ou None se vazio."""
    if value is None:
        return None
    digits = re.sub(r"\D+", "", str(value))
    if not digits:
        return None
    return digits[-4:]
