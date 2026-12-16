"""
=============================================================================
DemBase v3 — tests/test_kpi_subtle_gradient.py  (Flet 1.0.1)
Suíte automatizada do degradê vertical ultra-suave 100% opaco no topo dos
cards KPI (sem vazamento de sombra nem fundo):
  1. Helpers `core.theme.blend_hex` e `core.theme.build_kpi_subtle_gradient`:
     - Todas as cores do gradiente são 100% opacas (`#RRGGBB`, 7 caracteres,
       sem canal alpha, sem `,opacidade`, sem hex de 8 dígitos);
     - `stops=[0.0, 0.36, 1.0]` (termina bem acima dos números principais);
     - Mistura ultra suave (`ratio <= 0.06`: 0.055 no Light sobre `#FFFFFF`,
       0.05 no Dark sobre `#141B26`, estritamente mais fraco que Contas e DemBoxes).
  2. Mapeamento exato de acentos, preservação de bordas/sombras/valores/cliques
     em todas as 3 telas (Desktop & Mobile, Light & Dark):
     - Início (`desktop_kpi_strip.py` + `home_mobile_cards.py`)
     - DemBoxes (`demboxes_desktop.py` + `demboxes_mobile.py`)
     - Contas & Cartões (`contas_cartoes_view.py` + `contas_cartoes_mobile.py`)
  3. Travas anti-regressão:
     - Cards de Contas Bancárias e DemBoxes individuais preservam seus degradês;
     - `Livre para gastar` preserva borda verde sutil, cálculo e `Com pendentes:`.
  4. Validador recursivo Anti-Gray-Box nas 3 telas (Desktop & Mobile, Light & Dark,
     incluindo estados extremos saldo == 0, < 0, > 0 e loading).
=============================================================================
"""
from __future__ import annotations

from datetime import date
import math
import re
from typing import Any

import flet as ft
import pytest

from core import card_styles as cs
from core import demboxes_mobile_logic as dml
from core import theme as T
from core import theme_tokens as TT
from views import contas_cartoes_view as ccv
from views.widgets import demboxes_desktop as dd
from views.widgets import demboxes_mobile as dm
from views.widgets import desktop_kpi_strip as dks
from views.widgets import home_mobile_cards as hmc


_HEX6_RE = re.compile(r"^#[0-9A-F]{6}$")
_HEX8_RE = re.compile(r"^#[0-9a-fA-F]{8}$")


# =============================================================================
# HELPERS DE INSPEÇÃO E VALIDADOR RECURSIVO ANTI-GRAY-BOX (FLET 1.0.1)
# =============================================================================
def _assert_opaque_hex6(color_str: Any, label: str = "") -> str:
    """Valida que a cor é um hex sólido 100% opaco '#RRGGBB' (7 chars, sem alpha)."""
    assert isinstance(color_str, str), f"[{label}] Cor deve ser str, obtido {type(color_str)}"
    s = color_str.strip().upper()
    assert "," not in s, f"[{label}] Proibida transparência ',alpha' no degradê KPI: {color_str}"
    assert not _HEX8_RE.match(s), f"[{label}] Proibido hex de 8 dígitos: {color_str}"
    assert "TRANSPARENT" not in s, f"[{label}] Proibida cor transparente no degradê KPI: {color_str}"
    assert len(s) == 7 and _HEX6_RE.match(s), (
        f"[{label}] Cor deve ser hex 100% opaco '#RRGGBB' (7 chars), obtido: {color_str!r}"
    )
    return s


def _parse_opacity_color(color_str: str) -> tuple[str, float]:
    """Extrai (hex_upper, alpha) de uma string oficial Flet 1.0.1 '#RRGGBB,0.xxx'."""
    assert isinstance(color_str, str) and "," in color_str
    cor, alpha_s = color_str.split(",", 1)
    return cor.strip().upper(), float(alpha_s.strip())


def _iter_controls(ctrl: Any):
    if ctrl is None:
        return
    yield ctrl
    if hasattr(ctrl, "controls") and isinstance(ctrl.controls, list):
        for c in ctrl.controls:
            yield from _iter_controls(c)
    for attr in ("content", "leading", "trailing", "title", "subtitle"):
        sub = getattr(ctrl, attr, None)
        if isinstance(sub, ft.Control):
            yield from _iter_controls(sub)


def _encontrar_por_data(root: Any, data_id: str) -> Any | None:
    for c in _iter_controls(root):
        if getattr(c, "data", None) == data_id:
            return c
    return None


def _extrair_textos(root: Any) -> list[str]:
    textos: list[str] = []
    for c in _iter_controls(root):
        if isinstance(c, ft.Text) and c.value is not None:
            textos.append(str(c.value))
    return textos


