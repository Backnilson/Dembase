"""
=============================================================================
DemBase v3 — core/theme.py  (Flet 1.0.1 compatible)
Design tokens, paleta de cores dinâmica (Dark / Light) e estilos reutilizáveis.
=============================================================================
"""
import flet as ft

# =============================================================================
# DEFINIÇÃO DAS PALETAS (DARK & LIGHT) — TOKENS EXTRAÍDOS DO STITCH
# =============================================================================
_DARK = {
    "BG": "#0B0F17",
    "SURFACE": "#141B26",
    "SURFACE_ALT": "#1C2534",
    "BORDER": "#222D3D",
    "OUTLINE_VARIANT": "#2E3B4E",
    "TEXT_PRIMARY": "#F3F4F6",
    "TEXT_MUTED": "#9CA3AF",
    "TEXT_SECONDARY": "#9CA3AF",
    "PRIMARY": "#10B981",          # Verde Esmeralda Stitch (Dark)
    "PRIMARY_DARK": "#059669",
    "PRIMARY_SOFT": "#34D399",
    "PRIMARY_CONTAINER": "#0E2923",
    "ON_PRIMARY_CONTAINER": "#34D399",
    "SECONDARY": "#F59E0B",
    "ON_SECONDARY": "#1F1402",
    "SECONDARY_CONTAINER": "#2A1F0D",
    "ON_SECONDARY_CONTAINER": "#FBBF24",
    "RECEITA": "#10B981",
    "DESPESA": "#EF4444",
    "SALDO": "#6366F1",
    "ERROR": "#EF4444",
    "ON_ERROR": "#1F0505",
    "ERROR_CONTAINER": "#2B1418",
    "ON_ERROR_CONTAINER": "#F87171",
    "WARNING": "#F59E0B",
    "INFO": "#3B82F6",
    "ON_PRIMARY": "#052E1E",       # Contraste sobre PRIMARY no tema escuro
    # Cores dos 6 Potes (Stitch)
    "POT_BLUE": "#3B82F6",
    "POT_PINK": "#EC4899",
    "POT_PINK_PILL": "#EC4899",
    "POT_GREEN": "#10B981",
    "POT_PURPLE": "#A855F7",
    "POT_INDIGO": "#6366F1",
    "POT_CYAN": "#06B6D4",
    "POT_AMBER": "#F59E0B",
}

_LIGHT = {
    "BG": "#F4F6F9",
    "SURFACE": "#FFFFFF",
    "SURFACE_ALT": "#F1F5F9",
    "BORDER": "#E5E7EB",
    "OUTLINE_VARIANT": "#CBD5E1",
    "TEXT_PRIMARY": "#0F172A",
    "TEXT_MUTED": "#637289",
    "TEXT_SECONDARY": "#64748B",
    "PRIMARY": "#059669",          # Verde Esmeralda Stitch (Light)
    "PRIMARY_DARK": "#047857",
    "PRIMARY_SOFT": "#10B981",
    "PRIMARY_CONTAINER": "#ECFDF5",
    "ON_PRIMARY_CONTAINER": "#065F46",
    "SECONDARY": "#D97706",
    "ON_SECONDARY": "#271400",
    "SECONDARY_CONTAINER": "#FEF3C7",
    "ON_SECONDARY_CONTAINER": "#92400E",
    "RECEITA": "#059669",
    "DESPESA": "#DC2626",
    "SALDO": "#4F46E5",
    "ERROR": "#DC2626",
    "ON_ERROR": "#FFFFFF",
    "ERROR_CONTAINER": "#FEE2E2",
    "ON_ERROR_CONTAINER": "#991B1B",
    "WARNING": "#D97706",
    "INFO": "#2563EB",
    "ON_PRIMARY": "#FFFFFF",       # Contraste WCAG AA+ sobre #059669 no tema claro
    # Cores dos 6 Potes (Stitch)
    "POT_BLUE": "#3B82F6",
    "POT_PINK": "#EC4899",
    "POT_PINK_PILL": "#DB2777",    # Rosa sólido para pílulas Light com texto branco
    "POT_GREEN": "#059669",
    "POT_PURPLE": "#A855F7",
    "POT_INDIGO": "#6366F1",
    "POT_CYAN": "#06B6D4",
    "POT_AMBER": "#D97706",
}

