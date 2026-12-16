"""
=============================================================================
DemBase v3 — core/theme_tokens.py  (Flet 1.0.1)
Sistema centralizado de Cores Adaptativas (Dark & Light Mode - WCAG AA),
Emojis Semânticos e Helpers de Contraste para 6 Potes, Categorias e Badges.
=============================================================================
"""
from __future__ import annotations

import hashlib
import unicodedata

from core import theme as T


def _norm(texto: str | None) -> str:
    s = str(texto or "").strip().lower()
    return "".join(
        ch for ch in unicodedata.normalize("NFD", s)
        if unicodedata.category(ch) != "Mn"
    )


def _eh_emoji_real(texto: str | None) -> bool:
    """Retorna True se a string começa com um caractere Unicode não-ASCII (emoji)."""
    s = str(texto or "").strip()
    if not s or len(s) > 8:
        return False
    return ord(s[0]) > 127


# =============================================================================
# 1. PALETA CURADA ADAPTATIVA (Dark ~400 luminoso | Light ~600/700 saturado)
# =============================================================================
PALETA_CATEGORIAS: list[dict[str, str]] = [
    {"id": "sky",     "nome": "Azul Celeste",  "dark": "#38BDF8", "light": "#0284C7"},
    {"id": "teal",    "nome": "Turquesa",      "dark": "#2DD4BF", "light": "#0F766E"},
    {"id": "violet",  "nome": "Violeta",       "dark": "#A78BFA", "light": "#7C3AED"},
    {"id": "orange",  "nome": "Laranja Coral", "dark": "#FB923C", "light": "#EA580C"},
    {"id": "rose",    "nome": "Vermelho Rubi", "dark": "#FB7185", "light": "#E11D48"},
    {"id": "fuchsia", "nome": "Fúcsia",        "dark": "#E879F9", "light": "#C026D3"},
    {"id": "cyan",    "nome": "Ciano",         "dark": "#22D3EE", "light": "#0891B2"},
    {"id": "blue",    "nome": "Azul Royal",    "dark": "#60A5FA", "light": "#1D4ED8"},
    {"id": "amber",   "nome": "Âmbar",         "dark": "#FBBF24", "light": "#D97706"},
    {"id": "mint",    "nome": "Verde Menta",   "dark": "#34D399", "light": "#059669"},
    {"id": "indigo",  "nome": "Índigo",        "dark": "#818CF8", "light": "#4F46E5"},
    {"id": "pink",    "nome": "Rosa",          "dark": "#F472B6", "light": "#DB2777"},
]

_PALETA_POR_ID = {c["id"]: c for c in PALETA_CATEGORIAS}

# Mapa reverso de hex (dark ou light) -> entrada da paleta para adaptação automática
_HEX_PARA_FAMILIA: dict[str, dict[str, str]] = {}
for _c in PALETA_CATEGORIAS:
    _HEX_PARA_FAMILIA[_c["dark"].lower()] = _c
    _HEX_PARA_FAMILIA[_c["light"].lower()] = _c

# Cores genéricas antigas que devem ser substituídas pelo mapa semântico/determinístico
_CORES_GENERICAS = {
    "", "#64748b", "#94a3b8", "#00e676", "#00a152", "#00c853", "#10b981",
}

# =============================================================================
# 2. 6 POTES FINANCEIROS (Emoji + Cores Calibradas Dark/Light + Micro-Dicas)
# =============================================================================
MAPA_POTES_VISUAL: dict[int, dict[str, str]] = {
    1: {
        "nome": "Contas Fixas", "emoji": "🏠", "dark": "#60A5FA", "light": "#1D4ED8",
        "dica": "Obrigações mensais e base da casa (aluguel, contas, mercado, dívidas).",
    },
    2: {
        "nome": "Dia a Dia", "emoji": "⚡", "dark": "#F472B6", "light": "#BE185D",
        "dica": "Gastos variáveis da rotina (transporte, academia, beleza, assinaturas, diversos).",
    },
    3: {
        "nome": "Metas", "emoji": "🎯", "dark": "#C084FC", "light": "#6D28D9",
        "dica": "Projetos, equipamentos (DJ/tech), viagens planejadas e quitações.",
    },
    4: {
        "nome": "Prazeres", "emoji": "🎉", "dark": "#FB923C", "light": "#C2410C",
        "dica": "Gastar sem culpa: cafés, delivery, bares, passeios e mimos.",
    },
    5: {
        "nome": "Evolução", "emoji": "📚", "dark": "#FACC15", "light": "#B45309",
        "dica": "Cursos, livros, IA, softwares e crescimento pessoal ou profissional.",
    },
    6: {
        "nome": "Liberdade", "emoji": "🚀", "dark": "#818CF8", "light": "#4338CA",
        "dica": "Aportes, reserva de emergência e construção de patrimônio.",
    },
}