def _assert_kpi_gradient(
    container: ft.Container,
    *,
    expected_accent_hex: str,
    is_dark: bool,
    label: str,
) -> None:
    grad = getattr(container, "gradient", None)
    assert isinstance(grad, ft.LinearGradient), f"[{label}] KPI deve possuir ft.LinearGradient!"
    assert grad.begin == ft.Alignment.TOP_CENTER, f"[{label}] begin deve ser TOP_CENTER"
    assert grad.end == ft.Alignment.BOTTOM_CENTER, f"[{label}] end deve ser BOTTOM_CENTER"
    assert grad.stops == [0.0, 0.36, 1.0], f"[{label}] stops esperados [0.0, 0.36, 1.0], obtido {grad.stops}"
    assert isinstance(grad.colors, list) and len(grad.colors) == 3, f"[{label}] gradient deve ter 3 cores"

    # Todas as 3 cores precisam ser 100% opacas (#RRGGBB, 7 caracteres, zero vazamento de sombra)
    c0 = _assert_opaque_hex6(grad.colors[0], f"{label}:top")
    c1 = _assert_opaque_hex6(grad.colors[1], f"{label}:mid")
    c2 = _assert_opaque_hex6(grad.colors[2], f"{label}:bot")

    expected_surface = "#141B26" if is_dark else "#FFFFFF"
    expected_ratio = T.KPI_GRADIENT_RATIO_DARK if is_dark else T.KPI_GRADIENT_RATIO_LIGHT
    expected_top = T.blend_hex(expected_surface, expected_accent_hex, expected_ratio)

    assert c0 == expected_top, f"[{label}] cor topo esperada {expected_top}, obtida {c0}"
    assert c1 == expected_surface, f"[{label}] cor do meio deve ser {expected_surface}"
    assert c2 == expected_surface, f"[{label}] cor da base deve ser {expected_surface}"

    # Container preserva fundo sólido, borda e border_radius
    assert getattr(container, "bgcolor", None) is not None, f"[{label}] bgcolor sólido deve ser preservado"
    assert getattr(container, "border", None) is not None, f"[{label}] border deve ser preservada"
    assert getattr(container, "border_radius", None) is not None, f"[{label}] border_radius deve ser preservado"


def _auditar_anti_gray_box(
    root: ft.Control,
    caminho: str = "root",
    *,
    dentro_scroll_vertical: bool = False,
) -> None:
    """Validador recursivo estrito das 5 regras Anti-Gray-Box de regras_dembase.md."""
    assert root is not None, f"Controle None encontrado em {caminho}"
    tipo = type(root).__name__
    caminho_atual = f"{caminho}/{tipo}"

    for attr in ("width", "height", "spacing", "run_spacing"):
        val = getattr(root, attr, None)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            assert math.isfinite(val) and val >= 0, (
                f"[Anti-Gray-Box #4] {caminho_atual}.{attr}={val!r} inválido"
            )

    if isinstance(root, ft.ProgressBar) and root.value is not None:
        v = float(root.value)
        assert math.isfinite(v) and 0.0 <= v <= 1.0, (
            f"[Anti-Gray-Box #4] ProgressBar fora de [0,1] em {caminho_atual}: {v}"
        )

    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        assert isinstance(exp, int) and exp >= 1, (
            f"[Anti-Gray-Box #3] expand={exp!r} inválido em {caminho_atual}"
        )

    for attr in ("bgcolor", "color"):
        c_val = getattr(root, attr, None)
        if isinstance(c_val, str):
            assert not _HEX8_RE.match(c_val.strip()), (
                f"[Anti-Gray-Box #5] Hex de 8 dígitos proibido em {caminho_atual}.{attr}: {c_val}"
            )
    grad = getattr(root, "gradient", None)
    if isinstance(grad, ft.LinearGradient):
        for g_cor in (grad.colors or []):
            if isinstance(g_cor, str):
                assert not _HEX8_RE.match(g_cor.strip()), (
                    f"[Anti-Gray-Box #5] Hex de 8 dígitos em gradiente {caminho_atual}: {g_cor}"
                )

    eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
    scroll_mode = getattr(root, "scroll", None)
    eh_col_scroll = isinstance(root, ft.Column) and scroll_mode is not None

    if hasattr(root, "controls") and isinstance(root.controls, list):
        for idx, filho in enumerate(root.controls):
            assert filho is not None, f"[Anti-Gray-Box #5] None em controls[{idx}] de {caminho_atual}"
            f_exp = getattr(filho, "expand", None)
            if eh_wrap:
                assert not f_exp, (
                    f"[Anti-Gray-Box #1] Filho {type(filho).__name__} com expand={f_exp!r} "
                    f"dentro de {tipo}(wrap=True) em {caminho_atual}[{idx}]"
                )
            if eh_col_scroll or dentro_scroll_vertical:
                if isinstance(root, ft.Column) and f_exp:
                    raise AssertionError(
                        f"[Anti-Gray-Box #2] Filho {type(filho).__name__} com expand={f_exp!r} "
                        f"em Column sob scroll vertical em {caminho_atual}[{idx}]"
                    )
                if isinstance(filho, (ft.ListView, ft.GridView)):
                    fh = getattr(filho, "height", None)
                    assert isinstance(fh, (int, float)) and fh > 0, (
                        f"[Anti-Gray-Box #2] {type(filho).__name__} sem height finito sob scroll em {caminho_atual}[{idx}]"
                    )
            _auditar_anti_gray_box(
                filho,
                f"{caminho_atual}[{idx}]",
                dentro_scroll_vertical=(eh_col_scroll or dentro_scroll_vertical),
            )

    for attr_single in ("content", "leading", "trailing", "title", "subtitle"):
        sub = getattr(root, attr_single, None)
        if isinstance(sub, ft.Control):
            _auditar_anti_gray_box(
                sub,
                f"{caminho_atual}.{attr_single}",
                dentro_scroll_vertical=dentro_scroll_vertical,
            )