PALETA_DARK: dict[str, str] = dict(_DARK)
PALETA_LIGHT: dict[str, str] = dict(_LIGHT)

# Tokens de geometria e tipografia extraídos do Stitch
FONT_FAMILY = "Plus Jakarta Sans"

RADIUS_SM = 8
RADIUS_MD = 12
RADIUS_LG = 16
RADIUS_XL = 20
RADIUS_FULL = 9999

RADIUS_CELL = RADIUS_SM       # 8px células/botões
RADIUS_SUBCARD = RADIUS_MD    # 12px sub-cards
RADIUS_CARD = RADIUS_LG       # 16px cards principais

GUTTER_XS = 4
GUTTER_SM = 8
GUTTER_MD = 12
GUTTER_LG = 16
GUTTER_XL = 24

# =============================================================================
# CORES DE DESTAQUE NEON (Constantes fixas para botões principais)
# =============================================================================
NEON        = "#00E676"  # Verde Neon vibrante
NEON_HOVER  = "#00C853"  # Verde Neon escuro para hover/overlay
ON_NEON     = "#04130B"  # Texto escuro de alto contraste sobre Verde Neon (WCAG AAA)
NEON_GLOW   = ft.Colors.with_opacity(0.15, NEON)  # 15% opacity neon glow (Flet 1.0.1)

# Estado padrão fallback (Desktop/CLI/testes sem contexto ativo).
# Em sessões com ContextVar ativo (incluindo servidor Web multi-usuário), o tema
# é resolvido dinamicamente a partir de `UserSessionContext.tema_escuro` via
# PEP 562 (`__getattr__`), impedindo vazamento de Dark/Light entre usuários.
_FALLBACK_IS_DARK: bool = True
_FALLBACK_PREFERENCIA_TEMA: str = "dark"

# Constantes de preferência de tema
TEMA_SISTEMA: str = "system"
TEMA_ESCURO: str  = "dark"
TEMA_CLARO: str   = "light"

_CHAVES_DINAMICAS_TEMA: frozenset[str] = frozenset(_DARK.keys()) | frozenset({"IS_DARK", "PREFERENCIA_TEMA"})


def _sessao_tema_ctx():
    try:
        from core import security as _sec
        return _sec._CURRENT_SESSION_CTX.get()
    except Exception:
        return None


def _resolver_is_dark_atual() -> bool:
    ctx = _sessao_tema_ctx()
    if ctx is not None and ctx.tema_escuro is not None:
        return bool(ctx.tema_escuro)
    return bool(_FALLBACK_IS_DARK)


def _resolver_preferencia_atual() -> str:
    ctx = _sessao_tema_ctx()
    if ctx is not None and ctx.preferencia_tema in ("system", "dark", "light"):
        return str(ctx.preferencia_tema)
    return _FALLBACK_PREFERENCIA_TEMA


def _token_atual(chave: str) -> str:
    paleta = _DARK if _resolver_is_dark_atual() else _LIGHT
    return paleta[chave]


def __getattr__(name: str):
    if name == "IS_DARK":
        return _resolver_is_dark_atual()
    if name == "PREFERENCIA_TEMA":
        return _resolver_preferencia_atual()
    if name in _DARK:
        return _token_atual(name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals().keys()) | set(_CHAVES_DINAMICAS_TEMA))