# Registra também as cores dos 6 Potes no mapa de adaptação Dark/Light (WCAG AA)
for _pote_cfg in MAPA_POTES_VISUAL.values():
    _HEX_PARA_FAMILIA[_pote_cfg["dark"].lower()] = _pote_cfg
    _HEX_PARA_FAMILIA[_pote_cfg["light"].lower()] = _pote_cfg
# Compatibilidade com hexes legados de potes
_HEX_PARA_FAMILIA.setdefault("#3b82f6", MAPA_POTES_VISUAL[1])
_HEX_PARA_FAMILIA.setdefault("#2563eb", MAPA_POTES_VISUAL[1])
_HEX_PARA_FAMILIA.setdefault("#ec4899", MAPA_POTES_VISUAL[2])
_HEX_PARA_FAMILIA.setdefault("#db2777", MAPA_POTES_VISUAL[2])
_HEX_PARA_FAMILIA.setdefault("#a855f7", MAPA_POTES_VISUAL[3])
_HEX_PARA_FAMILIA.setdefault("#7c3aed", MAPA_POTES_VISUAL[3])
_HEX_PARA_FAMILIA.setdefault("#f97316", MAPA_POTES_VISUAL[4])
_HEX_PARA_FAMILIA.setdefault("#ea580c", MAPA_POTES_VISUAL[4])


def _resolver_pos_pote(posicao: int | None, nome: str | None = None) -> int | None:
    if posicao in MAPA_POTES_VISUAL:
        return int(posicao)
    n = _norm(nome)
    if not n:
        return None
    if "dia a dia" in n or "semi" in n or "confort" in n:
        return 2
    if "fixo" in n or "fixa" in n:
        return 1
    if "meta" in n:
        return 3
    if "prazer" in n or "livre" in n:
        return 4
    if "evoluc" in n or "conhec" in n or "estudo" in n:
        return 5
    if "liberdade" in n or "invest" in n:
        return 6
    return None


def emoji_pote(posicao: int | None = None, nome: str | None = None) -> str:
    pos = _resolver_pos_pote(posicao, nome)
    if pos in MAPA_POTES_VISUAL:
        return MAPA_POTES_VISUAL[pos]["emoji"]
    return "🏺"


def dica_pote(posicao: int | None = None, nome: str | None = None) -> str:
    pos = _resolver_pos_pote(posicao, nome)
    if pos in MAPA_POTES_VISUAL:
        return MAPA_POTES_VISUAL[pos]["dica"]
    return ""


def nome_pote_padrao(posicao: int) -> str:
    if posicao in MAPA_POTES_VISUAL:
        return MAPA_POTES_VISUAL[posicao]["nome"]
    return f"Pote {posicao}"


def cor_pote_adaptativa(
    posicao: int | None = None,
    nome: str | None = None,
    cor_salva: str | None = None,
    is_dark: bool | None = None,
) -> str:
    escuro = T.IS_DARK if is_dark is None else bool(is_dark)
    pos = _resolver_pos_pote(posicao, nome)
    if pos in MAPA_POTES_VISUAL:
        return MAPA_POTES_VISUAL[pos]["dark" if escuro else "light"]
    return adaptar_cor(cor_salva or "#60A5FA", is_dark=escuro)