# =============================================================================
# 1. TESTES DO `blend_hex` E DO HELPER CENTRALIZADO `build_kpi_subtle_gradient`
# =============================================================================
def test_blend_hex_calculo_rgb_exato_e_100_porcento_opaco():
    # Light: 5.5% de #059669 sobre #FFFFFF -> branco levemente mentolado sólido
    # R: round(255 * 0.945 + 5 * 0.055) = round(241.25) = 241 (0xF1)
    # G: round(255 * 0.945 + 150 * 0.055) = round(249.225) = 249 (0xF9)
    # B: round(255 * 0.945 + 105 * 0.055) = round(246.75) = 247 (0xF7)
    res_light = T.blend_hex("#FFFFFF", "#059669", 0.055)
    assert res_light == "#F1F9F7"
    _assert_opaque_hex6(res_light, "blend_hex_light")

    # Dark: 5% de #10B981 sobre #141B26 -> escuro levemente esmeralda sólido
    # R: round(20 * 0.95 + 16 * 0.05) = 20 (0x14)
    # G: round(27 * 0.95 + 185 * 0.05) = round(34.9) = 35 (0x23)
    # B: round(38 * 0.95 + 129 * 0.05) = round(42.55) = 43 (0x2B)
    res_dark = T.blend_hex("#141B26", "#10B981", 0.05)
    assert res_dark == "#14232B"
    _assert_opaque_hex6(res_dark, "blend_hex_dark")

    # Extremos e clamping
    assert T.blend_hex("#FFFFFF", "#000000", 0.0) == "#FFFFFF"
    assert T.blend_hex("#FFFFFF", "#000000", 1.0) == "#000000"
    assert T.blend_hex("#FFFFFF", "#059669", -0.5) == "#FFFFFF"
    assert T.blend_hex("#FFFFFF", "#059669", 2.0) == "#059669"
    # Re-export em theme_tokens
    assert TT.blend_hex("#FFFFFF", "#059669", 0.055) == "#F1F9F7"


@pytest.mark.parametrize(
    "is_dark,accent,expected_surface,expected_ratio",
    [
        (False, "#059669", "#FFFFFF", 0.055),
        (False, "#DC2626", "#FFFFFF", 0.055),
        (False, "#D97706", "#FFFFFF", 0.055),
        (False, "#7C3AED", "#FFFFFF", 0.055),
        (False, "#0D9488", "#FFFFFF", 0.055),
        (False, "#2563EB", "#FFFFFF", 0.055),
        (True, "#10B981", "#141B26", 0.05),
        (True, "#EF4444", "#141B26", 0.05),
        (True, "#F59E0B", "#141B26", 0.05),
        (True, "#8B5CF6", "#141B26", 0.05),
        (True, "#14B8A6", "#141B26", 0.05),
        (True, "#3B82F6", "#141B26", 0.05),
    ],
)
def test_build_kpi_subtle_gradient_opaco_stops_curtos_e_ultra_suave(
    is_dark, accent, expected_surface, expected_ratio
):
    assert 0.0 < T.KPI_GRADIENT_RATIO_LIGHT <= 0.06
    assert 0.0 < T.KPI_GRADIENT_RATIO_DARK <= 0.06

    grad = T.build_kpi_subtle_gradient(accent, is_dark)
    assert isinstance(grad, ft.LinearGradient)
    assert grad.begin == ft.Alignment.TOP_CENTER
    assert grad.end == ft.Alignment.BOTTOM_CENTER
    assert grad.stops == [0.0, 0.36, 1.0]
    assert len(grad.colors) == 3

    for idx, c in enumerate(grad.colors):
        _assert_opaque_hex6(c, f"grad_color[{idx}]")

    assert grad.colors[0] == T.blend_hex(expected_surface, accent, expected_ratio)
    assert grad.colors[1] == expected_surface
    assert grad.colors[2] == expected_surface

    # Re-export em core.theme_tokens deve produzir exatamente o mesmo gradiente
    grad_re = TT.build_kpi_subtle_gradient(accent, is_dark)
    assert grad_re.colors == grad.colors
    assert grad_re.stops == grad.stops


