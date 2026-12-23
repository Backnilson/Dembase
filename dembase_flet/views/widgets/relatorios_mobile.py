"""
=============================================================================
DemBase v3 — views/widgets/relatorios_mobile.py  (Flet 1.0.1)
Camada visual dedicada da Nova Tela "Relatórios" Mobile (`width < 1024px`,
Dark & Light Mode), alinhada aos protótipos Stitch aprovados e às 5 Regras
Anti-Gray-Box de `regras_dembase.md`:

  - Hub de busca (`Buscar lançamento...`) + botão compacto `⚙ Filtros` com
    badge numérico verde + faixa horizontal rolável (`ScrollMode.HIDDEN`) de
    chips dinâmicos de bancos/contas (`Todos` + contas/cartões reais da sessão).
  - Navegação estritamente das **3 abas reais**:
      1. `Extrato Geral`
      2. `Saldo por Banco`
      3. `Cartões & Parcelas`
    (ZERO Empréstimos, Auditoria, Reembolsos, Balanço Semestral ou banner
    amarelo de pendências).
  - Card único de resumo do recorte com degradê 100% opaco via
    `core.theme.build_kpi_subtle_gradient` (ZERO `with_opacity` / alpha),
    atalhos clicáveis `Entradas ›` / `Saídas ›` e coluna `Líquido`.
  - Aba `Extrato Geral`: cabeçalho com dropdown `Ordenar: ...`, card único
    agrupado por data com faixa de data + saldo diário e divisores finos `1px`,
    checkbox quadrado nítido `16×16` de alto contraste, ponto na cor oficial
    do pote, no máximo 2 mini-pílulas por item e 3 ações diretas (`✓`, `✎`, `🗑`).
  - Abas `Saldo por Banco` e `Cartões & Parcelas` com paridade Mobile limpa.
  - Barra condicional de ações em lote (Pagar, Pote, Excluir, Limpar) elevada
    acima do FAB central `+` da Bottom Nav.
  - BottomSheet de exportação (`Planilha Excel (CSV)` e `Relatório PDF`).
  - Modo Privacidade (`R$ ••••`) aplicado a todos os valores financeiros.
=============================================================================
"""
from __future__ import annotations

from datetime import date, datetime
import math
from typing import Any, Callable

import flet as ft

from core import potes as P
from core import theme as T
from core import theme_tokens as TT
from core.constants import formatar_moeda
from core.theme import borda, borda_bottom, pad
from views.widgets.relatorios_auditoria_ui import (
    ORDENACAO_OPCOES,
    formatar_cabecalho_dia,
    formatar_data_curta_item,
    formatar_valor_privacidade,
)

MASCARA_PRIVACIDADE = "R$ ••••"

_ROTULOS_POTE_PROIBIDOS = frozenset({"6 potes", "pote vinculado", "potes"})

_ABAS_REAIS_MOBILE: tuple[dict[str, Any], ...] = (
    {
        "id": "extrato_geral",
        "label": "Extrato Geral",
        "data": "relatorios_view_extrato_geral",
        "icone": ft.Icons.RECEIPT_LONG_ROUNDED,
        "cor_chave": "primary_accent",
    },
    {
        "id": "saldo_por_banco",
        "label": "Saldo por Banco",
        "data": "relatorios_view_saldo_por_banco",
        "icone": ft.Icons.ACCOUNT_BALANCE_OUTLINED,
        "cor_chave": "tab_saldos_icon",
    },
    {
        "id": "cartoes_parcelas",
        "label": "Cartões & Parcelas",
        "data": "relatorios_view_cartoes_parcelas",
        "icone": ft.Icons.CREDIT_CARD_OUTLINED,
        "cor_chave": "tab_cartoes_icon",
    },
)


# =============================================================================
# HELPERS PUROS DE SANITIZAÇÃO, DATAS E CLASSIFICAÇÃO
# =============================================================================
def _safe_float(valor: Any, default: float = 0.0) -> float:
    try:
        v = float(valor)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _clamp_progress(valor: Any) -> float:
    v = _safe_float(valor, 0.0)
    return max(0.0, min(1.0, v))


def _parse_date_safe(valor: Any) -> date:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    if isinstance(valor, str):
        raw = valor.strip()
        if len(raw) >= 10:
            try:
                return date.fromisoformat(raw[:10])
            except ValueError:
                pass
    return date.today()


def _eh_item_transferencia(item: dict) -> bool:
    tipo = str(item.get("tipo") or "").strip().lower()
    if "trans" in tipo:
        return True
    forma = str(item.get("forma_movimentacao") or "").strip().lower()
    return "trans" in forma


def _eh_item_dembox_neutro(item: dict) -> bool:
    if bool(item.get("neutro_caixinha")):
        return True
    subtipo = str(item.get("subtipo") or "").strip().lower()
    forma = str(item.get("forma_movimentacao") or "").strip().lower()
    if "consumo" in subtipo and ("caixinha" in subtipo or item.get("caixinha_id")):
        return True
    if forma == "caixinha" and item.get("caixinha_id"):
        return True
    return False


def _eh_item_receita(item: dict) -> bool:
    direcao = str(item.get("direcao_conta") or "").strip().lower()
    if direcao == "entrada":
        return True
    if direcao == "saida":
        return False
    tipo = str(item.get("tipo") or "").strip().lower()
    return "rec" in tipo or tipo == "entrada"


def _eh_item_cartao(item: dict) -> bool:
    return bool(
        str(item.get("cartao_id") or "").strip()
        or str(item.get("fatura_id") or "").strip()
    )


def _resolver_pote_item(item: dict) -> tuple[int | None, str]:
    """Resolve (posicao 1..6 ou None, rotulo canônico) evitando rótulos genéricos proibidos."""
    pos_raw = item.get("pote_posicao")
    pos: int | None = None
    if pos_raw is not None:
        try:
            cand = int(pos_raw)
            if 1 <= cand <= 6:
                pos = cand
        except (TypeError, ValueError):
            pos = None
    if pos is None and item.get("pote_id"):
        pos = P.obter_posicao_pote(item.get("pote_id"))

    nome_raw = str(item.get("pote_nome") or "").strip()
    if nome_raw.lower() in _ROTULOS_POTE_PROIBIDOS:
        nome_raw = ""
    if not nome_raw and pos is not None:
        nome_raw = TT.nome_pote_padrao(pos)
    return pos, nome_raw


def _cor_ponto_pote_item(paleta: dict[str, Any], item: dict) -> str:
    """Resolve a cor do ponto indicador na sublinha 1 pela cor oficial do pote."""
    is_dark = bool(paleta["is_dark"])
    if _eh_item_transferencia(item) or _eh_item_dembox_neutro(item):
        return paleta["info"]
    if _eh_item_receita(item):
        pote_pos_rec, pote_nome_rec = _resolver_pote_item(item)
        if pote_pos_rec is not None or pote_nome_rec:
            return TT.cor_pote_adaptativa(
                posicao=pote_pos_rec,
                nome=pote_nome_rec or None,
                cor_salva=item.get("pote_cor"),
                is_dark=is_dark,
            )
        return paleta["receita"]

    pote_pos, pote_nome = _resolver_pote_item(item)
    if pote_pos is not None or pote_nome:
        return TT.cor_pote_adaptativa(
            posicao=pote_pos,
            nome=pote_nome or None,
            cor_salva=item.get("pote_cor"),
            is_dark=is_dark,
        )

    cat_nome = str(item.get("categoria_nome") or "Sem categoria").strip()
    return TT.cor_categoria_adaptativa(
        cat_nome,
        cor_salva=item.get("categoria_cor"),
        is_dark=is_dark,
    )


def _valor_e_cor_item(paleta: dict[str, Any], item: dict, privacidade: bool) -> tuple[str, str]:
    valor_raw = _safe_float(item.get("valor"), 0.0)
    valor = abs(valor_raw)
    if _eh_item_transferencia(item):
        return (
            MASCARA_PRIVACIDADE if privacidade else f"⇄ {formatar_moeda(valor)}",
            paleta["info"],
        )
    if _eh_item_dembox_neutro(item):
        return (
            MASCARA_PRIVACIDADE if privacidade else f"• {formatar_moeda(valor)}",
            paleta["neutral"],
        )
    if _eh_item_receita(item) or valor_raw < -0.005:
        return (
            formatar_valor_privacidade(valor, privacidade, sinal_fixo="+"),
            paleta["receita"],
        )
    return (
        formatar_valor_privacidade(valor, privacidade, sinal_fixo="-"),
        paleta["despesa"],
    )