def cor_investimento_adaptativa(
    is_dark: bool | None = None,
    solido: bool = False,
) -> str:
    """
    Cor oficial roxa/índigo da seção de Investimentos (Pote 6), calibrada para Dark & Light Mode:
    - Suave / texto / borda (solido=False): #818CF8 (Dark) | #4F46E5 (Light)
    - Pílula sólida com texto branco #FFFFFF (solido=True): #5B56E8 (Dark, WCAG AA > 5:1) | #4F46E5 (Light, WCAG AA > 6:1)
    """
    escuro = T.IS_DARK if is_dark is None else bool(is_dark)
    if solido:
        return "#5B56E8" if escuro else "#4F46E5"
    return MAPA_POTES_VISUAL[6]["dark" if escuro else "light"]


# =============================================================================
# 3. CATEGORIAS (Mapa Semântico das 9 Macro-Categorias + Fallback Determinístico)
# =============================================================================
_REGRAS_CATEGORIAS: list[tuple[tuple[str, ...], str, str]] = [
    (("sem categoria",),                                                      "❓", "gray"),
    (("renda", "salario", "freela", "bonus"),                                 "💰", "mint"),
    (("moradia", "casa", "aluguel", "condom"),                                "🏡", "sky"),
    (("aliment", "mercado", "supermercado", "restaurante", "ifood", "lanche"), "🍔", "amber"),
    (("transporte", "auto", "moto", "carro", "combust", "uber", "gasolina"),  "🚗", "rose"),
    (("saude", "bem-estar", "drogaria", "farmacia", "medico", "dentista", "academia"), "💊", "teal"),
    (("lazer", "viagem", "viagens", "entretenimento", "cinema", "show", "festa", "bebida"), "🍻", "orange"),
    (("educac", "carreira", "curso", "livro", "faculdade", "escola", "dj"),   "🎓", "indigo"),
    (("pessoal", "familia", "denilson", "erika", "brayan", "lais", "pet", "presente", "vestuario"), "👨‍👩‍👦", "violet"),
    (("financas", "invest", "acao", "acoes", "renda fixa", "cdb", "tesouro", "divida", "emprestimo", "juros", "fatura"), "📈", "blue"),
]

EMOJIS_CURADOS: list[str] = [
    "💰", "🏡", "🍔", "🚗", "💊", "🍻", "🎓", "👨‍👩‍👦", "📈",
    "🏠", "⚡", "🎯", "🎉", "📚", "🚀", "🏍️", "🎁", "✈️",
    "🌐", "🐶", "💳", "💻", "🎧", "🛍️", "🛒", "☕", "🏋️",
    "🎬", "📱", "🔧", "🏦", "🧾", "🏷️", "❓",
]


def _familia_por_nome(nome: str | None) -> tuple[str, str]:
    n = _norm(nome)
    if not n:
        return "❓", "gray"
    for palavras, emoji, fam in _REGRAS_CATEGORIAS:
        if any(p in n for p in palavras):
            return emoji, fam
    # Fallback determinístico por hash estável do nome (nunca repete tudo em cinza/verde)
    idx = int(hashlib.md5(n.encode("utf-8")).hexdigest()[:8], 16) % len(PALETA_CATEGORIAS)
    return "🏷️", PALETA_CATEGORIAS[idx]["id"]


def emoji_categoria(nome: str | None, icone_salvo: str | None = None) -> str:
    if _eh_emoji_real(icone_salvo):
        return str(icone_salvo).strip()
    emoji, _ = _familia_por_nome(nome)
    return emoji


def adaptar_cor(cor_hex: str | None, is_dark: bool | None = None) -> str:
    escuro = T.IS_DARK if is_dark is None else bool(is_dark)
    c = str(cor_hex or "").strip()
    if not c.startswith("#") or len(c) < 7:
        return "#94A3B8" if escuro else "#64748B"
    fam = _HEX_PARA_FAMILIA.get(c[:7].lower())
    if fam:
        return fam["dark" if escuro else "light"]
    return c[:7]