def test_kpi_gradient_estritamente_mais_fraco_que_contas_e_demboxes():
    """
    Regra de Intensidade: a razão de mistura dos KPIs (5.5% Light / 5.0% Dark)
    é estritamente menor que a opacidade aplicada nos cards de Contas Bancárias
    e DemBoxes (Desktop e Mobile).
    """
    conta_light = cs.get_account_card_style("Itaú", is_dark=False)
    _, alpha_conta_light = _parse_opacity_color(conta_light["gradient_colors"][0])
    alpha_dembox_desk_light = float(dd._obter_paleta_desktop(is_dark=False)["card_tint_alpha"])
    alpha_dembox_mob_light = float(dm._obter_paleta_demboxes(is_dark=False)["card_tint_alpha"])

    assert T.KPI_GRADIENT_RATIO_LIGHT <= 0.06
    assert T.KPI_GRADIENT_RATIO_LIGHT < alpha_conta_light
    assert T.KPI_GRADIENT_RATIO_LIGHT < alpha_dembox_desk_light
    assert T.KPI_GRADIENT_RATIO_LIGHT < alpha_dembox_mob_light

    conta_dark = cs.get_account_card_style("Itaú", is_dark=True)
    _, alpha_conta_dark = _parse_opacity_color(conta_dark["gradient_colors"][0])
    alpha_dembox_desk_dark = float(dd._obter_paleta_desktop(is_dark=True)["card_tint_alpha"])
    alpha_dembox_mob_dark = float(dm._obter_paleta_demboxes(is_dark=True)["card_tint_alpha"])

    assert T.KPI_GRADIENT_RATIO_DARK <= 0.06
    assert T.KPI_GRADIENT_RATIO_DARK < alpha_conta_dark
    assert T.KPI_GRADIENT_RATIO_DARK < alpha_dembox_desk_dark
    assert T.KPI_GRADIENT_RATIO_DARK < alpha_dembox_mob_dark


def test_build_kpi_subtle_gradient_sanitiza_entrada_com_opacidade_ou_vazia():
    g_strip = T.build_kpi_subtle_gradient("#059669,0.5", is_dark=False)
    assert _assert_opaque_hex6(g_strip.colors[0], "strip") == T.blend_hex(
        "#FFFFFF", "#059669", T.KPI_GRADIENT_RATIO_LIGHT
    )

    g_empty_dark = T.build_kpi_subtle_gradient("", is_dark=True)
    assert _assert_opaque_hex6(g_empty_dark.colors[0], "empty_dark") == T.blend_hex(
        "#141B26", "#10B981", T.KPI_GRADIENT_RATIO_DARK
    )


# =============================================================================
# 2. TELA INÍCIO — DESKTOP & MOBILE (LIGHT & DARK)
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False])
def test_inicio_desktop_4_kpis_gradiente_opaco_borda_valores_e_cliques(is_dark):
    cliques: list[str] = []
    strip = dks.build_desktop_kpi_strip(
        livre_gastar=1250.40,
        livre_projetado_mes=980.10,
        receitas=5200.00,
        qtd_entradas=4,
        despesas=3100.50,
        qtd_despesas=18,
        faturas_abertas=849.10,
        qtd_cartoes=3,
        is_dark=is_dark,
        on_click_livre=lambda _: cliques.append("livre"),
        on_click_receitas=lambda _: cliques.append("receitas"),
        on_click_despesas=lambda _: cliques.append("despesas"),
        on_click_faturas=lambda _: cliques.append("faturas"),
    )
    assert isinstance(strip, ft.ResponsiveRow)
    assert len(strip.controls) == 4

    esperados = [
        ("Livre para gastar", "#10B981" if is_dark else "#059669"),
        ("Receitas", "#10B981" if is_dark else "#059669"),
        ("Despesas", "#EF4444" if is_dark else "#DC2626"),
        ("Faturas Abertas", "#F59E0B" if is_dark else "#D97706"),
    ]
    for card, (titulo_esp, accent_esp) in zip(strip.controls, esperados):
        _assert_kpi_gradient(card, expected_accent_hex=accent_esp, is_dark=is_dark, label=f"inicio_desk:{titulo_esp}")
        textos = " | ".join(_extrair_textos(card))
        assert titulo_esp in textos
        assert callable(card.on_click)
        card.on_click(None)
        if not is_dark:
            assert card.shadow is not None, f"[{titulo_esp}] sombra Light preservada"

    # Trava anti-regressão: borda verde sutil do Livre para gastar + 'Com pendentes:'
    kpi_livre = strip.controls[0]
    borda_livre_cor = kpi_livre.border.top.color
    assert "#10B981" in borda_livre_cor.upper() or "#059669" in borda_livre_cor.upper()
    assert "Com pendentes:" in " | ".join(_extrair_textos(kpi_livre))
    assert cliques == ["livre", "receitas", "despesas", "faturas"]

    _auditar_anti_gray_box(strip, f"inicio_desktop[dark={is_dark}]")