def _pill_compacta(
    texto: str,
    bg: str,
    fg: str,
    border_color: str | None = None,
    *,
    data: str | None = None,
) -> ft.Container:
    """Mini-pílula compacta sem `alignment` (evita esticamento sem `width` explícito)."""
    return ft.Container(
        data=data,
        padding=pad(h=8, v=2),
        border_radius=T.RADIUS_FULL,
        bgcolor=bg,
        border=borda(1, border_color) if border_color else None,
        content=ft.Text(
            texto,
            size=10.5,
            weight=ft.FontWeight.W_600,
            color=fg,
            max_lines=1,
            no_wrap=True,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
    )


def _construir_pilulas_lancamento_mobile(paleta: dict[str, Any], item: dict) -> list[ft.Control]:
    """
    Constrói no MÁXIMO 2 mini-pílulas compactas por lançamento:
      1. Classificação: Pote oficial (despesas), `Entrada` (receitas),
         `Transferência` ou `DemBox` (movimentos internos).
      2. Status `Pendente` em âmbar (exibido somente quando não pago).
    """
    is_dark = bool(paleta["is_dark"])
    pilulas: list[ft.Control] = []

    if _eh_item_transferencia(item):
        pilulas.append(
            _pill_compacta(
                "Transferência",
                paleta["badge_transf_bg"],
                paleta["badge_transf_txt"],
                paleta["badge_transf_border"],
            )
        )
    elif _eh_item_dembox_neutro(item):
        nome_box = str(item.get("caixinha_nome") or "").strip()
        rotulo_box = f"DemBox · {nome_box}" if (nome_box and nome_box.lower() != "dembox") else "DemBox"
        pilulas.append(
            _pill_compacta(
                rotulo_box,
                paleta["badge_transf_bg"],
                paleta["badge_transf_txt"],
                paleta["badge_transf_border"],
            )
        )
    elif _eh_item_receita(item):
        pote_pos, pote_nome = _resolver_pote_item(item)
        if pote_pos is not None or pote_nome:
            cor_pote = TT.cor_pote_adaptativa(
                posicao=pote_pos,
                nome=pote_nome or None,
                cor_salva=item.get("pote_cor"),
                is_dark=is_dark,
            )
            bg_p = T.blend_hex(paleta["surface"], cor_pote, 0.16 if is_dark else 0.11)
            bd_p = T.blend_hex(paleta["surface"], cor_pote, 0.38 if is_dark else 0.30)
            pilulas.append(_pill_compacta(pote_nome, bg_p, cor_pote, bd_p))
        else:
            pilulas.append(
                _pill_compacta(
                    "Entrada",
                    paleta["badge_entrada_bg"],
                    paleta["badge_entrada_txt"],
                    paleta["badge_entrada_border"],
                )
            )
    else:
        pote_pos, pote_nome = _resolver_pote_item(item)
        if pote_pos is not None or pote_nome:
            cor_pote = TT.cor_pote_adaptativa(
                posicao=pote_pos,
                nome=pote_nome or None,
                cor_salva=item.get("pote_cor"),
                is_dark=is_dark,
            )
            bg_p = T.blend_hex(paleta["surface"], cor_pote, 0.16 if is_dark else 0.11)
            bd_p = T.blend_hex(paleta["surface"], cor_pote, 0.38 if is_dark else 0.30)
            pilulas.append(_pill_compacta(pote_nome, bg_p, cor_pote, bd_p))
        else:
            pilulas.append(
                _pill_compacta(
                    "Sem pote",
                    paleta["surface_alt"],
                    paleta["text_muted"],
                    paleta["outline"],
                )
            )

    status_raw = str(item.get("status") or "Pago").strip().lower()
    if status_raw != "pago":
        pilulas.append(
            _pill_compacta(
                "Pendente",
                paleta["badge_pendente_bg"],
                paleta["badge_pendente_txt"],
                paleta["badge_pendente_border"],
            )
        )

    return pilulas[:2]


# =============================================================================
# 1. PALETA MOBILE EXATA (DARK & LIGHT MODE — 100% OPACA)
# =============================================================================
def obter_paleta_relatorios_mobile(is_dark: bool | ft.Page | str | None = True) -> dict[str, Any]:
    """
    Retorna a paleta exata da Nova Tela `Relatórios` Mobile (Dark & Light Mode).
    Aceita `is_dark: bool`, `ft.Page`, `'dark'`/`'light'` ou `None`.
    """
    tk = T.get_desktop_tokens(is_dark)
    escuro = bool(tk["is_dark"])

    if escuro:
        surface = "#141B26"
        return {
            "is_dark": True,
            "bg": "#0B0F17",
            "surface": surface,
            "surface_alt": "#1C2534",
            "surface_subtle": "#101620",
            "date_header_bg": "#101620",
            "outline": "#222D3D",
            "outline_variant": "#2E3B4E",
            "row_divider": "#222D3D",
            "text_primary": "#F3F4F6",
            "text_secondary": "#CBD5E1",
            "text_muted": "#9CA3AF",
            "text_hint": "#9CA3AF",
            "primary": "#10B981",
            "primary_active_bg": "#10B981",
            "primary_active_txt": "#052E1E",
            "primary_accent": "#10B981",
            "filter_btn_bg": surface,
            "filter_btn_border": "#222D3D",
            "filter_btn_active_bg": T.blend_hex(surface, "#10B981", 0.12),
            "filter_btn_active_border": T.blend_hex(surface, "#10B981", 0.45),
            "filter_btn_active_txt": "#F3F4F6",
            "filter_badge_bg": "#10B981",
            "filter_badge_txt": "#052E1E",
            "chip_inactive_bg": surface,
            "chip_inactive_border": "#222D3D",
            "chip_inactive_txt": "#9CA3AF",
            "tab_active_bg": T.blend_hex(surface, "#10B981", 0.14),
            "tab_active_border": "#10B981",
            "tab_active_txt": "#10B981",
            "tab_inactive_bg": surface,
            "tab_inactive_border": "#222D3D",
            "tab_inactive_txt": "#9CA3AF",
            "tab_saldos_icon": "#38BDF8",
            "tab_cartoes_icon": "#F59E0B",
            "input_bg": surface,
            "input_border": "#222D3D",
            "sort_bg": surface,
            "sort_border": "#222D3D",
            "sort_txt": "#9CA3AF",
            "receita": "#10B981",
            "despesa": "#F87171",
            "despesa_strong": "#EF4444",
            "neutral": "#9CA3AF",
            "amber": "#F59E0B",
            "cyan": "#38BDF8",
            "info": "#60A5FA",
            "checkbox_bg": "#0B0F17",
            "checkbox_border": "#64748B",
            "selected_row_bg": T.blend_hex(surface, "#10B981", 0.10),
            "badge_entrada_bg": T.blend_hex(surface, "#10B981", 0.14),
            "badge_entrada_border": T.blend_hex(surface, "#10B981", 0.36),
            "badge_entrada_txt": "#34D399",
            "badge_pago_bg": T.blend_hex(surface, "#10B981", 0.14),
            "badge_pago_border": T.blend_hex(surface, "#10B981", 0.36),
            "badge_pago_txt": "#34D399",
            "badge_pendente_bg": T.blend_hex(surface, "#F59E0B", 0.14),
            "badge_pendente_border": T.blend_hex(surface, "#F59E0B", 0.36),
            "badge_pendente_txt": "#FBBF24",
            "badge_transf_bg": T.blend_hex(surface, "#3B82F6", 0.14),
            "badge_transf_border": T.blend_hex(surface, "#3B82F6", 0.36),
            "badge_transf_txt": "#60A5FA",
            "bulk_bg": "#1C2534",
            "bulk_border": "#10B981",
            "bulk_shadow": [
                ft.BoxShadow(
                    spread_radius=0,
                    blur_radius=18,
                    color=T.cor_com_opacidade("#000000", 0.45),
                    offset=ft.Offset(0, 6),
                )
            ],
            "card_shadow": None,
        }

    surface = "#FFFFFF"
    return {
        "is_dark": False,
        "bg": "#F4F6F9",
        "surface": surface,
        "surface_alt": "#F1F5F9",
        "surface_subtle": "#F8FAFC",
        "date_header_bg": "#F8FAFC",
        "outline": "#E5E7EB",
        "outline_variant": "#CBD5E1",
        "row_divider": "#E5E7EB",
        "text_primary": "#0F172A",
        "text_secondary": "#475569",
        "text_muted": "#475569",
        "text_hint": "#64748B",
        "primary": "#059669",
        "primary_active_bg": "#047857",
        "primary_active_txt": "#FFFFFF",
        "primary_accent": "#047857",
        "filter_btn_bg": "#F8FAFC",
        "filter_btn_border": "#E5E7EB",
        "filter_btn_active_bg": "#ECFDF5",
        "filter_btn_active_border": "#A7F3D0",
        "filter_btn_active_txt": "#047857",
        "filter_badge_bg": "#047857",
        "filter_badge_txt": "#FFFFFF",
        "chip_inactive_bg": "#F8FAFC",
        "chip_inactive_border": "#E5E7EB",
        "chip_inactive_txt": "#475569",
        "tab_active_bg": "#ECFDF5",
        "tab_active_border": "#059669",
        "tab_active_txt": "#047857",
        "tab_inactive_bg": surface,
        "tab_inactive_border": "#E5E7EB",
        "tab_inactive_txt": "#475569",
        "tab_saldos_icon": "#0284C7",
        "tab_cartoes_icon": "#D97706",
        "input_bg": "#F8FAFC",
        "input_border": "#E5E7EB",
        "sort_bg": "#F8FAFC",
        "sort_border": "#E5E7EB",
        "sort_txt": "#475569",
        "receita": "#059669",
        "despesa": "#DC2626",
        "despesa_strong": "#DC2626",
        "neutral": "#475569",
        "amber": "#D97706",
        "cyan": "#0284C7",
        "info": "#2563EB",
        "checkbox_bg": surface,
        "checkbox_border": "#64748B",
        "selected_row_bg": "#ECFDF5",
        "badge_entrada_bg": "#ECFDF5",
        "badge_entrada_border": "#A7F3D0",
        "badge_entrada_txt": "#047857",
        "badge_pago_bg": "#ECFDF5",
        "badge_pago_border": "#A7F3D0",
        "badge_pago_txt": "#047857",
        "badge_pendente_bg": "#FEF3C7",
        "badge_pendente_border": "#FDE68A",
        "badge_pendente_txt": "#B45309",
        "badge_transf_bg": "#EFF6FF",
        "badge_transf_border": "#BFDBFE",
        "badge_transf_txt": "#1D4ED8",
        "bulk_bg": surface,
        "bulk_border": "#059669",
        "bulk_shadow": [
            ft.BoxShadow(
                spread_radius=0,
                blur_radius=18,
                color=T.cor_com_opacidade("#0F172A", 0.14),
                offset=ft.Offset(0, 6),
            )
        ],
        "card_shadow": None,
    }


# =============================================================================
# 2. FORMATAÇÃO DE INTERVALO LIVRE MOBILE (`01/12 – 31/12`)
# =============================================================================
def formatar_intervalo_mobile(data_inicio: date | str | None, data_fim: date | str | None) -> str:
    """Formata o intervalo livre para a faixa de contexto mobile (`01/12 – 31/12`)."""
    d_ini = _parse_date_safe(data_inicio)
    d_fim = _parse_date_safe(data_fim)
    if d_fim < d_ini:
        d_ini, d_fim = d_fim, d_ini
    if d_ini.year != d_fim.year:
        return (
            f"{d_ini.day:02d}/{d_ini.month:02d}/{d_ini.year % 100:02d} – "
            f"{d_fim.day:02d}/{d_fim.month:02d}/{d_fim.year % 100:02d}"
        )
    return f"{d_ini.day:02d}/{d_ini.month:02d} – {d_fim.day:02d}/{d_fim.month:02d}"


# =============================================================================
# 3. HUB DE BUSCA + FILTROS RÁPIDOS + 3 ABAS REAIS
# =============================================================================
def _construir_chip_banco_mobile(
    paleta: dict[str, Any],
    *,
    label: str,
    ativo: bool,
    data_id: str,
    on_click: Callable,
) -> ft.Container:
    """Chip fino de banco/conta sem `alignment` (evita esticamento no Flutter)."""
    return ft.Container(
        data=data_id,
        padding=pad(h=12, v=6),
        border_radius=T.RADIUS_FULL,
        bgcolor=paleta["primary_active_bg"] if ativo else paleta["chip_inactive_bg"],
        border=None if ativo else borda(1, paleta["chip_inactive_border"]),
        ink=True,
        on_click=on_click,
        content=ft.Text(
            label,
            size=11.5,
            weight=ft.FontWeight.W_600,
            color=paleta["primary_active_txt"] if ativo else paleta["chip_inactive_txt"],
            max_lines=1,
            no_wrap=True,
        ),
    )


def _construir_chip_aba_mobile(
    paleta: dict[str, Any],
    *,
    label: str,
    icone,
    cor_icone_inativa: str,
    ativo: bool,
    data_id: str,
    on_click: Callable,
) -> ft.Container:
    """Aba real compacta sem `alignment` (ícone + texto em 1 linha, `no_wrap=True`)."""
    cor_fg = paleta["tab_active_txt"] if ativo else paleta["tab_inactive_txt"]
    return ft.Container(
        data=data_id,
        padding=pad(h=11, v=7),
        border_radius=12,
        bgcolor=paleta["tab_active_bg"] if ativo else paleta["tab_inactive_bg"],
        border=borda(1, paleta["tab_active_border"] if ativo else paleta["tab_inactive_border"]),
        ink=True,
        on_click=on_click,
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(
                    icone,
                    size=15,
                    color=paleta["tab_active_txt"] if ativo else cor_icone_inativa,
                ),
                ft.Text(
                    label,
                    size=11.5,
                    weight=ft.FontWeight.W_600,
                    color=cor_fg,
                    max_lines=1,
                    no_wrap=True,
                ),
            ],
        ),
    )