def aplicar_paleta(escuro: bool = True) -> None:
    """
    Atualiza o tema na sessão ativa (`UserSessionContext`) sem sobrescrever
    globais compartilhados entre usuários em modo Web multi-usuário.
    """
    global _FALLBACK_IS_DARK
    esc = bool(escuro)
    ctx = _sessao_tema_ctx()
    if ctx is not None:
        ctx.tema_escuro = esc
    try:
        from core import security as _sec
        eh_web = _sec.eh_modo_web()
    except Exception:
        eh_web = False
    if not eh_web or ctx is None:
        _FALLBACK_IS_DARK = esc


def obter_tema_sessao(page: ft.Page | None = None) -> str:
    """
    Retorna 'dark' ou 'light' isoladamente para a sessão do usuário (page.session),
    sem depender de variável global compartilhada entre usuários no servidor Web.
    """
    if page is not None:
        from core import storage
        pref = storage.obter_preferencia_tema_memoria(page)
        if pref == "light":
            return "light"
        if pref == "system":
            pb = getattr(page, "platform_brightness", None)
            if pb == ft.Brightness.LIGHT:
                return "light"
            return "dark"
        return "dark"
    return "dark" if _resolver_is_dark_atual() else "light"


def obter_tokens_tema(page_ou_modo: ft.Page | str | None = None) -> dict[str, str]:
    """
    Retorna uma cópia da paleta de tokens ('dark' ou 'light') isolada para a
    sessão informada ou modo explícito ('dark'/'light').
    """
    if isinstance(page_ou_modo, bool):
        modo = "dark" if page_ou_modo else "light"
    elif isinstance(page_ou_modo, str):
        modo = "light" if page_ou_modo.strip().lower() == "light" else "dark"
    else:
        modo = obter_tema_sessao(page_ou_modo)
    base = PALETA_LIGHT if modo == "light" else PALETA_DARK
    tokens = dict(base)
    tokens["MODE"] = modo
    tokens["IS_DARK"] = (modo == "dark")
    return tokens


def card_shadow(is_dark: bool) -> list[ft.BoxShadow] | None:
    """Sombra sutil para cards principais no Light Mode (None no Dark Mode)."""
    if is_dark:
        return None
    return [
        ft.BoxShadow(
            spread_radius=0,
            blur_radius=6,
            color=ft.Colors.with_opacity(0.05, "#0F172A"),
            offset=ft.Offset(0, 1),
        )
    ]


# Calibração centralizada do degradê ultra-suave no topo dos cards KPI
# Usa mistura linear RGB 100% opaca (#RRGGBB, alpha=1.0) para eliminar
# qualquer vazamento de sombra ou fundo através do gradiente.
KPI_GRADIENT_RATIO_LIGHT: float = 0.055  # 5.5% sólido sobre #FFFFFF -> termina em 36%
KPI_GRADIENT_RATIO_DARK: float = 0.05    # 5.0% sólido sobre #141B26 -> termina em 36%
KPI_GRADIENT_STOPS: tuple[float, float, float] = (0.0, 0.36, 1.0)