@pytest.mark.parametrize("is_dark", [True, False])
def test_inicio_mobile_4_kpis_gradiente_opaco_borda_valores_e_privacidade(is_dark):
    tokens = T.get_desktop_tokens(is_dark)
    cliques: list[str] = []
    ctx = {
        "livre_real_hoje": 1420.00,
        "livre_projetado_mes": 1100.00,
        "receitas": 6000.00,
        "despesas": 3480.00,
        "faturas": 1100.00,
        "privacidade_oculta": False,
        "carregando": False,
        "on_tap_livre": lambda _: cliques.append("livre"),
        "on_tap_entradas": lambda _: cliques.append("entradas"),
        "on_tap_saidas": lambda _: cliques.append("saidas"),
        "on_tap_faturas": lambda _: cliques.append("faturas"),
    }
    col = hmc.construir_card_hero_e_resumo(ctx, tokens)
    assert isinstance(col, ft.Column) and len(col.controls) == 2

    card_hero = col.controls[0]
    faixa_mini = col.controls[1]
    assert card_hero.data == "mobile_card_hero_livre_gastar"
    assert isinstance(faixa_mini, ft.Row) and len(faixa_mini.controls) == 3

    _assert_kpi_gradient(
        card_hero,
        expected_accent_hex="#10B981" if is_dark else "#059669",
        is_dark=is_dark,
        label="inicio_mob:Livre para gastar",
    )
    assert "Com pendentes:" in " | ".join(_extrair_textos(card_hero))
    borda_hero_cor = card_hero.border.top.color
    assert "#10B981" in borda_hero_cor.upper() or "#059669" in borda_hero_cor.upper()

    mini_esperados = [
        ("Entradas", "#10B981" if is_dark else "#059669"),
        ("Saídas", "#EF4444" if is_dark else "#DC2626"),
        ("Faturas", "#F59E0B" if is_dark else "#D97706"),
    ]
    for mini_card, (titulo_esp, accent_esp) in zip(faixa_mini.controls, mini_esperados):
        _assert_kpi_gradient(
            mini_card,
            expected_accent_hex=accent_esp,
            is_dark=is_dark,
            label=f"inicio_mob:{titulo_esp}",
        )
        assert titulo_esp in " | ".join(_extrair_textos(mini_card))
        assert callable(mini_card.on_click)
        mini_card.on_click(None)

    card_hero.on_click(None)
    assert set(cliques) == {"livre", "entradas", "saidas", "faturas"}

    # Modo privacidade (Olhinho) preserva gradientes opacos e mascara valores
    ctx_priv = {**ctx, "privacidade_oculta": True}
    col_priv = hmc.construir_card_hero_e_resumo(ctx_priv, tokens)
    assert "R$ •••••" in " | ".join(_extrair_textos(col_priv.controls[0]))
    _assert_kpi_gradient(
        col_priv.controls[0],
        expected_accent_hex="#10B981" if is_dark else "#059669",
        is_dark=is_dark,
        label="inicio_mob_priv:Livre",
    )

    _auditar_anti_gray_box(col, f"inicio_mobile[dark={is_dark}]")