def construir_hub_comando_mobile(
    paleta: dict[str, Any],
    *,
    state: Any,
    contas: list[dict],
    qtd_filtros_avancados: int,
    txt_busca_control: ft.TextField,
    on_open_filtros_sheet: Callable,
    on_select_banco: Callable[[str | None], None],
    on_select_view: Callable[[str], None],
) -> ft.Column:
    """
    Constrói o Hub Mobile de Busca, Filtros, Chips de Bancos/Contas e as 3 Abas Reais:
      1. Linha 1: Campo `Buscar lançamento...` (`expand=1`, `border_radius=14`) +
         botão compacto `⚙ Filtros` com badge numérico verde quando `qtd_filtros_avancados > 0`.
      2. Linha 2: Faixa horizontal rolável (`ScrollMode.HIDDEN`) com `Todos` +
         bancos/contas reais da sessão (deduplicados por ID).
      3. Linha 3: Faixa horizontal rolável (`ScrollMode.HIDDEN`) estritamente com as
         3 abas reais (`Extrato Geral`, `Saldo por Banco`, `Cartões & Parcelas`).
    """
    if isinstance(txt_busca_control, ft.TextField):
        txt_busca_control.expand = 1
        txt_busca_control.height = 42
        txt_busca_control.border_radius = 14
        txt_busca_control.hint_text = "Buscar lançamento..."
        txt_busca_control.filled = True
        txt_busca_control.fill_color = paleta["input_bg"]
        txt_busca_control.border_color = paleta["input_border"]
        txt_busca_control.focused_border_color = paleta["primary_accent"]
        txt_busca_control.cursor_color = paleta["primary_accent"]
        txt_busca_control.color = paleta["text_primary"]
        txt_busca_control.hint_style = ft.TextStyle(color=paleta["text_hint"], size=12.5)
        txt_busca_control.content_padding = pad(h=12, v=8)

    qtd_filtros = max(0, int(_safe_float(qtd_filtros_avancados, 0)))
    filtros_ativo = qtd_filtros > 0

    controles_btn_filtros: list[ft.Control] = [
        ft.Icon(
            ft.Icons.TUNE_ROUNDED,
            size=16,
            color=paleta["primary_accent"] if filtros_ativo else paleta["text_muted"],
        ),
        ft.Text(
            "Filtros",
            size=12,
            weight=ft.FontWeight.W_600,
            color=paleta["filter_btn_active_txt"] if filtros_ativo else paleta["text_primary"],
            max_lines=1,
            no_wrap=True,
        ),
    ]
    if filtros_ativo:
        badge_txt = "99+" if qtd_filtros > 99 else str(qtd_filtros)
        controles_btn_filtros.append(
            ft.Container(
                data="relatorios_mobile_badge_filtros",
                width=24 if qtd_filtros > 99 else 18,
                height=18,
                border_radius=T.RADIUS_FULL,
                bgcolor=paleta["filter_badge_bg"],
                alignment=ft.Alignment(0, 0),
                content=ft.Text(
                    badge_txt,
                    size=10,
                    weight=ft.FontWeight.W_700,
                    color=paleta["filter_badge_txt"],
                    no_wrap=True,
                ),
            )
        )

    btn_filtros = ft.Container(
        data="relatorios_mobile_btn_filtros",
        height=42,
        padding=pad(h=11, v=0),
        border_radius=14,
        bgcolor=paleta["filter_btn_active_bg"] if filtros_ativo else paleta["filter_btn_bg"],
        border=borda(
            1,
            paleta["filter_btn_active_border"] if filtros_ativo else paleta["filter_btn_border"],
        ),
        ink=True,
        tooltip="Filtros avançados",
        on_click=lambda _: on_open_filtros_sheet(),
        content=ft.Row(
            height=42,
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=controles_btn_filtros,
        ),
    )

    linha_busca = ft.Row(
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[txt_busca_control, btn_filtros],
    )

    conta_sel = str(getattr(state, "conta_cartao_id", None) or "").strip()
    if conta_sel.lower() == "todos":
        conta_sel = ""

    chips_bancos: list[ft.Control] = [
        _construir_chip_banco_mobile(
            paleta,
            label="Todos",
            ativo=(not conta_sel),
            data_id="relatorios_chip_banco_todos",
            on_click=lambda _: on_select_banco(None),
        )
    ]
    ids_vistos: set[str] = set()
    for conta in (contas or []):
        if not isinstance(conta, dict):
            continue
        cid = str(conta.get("id") or "").strip()
        if not cid or cid in ids_vistos:
            continue
        ids_vistos.add(cid)
        nome_c = str(conta.get("nome") or conta.get("banco") or "Conta").strip()
        if not nome_c:
            nome_c = "Conta"
        chips_bancos.append(
            _construir_chip_banco_mobile(
                paleta,
                label=nome_c,
                ativo=(conta_sel == cid),
                data_id=f"relatorios_chip_banco_{cid}",
                on_click=lambda _, _cid=cid: on_select_banco(_cid),
            )
        )

    trilho_bancos = ft.Row(
        data="relatorios_mobile_chips_bancos",
        height=32,
        spacing=8,
        scroll=ft.ScrollMode.HIDDEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=chips_bancos,
    )

    view_atual = str(getattr(state, "view_mode", "extrato_geral") or "extrato_geral").strip().lower()
    if view_atual not in ("extrato_geral", "saldo_por_banco", "cartoes_parcelas"):
        view_atual = "extrato_geral"

    chips_abas: list[ft.Control] = [
        _construir_chip_aba_mobile(
            paleta,
            label=aba["label"],
            icone=aba["icone"],
            cor_icone_inativa=paleta[aba["cor_chave"]],
            ativo=(view_atual == aba["id"]),
            data_id=aba["data"],
            on_click=lambda _, _vid=aba["id"]: on_select_view(_vid),
        )
        for aba in _ABAS_REAIS_MOBILE
    ]

    trilho_abas = ft.Row(
        data="relatorios_mobile_tabs",
        height=36,
        spacing=8,
        scroll=ft.ScrollMode.HIDDEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=chips_abas,
    )

    return ft.Column(
        data="relatorios_command_card_mobile",
        spacing=10,
        controls=[
            linha_busca,
            trilho_bancos,
            trilho_abas,
        ],
    )