def cor_categoria_adaptativa(
    nome: str | None,
    cor_salva: str | None = None,
    is_dark: bool | None = None,
) -> str:
    escuro = T.IS_DARK if is_dark is None else bool(is_dark)
    n = _norm(nome)
    if n in ("", "sem categoria"):
        return "#94A3B8" if escuro else "#64748B"

    c_raw = str(cor_salva or "").strip().lower()
    if c_raw and c_raw not in _CORES_GENERICAS:
        return adaptar_cor(c_raw, is_dark=escuro)

    _, fam_id = _familia_por_nome(nome)
    if fam_id == "gray":
        return "#94A3B8" if escuro else "#64748B"
    fam = _PALETA_POR_ID.get(fam_id, PALETA_CATEGORIAS[0])
    return fam["dark" if escuro else "light"]


# =============================================================================
# 4. HELPER DE CONTRASTE PARA BADGES / PÍLULAS (WCAG AA)
# =============================================================================
def estilo_badge_adaptativo(
    cor_hex: str | None,
    is_dark: bool | None = None,
    solido: bool = False,
) -> tuple[str, str]:
    """
    Retorna (bgcolor, text_color) calibrados para Dark & Light Mode:
    - Suave (padrão): fundo ~15% opacidade no Dark / ~12% no Light + texto da mesma família.
    - Sólido: fundo cheio + texto branco (ou escuro se a cor for muito clara).
    """
    escuro = T.IS_DARK if is_dark is None else bool(is_dark)
    cor = adaptar_cor(cor_hex, is_dark=escuro)
    if solido:
        try:
            r = int(cor[1:3], 16)
            g = int(cor[3:5], 16)
            b = int(cor[5:7], 16)
            lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
            txt = "#0F172A" if lum > 0.68 else "#FFFFFF"
        except Exception:
            txt = "#FFFFFF"
        return cor, txt

    alpha = 0.14 if escuro else 0.10  # ~14% no Dark, ~10% no Light (translúcido sutil WCAG AA)
    return T.cor_com_opacidade(cor, alpha), cor


def estilo_banner_adaptativo(
    cor_hex: str | None,
    is_dark: bool | None = None,
) -> tuple[str, str, str]:
    """
    Retorna (bgcolor, border_color, text_color) para banners/alertas translúcidos
    com alto contraste WCAG AA em Dark & Light Mode.
    """
    escuro = T.IS_DARK if is_dark is None else bool(is_dark)
    cor = adaptar_cor(cor_hex, is_dark=escuro)
    bg_alpha = 0.13 if escuro else 0.09      # ~13% Dark | ~9% Light
    border_alpha = 0.33 if escuro else 0.28  # ~33% Dark | ~28% Light
    return (
        T.cor_com_opacidade(cor, bg_alpha),
        T.cor_com_opacidade(cor, border_alpha),
        cor,
    )


# =============================================================================
# 5. PERFIS DE TRABALHO (Tokens Adaptativos Dark & Light - WCAG AA)
# =============================================================================
TOKENS_TRABALHO: dict[str, dict[str, str]] = {
    "veiculo_app": {
        "nome": "Veículo / App",
        "emoji": "🏍️",
        "dark": "#38BDF8",
        "light": "#0369A1",
    },
    "servicos": {
        "nome": "Renda Extra / Serviços",
        "emoji": "💼",
        "dark": "#C084FC",
        "light": "#7C3AED",
    },
    "pendente_repasse": {
        "nome": "A Receber (Pendente)",
        "emoji": "⏳",
        "dark": "#FBBF24",
        "light": "#B45309",
    },
}

for _trab_cfg in TOKENS_TRABALHO.values():
    _HEX_PARA_FAMILIA.setdefault(_trab_cfg["dark"].lower(), _trab_cfg)
    _HEX_PARA_FAMILIA.setdefault(_trab_cfg["light"].lower(), _trab_cfg)


_MAPA_MATERIAL_PARA_EMOJI_TRABALHO: dict[str, str] = {
    "two_wheeler": "🏍️",
    "delivery_dining": "🛵",
    "directions_car": "🚗",
    "local_shipping": "🚚",
    "content_cut": "✂️",
    "spa": "💅",
    "headphones": "🎧",
    "work": "💼",
    "build": "🔧",
    "handyman": "🔧",
    "storefront": "🏪",
    "computer": "💻",
    "camera_alt": "📸",
}