# =============================================================================
# 3. TELA DEMBOXES — DESKTOP (4 KPIS) & MOBILE (CARD HERO) + ANTI-REGRESSÃO
# =============================================================================
def _make_demboxes_dataset() -> dict[str, Any]:
    hoje_ref = date(2026, 12, 16)
    boxes_fatura = [
        {
            "caixinha": {
                "id": "bf-itau",
                "nome": "Fatura Itaú",
                "modalidade": "fatura_cartao",
                "cartao_id": "card-itau",
                "cor": "#F59E0B",
                "icone": "credit_card",
                "ativo": True,
                "saldo_atual": 383.89,
            },
            "cartao": {
                "id": "card-itau",
                "nome": "Itaú",
                "cor": "#F59E0B",
                "dia_vencimento": 23,
            },
            "fatura_valor": 383.89,
            "valor_guardado": 383.89,
            "falta_guardar": 0.0,
            "percentual_coberto": 100.0,
            "fatura_mes": 12,
            "fatura_ano": 2026,
            "data_vencimento": "2026-12-23",
            "fatura_paga": False,
        }
    ]
    caixinhas = [
        {
            "id": "cx-moto",
            "nome": "Moto",
            "modalidade": "provisao_mensal",
            "icone": "two_wheeler",
            "cor": "#EC4899",
            "ativo": True,
            "recorrente": True,
            "pote_id": "pote-2",
            "valor_meta": 400.0,
            "valor_provisionado_periodo": 400.0,
            "saldo_disponivel": 253.79,
            "saldo_atual": 253.79,
            "valor_previsto": 167.54,
            "valor_consumido": 146.21,
        },
        {
            "id": "cx-divida",
            "nome": "Dívida Moto",
            "modalidade": "divida",
            "icone": "person",
            "cor": "#7C3AED",
            "ativo": True,
            "pote_id": "pote-3",
            "valor_meta": 4750.0,
            "saldo_atual": 500.0,
            "total_guardado": 500.0,
            "total_abatido": 0.0,
            "total_parcelas": 10,
        },
    ]
    cartoes_sem_box = [{"id": "card-nubank", "nome": "Nubank", "cor": "#A855F7", "ativo": True}]
    potes = [
        {"id": "pote-2", "nome": "Dia a Dia", "posicao": 2},
        {"id": "pote-3", "nome": "Metas", "posicao": 3},
    ]
    return {
        "caixinhas": caixinhas,
        "boxes_fatura": boxes_fatura,
        "cartoes_sem_box": cartoes_sem_box,
        "potes": potes,
        "hoje": hoje_ref,
    }


@pytest.mark.parametrize("is_dark", [True, False])
def test_demboxes_desktop_4_kpis_gradiente_opaco_e_preservacao_cards_e_criar_fatura(is_dark):
    ds = _make_demboxes_dataset()
    snap = dml.build_demboxes_mobile_snapshot(**ds)
    tabs_clicadas: list[str] = []

    kpis_row = dd.build_desktop_kpis_row(
        snap.hero,
        is_dark=is_dark,
        on_select_tab=lambda t: tabs_clicadas.append(t),
    )
    assert isinstance(kpis_row, ft.Row) and len(kpis_row.controls) == 4

    esperados = [
        ("demboxes_desktop_kpi_total", "Total Guardado", "#10B981" if is_dark else "#059669", "todos"),
        ("demboxes_desktop_kpi_faturas", "Faturas de Cartão", "#F59E0B" if is_dark else "#D97706", "faturas"),
        ("demboxes_desktop_kpi_mensais", "Caixinhas Mensais", "#10B981" if is_dark else "#059669", "mensais"),
        ("demboxes_desktop_kpi_metas", "Metas & Dívidas", "#8B5CF6" if is_dark else "#7C3AED", "metas"),
    ]
    for data_id, titulo, accent_hex, _ in esperados:
        card = _encontrar_por_data(kpis_row, data_id)
        assert card is not None, f"KPI {data_id} não encontrado!"
        _assert_kpi_gradient(card, expected_accent_hex=accent_hex, is_dark=is_dark, label=f"demboxes_desk:{titulo}")
        assert titulo in " | ".join(_extrair_textos(card))
        assert callable(card.on_click)
        card.on_click(None)

    assert tabs_clicadas == ["todos", "faturas", "mensais", "metas"]

    ctrl = dd.construir_demboxes_desktop(
        caixinhas=ds["caixinhas"],
        boxes_fatura=ds["boxes_fatura"],
        cartoes_sem_box=ds["cartoes_sem_box"],
        potes=ds["potes"],
        is_dark=is_dark,
    )
    assert "Criar p/ fatura:" in " | ".join(_extrair_textos(ctrl.root))
    _auditar_anti_gray_box(ctrl.root, f"demboxes_desktop[dark={is_dark}]")