# =============================================================================
# 4. CARD ÚNICO DE RESUMO DO RECORTE (`build_kpi_subtle_gradient` 100% OPACO)
# =============================================================================
def construir_card_resumo_mobile(
    paleta: dict[str, Any],
    *,
    metricas: dict[str, Any],
    preset_ativo: str | None,
    privacidade: bool,
    on_click_entradas: Callable,
    on_click_saidas: Callable,
) -> ft.Container:
    """
    Card único de resumo do recorte filtrado (`border_radius=16`, `padding=12`):
      - Gradiente 100% opaco via `T.build_kpi_subtle_gradient` (ZERO `with_opacity`).
      - 3 colunas em 1 linha (`expand=1` cada):
          1. `Entradas ›` (clicável -> filtra receitas)
          2. `Saídas ›`   (clicável -> filtra despesas)
          3. `Líquido`    (verde se >= 0, coral/vermelho se < 0)
      - Rodapé em 1 linha: `"<N> lançamentos encontrados no período"` + pontinho verde.
    """
    m = metricas if isinstance(metricas, dict) else {}
    qtd = max(0, int(_safe_float(m.get("quantidade", m.get("qtd", 0)), 0)))
    entradas = max(0.0, _safe_float(m.get("total_entradas", m.get("entradas", 0.0)), 0.0))
    saidas = max(0.0, _safe_float(m.get("total_saidas", m.get("saidas", 0.0)), 0.0))
    saldo = _safe_float(m.get("saldo_recorte", m.get("saldo", entradas - saidas)), 0.0)

    is_dark = bool(paleta["is_dark"])
    cor_liq = paleta["receita"] if saldo >= -0.005 else paleta["despesa"]
    cor_acento_grad = paleta["despesa_strong"] if saldo < -0.005 else paleta["primary"]
    gradiente = T.build_kpi_subtle_gradient(cor_acento_grad, is_dark)

    ativo_rec = str(preset_ativo or "").strip().lower() == "receitas"
    ativo_desp = str(preset_ativo or "").strip().lower() == "despesas"

    col_entradas = ft.Container(
        data="relatorios_metric_entradas",
        expand=1,
        border_radius=10,
        padding=pad(left=4, right=6, top=3, bottom=3),
        bgcolor=paleta["badge_entrada_bg"] if ativo_rec else None,
        ink=True,
        tooltip="Filtrar apenas receitas",
        on_click=lambda _: on_click_entradas(),
        content=ft.Column(
            spacing=2,
            tight=True,
            controls=[
                ft.Row(
                    spacing=2,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            "Entradas",
                            size=11,
                            weight=ft.FontWeight.W_600 if ativo_rec else ft.FontWeight.W_500,
                            color=paleta["receita"] if ativo_rec else paleta["text_muted"],
                            max_lines=1,
                            no_wrap=True,
                        ),
                        ft.Text(
                            "›",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=paleta["receita"] if ativo_rec else paleta["text_muted"],
                            no_wrap=True,
                        ),
                    ],
                ),
                ft.Text(
                    formatar_valor_privacidade(entradas, privacidade, sinal_fixo="+"),
                    size=12.5,
                    weight=ft.FontWeight.W_700,
                    color=paleta["receita"],
                    max_lines=1,
                    no_wrap=True,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ],
        ),
    )

    col_saidas = ft.Container(
        data="relatorios_metric_saidas",
        expand=1,
        border_radius=10,
        padding=pad(left=8, right=6, top=3, bottom=3),
        bgcolor=(
            T.blend_hex(paleta["surface"], paleta["despesa_strong"], 0.14 if is_dark else 0.08)
            if ativo_desp
            else None
        ),
        ink=True,
        tooltip="Filtrar apenas despesas",
        on_click=lambda _: on_click_saidas(),
        content=ft.Column(
            spacing=2,
            tight=True,
            controls=[
                ft.Row(
                    spacing=2,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            "Saídas",
                            size=11,
                            weight=ft.FontWeight.W_600 if ativo_desp else ft.FontWeight.W_500,
                            color=paleta["despesa"] if ativo_desp else paleta["text_muted"],
                            max_lines=1,
                            no_wrap=True,
                        ),
                        ft.Text(
                            "›",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=paleta["despesa"] if ativo_desp else paleta["text_muted"],
                            no_wrap=True,
                        ),
                    ],
                ),
                ft.Text(
                    formatar_valor_privacidade(saidas, privacidade, sinal_fixo="-"),
                    size=12.5,
                    weight=ft.FontWeight.W_700,
                    color=paleta["despesa"],
                    max_lines=1,
                    no_wrap=True,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ],
        ),
    )

    col_liquido = ft.Container(
        data="relatorios_metric_saldo",
        expand=1,
        padding=pad(left=8, right=2, top=3, bottom=3),
        content=ft.Column(
            spacing=2,
            tight=True,
            controls=[
                ft.Text(
                    "Líquido",
                    size=11,
                    weight=ft.FontWeight.W_500,
                    color=paleta["text_muted"],
                    max_lines=1,
                    no_wrap=True,
                ),
                ft.Text(
                    formatar_valor_privacidade(saldo, privacidade, sinal_explicito=True),
                    size=12.5,
                    weight=ft.FontWeight.W_700,
                    color=cor_liq,
                    max_lines=1,
                    no_wrap=True,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ],
        ),
    )

    linha_3_cols = ft.Row(
        spacing=0,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            col_entradas,
            ft.Container(width=1, height=34, bgcolor=paleta["outline"]),
            col_saidas,
            ft.Container(width=1, height=34, bgcolor=paleta["outline"]),
            col_liquido,
        ],
    )

    rodape = ft.Container(
        padding=pad(top=8),
        border=ft.Border(top=ft.BorderSide(1, paleta["outline"])),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Text(
                    f"{qtd} lançamentos encontrados no período",
                    data="relatorios_metric_qtd",
                    size=11.5,
                    color=paleta["text_muted"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    expand=1,
                ),
                ft.Container(
                    width=6,
                    height=6,
                    border_radius=3,
                    bgcolor=paleta["primary_accent"],
                ),
            ],
        ),
    )

    return ft.Container(
        data="relatorios_card_resumo_mobile",
        border_radius=16,
        padding=pad(all_=12),
        bgcolor=paleta["surface"],
        gradient=gradiente,
        border=borda(1, paleta["outline"]),
        shadow=None,
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=[linha_3_cols, rodape],
        ),
    )


# =============================================================================
# 5. ABA 1 — EXTRATO GERAL MOBILE (CARD ÚNICO AGRUPADO POR DATA)
# =============================================================================
def _botoes_acoes_linha_mobile(
    paleta: dict[str, Any],
    item: dict,
    *,
    on_toggle_status: Callable[[dict], None],
    on_edit_item: Callable[[dict], None],
    on_delete_item: Callable[[dict], None],
) -> ft.Row:
    item_id = str(item.get("id") or "")
    eh_pago = str(item.get("status") or "Pago").strip().lower() == "pago"
    eh_cartao = _eh_item_cartao(item)

    def _btn(data_id: str, icone, cor: str, tooltip: str, handler: Callable) -> ft.Container:
        return ft.Container(
            data=data_id,
            width=26,
            height=26,
            border_radius=8,
            alignment=ft.Alignment(0, 0),
            ink=True,
            tooltip=tooltip,
            on_click=lambda _, _it=item: handler(_it),
            content=ft.Icon(icone, size=16, color=cor),
        )

    return ft.Row(
        spacing=4,
        tight=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            _btn(
                f"relatorios_acao_status_{item_id}",
                ft.Icons.CHECK_CIRCLE_ROUNDED if eh_pago else ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED,
                paleta["neutral"] if eh_cartao else (paleta["primary_accent"] if eh_pago else paleta["amber"]),
                "Compras no cartão são quitadas via fatura"
                if eh_cartao
                else ("Marcar como Pendente" if eh_pago else "Efetivar lançamento"),
                on_toggle_status,
            ),
            _btn(
                f"relatorios_acao_editar_{item_id}",
                ft.Icons.EDIT_OUTLINED,
                paleta["text_muted"],
                "Editar lançamento",
                on_edit_item,
            ),
            _btn(
                f"relatorios_acao_excluir_{item_id}",
                ft.Icons.DELETE_OUTLINE_ROUNDED,
                paleta["despesa"],
                "Excluir lançamento",
                on_delete_item,
            ),
        ],
    )


def _linha_extrato_mobile(
    paleta: dict[str, Any],
    item: dict,
    *,
    selecionado: bool,
    privacidade: bool,
    agrupado_por_dia: bool,
    mostrar_divisor: bool,
    on_toggle_select_item: Callable[[str, bool], None],
    on_toggle_status: Callable[[dict], None],
    on_edit_item: Callable[[dict], None],
    on_delete_item: Callable[[dict], None],
) -> ft.Container:
    """
    Linha enxuta de lançamento em 3 sublinhas:
      1. Checkbox quadrado nítido `16×16` + ponto na cor do pote + título negrito | valor
      2. Recuo alinhado: `Categoria · Subcategoria · Conta/Banco`
      3. Recuo alinhado: máx 2 mini-pílulas | 3 ícones de ação (`✓`, `✎`, `🗑`)
    """
    item_id = str(item.get("id") or "")
    desc = str(item.get("descricao") or item.get("categoria_nome") or "Lançamento").strip()
    cat_nome = str(item.get("categoria_nome") or "Sem categoria").strip()
    sub_nome = str(item.get("subcategoria_nome") or "").strip()
    conta_nome = str(item.get("cartao_nome") or item.get("conta_nome") or "").strip()

    partes_meta: list[str] = []
    if not agrupado_por_dia:
        dt_curta = formatar_data_curta_item(
            item.get("data_efetiva") or item.get("data_vencimento") or item.get("data")
        )
        if dt_curta and dt_curta != "—":
            partes_meta.append(dt_curta)
    if cat_nome:
        partes_meta.append(cat_nome)
    if sub_nome:
        partes_meta.append(sub_nome)
    if conta_nome:
        partes_meta.append(conta_nome)
    try:
        p_at = int(item.get("parcela_atual") or 0)
        p_tot = int(item.get("total_parcelas") or 0)
        if p_at > 0 and p_tot > 1:
            partes_meta.append(f"{p_at}/{p_tot}")
    except (TypeError, ValueError):
        pass

    meta_texto = " · ".join(partes_meta) if partes_meta else "Sem categoria"
    cor_ponto = _cor_ponto_pote_item(paleta, item)
    val_txt, val_cor = _valor_e_cor_item(paleta, item, privacidade)

    chk = ft.Checkbox(
        data=f"relatorios_chk_item_{item_id}",
        value=bool(selecionado),
        width=16,
        height=16,
        active_color=paleta["primary_active_bg"],
        check_color=paleta["primary_active_txt"],
        fill_color={
            ft.ControlState.SELECTED: paleta["primary_active_bg"],
            ft.ControlState.DEFAULT: paleta["checkbox_bg"],
        },
        border_side={
            ft.ControlState.SELECTED: ft.BorderSide(width=1.8, color=paleta["primary_active_bg"]),
            ft.ControlState.DEFAULT: ft.BorderSide(width=1.8, color=paleta["checkbox_border"]),
        },
        shape=ft.RoundedRectangleBorder(radius=4),
        visual_density=ft.VisualDensity.COMPACT,
        on_change=lambda e, _id=item_id: on_toggle_select_item(
            _id, bool(e.control.value) if e and e.control else False
        ),
    )

    sublinha_1 = ft.Row(
        spacing=8,
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Row(
                spacing=8,
                expand=1,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        width=18,
                        height=18,
                        alignment=ft.Alignment(0, 0),
                        content=chk,
                    ),
                    ft.Container(
                        width=8,
                        height=8,
                        border_radius=4,
                        bgcolor=cor_ponto,
                    ),
                    ft.Text(
                        desc,
                        size=12.5,
                        weight=ft.FontWeight.W_600,
                        color=paleta["text_primary"],
                        expand=1,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
            ft.Text(
                val_txt,
                size=12.5,
                weight=ft.FontWeight.W_700,
                color=val_cor,
                max_lines=1,
                no_wrap=True,
            ),
        ],
    )

    sublinha_2 = ft.Container(
        padding=pad(left=26),
        content=ft.Text(
            meta_texto,
            size=11.5,
            color=paleta["text_muted"],
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
    )

    pilulas = _construir_pilulas_lancamento_mobile(paleta, item)
    sublinha_3 = ft.Container(
        padding=pad(left=26),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Row(
                    spacing=6,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=pilulas,
                ),
                _botoes_acoes_linha_mobile(
                    paleta,
                    item,
                    on_toggle_status=on_toggle_status,
                    on_edit_item=on_edit_item,
                    on_delete_item=on_delete_item,
                ),
            ],
        ),
    )

    return ft.Container(
        data=f"relatorios_row_item_{item_id}",
        padding=pad(h=14, v=11),
        bgcolor=paleta["selected_row_bg"] if selecionado else paleta["surface"],
        border=borda_bottom(1, paleta["row_divider"]) if mostrar_divisor else None,
        content=ft.Column(
            spacing=5,
            tight=True,
            controls=[sublinha_1, sublinha_2, sublinha_3],
        ),
    )