def emoji_trabalho(
    tipo: str | None = None,
    icone_salvo: str | None = None,
    nome: str | None = None,
) -> str:
    """Retorna emoji semântico para Perfil de Trabalho (veiculo_app ou servicos)."""
    if _eh_emoji_real(icone_salvo):
        return str(icone_salvo).strip()
    ic_norm = _norm(icone_salvo).replace("-", "_").replace(" ", "_")
    if ic_norm in _MAPA_MATERIAL_PARA_EMOJI_TRABALHO:
        return _MAPA_MATERIAL_PARA_EMOJI_TRABALHO[ic_norm]
    n_norm = _norm(nome)
    if any(k in n_norm for k in ("cabeleir", "salao", "barbeir", "corte", "tesoura")):
        return "✂️"
    if any(k in n_norm for k in ("manicur", "estetic", "beleza", "sobrancelh")):
        return "💅"
    if any(k in n_norm for k in ("dj", "music", "som")):
        return "🎧"
    if any(k in n_norm for k in ("carro", "uber", "99", "motorista", "taxi")):
        return "🚗"
    if any(k in n_norm for k in ("moto", "entreg", "ifood")):
        return "🏍️"
    chave = _norm(tipo)
    if chave in TOKENS_TRABALHO:
        return TOKENS_TRABALHO[chave]["emoji"]
    if any(k in chave for k in ("moto", "veic", "uber", "99", "entreg", "app", "carro")):
        return TOKENS_TRABALHO["veiculo_app"]["emoji"]
    if any(k in chave for k in ("serv", "freela", "vend", "extra")):
        return TOKENS_TRABALHO["servicos"]["emoji"]
    return "💼"


def resolver_icone_material_trabalho(
    icone_salvo: str | None = None,
    tipo: str | None = None,
    nome: str | None = None,
):
    """
    Resolve o ícone Material (ft.Icons.*) adequado para um Perfil de Trabalho.
    Suporta nomes salvos no banco (ex: 'two_wheeler', 'content_cut', 'work',
    'directions_car') e fallback semântico por nome/tipo.
    """
    import flet as ft

    mapa_explicito = {
        "two_wheeler": ft.Icons.TWO_WHEELER_ROUNDED,
        "delivery_dining": ft.Icons.DELIVERY_DINING_ROUNDED,
        "directions_car": ft.Icons.DIRECTIONS_CAR_ROUNDED,
        "local_shipping": ft.Icons.LOCAL_SHIPPING_ROUNDED,
        "content_cut": ft.Icons.CONTENT_CUT_ROUNDED,
        "spa": ft.Icons.SPA_ROUNDED,
        "headphones": ft.Icons.HEADPHONES_ROUNDED,
        "work": ft.Icons.WORK_ROUNDED,
        "build": ft.Icons.BUILD_ROUNDED,
        "storefront": ft.Icons.STOREFRONT_ROUNDED,
    }

    ic_raw = str(icone_salvo or "").strip()
    if ic_raw and not _eh_emoji_real(ic_raw):
        chave_ic = _norm(ic_raw).replace("-", "_").replace(" ", "_")
        if chave_ic in mapa_explicito:
            return mapa_explicito[chave_ic]
        upper = chave_ic.upper()
        for candidato in (f"{upper}_ROUNDED", upper):
            if hasattr(ft.Icons, candidato):
                return getattr(ft.Icons, candidato)

    n_norm = _norm(nome)
    if any(k in n_norm for k in ("cabeleir", "salao", "barbeir", "corte", "tesoura")):
        return ft.Icons.CONTENT_CUT_ROUNDED
    if any(k in n_norm for k in ("manicur", "estetic", "beleza", "sobrancelh")):
        return ft.Icons.SPA_ROUNDED
    if any(k in n_norm for k in ("dj", "music", "som")):
        return ft.Icons.HEADPHONES_ROUNDED
    if any(k in n_norm for k in ("carro", "uber", "99", "motorista", "taxi")):
        return ft.Icons.DIRECTIONS_CAR_ROUNDED
    if any(k in n_norm for k in ("moto", "entreg", "ifood")):
        return ft.Icons.TWO_WHEELER_ROUNDED

    t_norm = _norm(tipo)
    if t_norm == "veiculo_app" or any(k in t_norm for k in ("moto", "veic", "entreg", "app")):
        return ft.Icons.TWO_WHEELER_ROUNDED
    return ft.Icons.WORK_ROUNDED