def _parse_hex_rgb(hex_color: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    """Converte '#RGB' ou '#RRGGBB' (descartando eventual ',alpha') para (r, g, b)."""
    s = str(hex_color or "").strip()
    if "," in s:
        s = s.split(",", 1)[0].strip()
    if s.startswith("#"):
        s = s[1:]
    if len(s) == 3 and all(c in "0123456789abcdefABCDEF" for c in s):
        s = "".join(c * 2 for c in s)
    if len(s) == 6 and all(c in "0123456789abcdefABCDEF" for c in s):
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return fallback


def blend_hex(surface_hex: str, accent_hex: str, ratio: float) -> str:
    """
    Mistura linearmente `surface_hex` e `accent_hex` no espaço RGB e retorna
    uma cor hexadecimal 100% opaca (`#RRGGBB`, 7 caracteres, alpha = 1.0):
        channel = round(surface * (1 - ratio) + accent * ratio)
    """
    try:
        r_ratio = float(ratio)
    except (TypeError, ValueError):
        r_ratio = 0.0
    r_ratio = max(0.0, min(1.0, r_ratio))

    sr, sg, sb = _parse_hex_rgb(surface_hex, (255, 255, 255))
    ar, ag, ab = _parse_hex_rgb(accent_hex, (sr, sg, sb))

    inv = 1.0 - r_ratio
    nr = max(0, min(255, int(round(sr * inv + ar * r_ratio))))
    ng = max(0, min(255, int(round(sg * inv + ag * r_ratio))))
    nb = max(0, min(255, int(round(sb * inv + ab * r_ratio))))
    return f"#{nr:02X}{ng:02X}{nb:02X}"


def build_kpi_subtle_gradient(accent_hex: str, is_dark: bool) -> ft.LinearGradient:
    """
    Constrói o degradê vertical ultra-suave concentrado no topo dos cards KPI
    (Início, DemBoxes e Contas & Cartões — Desktop & Mobile, Light & Dark),
    com cores 100% opacas (`#RRGGBB`) para evitar vazamento de sombra/fundo.

    - Light Mode (`is_dark=False`): `blend_hex("#FFFFFF", accent_hex, 0.055)`
      no topo, fundindo-se 100% em `#FFFFFF` a partir de 36% da altura.
    - Dark Mode (`is_dark=True`): `blend_hex("#141B26", accent_hex, 0.05)`
      no topo, fundindo-se 100% em `#141B26` a partir de 36% da altura.
    """
    escuro = bool(is_dark)
    base_surface = PALETA_DARK["SURFACE"] if escuro else PALETA_LIGHT["SURFACE"]
    ratio = KPI_GRADIENT_RATIO_DARK if escuro else KPI_GRADIENT_RATIO_LIGHT

    cor_limpa = str(accent_hex or "").strip()
    if "," in cor_limpa:
        cor_limpa = cor_limpa.split(",", 1)[0].strip()
    if not cor_limpa:
        cor_limpa = PALETA_DARK["PRIMARY"] if escuro else PALETA_LIGHT["PRIMARY"]

    top_color = blend_hex(base_surface, cor_limpa, ratio)

    return ft.LinearGradient(
        begin=ft.Alignment.TOP_CENTER,
        end=ft.Alignment.BOTTOM_CENTER,
        colors=[
            top_color,
            base_surface,
            base_surface,
        ],
        stops=list(KPI_GRADIENT_STOPS),
    )


def get_desktop_tokens(is_dark_or_page: bool | ft.Page | str | None = None) -> dict:
    """
    Retorna o dicionário completo e isolado de Design Tokens Stitch (Dark & Light Mode)
    para o Modo Essencial Desktop.

    Inclui:
    - Chaves canônicas Stitch em snake_case: `surface`, `surface_container`,
      `surface_container_high`, `outline`, `outline_variant`, `on_surface`,
      `on_surface_variant`, `primary`, `on_primary`, `primary_container`,
      `on_primary_container`, `secondary`, `on_secondary`, `secondary_container`,
      `on_secondary_container`, `error`, `on_error`, `error_container`,
      `on_error_container`, `pot_blue`, `pot_pink`, `pot_pink_pill`,
      `pot_purple`, `pot_indigo`, `pot_cyan`, `pot_green`, `pot_amber`,
      `font_family`, `radius_card`, `radius_subcard`, `radius_cell`, `radius_full`,
      `card_shadow`, `is_dark`, `mode`.
    - Todas as chaves legadas em UPPERCASE (`BG`, `SURFACE`, `TEXT_PRIMARY`, etc.)
      para compatibilidade total entre widgets novos e existentes.
    """
    raw = obter_tokens_tema(is_dark_or_page)
    is_dark = bool(raw["IS_DARK"])
    tokens = dict(raw)
    tokens.update({
        "is_dark": is_dark,
        "mode": raw["MODE"],
        "surface": raw["BG"],
        "surface_container": raw["SURFACE"],
        "surface_container_high": raw["SURFACE_ALT"],
        "outline": raw["BORDER"],
        "outline_variant": raw["OUTLINE_VARIANT"],
        "on_surface": raw["TEXT_PRIMARY"],
        "on_surface_variant": raw["TEXT_MUTED"],
        "primary": raw["PRIMARY"],
        "on_primary": raw["ON_PRIMARY"],
        "primary_container": raw["PRIMARY_CONTAINER"],
        "on_primary_container": raw["ON_PRIMARY_CONTAINER"],
        "secondary": raw["SECONDARY"],
        "on_secondary": raw["ON_SECONDARY"],
        "secondary_container": raw["SECONDARY_CONTAINER"],
        "on_secondary_container": raw["ON_SECONDARY_CONTAINER"],
        "error": raw["ERROR"],
        "on_error": raw["ON_ERROR"],
        "error_container": raw["ERROR_CONTAINER"],
        "on_error_container": raw["ON_ERROR_CONTAINER"],
        "pot_blue": raw["POT_BLUE"],
        "pot_pink": raw["POT_PINK"],
        "pot_pink_pill": raw["POT_PINK_PILL"],
        "pot_purple": raw["POT_PURPLE"],
        "pot_indigo": raw["POT_INDIGO"],
        "pot_cyan": raw["POT_CYAN"],
        "pot_green": raw["POT_GREEN"],
        "pot_amber": raw["POT_AMBER"],
        "font_family": FONT_FAMILY,
        "radius_card": RADIUS_CARD,
        "radius_subcard": RADIUS_SUBCARD,
        "radius_cell": RADIUS_CELL,
        "radius_full": RADIUS_FULL,
        "card_shadow": card_shadow(is_dark),
    })
    return tokens


def get_theme_tokens(page_or_dark: ft.Page | bool | str | None = None) -> dict:
    """Alias semântico para `get_desktop_tokens(page_or_dark)`."""
    return get_desktop_tokens(page_or_dark)


async def alternar_tema_sessao(page: ft.Page) -> str:
    """
    Alterna instantaneamente entre 'dark' e 'light' apenas para a sessão atual,
    persiste no storage da sessão/usuário e reconstrói a rota ativa.
    """
    from core import storage
    atual = obter_tema_sessao(page)
    novo = "light" if atual == "dark" else "dark"
    await storage.salvar_preferencia_tema(page, novo)
    aplicar_tema_app(page, novo)
    return novo


def aplicar_tema_app(page: ft.Page, preferencia: str = None) -> bool:
    """
    Aplica o tema à página e reconstrói as views em tempo real.
    Retorna True se o tema final aplicado for escuro, False se for claro.
    Garante Dark Mode como padrão absoluto DemBase em qualquer dispositivo.
    """
    from core.router import reconstruir_rota_atual
    from core import storage

    pref = preferencia or storage.obter_preferencia_tema_memoria(page) or "dark"
    if pref == "light":
        escuro = False
        page.theme_mode = ft.ThemeMode.LIGHT
    elif pref == "system":
        pb = getattr(page, "platform_brightness", None)
        escuro = (pb != ft.Brightness.LIGHT)
        page.theme_mode = ft.ThemeMode.SYSTEM
    else:  # "dark" ou qualquer fallback
        escuro = True
        pref = "dark"
        page.theme_mode = ft.ThemeMode.DARK

    global _FALLBACK_PREFERENCIA_TEMA
    ctx = None
    try:
        from core import security as _sec
        ctx = _sec.obter_ou_criar_sessao_pagina(page) if page is not None else _sessao_tema_ctx()
        if ctx is not None:
            ctx.tema_escuro = escuro
            ctx.preferencia_tema = pref
        if not _sec.eh_modo_web(page):
            _FALLBACK_PREFERENCIA_TEMA = pref
    except Exception:
        _FALLBACK_PREFERENCIA_TEMA = pref

    aplicar_paleta(escuro)
    tokens = obter_tokens_tema("dark" if escuro else "light")
    page.bgcolor = tokens["BG"]
    page.theme = ft.Theme(font_family="Plus Jakarta Sans", color_scheme_seed=tokens["PRIMARY"])
    page.dark_theme = ft.Theme(font_family="Plus Jakarta Sans", color_scheme_seed=PALETA_DARK["PRIMARY"])
    reconstruir_rota_atual(page)
    return escuro


# Aplica paleta escura por padrão no carregamento
aplicar_paleta(True)


# =============================================================================
# HELPERS DE LAYOUT (Flet 1.0 — sem ft.padding.all/symmetric/ft.border.all)
# =============================================================================
def cor_com_opacidade(cor: str | None, opacidade: float | str) -> str:
    """
    Aplica opacidade a uma cor hex (#RRGGBB) ou token Flet no formato oficial
    Flet 1.0.1 (`ft.Colors.with_opacity`), eliminando concatenação CSS `#RRGGBBAA`
    (que o Flutter interpreta incorretamente como `#AARRGGBB`).

    Aceita `opacidade` como float em [0.0, 1.0] (ex: 0.15) ou string hex de
    2 dígitos (ex: "24" -> 0.14).
    """
    if not cor:
        return "transparent"
    cor_str = str(cor).strip()
    if not cor_str or cor_str.lower() == "transparent":
        return "transparent"
    if "," in cor_str:
        cor_str = cor_str.split(",", 1)[0].strip()

    if isinstance(opacidade, str):
        op_s = opacidade.strip()
        try:
            alpha = int(op_s, 16) / 255.0 if len(op_s) <= 2 else float(op_s)
        except ValueError:
            alpha = 0.15
    else:
        try:
            alpha = float(opacidade)
        except (TypeError, ValueError):
            alpha = 0.15

    alpha = max(0.0, min(1.0, round(alpha, 3)))
    return ft.Colors.with_opacity(alpha, cor_str)


def pad(all_: int = None, h: int = 0, v: int = 0,
        left: int = 0, top: int = 0, right: int = 0, bottom: int = 0) -> ft.Padding:
    """Helper de padding compatível com Flet 1.0."""
    if all_ is not None:
        return ft.Padding(left=all_, top=all_, right=all_, bottom=all_)
    if h or v:
        return ft.Padding(left=h, right=h, top=v, bottom=v)
    return ft.Padding(left=left, top=top, right=right, bottom=bottom)


def borda(width: float = 1, color: str = None) -> ft.Border:
    """Cria border em todos os lados. Resolve dinamicamente a cor da borda se None."""
    cor = color if color is not None else _token_atual("BORDER")
    s = ft.BorderSide(width=width, color=cor)
    return ft.Border(top=s, right=s, bottom=s, left=s)


def borda_bottom(width: float = 1, color: str = None) -> ft.Border:
    """Cria border apenas embaixo. Resolve dinamicamente a cor da borda se None."""
    cor = color if color is not None else _token_atual("BORDER")
    return ft.Border(bottom=ft.BorderSide(width=width, color=cor))


def centro() -> ft.Alignment:
    """Equivalente ao antigo ft.alignment.center."""
    return ft.Alignment(0, 0)


def topo_centro() -> ft.Alignment:
    return ft.Alignment(0, -1)


# =============================================================================
# ESTILO DE CAMPO (TextField / Dropdown) — Flet 1.0
# =============================================================================
def campo_estilo(**kwargs) -> dict:
    escuro = _resolver_is_dark_atual()
    pal = _DARK if escuro else _LIGHT
    base = dict(
        border_color=pal["BORDER"],
        focused_border_color=NEON if escuro else pal["PRIMARY"],
        border_radius=12,
        filled=True,
        fill_color=pal["SURFACE_ALT"],
        cursor_color=NEON if escuro else pal["PRIMARY"],
        text_size=13.5,
        color=pal["TEXT_PRIMARY"],
        label_style=ft.TextStyle(color=pal["TEXT_MUTED"], size=13),
        hint_style=ft.TextStyle(color=pal["TEXT_MUTED"], size=12),
        content_padding=pad(h=16, v=14),
    )
    base.update(kwargs)
    return base


def dropdown_estilo(**kwargs) -> dict:
    escuro = _resolver_is_dark_atual()
    pal = _DARK if escuro else _LIGHT
    base = dict(
        border_color=pal["BORDER"],
        focused_border_color=NEON if escuro else pal["PRIMARY"],
        border_radius=12,
        filled=True,
        fill_color=pal["SURFACE_ALT"],
        text_size=13.5,
        color=pal["TEXT_PRIMARY"],
        label_style=ft.TextStyle(color=pal["TEXT_MUTED"], size=13),
        hint_style=ft.TextStyle(color=pal["TEXT_MUTED"], size=12),
        content_padding=pad(h=16, v=14),
    )
    base.update(kwargs)
    return base


# =============================================================================
# BOTÕES — Flet 1.0 (FilledButton & OutlinedButton com Acento Neon)
# =============================================================================
def botao_primario(texto: str, on_click=None, icone=None, expand=False) -> ft.FilledButton:
    """Botão principal de ação em Verde Neon com texto escuro de alto contraste."""
    return ft.FilledButton(
        content=texto,
        icon=icone,
        on_click=on_click,
        expand=expand if expand else None,
        style=ft.ButtonStyle(
            bgcolor=NEON,
            color=ON_NEON,
            icon_color=ON_NEON,
            overlay_color=NEON_HOVER,
            shape=ft.RoundedRectangleBorder(radius=12),
            padding=pad(h=24, v=15),
            text_style=ft.TextStyle(size=14, weight=ft.FontWeight.W_700),
        ),
    )


def botao_outline(texto: str, on_click=None, icone=None, cor=None) -> ft.OutlinedButton:
    pal = _DARK if _resolver_is_dark_atual() else _LIGHT
    cor_txt = cor or pal["TEXT_PRIMARY"]
    return ft.OutlinedButton(
        content=texto,
        icon=icone,
        on_click=on_click,
        style=ft.ButtonStyle(
            color=cor_txt,
            side=ft.BorderSide(width=1, color=pal["BORDER"]),
            shape=ft.RoundedRectangleBorder(radius=12),
            padding=pad(h=20, v=14),
            text_style=ft.TextStyle(size=13, weight=ft.FontWeight.W_600),
        ),
    )


# =============================================================================
# CONTAINER SURFACE
# =============================================================================
def surface_container(content, padding=20, radius=16, border=True) -> ft.Container:
    p = pad(all_=padding) if isinstance(padding, int) else padding
    return ft.Container(
        content=content,
        padding=p,
        bgcolor=_token_atual("SURFACE"),
        border_radius=radius,
        border=borda() if border else None,
    )


# =============================================================================
# FEEDBACK VISUAL (SnackBar)
# =============================================================================
def mostrar_feedback(page: ft.Page, mensagem: str, tipo: str = "info"):
    if tipo == "erro":
        try:
            from core import security as _sec
            mensagem = _sec.mensagem_erro_amigavel(
                mensagem,
                fallback="Não foi possível concluir a operação. Tente novamente.",
            )
        except Exception:
            pass
    paleta_dark = {
        "sucesso": {"bg": "#064E3B", "icon_color": "#34D399", "icon": ft.Icons.CHECK_CIRCLE_ROUNDED},
        "erro":    {"bg": "#7F1D1D", "icon_color": "#F87171", "icon": ft.Icons.ERROR_OUTLINE_ROUNDED},
        "alerta":  {"bg": "#78350F", "icon_color": "#FBBF24", "icon": ft.Icons.WARNING_AMBER_ROUNDED},
        "info":    {"bg": "#1E3A8A", "icon_color": "#60A5FA", "icon": ft.Icons.INFO_OUTLINE_ROUNDED},
    }
    paleta_light = {
        "sucesso": {"bg": "#DCFCE7", "icon_color": "#166534", "icon": ft.Icons.CHECK_CIRCLE_ROUNDED, "text_color": "#14532D"},
        "erro":    {"bg": "#FEE2E2", "icon_color": "#991B1B", "icon": ft.Icons.ERROR_OUTLINE_ROUNDED, "text_color": "#7F1D1D"},
        "alerta":  {"bg": "#FEF3C7", "icon_color": "#92400E", "icon": ft.Icons.WARNING_AMBER_ROUNDED, "text_color": "#78350F"},
        "info":    {"bg": "#DBEAFE", "icon_color": "#1E40AF", "icon": ft.Icons.INFO_OUTLINE_ROUNDED, "text_color": "#1E3A8A"},
    }
    tokens_sess = obter_tokens_tema(page)
    escuro_sess = bool(tokens_sess.get("IS_DARK", True))
    fonte_paleta = paleta_dark if escuro_sess else paleta_light
    c = fonte_paleta.get(tipo, fonte_paleta["info"])
    txt_cor = c.get("text_color", tokens_sess["TEXT_PRIMARY"])

    snack = ft.SnackBar(
        content=ft.Row(
            controls=[
                ft.Icon(c["icon"], color=c["icon_color"], size=20),
                ft.Text(mensagem, color=txt_cor, size=13,
                        weight=ft.FontWeight.W_500, expand=True),
            ],
            spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor=c["bg"],
        behavior=ft.SnackBarBehavior.FLOATING,
        duration=4000,
    )
    # Remove SnackBars antigos já fechados para não acumular no overlay
    page.overlay[:] = [
        ctrl for ctrl in page.overlay
        if not (isinstance(ctrl, ft.SnackBar) and not getattr(ctrl, "open", False))
    ]
    page.overlay.append(snack)
    snack.open = True
    page.update()


def abrir_dialogo(page: ft.Page, dialog: ft.Control):
    """Abre um AlertDialog, DatePicker ou DateRangePicker usando a API oficial do Flet 1.0.1."""
    page.show_dialog(dialog)


def fechar_dialogo(page: ft.Page, dialog: ft.Control = None):
    """Fecha um diálogo aberto de forma segura no Flet 1.0.1."""
    try:
        page.pop_dialog()
    except Exception:
        pass
    if dialog is not None and getattr(dialog, "open", False):
        dialog.open = False
        try:
            dialog.update()
        except Exception:
            pass
    try:
        page.update()
    except Exception:
        pass


# =============================================================================
# TRADUÇÃO DE ERROS AUTH
# =============================================================================
def traduzir_erro_auth(msg: str) -> str:
    from core import security as _sec
    m = str(msg or "").lower()
    if "cadastro público desativado" in m:
        return "Cadastro público desativado temporariamente."
    if "muitas tentativas" in m or "rate limit" in m or "too many requests" in m:
        return str(msg) if "muitas tentativas" in m else "Muitas tentativas em sequência. Aguarde alguns instantes."
    if "invalid login credentials" in m:
        return "E-mail ou senha incorretos."
    if "user already registered" in m:
        return "Não foi possível concluir o cadastro com este e-mail."
    if "password should be at least" in m:
        return "Senha: mínimo 6 caracteres."
    if "valid email" in m or "invalid email" in m:
        return "Informe um e-mail válido."
    if "email not confirmed" in m:
        return "Confirme seu e-mail antes de entrar."
    if "network" in m or "connection" in m or "timeout" in m:
        return "Sem conexão. Verifique a internet."
    return _sec.mensagem_erro_amigavel(
        msg,
        fallback="Não foi possível autenticar agora. Tente novamente em instantes.",
    )