def _construir_empty_state_mobile(
    paleta: dict[str, Any],
    *,
    tem_filtros_ativos: bool,
    on_limpar_filtros: Callable,
    on_novo_lancamento: Callable,
) -> ft.Container:
    botoes: list[ft.Control] = []
    if tem_filtros_ativos:
        botoes.append(
            ft.Container(
                data="relatorios_empty_btn_limpar",
                padding=pad(h=14, v=9),
                border_radius=12,
                bgcolor=paleta["surface_subtle"],
                border=borda(1, paleta["outline"]),
                ink=True,
                on_click=lambda _: on_limpar_filtros(),
                content=ft.Text(
                    "Limpar filtros",
                    size=12,
                    weight=ft.FontWeight.W_600,
                    color=paleta["text_primary"],
                    no_wrap=True,
                ),
            )
        )
    botoes.append(
        ft.Container(
            data="relatorios_empty_btn_novo",
            padding=pad(h=14, v=9),
            border_radius=12,
            bgcolor=paleta["primary_active_bg"],
            ink=True,
            on_click=lambda _: on_novo_lancamento(),
            content=ft.Row(
                spacing=5,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.ADD_ROUNDED, size=15, color=paleta["primary_active_txt"]),
                    ft.Text(
                        "Novo Lançamento",
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=paleta["primary_active_txt"],
                        no_wrap=True,
                    ),
                ],
            ),
        )
    )

    return ft.Container(
        data="relatorios_empty_state",
        bgcolor=paleta["surface"],
        border_radius=18,
        border=borda(1, paleta["outline"]),
        padding=pad(h=20, v=32),
        content=ft.Column(
            spacing=10,
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    width=52,
                    height=52,
                    border_radius=26,
                    bgcolor=paleta["surface_alt"],
                    alignment=ft.Alignment(0, 0),
                    content=ft.Icon(
                        ft.Icons.RECEIPT_LONG_OUTLINED,
                        size=26,
                        color=paleta["text_muted"],
                    ),
                ),
                ft.Text(
                    "Nenhum lançamento encontrado",
                    size=14.5,
                    weight=ft.FontWeight.W_700,
                    color=paleta["text_primary"],
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Text(
                    "Ajuste os filtros ou o período selecionado para consultar suas movimentações.",
                    size=12,
                    color=paleta["text_muted"],
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Container(height=2),
                ft.Row(
                    spacing=8,
                    wrap=True,
                    run_spacing=8,
                    alignment=ft.MainAxisAlignment.CENTER,
                    controls=botoes,
                ),
            ],
        ),
    )


def construir_aba_extrato_mobile(
    paleta: dict[str, Any],
    *,
    lancamentos: list[dict],
    grupos_dia: list[dict] | None,
    agrupado_por_dia: bool,
    ordenacao: str,
    selecionados_ids: set[str],
    privacidade: bool,
    tem_filtros_ativos: bool,
    on_change_ordenacao: Callable[[str], None],
    on_toggle_select_item: Callable[[str, bool], None],
    on_toggle_status: Callable[[dict], None],
    on_edit_item: Callable[[dict], None],
    on_delete_item: Callable[[dict], None],
    on_limpar_filtros: Callable,
    on_novo_lancamento: Callable,
    limite_visivel: int | None = 50,
    passo_paginacao: int = 50,
    on_carregar_mais: Callable[[], None] | None = None,
) -> ft.Column:
    """
    Aba 1 (`Extrato Geral`) Mobile:
      - Cabeçalho acima da lista: ícone + `Extrato Detalhado` à esquerda |
        dropdown compacto `Ordenar: ...` (`data="relatorios_dd_ordenacao"`) à direita.
      - Card único (`border_radius=18`) agrupado por data com faixa de data + saldo diário
        e divisores finos `1px` internos.
    """
    ord_valida = ordenacao if any(k == ordenacao for k, _ in ORDENACAO_OPCOES) else "data_desc"
    dd_ord = ft.Dropdown(
        data="relatorios_dd_ordenacao",
        width=152,
        dense=True,
        filled=True,
        fill_color=paleta["sort_bg"],
        border_color=paleta["sort_border"],
        border_radius=T.RADIUS_FULL,
        text_size=11.5,
        color=paleta["sort_txt"],
        content_padding=pad(h=10, v=4),
        value=ord_valida,
        options=[ft.dropdown.Option(key=k, text=f"Ordenar: {lbl}") for k, lbl in ORDENACAO_OPCOES],
        on_select=lambda e: on_change_ordenacao(
            str(e.control.value or "data_desc")
        ) if e and e.control else None,
    )

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Row(
                spacing=6,
                expand=1,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        ft.Icons.RECEIPT_LONG_ROUNDED,
                        size=16,
                        color=paleta["primary_accent"],
                    ),
                    ft.Text(
                        "Extrato Detalhado",
                        size=14,
                        weight=ft.FontWeight.W_700,
                        color=paleta["text_primary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        expand=1,
                    ),
                ],
            ),
            dd_ord,
        ],
    )

    itens_lista = list(lancamentos or [])
    if not itens_lista:
        return ft.Column(
            data="relatorios_aba_extrato_mobile",
            spacing=10,
            controls=[
                cabecalho,
                _construir_empty_state_mobile(
                    paleta,
                    tem_filtros_ativos=tem_filtros_ativos,
                    on_limpar_filtros=on_limpar_filtros,
                    on_novo_lancamento=on_novo_lancamento,
                ),
            ],
        )

    sel_set = set(selecionados_ids or set())
    blocos_card: list[ft.Control] = []
    total_itens_all = len(itens_lista)
    cap_mob = (
        max(1, int(limite_visivel))
        if (limite_visivel is not None and int(limite_visivel) > 0)
        else total_itens_all
    )
    renderizados_mob = 0

    if agrupado_por_dia and grupos_dia:
        for g_idx, grp in enumerate(grupos_dia):
            if renderizados_mob >= cap_mob:
                break
            if not isinstance(grp, dict):
                continue
            dt_key = str(grp.get("data_iso") or grp.get("data") or "")
            titulo_grp = str(
                grp.get("titulo_curto")
                or grp.get("titulo")
                or formatar_cabecalho_dia(dt_key, mobile=True)
            )
            saldo_dia = _safe_float(grp.get("saldo_dia", grp.get("subtotal", 0.0)), 0.0)
            saldo_str = formatar_valor_privacidade(saldo_dia, privacidade, sinal_explicito=True)
            itens_dia_bruto = [it for it in (grp.get("itens") or []) if isinstance(it, dict)]
            itens_dia = itens_dia_bruto[: max(0, cap_mob - renderizados_mob)]
            if not itens_dia:
                continue

            borda_faixa = (
                ft.Border(
                    top=ft.BorderSide(1, paleta["row_divider"]),
                    bottom=ft.BorderSide(1, paleta["row_divider"]),
                )
                if g_idx > 0
                else borda_bottom(1, paleta["row_divider"])
            )

            blocos_card.append(
                ft.Container(
                    data=f"relatorios_grupo_dia_{dt_key}",
                    padding=pad(h=14, v=8),
                    bgcolor=paleta["date_header_bg"],
                    border=borda_faixa,
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Text(
                                titulo_grp,
                                size=11.5,
                                weight=ft.FontWeight.W_600,
                                color=paleta["text_primary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=1,
                            ),
                            ft.Text(
                                f"Saldo: {saldo_str}",
                                size=11.5,
                                weight=ft.FontWeight.W_500,
                                color=paleta["text_muted"],
                                max_lines=1,
                                no_wrap=True,
                            ),
                        ],
                    ),
                )
            )

            total_dia = len(itens_dia)
            for i_idx, it in enumerate(itens_dia):
                iid = str(it.get("id") or "")
                renderizados_mob += 1
                blocos_card.append(
                    _linha_extrato_mobile(
                        paleta,
                        it,
                        selecionado=(iid in sel_set),
                        privacidade=privacidade,
                        agrupado_por_dia=True,
                        mostrar_divisor=(i_idx < total_dia - 1),
                        on_toggle_select_item=on_toggle_select_item,
                        on_toggle_status=on_toggle_status,
                        on_edit_item=on_edit_item,
                        on_delete_item=on_delete_item,
                    )
                )
    else:
        fatia_plana = itens_lista[:cap_mob]
        total_itens = len(fatia_plana)
        for i_idx, it in enumerate(fatia_plana):
            if not isinstance(it, dict):
                continue
            iid = str(it.get("id") or "")
            renderizados_mob += 1
            blocos_card.append(
                _linha_extrato_mobile(
                    paleta,
                    it,
                    selecionado=(iid in sel_set),
                    privacidade=privacidade,
                    agrupado_por_dia=False,
                    mostrar_divisor=(i_idx < total_itens - 1),
                    on_toggle_select_item=on_toggle_select_item,
                    on_toggle_status=on_toggle_status,
                    on_edit_item=on_edit_item,
                    on_delete_item=on_delete_item,
                )
            )

    restantes_mob = max(0, total_itens_all - renderizados_mob)
    if restantes_mob > 0:
        prox_lote_mob = min(max(1, int(passo_paginacao or 50)), restantes_mob)
        blocos_card.append(
            ft.Container(
                data="relatorios_paginacao_rodape",
                padding=pad(h=14, v=12),
                border=ft.Border(top=ft.BorderSide(1, paleta["row_divider"])),
                alignment=ft.Alignment(0, 0),
                content=ft.Column(
                    spacing=6,
                    tight=True,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            f"Mostrando {renderizados_mob} de {total_itens_all} lançamentos",
                            size=11.5,
                            color=paleta["text_muted"],
                        ),
                        ft.OutlinedButton(
                            data="relatorios_btn_carregar_mais",
                            content=ft.Text(
                                f"Carregar mais {prox_lote_mob}",
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=paleta["primary_accent"],
                            ),
                            icon=ft.Icons.EXPAND_MORE_ROUNDED,
                            style=ft.ButtonStyle(
                                color=paleta["primary_accent"],
                                side=ft.BorderSide(1, paleta["primary_accent"]),
                                shape=ft.RoundedRectangleBorder(radius=T.RADIUS_FULL),
                            ),
                            on_click=(lambda _e: on_carregar_mais()) if callable(on_carregar_mais) else None,
                        ),
                    ],
                ),
            )
        )

    card_extrato = ft.Container(
        data="relatorios_card_extrato",
        bgcolor=paleta["surface"],
        border_radius=18,
        border=borda(1, paleta["outline"]),
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Column(spacing=0, tight=True, controls=blocos_card),
    )

    return ft.Column(
        data="relatorios_aba_extrato_mobile",
        spacing=10,
        controls=[cabecalho, card_extrato],
    )