def criar_icone_perfil_trabalho(
    icone_salvo: str | None = None,
    tipo: str | None = None,
    nome: str | None = None,
    cor: str | None = None,
    size: int = 18,
):
    """
    Renderizador único de ícone de Perfil de Trabalho para todo o app
    (Dashboard, chips, seletor superior, modal Seletor de Perfis e Painel de Trabalho).
    - Se `icone_salvo` for um emoji real -> renderiza `ft.Text(emoji, size=size)`.
    - Se `icone_salvo` for nome de Material Icon (ex: 'two_wheeler', 'content_cut')
      ou vazio -> renderiza `ft.Icon(...)` (NUNCA `ft.Text` com string técnica).
    """
    import flet as ft

    if _eh_emoji_real(icone_salvo):
        return ft.Text(str(icone_salvo).strip(), size=size)

    ic_mat = resolver_icone_material_trabalho(icone_salvo=icone_salvo, tipo=tipo, nome=nome)
    cor_efetiva = adaptar_cor(cor) if cor else cor_trabalho_adaptativa(tipo=tipo)
    return ft.Icon(ic_mat, color=cor_efetiva, size=size)


def cor_trabalho_adaptativa(
    tipo: str | None = None,
    cor_salva: str | None = None,
    is_dark: bool | None = None,
) -> str:
    """Retorna cor hex calibrada WCAG AA para Dark & Light Mode em Perfis de Trabalho."""
    escuro = T.IS_DARK if is_dark is None else bool(is_dark)
    c_raw = str(cor_salva or "").strip().lower()
    if c_raw and c_raw not in _CORES_GENERICAS:
        return adaptar_cor(c_raw, is_dark=escuro)
    chave = _norm(tipo)
    if chave in TOKENS_TRABALHO:
        return TOKENS_TRABALHO[chave]["dark" if escuro else "light"]
    if any(k in chave for k in ("moto", "veic", "uber", "99", "entreg", "app")):
        return TOKENS_TRABALHO["veiculo_app"]["dark" if escuro else "light"]
    if any(k in chave for k in ("pend", "repasse", "aguard")):
        return TOKENS_TRABALHO["pendente_repasse"]["dark" if escuro else "light"]
    return TOKENS_TRABALHO["servicos"]["dark" if escuro else "light"]


# =============================================================================
# 6. DESIGN TOKENS DESKTOP (MODO ESSENCIAL — DARK & LIGHT MODE STITCH)
# =============================================================================
FONT_FAMILY_DESKTOP: str = T.FONT_FAMILY
RADIUS_CARD: int = T.RADIUS_CARD
RADIUS_SUBCARD: int = T.RADIUS_SUBCARD
RADIUS_CELL: int = T.RADIUS_CELL

DESKTOP_POT_COLORS: dict[str, str] = {
    "pot_blue": "#3B82F6",
    "pot_pink": "#EC4899",
    "pot_pink_pill_light": "#DB2777",
    "pot_purple": "#A855F7",
    "pot_indigo": "#6366F1",
    "pot_cyan": "#06B6D4",
}


def get_desktop_tokens(is_dark_or_page=None) -> dict:
    """
    Retorna os Design Tokens do Modo Essencial Desktop (Dark ou Light Mode).
    Aceita `is_dark: bool`, `page: ft.Page`, `'dark'/'light'` ou `None`.
    """
    return T.get_desktop_tokens(is_dark_or_page)


def get_theme_tokens(page_or_dark=None) -> dict:
    """Alias para `get_desktop_tokens(page_or_dark)`."""
    return T.get_theme_tokens(page_or_dark)


def blend_hex(surface_hex: str, accent_hex: str, ratio: float) -> str:
    """Re-export do helper puro `core.theme.blend_hex`."""
    return T.blend_hex(surface_hex, accent_hex, ratio)


def build_kpi_subtle_gradient(accent_hex: str, is_dark: bool):
    """Re-export do helper centralizado `core.theme.build_kpi_subtle_gradient`."""
    return T.build_kpi_subtle_gradient(accent_hex, is_dark)