@pytest.mark.parametrize("is_dark", [True, False])
def test_demboxes_mobile_hero_gradiente_opaco_harmonizado_e_anti_gray_box(is_dark):
    ds = _make_demboxes_dataset()
    snap = dml.build_demboxes_mobile_snapshot(**ds)
    hero_card = dm.build_hero_card(snap.hero, is_dark=is_dark)
    assert hero_card.data == "demboxes_mobile_hero_card"

    _assert_kpi_gradient(
        hero_card,
        expected_accent_hex="#10B981" if is_dark else "#059669",
        is_dark=is_dark,
        label="demboxes_mob:Total Guardado",
    )
    assert "Total Guardado" in " | ".join(_extrair_textos(hero_card))
    if not is_dark:
        assert hero_card.shadow is not None

    ctrl = dm.construir_demboxes_mobile(
        caixinhas=ds["caixinhas"],
        boxes_fatura=ds["boxes_fatura"],
        cartoes_sem_box=ds["cartoes_sem_box"],
        potes=ds["potes"],
        is_dark=is_dark,
    )
    assert "Criar p/ fatura:" in " | ".join(_extrair_textos(ctrl.root))
    _auditar_anti_gray_box(ctrl.root, f"demboxes_mobile[dark={is_dark}]")


# =============================================================================
# 4. TELA CONTAS & CARTÕES — DESKTOP & MOBILE (LIGHT & DARK) + ANTI-REGRESSÃO
# =============================================================================
def _sample_contas_cartoes_payload():
    contas = [
        {
            "id": "cta-itau",
            "nome": "Itaú",
            "tipo_conta": "corrente",
            "saldo_atual": 2150.00,
            "entradas_periodo": 4500.00,
            "saidas_periodo": 2350.00,
        },
        {
            "id": "cta-mp",
            "nome": "MercadoPago",
            "tipo_conta": "digital",
            "saldo_atual": 680.50,
            "entradas_periodo": 1200.00,
            "saidas_periodo": 519.50,
        },
        {
            "id": "cta-santander",
            "nome": "Santander",
            "tipo_conta": "corrente",
            "saldo_atual": 940.00,
            "entradas_periodo": 2000.00,
            "saidas_periodo": 1060.00,
        },
    ]
    cartoes = [
        {
            "id": "card-itau",
            "nome": "Itaú Click",
            "conta_id": "cta-itau",
            "limite_total": 5000.00,
            "limite_disponivel": 3800.00,
            "dia_fechamento": 16,
            "dia_vencimento": 23,
            "bandeira": "mastercard",
        },
        {
            "id": "card-sant",
            "nome": "Santander SX",
            "conta_id": "cta-santander",
            "limite_total": 3000.00,
            "limite_disponivel": 2400.00,
            "dia_fechamento": 5,
            "dia_vencimento": 12,
            "bandeira": "visa",
        },
    ]
    faturas = [
        {
            "cartao_id": "card-itau",
            "mes": 12,
            "ano": 2026,
            "valor_total": 1200.00,
            "valor_pago": 0.0,
            "status": "aberta",
            "data_vencimento": "2026-12-23",
        },
        {
            "cartao_id": "card-sant",
            "mes": 12,
            "ano": 2026,
            "valor_total": 600.00,
            "valor_pago": 0.0,
            "status": "aberta",
            "data_vencimento": "2026-12-12",
        },
    ]
    return contas, cartoes, faturas


@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("is_mobile_view", [False, True])
def test_contas_cartoes_4_kpis_gradiente_opaco_desktop_e_mobile_sem_regressao_contas(is_dark, is_mobile_view):
    contas, cartoes, faturas = _sample_contas_cartoes_payload()
    cliques: list[str] = []

    raiz = ccv.build_contas_cartoes_content(
        contas=contas,
        cartoes=cartoes,
        faturas=faturas,
        mes=12,
        ano=2026,
        hoje=date(2026, 12, 16),
        is_dark=is_dark,
        is_mobile_view=is_mobile_view,
        viewport_width=375.0 if is_mobile_view else 1180.0,
        on_click_kpi_contas=lambda: cliques.append("contas"),
        on_click_kpi_faturas=lambda: cliques.append("faturas"),
        on_click_kpi_mov=lambda: cliques.append("mov"),
    )

    esperados = [
        ("kpi_saldo_contas", "#10B981" if is_dark else "#059669", True),
        ("kpi_limite_disponivel", "#14B8A6" if is_dark else "#0D9488", False),
        ("kpi_faturas_abertas", "#F59E0B" if is_dark else "#D97706", True),
        ("kpi_movimentacao_mes", "#3B82F6" if is_dark else "#2563EB", True),
    ]
    modo_lbl = "mobile" if is_mobile_view else "desktop"
    for kpi_id, accent_hex, clicavel in esperados:
        card = _encontrar_por_data(raiz, kpi_id)
        assert card is not None, f"[{modo_lbl}] KPI {kpi_id} não encontrado!"
        _assert_kpi_gradient(card, expected_accent_hex=accent_hex, is_dark=is_dark, label=f"cc_{modo_lbl}:{kpi_id}")
        if not is_dark:
            assert card.shadow is not None
        if clicavel:
            assert callable(card.on_click)
            card.on_click(None)

    assert cliques == ["contas", "faturas", "mov"]

    # Trava anti-regressão: cards de Contas Bancárias abaixo dos KPIs intactos
    card_itau = _encontrar_por_data(raiz, "conta_card_cta-itau")
    assert card_itau is not None
    grad_itau = card_itau.gradient
    assert isinstance(grad_itau, ft.LinearGradient)
    assert grad_itau.stops == [0.0, 0.48, 1.0]
    _, alpha_itau = _parse_opacity_color(grad_itau.colors[0])
    assert alpha_itau == pytest.approx(0.13 if is_dark else 0.09)

    _auditar_anti_gray_box(raiz, f"contas_cartoes_{modo_lbl}[dark={is_dark}]")