# =============================================================================
# 6. ABA 2 — SALDO POR BANCO MOBILE
# =============================================================================
def construir_aba_saldo_banco_mobile(
    paleta: dict[str, Any],
    *,
    contas_resumo: list[dict],
    conta_selecionada_id: str | None,
    relatorio_conta: dict | None,
    privacidade: bool,
    on_select_banco: Callable[[str], None],
) -> ft.Column:
    """
    Aba 2 (`Saldo por Banco`) Mobile:
      - Lista única em card limpo com divisores finos `1px` das contas reais e seus saldos.
      - Card de conciliação da conta ativa (`Saldo Inicial`, `+ Entradas`, `- Saídas`,
        `± Transferências`, `Saldo Final`) + extrato resumido da conta.
    """
    contas_validas = [c for c in (contas_resumo or []) if isinstance(c, dict)]
    if not contas_validas:
        return ft.Column(
            data="relatorios_visao_saldo_por_banco",
            spacing=12,
            controls=[
                ft.Container(
                    data="relatorios_saldo_banco_vazio",
                    bgcolor=paleta["surface"],
                    border_radius=18,
                    border=borda(1, paleta["outline"]),
                    padding=pad(h=20, v=32),
                    content=ft.Column(
                        spacing=8,
                        tight=True,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(
                                ft.Icons.ACCOUNT_BALANCE_OUTLINED,
                                size=30,
                                color=paleta["cyan"],
                            ),
                            ft.Text(
                                "Nenhuma conta bancária cadastrada",
                                size=14,
                                weight=ft.FontWeight.W_600,
                                color=paleta["text_primary"],
                                text_align=ft.TextAlign.CENTER,
                            ),
                            ft.Text(
                                "Cadastre uma conta em Contas & Cartões para acompanhar a conciliação.",
                                size=12,
                                color=paleta["text_muted"],
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ],
                    ),
                )
            ],
        )

    is_dark = bool(paleta["is_dark"])
    conta_ativa_id = str(conta_selecionada_id or "").strip() or str(contas_validas[0].get("id") or "")

    linhas_contas: list[ft.Control] = []
    total_contas = len(contas_validas)
    for idx, conta in enumerate(contas_validas):
        cid = str(conta.get("id") or "")
        nome = str(conta.get("nome") or conta.get("banco") or "Conta").strip()
        tipo_c = str(conta.get("tipo_conta") or "Conta Bancária").replace("_", " ").title()
        saldo_atual = _safe_float(conta.get("saldo_atual", conta.get("saldo_inicial", 0.0)), 0.0)
        ativo = bool(cid and cid == conta_ativa_id)
        cor_saldo = paleta["receita"] if saldo_atual >= -0.005 else paleta["despesa"]

        linhas_contas.append(
            ft.Container(
                data=f"relatorios_banco_card_{cid}",
                padding=pad(h=14, v=12),
                bgcolor=paleta["tab_active_bg"] if ativo else paleta["surface"],
                border=borda_bottom(1, paleta["row_divider"]) if idx < total_contas - 1 else None,
                ink=True,
                on_click=lambda _, _cid=cid: on_select_banco(_cid),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=10,
                    controls=[
                        ft.Row(
                            spacing=10,
                            expand=1,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Container(
                                    width=32,
                                    height=32,
                                    border_radius=10,
                                    bgcolor=T.blend_hex(
                                        paleta["surface"],
                                        paleta["cyan"],
                                        0.16 if is_dark else 0.10,
                                    ),
                                    alignment=ft.Alignment(0, 0),
                                    content=ft.Icon(
                                        ft.Icons.ACCOUNT_BALANCE_ROUNDED,
                                        size=17,
                                        color=paleta["cyan"],
                                    ),
                                ),
                                ft.Column(
                                    spacing=1,
                                    tight=True,
                                    expand=1,
                                    controls=[
                                        ft.Text(
                                            nome,
                                            size=13,
                                            weight=ft.FontWeight.W_600,
                                            color=paleta["text_primary"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                        ft.Text(
                                            tipo_c,
                                            size=11,
                                            color=paleta["text_muted"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        ft.Text(
                            formatar_valor_privacidade(saldo_atual, privacidade, sinal_explicito=True),
                            size=13,
                            weight=ft.FontWeight.W_700,
                            color=cor_saldo,
                            max_lines=1,
                            no_wrap=True,
                        ),
                    ],
                ),
            )
        )

    card_lista_contas = ft.Container(
        data="relatorios_mobile_card_saldos_lista",
        bgcolor=paleta["surface"],
        border_radius=18,
        border=borda(1, paleta["outline"]),
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Column(spacing=0, tight=True, controls=linhas_contas),
    )

    conta_obj = next(
        (c for c in contas_validas if str(c.get("id") or "") == conta_ativa_id),
        contas_validas[0],
    )
    kpis = (relatorio_conta or {}).get("kpis") if isinstance(relatorio_conta, dict) else {}
    kpis = kpis if isinstance(kpis, dict) else {}

    saldo_ini = _safe_float(kpis.get("saldo_inicial_periodo", conta_obj.get("saldo_inicial", 0.0)), 0.0)
    entradas = _safe_float(kpis.get("entradas", conta_obj.get("entradas_periodo", 0.0)), 0.0)
    saidas = _safe_float(kpis.get("saidas", conta_obj.get("saidas_periodo", 0.0)), 0.0)
    transf_rec = _safe_float(kpis.get("transferencias_recebidas", 0.0), 0.0)
    transf_env = _safe_float(kpis.get("transferencias_enviadas", 0.0), 0.0)
    transf_liq = transf_rec - transf_env
    saldo_fim = _safe_float(
        kpis.get("saldo_final_periodo", saldo_ini + entradas - saidas + transf_liq)
        if kpis
        else conta_obj.get("saldo_atual", saldo_ini + entradas - saidas),
        0.0,
    )

    def _bloco_passo(rotulo: str, valor_str: str, cor_val: str, *, destaque: bool = False, cols: int = 6) -> ft.Container:
        return ft.Container(
            col={"xs": cols},
            padding=pad(h=11, v=9),
            border_radius=12,
            bgcolor=paleta["tab_active_bg"] if destaque else paleta["surface_subtle"],
            border=borda(1, paleta["tab_active_border"] if destaque else paleta["outline"]),
            content=ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Text(
                        rotulo,
                        size=11,
                        weight=ft.FontWeight.W_700 if destaque else ft.FontWeight.W_500,
                        color=paleta["primary_accent"] if destaque else paleta["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        valor_str,
                        size=13.5 if destaque else 12.5,
                        weight=ft.FontWeight.W_700,
                        color=cor_val,
                        max_lines=1,
                        no_wrap=True,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

    grade_conciliacao = ft.ResponsiveRow(
        columns=12,
        spacing=8,
        run_spacing=8,
        controls=[
            _bloco_passo("Saldo Inicial", formatar_valor_privacidade(saldo_ini, privacidade), paleta["text_primary"]),
            _bloco_passo("+ Entradas", formatar_valor_privacidade(entradas, privacidade, sinal_fixo="+"), paleta["receita"]),
            _bloco_passo("- Saídas", formatar_valor_privacidade(saidas, privacidade, sinal_fixo="-"), paleta["despesa"]),
            _bloco_passo("± Transferências", formatar_valor_privacidade(transf_liq, privacidade, sinal_explicito=True), paleta["info"]),
            _bloco_passo(
                "Saldo Final",
                formatar_valor_privacidade(saldo_fim, privacidade),
                paleta["receita"] if saldo_fim >= -0.005 else paleta["despesa"],
                destaque=True,
                cols=12,
            ),
        ],
    )

    extrato_conta = [
        it for it in ((relatorio_conta or {}).get("lancamentos") or []) if isinstance(it, dict)
    ]
    linhas_extrato: list[ft.Control] = []
    extrato_visivel = extrato_conta[:25]
    for idx_e, it in enumerate(extrato_visivel):
        dt_s = formatar_data_curta_item(it.get("data"))
        desc_s = str(it.get("descricao") or it.get("categoria_nome") or "Movimentação").strip()
        val_s, cor_s = _valor_e_cor_item(paleta, it, privacidade)
        linhas_extrato.append(
            ft.Container(
                padding=pad(h=14, v=10),
                border=borda_bottom(1, paleta["row_divider"]) if idx_e < len(extrato_visivel) - 1 else None,
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Row(
                            spacing=8,
                            expand=1,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Text(dt_s, size=11, color=paleta["text_muted"], width=40, no_wrap=True),
                                ft.Text(
                                    desc_s,
                                    size=12.5,
                                    weight=ft.FontWeight.W_500,
                                    color=paleta["text_primary"],
                                    expand=1,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                        ft.Text(val_s, size=12.5, weight=ft.FontWeight.W_600, color=cor_s, no_wrap=True),
                    ],
                ),
            )
        )

    if not linhas_extrato:
        linhas_extrato.append(
            ft.Container(
                padding=pad(h=16, v=18),
                content=ft.Text(
                    "Nenhuma movimentação registrada nesta conta no período.",
                    size=12,
                    color=paleta["text_muted"],
                    text_align=ft.TextAlign.CENTER,
                ),
            )
        )

    card_conciliacao = ft.Container(
        data="relatorios_card_conciliacao_banco",
        bgcolor=paleta["surface"],
        border_radius=18,
        border=borda(1, paleta["outline"]),
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Column(
            spacing=0,
            tight=True,
            controls=[
                ft.Container(
                    padding=pad(h=14, v=12),
                    border=borda_bottom(1, paleta["row_divider"]),
                    content=ft.Row(
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(
                                ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED,
                                size=17,
                                color=paleta["cyan"],
                            ),
                            ft.Text(
                                f"Conciliação · {conta_obj.get('nome') or 'Conta'}",
                                size=14,
                                weight=ft.FontWeight.W_700,
                                color=paleta["text_primary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=1,
                            ),
                        ],
                    ),
                ),
                ft.Container(padding=pad(all_=14), content=grade_conciliacao),
                ft.Container(
                    padding=pad(h=14, v=8),
                    bgcolor=paleta["date_header_bg"],
                    border=ft.Border(
                        top=ft.BorderSide(1, paleta["row_divider"]),
                        bottom=ft.BorderSide(1, paleta["row_divider"]),
                    ),
                    content=ft.Text(
                        "EXTRATO DA CONTA",
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=paleta["text_muted"],
                    ),
                ),
                ft.Column(spacing=0, tight=True, controls=linhas_extrato),
            ],
        ),
    )

    return ft.Column(
        data="relatorios_visao_saldo_por_banco",
        spacing=12,
        controls=[card_lista_contas, card_conciliacao],
    )


# =============================================================================
# 7. ABA 3 — CARTÕES & PARCELAS MOBILE
# =============================================================================
def construir_aba_cartoes_parcelas_mobile(
    paleta: dict[str, Any],
    *,
    resumo_cartoes: dict[str, Any],
    cartao_selecionado_id: str | None,
    privacidade: bool,
    on_select_cartao: Callable[[str], None],
) -> ft.Column:
    """
    Aba 3 (`Cartões & Parcelas`) Mobile:
      - Card consolidado: Total em Faturas + comparativo Compras à Vista vs
        Compras Parceladas com `ProgressBar` clamped `[0.0, 1.0]`.
      - Lista limpa clicável de cartões e status de fatura.
      - Card de Parcelamentos Ativos com parcela X/Y, valor restante e pote oficial.
    """
    rc = resumo_cartoes if isinstance(resumo_cartoes, dict) else {}
    total_faturas = max(0.0, _safe_float(rc.get("total_faturas", 0.0), 0.0))
    total_avista = max(0.0, _safe_float(rc.get("total_a_vista", 0.0), 0.0))
    total_parcelado = max(0.0, _safe_float(rc.get("total_parcelado", 0.0), 0.0))
    pct_avista = max(0.0, min(100.0, _safe_float(rc.get("pct_a_vista", 0.0), 0.0)))
    pct_parcelado = max(0.0, min(100.0, _safe_float(rc.get("pct_parcelado", 0.0), 0.0)))
    por_cartao = [c for c in (rc.get("por_cartao") or []) if isinstance(c, dict)]
    parcelamentos = [p for p in (rc.get("parcelamentos_ativos") or []) if isinstance(p, dict)]

    # 1) Card consolidado Faturas + À Vista vs Parcelado
    card_resumo = ft.Container(
        data="relatorios_mobile_resumo_cartoes",
        bgcolor=paleta["surface"],
        border_radius=18,
        border=borda(1, paleta["outline"]),
        padding=pad(all_=14),
        content=ft.Column(
            spacing=12,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Column(
                            spacing=2,
                            tight=True,
                            expand=1,
                            controls=[
                                ft.Text(
                                    "Total em Faturas",
                                    size=11.5,
                                    weight=ft.FontWeight.W_600,
                                    color=paleta["text_muted"],
                                ),
                                ft.Text(
                                    f"{len(por_cartao)} cartão(ões) no recorte",
                                    size=11,
                                    color=paleta["text_muted"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                        ft.Text(
                            formatar_valor_privacidade(total_faturas, privacidade),
                            size=16,
                            weight=ft.FontWeight.W_700,
                            color=paleta["amber"],
                            max_lines=1,
                            no_wrap=True,
                        ),
                    ],
                ),
                ft.Container(height=1, bgcolor=paleta["row_divider"]),
                ft.Row(
                    spacing=12,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                    controls=[
                        ft.Column(
                            spacing=4,
                            tight=True,
                            expand=1,
                            controls=[
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Text(
                                            "Compras à Vista",
                                            size=11,
                                            weight=ft.FontWeight.W_600,
                                            color=paleta["text_muted"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                            expand=1,
                                        ),
                                        ft.Text(
                                            f"{pct_avista:.0f}%",
                                            size=11,
                                            weight=ft.FontWeight.W_700,
                                            color=paleta["primary_accent"],
                                            no_wrap=True,
                                        ),
                                    ],
                                ),
                                ft.Text(
                                    formatar_valor_privacidade(total_avista, privacidade),
                                    size=13.5,
                                    weight=ft.FontWeight.W_700,
                                    color=paleta["text_primary"],
                                    max_lines=1,
                                    no_wrap=True,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.ProgressBar(
                                    value=_clamp_progress(pct_avista / 100.0),
                                    color=paleta["primary_accent"],
                                    bgcolor=paleta["surface_alt"],
                                    height=5,
                                    border_radius=3,
                                ),
                            ],
                        ),
                        ft.Column(
                            spacing=4,
                            tight=True,
                            expand=1,
                            controls=[
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Text(
                                            "Compras Parceladas",
                                            size=11,
                                            weight=ft.FontWeight.W_600,
                                            color=paleta["text_muted"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                            expand=1,
                                        ),
                                        ft.Text(
                                            f"{pct_parcelado:.0f}%",
                                            size=11,
                                            weight=ft.FontWeight.W_700,
                                            color=paleta["amber"],
                                            no_wrap=True,
                                        ),
                                    ],
                                ),
                                ft.Text(
                                    formatar_valor_privacidade(total_parcelado, privacidade),
                                    size=13.5,
                                    weight=ft.FontWeight.W_700,
                                    color=paleta["text_primary"],
                                    max_lines=1,
                                    no_wrap=True,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.ProgressBar(
                                    value=_clamp_progress(pct_parcelado / 100.0),
                                    color=paleta["amber"],
                                    bgcolor=paleta["surface_alt"],
                                    height=5,
                                    border_radius=3,
                                ),
                            ],
                        ),
                    ],
                ),
            ],
        ),
    )

    blocos: list[ft.Control] = [card_resumo]

    # 2) Lista clicável de Cartões & Faturas
    if por_cartao:
        linhas_cartoes: list[ft.Control] = []
        tot_cartoes = len(por_cartao)
        sel_id = str(cartao_selecionado_id or "").strip()
        for idx_c, c in enumerate(por_cartao):
            cid = str(c.get("cartao_id") or c.get("id") or "").strip()
            nome = str(c.get("nome") or c.get("cartao_nome") or "Cartão").strip()
            bandeira = str(c.get("bandeira") or "Crédito").strip().title()
            total_c = _safe_float(c.get("total", c.get("total_fatura", 0.0)), 0.0)
            status_fat = str(c.get("status_fatura") or "Aberta").strip()
            eh_paga = status_fat.lower() == "paga"
            ativo = bool(cid and cid == sel_id)

            linhas_cartoes.append(
                ft.Container(
                    data=f"relatorios_cartao_card_{cid}",
                    padding=pad(h=14, v=12),
                    bgcolor=paleta["tab_active_bg"] if ativo else paleta["surface"],
                    border=borda_bottom(1, paleta["row_divider"]) if idx_c < tot_cartoes - 1 else None,
                    ink=bool(cid),
                    on_click=(lambda _, _cid=cid: on_select_cartao(_cid)) if cid else None,
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Row(
                                spacing=10,
                                expand=1,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Icon(
                                        ft.Icons.CREDIT_CARD_ROUNDED,
                                        size=18,
                                        color=paleta["amber"],
                                    ),
                                    ft.Column(
                                        spacing=1,
                                        tight=True,
                                        expand=1,
                                        controls=[
                                            ft.Text(
                                                nome,
                                                size=13,
                                                weight=ft.FontWeight.W_600,
                                                color=paleta["text_primary"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            ft.Text(
                                                bandeira,
                                                size=11,
                                                color=paleta["text_muted"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Row(
                                spacing=8,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    _pill_compacta(
                                        status_fat,
                                        paleta["badge_pago_bg"] if eh_paga else paleta["badge_pendente_bg"],
                                        paleta["badge_pago_txt"] if eh_paga else paleta["badge_pendente_txt"],
                                        paleta["badge_pago_border"] if eh_paga else paleta["badge_pendente_border"],
                                    ),
                                    ft.Text(
                                        formatar_valor_privacidade(total_c, privacidade),
                                        size=13,
                                        weight=ft.FontWeight.W_700,
                                        color=paleta["text_primary"],
                                        max_lines=1,
                                        no_wrap=True,
                                    ),
                                ],
                            ),
                        ],
                    ),
                )
            )

        blocos.append(
            ft.Container(
                data="relatorios_mobile_lista_cartoes",
                bgcolor=paleta["surface"],
                border_radius=18,
                border=borda(1, paleta["outline"]),
                clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                content=ft.Column(spacing=0, tight=True, controls=linhas_cartoes),
            )
        )

    # 3) Card de Parcelamentos Ativos
    linhas_parc: list[ft.Control] = []
    tot_parc = len(parcelamentos)
    for idx_p, p in enumerate(parcelamentos):
        desc = str(p.get("descricao") or p.get("categoria_nome") or "Compra parcelada").strip()
        cartao_n = str(p.get("cartao_nome") or "Cartão").strip()
        try:
            p_at = max(1, int(p.get("parcela_atual") or 1))
        except (TypeError, ValueError):
            p_at = 1
        try:
            p_tot = max(1, int(p.get("total_parcelas") or 1))
        except (TypeError, ValueError):
            p_tot = 1
        val_p = abs(_safe_float(p.get("valor_parcela", p.get("valor", 0.0)), 0.0))
        rest_val = max(0.0, _safe_float(p.get("valor_restante_estimado", 0.0), 0.0))
        try:
            rest_qtd = max(0, int(p.get("parcelas_restantes", max(0, p_tot - p_at)) or 0))
        except (TypeError, ValueError):
            rest_qtd = max(0, p_tot - p_at)

        sub_parc = (
            f"Parcela {p_at}/{p_tot} · Restam {rest_qtd}x ({formatar_valor_privacidade(rest_val, privacidade)})"
            if rest_qtd > 0
            else f"Parcela {p_at}/{p_tot} · Última parcela"
        )

        pote_pos, pote_nome = _resolver_pote_item(p)
        controles_parc: list[ft.Control] = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Text(
                        f"{desc} · {cartao_n}",
                        size=13,
                        weight=ft.FontWeight.W_600,
                        color=paleta["text_primary"],
                        expand=1,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        formatar_valor_privacidade(val_p, privacidade, sinal_fixo="-"),
                        size=13,
                        weight=ft.FontWeight.W_700,
                        color=paleta["despesa"],
                        max_lines=1,
                        no_wrap=True,
                    ),
                ],
            ),
            ft.Text(
                sub_parc,
                size=11.5,
                color=paleta["text_muted"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
        ]
        if pote_pos is not None or pote_nome:
            cor_pote = TT.cor_pote_adaptativa(
                posicao=pote_pos,
                nome=pote_nome or None,
                cor_salva=p.get("pote_cor"),
                is_dark=bool(paleta["is_dark"]),
            )
            bg_p = T.blend_hex(paleta["surface"], cor_pote, 0.16 if paleta["is_dark"] else 0.11)
            bd_p = T.blend_hex(paleta["surface"], cor_pote, 0.38 if paleta["is_dark"] else 0.30)
            controles_parc.append(
                ft.Row(
                    spacing=6,
                    tight=True,
                    controls=[_pill_compacta(pote_nome, bg_p, cor_pote, bd_p)],
                )
            )

        linhas_parc.append(
            ft.Container(
                padding=pad(h=14, v=11),
                border=borda_bottom(1, paleta["row_divider"]) if idx_p < tot_parc - 1 else None,
                content=ft.Column(spacing=4, tight=True, controls=controles_parc),
            )
        )

    if not linhas_parc:
        linhas_parc.append(
            ft.Container(
                padding=pad(h=16, v=22),
                content=ft.Text(
                    "Nenhum parcelamento ativo encontrado neste recorte.",
                    size=12,
                    color=paleta["text_muted"],
                    text_align=ft.TextAlign.CENTER,
                ),
            )
        )

    card_parcelas = ft.Container(
        data="relatorios_card_parcelamentos",
        bgcolor=paleta["surface"],
        border_radius=18,
        border=borda(1, paleta["outline"]),
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Column(
            spacing=0,
            tight=True,
            controls=[
                ft.Container(
                    padding=pad(h=14, v=12),
                    border=borda_bottom(1, paleta["row_divider"]),
                    content=ft.Row(
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(
                                ft.Icons.CREDIT_SCORE_ROUNDED,
                                size=17,
                                color=paleta["amber"],
                            ),
                            ft.Text(
                                "Parcelamentos Ativos",
                                size=14,
                                weight=ft.FontWeight.W_700,
                                color=paleta["text_primary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=1,
                            ),
                        ],
                    ),
                ),
                ft.Column(spacing=0, tight=True, controls=linhas_parc),
            ],
        ),
    )

    blocos.append(card_parcelas)
    return ft.Column(
        data="relatorios_visao_cartoes_parcelas",
        spacing=12,
        controls=blocos,
    )


# =============================================================================
# 8. BARRA DE AÇÕES EM LOTE CONDICIONAL (SEM COLIDIR COM O FAB `+`)
# =============================================================================
def construir_barra_lote_mobile(
    paleta: dict[str, Any],
    *,
    quantidade: int,
    soma_liquida: float,
    privacidade: bool,
    on_marcar_pago: Callable,
    on_excluir_lote: Callable,
    on_alterar_pote: Callable | None = None,
    on_limpar_selecao: Callable | None = None,
) -> ft.Container:
    """
    Barra compacta de ações em lote para Mobile, posicionada com folga (`bottom=42`)
    para não colidir com o botão `+` central (`CENTER_DOCKED`) da Bottom Nav.
    Visível SOMENTE quando `quantidade >= 1`.
    """
    qtd = max(0, int(_safe_float(quantidade, 0)))
    visivel = qtd >= 1
    soma = _safe_float(soma_liquida, 0.0)
    cor_soma = paleta["receita"] if soma >= -0.005 else paleta["despesa"]
    soma_str = formatar_valor_privacidade(soma, privacidade, sinal_explicito=True)
    is_dark = bool(paleta["is_dark"])

    badge_qtd = ft.Container(
        width=22,
        height=22,
        border_radius=11,
        bgcolor=paleta["primary_active_bg"],
        alignment=ft.Alignment(0, 0),
        content=ft.Text(
            str(qtd),
            size=11,
            weight=ft.FontWeight.W_700,
            color=paleta["primary_active_txt"],
            no_wrap=True,
        ),
    )

    btn_fechar = ft.Container(
        data="relatorios_bulk_btn_fechar",
        width=28,
        height=28,
        border_radius=14,
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Limpar seleção",
        on_click=(lambda _: on_limpar_selecao()) if callable(on_limpar_selecao) else None,
        content=ft.Icon(ft.Icons.CLOSE_ROUNDED, size=16, color=paleta["text_muted"]),
    )

    botoes_acoes: list[ft.Control] = [
        ft.Container(
            data="relatorios_bulk_btn_pago",
            expand=1,
            height=36,
            border_radius=12,
            bgcolor=paleta["primary_active_bg"],
            ink=True,
            on_click=lambda _: on_marcar_pago(),
            content=ft.Row(
                height=36,
                spacing=5,
                alignment=ft.MainAxisAlignment.CENTER,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED,
                        size=15,
                        color=paleta["primary_active_txt"],
                    ),
                    ft.Text(
                        "Pagar",
                        size=11.5,
                        weight=ft.FontWeight.W_700,
                        color=paleta["primary_active_txt"],
                        no_wrap=True,
                    ),
                ],
            ),
        )
    ]

    if callable(on_alterar_pote):
        botoes_acoes.append(
            ft.Container(
                data="relatorios_bulk_btn_pote",
                expand=1,
                height=36,
                border_radius=12,
                bgcolor=paleta["surface"],
                border=borda(1, paleta["outline"]),
                ink=True,
                on_click=lambda _: on_alterar_pote(),
                content=ft.Row(
                    height=36,
                    spacing=5,
                    alignment=ft.MainAxisAlignment.CENTER,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(
                            ft.Icons.WORKSPACES_OUTLINED,
                            size=15,
                            color=paleta["primary_accent"],
                        ),
                        ft.Text(
                            "Pote",
                            size=11.5,
                            weight=ft.FontWeight.W_600,
                            color=paleta["text_primary"],
                            no_wrap=True,
                        ),
                    ],
                ),
            )
        )

    botoes_acoes.append(
        ft.Container(
            data="relatorios_bulk_btn_excluir",
            expand=1,
            height=36,
            border_radius=12,
            bgcolor=T.blend_hex(paleta["surface"], paleta["despesa_strong"], 0.16 if is_dark else 0.08),
            border=borda(
                1,
                T.blend_hex(paleta["surface"], paleta["despesa_strong"], 0.42 if is_dark else 0.30),
            ),
            ink=True,
            on_click=lambda _: on_excluir_lote(),
            content=ft.Row(
                height=36,
                spacing=5,
                alignment=ft.MainAxisAlignment.CENTER,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        ft.Icons.DELETE_OUTLINE_ROUNDED,
                        size=15,
                        color=paleta["despesa"],
                    ),
                    ft.Text(
                        "Excluir",
                        size=11.5,
                        weight=ft.FontWeight.W_600,
                        color=paleta["despesa"],
                        no_wrap=True,
                    ),
                ],
            ),
        )
    )

    pill = ft.Container(
        padding=pad(h=12, v=10),
        border_radius=16,
        bgcolor=paleta["bulk_bg"],
        border=borda(1, paleta["bulk_border"]),
        shadow=paleta["bulk_shadow"],
        content=ft.Column(
            spacing=8,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Row(
                            spacing=8,
                            expand=1,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                badge_qtd,
                                ft.Text(
                                    f"{qtd} selecionado(s) ·",
                                    size=11.5,
                                    weight=ft.FontWeight.W_500,
                                    color=paleta["text_primary"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    soma_str,
                                    size=12,
                                    weight=ft.FontWeight.W_700,
                                    color=cor_soma,
                                    max_lines=1,
                                    no_wrap=True,
                                ),
                            ],
                        ),
                        btn_fechar,
                    ],
                ),
                ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=botoes_acoes,
                ),
            ],
        ),
    )

    return ft.Container(
        data="relatorios_floating_bulk_bar",
        visible=visivel,
        left=12,
        right=12,
        bottom=42,
        content=pill,
    )


# =============================================================================
# 9. BOTTOM SHEET DE EXPORTAÇÃO MOBILE (CSV EXCEL / PDF)
# =============================================================================
def abrir_bottom_sheet_exportar_mobile(
    page: ft.Page,
    paleta: dict[str, Any],
    *,
    qtd_itens: int,
    on_export_csv: Callable,
    on_export_pdf: Callable,
) -> ft.BottomSheet:
    """Abre BottomSheet mobile de exportação do recorte filtrado (CSV Excel ou PDF)."""
    sheet_ref: list[ft.BottomSheet | None] = [None]
    is_dark = bool(paleta["is_dark"])
    qtd = max(0, int(_safe_float(qtd_itens, 0)))

    def _fechar() -> None:
        T.fechar_dialogo(page, sheet_ref[0])

    def _opcao(
        *,
        data_id: str,
        icone,
        cor_icone: str,
        titulo: str,
        subtitulo: str,
        handler: Callable,
    ) -> ft.Container:
        return ft.Container(
            data=data_id,
            padding=pad(h=12, v=12),
            border_radius=14,
            bgcolor=paleta["surface_subtle"],
            border=borda(1, paleta["outline"]),
            ink=True,
            on_click=lambda _: (_fechar(), handler()),
            content=ft.Row(
                spacing=12,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        width=38,
                        height=38,
                        border_radius=10,
                        bgcolor=T.blend_hex(
                            paleta["surface_subtle"],
                            cor_icone,
                            0.16 if is_dark else 0.12,
                        ),
                        alignment=ft.Alignment(0, 0),
                        content=ft.Icon(icone, size=20, color=cor_icone),
                    ),
                    ft.Column(
                        spacing=2,
                        tight=True,
                        expand=1,
                        controls=[
                            ft.Text(
                                titulo,
                                size=13,
                                weight=ft.FontWeight.W_600,
                                color=paleta["text_primary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                subtitulo,
                                size=11.5,
                                color=paleta["text_muted"],
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                    ),
                    ft.Icon(
                        ft.Icons.CHEVRON_RIGHT_ROUNDED,
                        size=18,
                        color=paleta["text_muted"],
                    ),
                ],
            ),
        )

    sheet = ft.BottomSheet(
        bgcolor=paleta["surface"],
        scrollable=True,
        show_drag_handle=True,
        content=ft.Container(
            padding=pad(left=18, right=18, top=6, bottom=24),
            content=ft.Column(
                spacing=12,
                tight=True,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Column(
                                spacing=2,
                                tight=True,
                                expand=1,
                                controls=[
                                    ft.Text(
                                        "Exportar Relatório",
                                        size=16,
                                        weight=ft.FontWeight.W_700,
                                        color=paleta["text_primary"],
                                    ),
                                    ft.Text(
                                        f"{qtd} lançamentos no recorte filtrado atual",
                                        size=12,
                                        color=paleta["text_muted"],
                                    ),
                                ],
                            ),
                            ft.IconButton(
                                ft.Icons.CLOSE_ROUNDED,
                                icon_size=20,
                                icon_color=paleta["text_muted"],
                                on_click=lambda _: _fechar(),
                            ),
                        ],
                    ),
                    _opcao(
                        data_id="relatorios_export_opt_csv",
                        icone=ft.Icons.TABLE_VIEW_ROUNDED,
                        cor_icone=paleta["primary_accent"],
                        titulo="Planilha Excel (CSV)",
                        subtitulo="Arquivo CSV UTF-8 com separador brasileiro, pronto para Excel e Sheets",
                        handler=on_export_csv,
                    ),
                    _opcao(
                        data_id="relatorios_export_opt_pdf",
                        icone=ft.Icons.PICTURE_AS_PDF_ROUNDED,
                        cor_icone=paleta["despesa"],
                        titulo="Relatório PDF",
                        subtitulo="Documento consolidado com resumo do período e extrato detalhado",
                        handler=on_export_pdf,
                    ),
                ],
            ),
        ),
    )
    sheet_ref[0] = sheet
    T.abrir_dialogo(page, sheet)
    return sheet