# =============================================================================
# 5. ESTADOS EXTREMOS (SALDO == 0, < 0, > 0) E LOADING — ANTI-GRAY-BOX
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("saldo_extremo", [-1500.75, 0.0, 4250.90])
def test_estados_extremos_saldo_e_loading_anti_gray_box_nas_3_telas(is_dark, saldo_extremo):
    # 1) Início Desktop & Mobile
    strip = dks.build_desktop_kpi_strip(
        livre_gastar=saldo_extremo,
        livre_projetado_mes=saldo_extremo - 200.0,
        receitas=max(0.0, saldo_extremo),
        despesas=abs(saldo_extremo),
        faturas_abertas=max(0.0, abs(saldo_extremo) / 2.0),
        is_dark=is_dark,
    )
    _auditar_anti_gray_box(strip, f"ext_inicio_desk[dark={is_dark}|s={saldo_extremo}]")

    strip_load = dks.build_desktop_kpi_strip(is_dark=is_dark, is_loading=True)
    _auditar_anti_gray_box(strip_load, f"ext_inicio_desk_load[dark={is_dark}]")

    tokens = T.get_desktop_tokens(is_dark)
    col_mob = hmc.construir_card_hero_e_resumo(
        {
            "livre_real_hoje": saldo_extremo,
            "livre_projetado_mes": saldo_extremo,
            "receitas": max(0.0, saldo_extremo),
            "despesas": abs(saldo_extremo),
            "faturas": 0.0,
        },
        tokens,
    )
    _auditar_anti_gray_box(col_mob, f"ext_inicio_mob[dark={is_dark}|s={saldo_extremo}]")

    # 2) DemBoxes Desktop & Mobile
    snap_ext = dml.build_demboxes_mobile_snapshot(
        caixinhas=[
            {
                "id": "cx-ext",
                "nome": "Box Extremo",
                "modalidade": "provisao_mensal",
                "icone": "savings",
                "cor": "#10B981",
                "ativo": True,
                "saldo_atual": saldo_extremo,
                "saldo_disponivel": saldo_extremo,
                "valor_meta": 500.0,
            }
        ],
        boxes_fatura=[],
        cartoes_sem_box=[],
        potes=[],
        hoje=date(2026, 12, 16),
    )
    _auditar_anti_gray_box(
        dd.build_desktop_kpis_row(snap_ext.hero, is_dark=is_dark),
        f"ext_demboxes_desk[dark={is_dark}|s={saldo_extremo}]",
    )
    _auditar_anti_gray_box(
        dm.build_hero_card(snap_ext.hero, is_dark=is_dark),
        f"ext_demboxes_mob[dark={is_dark}|s={saldo_extremo}]",
    )

    # 3) Contas & Cartões Desktop & Mobile (com saldo extremo e loading)
    contas_ext = [
        {
            "id": "cta-ext",
            "nome": "Itaú",
            "tipo_conta": "corrente",
            "saldo_atual": saldo_extremo,
            "entradas_periodo": max(0.0, saldo_extremo),
            "saidas_periodo": abs(saldo_extremo),
        }
    ]
    for is_mob in (False, True):
        raiz_ext = ccv.build_contas_cartoes_content(
            contas=contas_ext,
            cartoes=[],
            faturas=[],
            is_dark=is_dark,
            is_mobile_view=is_mob,
        )
        _auditar_anti_gray_box(raiz_ext, f"ext_cc[mob={is_mob}|dark={is_dark}|s={saldo_extremo}]")

        raiz_load = ccv.build_contas_cartoes_content(
            contas=[],
            cartoes=[],
            faturas=[],
            is_dark=is_dark,
            is_mobile_view=is_mob,
            is_loading=True,
        )
        _auditar_anti_gray_box(raiz_load, f"ext_cc_load[mob={is_mob}|dark={is_dark}]")
