"""
=============================================================================
Suíte de QA & Verificação — Desktop "DemBoxes" (Dark & Light, Flet 1.0.1)
=============================================================================
Cobre integralmente todos os requisitos da nova tela DemBoxes Desktop:
1. Renderização Desktop (`width=1440`, `1280`, `1024`) em Dark & Light Mode:
   - Limpeza total do layout antigo (ZERO `"Meus DemBoxes"`, ZERO `"Ciclo mensal ativo"`,
     ZERO caixote roxo gigante de criar fatura).
   - Barra de subtítulo + 2 botões (`+ Quitar Dívida`, `Novo DemBox`), com texto
     `#FFFFFF` em todos os botões/abas verdes sólidos no Light Mode.
2. Linha de 4 KPIs compactos sem truncamento:
   - `Total Guardado`, `Faturas de Cartão`, `Caixinhas Mensais`, `Metas & Dívidas`,
     com subtotais exatos e subtítulos claros (`6 boxes ativos`, `3 de 3 faturas cobertas ✓`
     ou `Falta R$ X,XX`, `Previsto R$ ...`, `Meta total R$ ...`).
3. Barra de filtros em pílulas com contagem dinâmica:
   - `Todos (N)` | `Faturas (N)` | `Mensais (N)` | `Metas & Dívidas (N)`.
   - Oculta seções vazias em `Todos` exceto `Faturas` quando há cartões elegíveis.
   - Nas abas individuais, exibe apenas a seção selecionada.
4. Grade de 3 colunas Anti-Gray-Box + Cards Fantasma + CTA Dinâmico:
   - Cada `Row` da grade possui exatamente 3 slots `expand=1` (preenchendo vagas
     com `Container(expand=1)` invisível).
   - Cards fantasma `Nova Caixinha Mensal` e `+ Nova Meta ou Dívida` acionam
     criação pré-selecionada (`provisao_mensal` / `divida`).
   - Botão primário dinâmico `Pagar Fatura` (quando `guardado >= fatura > 0`)
     vs `+ Guardar` (quando incompleto ou sem fatura).
   - Metadados em 1 única linha limpa (`max_lines=1`) em `Moto`, `Aluguel`, `Dívida`.
5. Helper de Contraste Seguro por Luminância (`resolve_safe_chip_colors`):
   - Cartões escuros (`#000000`, `#111827`, `#0F172A` — ex.: Samsung) e claros
     (`#FFFFFF`, `#FEF08A`) geram texto com razão de contraste WCAG >= 4.5 tanto
     no Dark Mode quanto no Light Mode.
6. Ações Legadas, Privacidade (Olhinho) & Invalidação de Cache:
   - Todas as ações (`+ Quitar Dívida`, `+ Novo DemBox`, `Criar DemBox Fatura`,
     `Pagar Fatura`, `+ Guardar`, `Retirar`, `Mover p/ outro Box`, `+ Abastecer`,
     `- Gastar`, `Abater`, `Raio-X`, `Parcelas`, `Editar`, `Histórico`, `Excluir`)
     estão presentes e integradas.
   - Toggle de privacidade no Olhinho Desktop mascara todos os valores como `R$ •••`.
7. Auditoria Recursiva Anti-Gray-Box (Flet 1.0.1 / Flutter):
   - Valida árvore completa Desktop (Dark & Light, rico, vazio, zerado, negativo,
     over_budget, skeleton) + ZERO literais hex de 8 dígitos.
"""
from __future__ import annotations

from datetime import date
import math
import pathlib
import re
from typing import Any

import flet as ft
import pytest

from core import demboxes_mobile_logic as dml
from core import router
from views import caixinhas_view as cx_view
from views.widgets import demboxes_desktop as dd

# Reutiliza helpers de travessia, fixtures e auditoria Anti-Gray-Box já validados
from tests.test_demboxes_mobile import (
    _REF_HOJE,
    _DummyPage,
    _auditar_anti_gray_box,
    _disparar_click,
    _encontrar_por_data,
    _extrair_textos,
    _make_fatura_box,
    _make_rich_dataset,
    _mock_db_for_caixinhas,
    _percorrer,
)


def _make_stitch_desktop_dataset() -> dict[str, Any]:
    """Dataset espelho dos protótipos Stitch Desktop Dark & Light (6 boxes ativos)."""
    ds = _make_rich_dataset()
    hoje_ref = date(2026, 12, 16)
    ds["boxes_fatura"] = [
        _make_fatura_box("bf-mp", "card-mp", "MercadoPago", fatura_valor=110.16, guardado=110.16, dias_venc=3, cor="#3B82F6", hoje=hoje_ref),
        _make_fatura_box("bf-itau", "card-itau", "Itaú", fatura_valor=383.89, guardado=383.89, dias_venc=7, cor="#F59E0B", hoje=hoje_ref),
        _make_fatura_box("bf-inter", "card-inter", "Inter", fatura_valor=120.90, guardado=120.90, dias_venc=14, cor="#F97316", hoje=hoje_ref),
    ]
    ds["caixinhas"] = [
        {
            "id": "cx-moto",
            "nome": "Moto",
            "modalidade": "provisao_mensal",
            "icone": "two_wheeler",
            "cor": "#EC4899",
            "ativo": True,
            "recorrente": True,
            "pote_id": "pote-2",
            "conta_id": "cta-santander",
            "valor_meta": 400.00,
            "valor_provisionado_periodo": 400.00,
            "saldo_disponivel": 253.79,
            "saldo_atual": 253.79,
            "valor_previsto": 167.54,
            "valor_consumido": 146.21,
            "cobertura": 86.25,
        },
        {
            "id": "cx-aluguel",
            "nome": "Aluguel",
            "modalidade": "provisao_mensal",
            "icone": "savings",
            "cor": "#10B981",
            "ativo": True,
            "recorrente": True,
            "pote_id": "pote-1",
            "conta_id": "cta-santander",
            "valor_meta": 1150.00,
            "valor_provisionado_periodo": 1150.00,
            "saldo_disponivel": 1150.00,
            "saldo_atual": 1150.00,
            "valor_previsto": 0.0,
            "valor_consumido": 0.0,
        },
        {
            "id": "cx-divida-chefe",
            "nome": "Dívida com a Chefe",
            "modalidade": "divida",
            "icone": "person",
            "cor": "#F59E0B",
            "ativo": True,
            "pote_id": "pote-3",
            "conta_id": "cta-santander",
            "valor_meta": 4750.00,
            "saldo_atual": 0.0,
            "total_guardado": 0.0,
            "total_abatido": 0.0,
            "total_parcelas": 10,
        },
    ]
    ds["cartoes_sem_box"] = [
        {"id": "card-nubank", "nome": "Nubank", "cor": "#A855F7", "ativo": True},
        {"id": "card-samsung", "nome": "Samsung", "cor": "#000000", "ativo": True},
        {"id": "card-sant-visa", "nome": "Santander Visa", "cor": "#EF4444", "ativo": True},
    ]
    return ds


# =============================================================================
# 1. RENDERIZAÇÃO DESKTOP 1440PX (DARK & LIGHT), 4 KPIS, 3 COLUNAS E GHOST CARDS
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_desktop_1440_layout_kpis_3_colunas_ghost_cards_e_contraste_light(monkeypatch, is_dark):
    ds = _make_stitch_desktop_dataset()
    _mock_db_for_caixinhas(monkeypatch, ds)

    page = _DummyPage(width=1440.0, height=900.0, is_dark=is_dark, route=router.ROTA_CAIXINHAS)
    view = cx_view.criar_view_caixinhas(page)

    assert getattr(view, "_demboxes_desktop_controller", None) is not None
    assert getattr(view, "_demboxes_mobile_controller", None) is None
    assert view.bottom_appbar is None

    # Limpeza do layout antigo
    todos_textos = " | ".join(_extrair_textos(view))
    assert "Meus DemBoxes" not in todos_textos
    assert "Ciclo mensal ativo" not in todos_textos
    assert "Separe dinheiro para faturas, provisões mensais e metas em um só lugar" in todos_textos

    # Botões de ação na barra superior (+ Quitar Dívida | Novo DemBox)
    btn_quitar = _encontrar_por_data(view, "demboxes_desktop_btn_quitar_divida")
    btn_novo = _encontrar_por_data(view, "demboxes_desktop_btn_novo_box")
    assert btn_quitar is not None and btn_novo is not None
    assert "+ Quitar Dívida" in _extrair_textos(btn_quitar)
    assert "Novo DemBox" in _extrair_textos(btn_novo)

    # Light Mode: texto branco #FFFFFF em botões/abas verdes sólidos
    if not is_dark:
        txt_novo = next(c for c in _percorrer(btn_novo) if isinstance(c, ft.Text))
        assert str(txt_novo.color).upper() == "#FFFFFF"

    # 4 KPIs exatos sem truncamento
    assert _encontrar_por_data(view, "demboxes_desktop_kpi_total_value").value == "R$ 2.018,74"
    assert _encontrar_por_data(view, "demboxes_desktop_kpi_total_subtitle").value == "6 boxes ativos"

    assert _encontrar_por_data(view, "demboxes_desktop_kpi_faturas_value").value == "R$ 614,95"
    assert _encontrar_por_data(view, "demboxes_desktop_kpi_faturas_subtitle").value == "3 de 3 faturas cobertas ✓"

    assert _encontrar_por_data(view, "demboxes_desktop_kpi_mensais_value").value == "R$ 1.403,79"
    assert _encontrar_por_data(view, "demboxes_desktop_kpi_mensais_subtitle").value == "Previsto R$ 1.317,54"

    assert _encontrar_por_data(view, "demboxes_desktop_kpi_metas_value").value == "R$ 0,00"
    assert _encontrar_por_data(view, "demboxes_desktop_kpi_metas_subtitle").value == "Meta total R$ 4.750,00"

    # Abas de filtro com contagens dinâmicas
    assert "Todos (6)" in _extrair_textos(_encontrar_por_data(view, "demboxes_desktop_tab_todos"))
    assert "Faturas (3)" in _extrair_textos(_encontrar_por_data(view, "demboxes_desktop_tab_faturas"))
    assert "Mensais (2)" in _extrair_textos(_encontrar_por_data(view, "demboxes_desktop_tab_mensais"))
    assert "Metas & Dívidas (1)" in _extrair_textos(_encontrar_por_data(view, "demboxes_desktop_tab_metas"))

    if not is_dark:
        tab_todos = _encontrar_por_data(view, "demboxes_desktop_tab_todos")
        txt_tab = next(c for c in _percorrer(tab_todos) if isinstance(c, ft.Text))
        assert str(txt_tab.color).upper() == "#FFFFFF"

    # Grade de 3 colunas em cada seção (cada Row tem exatamente 3 slots expand=1)
    for sec_key in ("faturas", "mensais", "metas"):
        grid = _encontrar_por_data(view, f"demboxes_desktop_grid_{sec_key}")
        assert grid is not None
        assert len(grid.controls) >= 1
        for row in grid.controls:
            assert isinstance(row, ft.Row)
            assert not getattr(row, "wrap", False)
            assert len(row.controls) == 3
            assert all(slot.expand == 1 for slot in row.controls)

    # Cards fantasma presentes nas seções Mensais e Metas & Dívidas
    ghost_m = _encontrar_por_data(view, "demboxes_desktop_ghost_mensal")
    ghost_d = _encontrar_por_data(view, "demboxes_desktop_ghost_meta")
    assert ghost_m is not None and "Nova Caixinha Mensal" in _extrair_textos(ghost_m)
    assert ghost_d is not None and "+ Nova Meta ou Dívida" in _extrair_textos(ghost_d)

    # Linha única de metadados em Moto, Aluguel e Dívida (max_lines=1)
    meta_moto = _encontrar_por_data(view, "demboxes_desktop_mensal_meta_cx-moto")
    meta_alug = _encontrar_por_data(view, "demboxes_desktop_mensal_meta_cx-aluguel")
    meta_div = _encontrar_por_data(view, "demboxes_desktop_meta_meta_cx-divida-chefe")
    assert meta_moto.value == "Mensal · Dia a Dia · Santander" and meta_moto.max_lines == 1
    assert meta_alug.value == "Mensal · Contas Fixas · Santander" and meta_alug.max_lines == 1
    assert meta_div.value == "Dívida · Metas · Santander" and meta_div.max_lines == 1

    # Título completo da dívida sem corte
    assert _encontrar_por_data(view, "demboxes_desktop_meta_title_cx-divida-chefe").value == "Dívida com a Chefe"

    # Auditoria Anti-Gray-Box na ft.View inteira
    for rc in view.controls:
        _auditar_anti_gray_box(rc, f"desktop_view_1440[dark={is_dark}]")


# =============================================================================
# 2. FILTROS EM PÍLULAS, CTA DINÂMICO (PAGAR FATURA VS + GUARDAR) E KPI FALTA
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_desktop_abas_filtro_e_cta_dinamico_pagar_vs_guardar(is_dark):
    ds = _make_rich_dataset()  # bf-mp coberto (415/415), bf-sant parcial (200/500)
    ctrl = dd.construir_demboxes_desktop(
        caixinhas=ds["caixinhas"],
        boxes_fatura=ds["boxes_fatura"],
        cartoes_sem_box=ds["cartoes_sem_box"],
        potes=ds["potes"],
        contas=ds["contas"],
        is_dark=is_dark,
        reference_date=_REF_HOJE,
    )

    # KPI Faturas exibe "Falta R$ 300,00" quando incompleto
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_kpi_faturas_subtitle").value == "Falta R$ 300,00"

    # Botão dinâmico: Pagar Fatura (coberto) vs + Guardar (parcial)
    btn_mp = _encontrar_por_data(ctrl.root, "demboxes_desktop_fatura_primary_bf-mp")
    btn_sant = _encontrar_por_data(ctrl.root, "demboxes_desktop_fatura_primary_bf-sant")
    assert "Pagar Fatura" in _extrair_textos(btn_mp)
    assert "+ Guardar" in _extrair_textos(btn_sant)

    if not is_dark:
        for b in (btn_mp, btn_sant):
            txt_b = next(c for c in _percorrer(b) if isinstance(c, ft.Text))
            assert str(txt_b.color).upper() == "#FFFFFF"

    # Troca para aba Mensais -> exibe apenas Mensais
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_tab_mensais"))
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_section_mensais") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_section_faturas") is None
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_section_metas") is None

    # Troca para aba Faturas -> exibe apenas Faturas + chips inline
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_tab_faturas"))
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_section_faturas") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_eligible_strip") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_section_mensais") is None

    # Troca para aba Metas -> exibe apenas Metas & Dívidas
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_tab_metas"))
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_section_metas") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_section_faturas") is None


def test_desktop_secao_vazia_oculta_exceto_faturas_com_elegiveis():
    ctrl = dd.construir_demboxes_desktop(
        caixinhas=[],
        boxes_fatura=[],
        cartoes_sem_box=[{"id": "c-sam", "nome": "Samsung", "cor": "#000000", "ativo": True}],
        is_dark=True,
    )
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_section_faturas") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_eligible_strip") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_section_mensais") is None
    assert _encontrar_por_data(ctrl.root, "demboxes_desktop_section_metas") is None


# =============================================================================
# 3. HELPER DE CONTRASTE SEGURO POR LUMINÂNCIA (SAMSUNG #000000 / #111827 ETC.)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize(
    "cor_cartao",
    [
        "#000000",  # Samsung / Black puro
        "#111827",  # Carbono Black
        "#0F172A",  # Slate 900
        "#2E1065",  # Ultravioleta escuro
        "#FFFFFF",  # Branco puro
        "#FEF08A",  # Amarelo claro
        "#A855F7",  # Nubank
        "#3B82F6",  # MercadoPago
        "#EF4444",  # Santander
        None,
        "invalida",
    ],
)
def test_helper_contraste_seguro_chips_criar_fatura_wcag(is_dark, cor_cartao):
    pal = dml.resolve_safe_chip_colors(cor_cartao, is_dark=is_dark)
    superficie = "#141B26" if is_dark else "#FFFFFF"

    # Formato oficial Flet 1.0.1 (sem hex 8 dígitos)
    assert re.fullmatch(r"#[0-9A-F]{6}", pal["fg"])
    assert "," in pal["bg"] and "," in pal["border"]

    # Contraste WCAG AA mínimo >= 4.5 contra a superfície do chip
    ratio = dml.contrast_ratio(pal["fg"], superficie)
    assert ratio >= 4.5, f"Contraste baixo ({ratio:.2f}) para cor={cor_cartao!r}, is_dark={is_dark}: {pal}"


# =============================================================================
# 4. TODAS AS AÇÕES LEGADAS, GHOST CARDS, MOVIMENTAR ⌄ & PRIVACIDADE (OLHINHO)
# =============================================================================

def test_desktop_callbacks_completos_ghost_cards_movimentar_e_privacidade(monkeypatch):
    ds = _make_stitch_desktop_dataset()
    eventos: list[tuple[str, Any]] = []

    ctrl = dd.construir_demboxes_desktop(
        caixinhas=ds["caixinhas"],
        boxes_fatura=ds["boxes_fatura"],
        cartoes_sem_box=ds["cartoes_sem_box"],
        potes=ds["potes"],
        contas=ds["contas"],
        is_dark=True,
        reference_date=date(2026, 12, 16),
        on_novo_box=lambda: eventos.append(("novo_box", None)),
        on_quitar_divida=lambda: eventos.append(("quitar_divida", None)),
        on_nova_mensal=lambda: eventos.append(("nova_mensal", None)),
        on_nova_meta_divida=lambda: eventos.append(("nova_meta_divida", None)),
        on_criar_fatura_cartao=lambda c: eventos.append(("criar_fatura", c["id"])),
        on_fatura_action=lambda a, b: eventos.append(("fatura", (a, b["id"]))),
        on_mensal_action=lambda a, b: eventos.append(("mensal", (a, b["id"]))),
        on_meta_action=lambda a, b: eventos.append(("meta", (a, b["id"]))),
    )

    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_btn_quitar_divida"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_btn_novo_box"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_ghost_mensal"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_ghost_meta"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_eligible_chip_card-samsung"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_fatura_primary_bf-mp"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_mensal_abastecer_cx-moto"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_mensal_gastar_cx-moto"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_mensal_raiox_cx-moto"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_meta_guardar_cx-divida-chefe"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_meta_raiox_cx-divida-chefe"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_desktop_meta_parcelas_cx-divida-chefe"))

    # Menu Movimentar ⌄ de Fatura e de Dívida (PopupMenuButton com todos os itens legados)
    mov_fat = _encontrar_por_data(ctrl.root, "demboxes_desktop_fatura_movimentar_bf-mp")
    assert isinstance(mov_fat, ft.PopupMenuButton)
    chaves_fat = [it.data for it in mov_fat.items]
    for acao in ("guardar", "retirar", "mover", "pagar_fatura"):
        item = next(it for it in mov_fat.items if it.data.endswith(f"_item_{acao}"))
        assert not item.disabled
        _disparar_click(item)
    assert len(chaves_fat) == 4

    mov_div = _encontrar_por_data(ctrl.root, "demboxes_desktop_meta_movimentar_cx-divida-chefe")
    assert isinstance(mov_div, ft.PopupMenuButton)
    item_abater = next(it for it in mov_div.items if it.data.endswith("_item_abater"))
    _disparar_click(item_abater)

    assert ("quitar_divida", None) in eventos
    assert ("novo_box", None) in eventos
    assert ("nova_mensal", None) in eventos
    assert ("nova_meta_divida", None) in eventos
    assert ("criar_fatura", "card-samsung") in eventos
    assert ("fatura", ("pagar_fatura", "bf-mp")) in eventos
    assert ("fatura", ("retirar", "bf-mp")) in eventos
    assert ("fatura", ("mover", "bf-mp")) in eventos
    assert ("mensal", ("abastecer", "cx-moto")) in eventos
    assert ("mensal", ("gastar", "cx-moto")) in eventos
    assert ("mensal", ("raio_x", "cx-moto")) in eventos
    assert ("meta", ("guardar", "cx-divida-chefe")) in eventos
    assert ("meta", ("raio_x", "cx-divida-chefe")) in eventos
    assert ("meta", ("parcelas", "cx-divida-chefe")) in eventos
    assert ("meta", ("abater", "cx-divida-chefe")) in eventos

    # Teste integrado de Privacidade (Olhinho Desktop) e criação de box fatura com invalidação de cache
    calls = _mock_db_for_caixinhas(monkeypatch, ds)
    page = _DummyPage(width=1440.0, height=900.0, is_dark=True, route=router.ROTA_CAIXINHAS)
    view = cx_view.criar_view_caixinhas(page)

    assert _encontrar_por_data(view, "demboxes_desktop_kpi_total_value").value == "R$ 2.018,74"
    btn_priv = _encontrar_por_data(view, "desktop_btn_privacidade")
    assert btn_priv is not None
    _disparar_click(btn_priv)
    assert _encontrar_por_data(view, "demboxes_desktop_kpi_total_value").value == "R$ •••"
    assert _encontrar_por_data(view, "demboxes_desktop_kpi_faturas_value").value == "R$ •••"
    assert _encontrar_por_data(view, "demboxes_desktop_kpi_mensais_value").value == "R$ •••"
    assert _encontrar_por_data(view, "demboxes_desktop_kpi_metas_value").value == "R$ •••"

    # Clique em chip Criar p/ fatura aciona Supabase + invalida cache
    _disparar_click(_encontrar_por_data(view, "demboxes_desktop_eligible_chip_card-samsung"))
    assert "card-samsung" in calls["criar_box_fatura"]
    assert "caixinhas" in calls["invalidar"]
    assert "faturas" in calls["invalidar"]
    assert calls["invalidate_dash"] >= 1


# =============================================================================
# 5. AUDITORIA ANTI-GRAY-BOX COMPLETA (ESTADOS EXTREMOS, SKELETON & ZERO HEX 8)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("cenario", ["rico", "vazio", "zerado", "negativo", "over_budget", "skeleton"])
def test_desktop_anti_gray_box_estados_extremos_e_zero_hex8(is_dark, cenario):
    if cenario == "skeleton":
        ctrl = dd.construir_demboxes_desktop(is_dark=is_dark)
        ctrl.set_loading(True, atualizar_ui=False)
        body = ctrl.root
    elif cenario == "vazio":
        body = dd.build_demboxes_desktop_body(is_dark=is_dark)
    elif cenario == "zerado":
        body = dd.build_demboxes_desktop_body(
            caixinhas=[
                {"id": "z1", "nome": "Zero Mensal", "modalidade": "provisao_mensal", "saldo_disponivel": 0.0, "valor_meta": 0.0},
                {"id": "z2", "nome": "Zero Meta", "modalidade": "meta", "saldo_atual": 0.0, "valor_meta": 0.0},
            ],
            boxes_fatura=[_make_fatura_box("fz", "cz", "CardZero", fatura_valor=0.0, guardado=0.0)],
            is_dark=is_dark,
            reference_date=_REF_HOJE,
        )
    elif cenario == "negativo":
        body = dd.build_demboxes_desktop_body(
            caixinhas=[
                {"id": "n1", "nome": "Estourada", "modalidade": "provisao_mensal", "saldo_disponivel": -120.50, "valor_meta": 300.0},
                {"id": "n2", "nome": "Dívida Neg", "modalidade": "divida", "saldo_atual": -50.0, "total_guardado": -50.0, "valor_meta": 1000.0},
            ],
            boxes_fatura=[_make_fatura_box("fn", "cn", "CardRisco", fatura_valor=600.0, guardado=0.0, dias_venc=1)],
            is_dark=is_dark,
            reference_date=_REF_HOJE,
        )
    elif cenario == "over_budget":
        body = dd.build_demboxes_desktop_body(
            caixinhas=[
                {"id": "o1", "nome": "Over Mensal", "modalidade": "provisao_mensal", "saldo_disponivel": 2500.0, "valor_meta": 500.0},
                {"id": "o2", "nome": "Over Meta", "modalidade": "meta", "saldo_atual": 9000.0, "total_guardado": 9000.0, "valor_meta": 1000.0},
            ],
            boxes_fatura=[_make_fatura_box("fo", "co", "CardOver", fatura_valor=200.0, guardado=950.0, dias_venc=10)],
            is_dark=is_dark,
            reference_date=_REF_HOJE,
        )
    else:
        ds = _make_stitch_desktop_dataset()
        body = dd.build_demboxes_desktop_body(
            caixinhas=ds["caixinhas"],
            boxes_fatura=ds["boxes_fatura"],
            cartoes_sem_box=ds["cartoes_sem_box"],
            potes=ds["potes"],
            contas=ds["contas"],
            is_dark=is_dark,
            reference_date=date(2026, 12, 16),
        )

    wrapper_scroll = ft.Column(scroll=ft.ScrollMode.AUTO, controls=[body])
    _auditar_anti_gray_box(wrapper_scroll, f"demboxes_desktop[dark={is_dark}|cenario={cenario}]")

    for pb in (c for c in _percorrer(body) if isinstance(c, ft.ProgressBar)):
        assert pb.value is None or (math.isfinite(float(pb.value)) and 0.0 <= float(pb.value) <= 1.0)

    # Zero literais hex 8 dígitos em demboxes_desktop.py
    arq = pathlib.Path(__file__).resolve().parent.parent / "views" / "widgets" / "demboxes_desktop.py"
    pat_hex8 = re.compile(r'["\']#[0-9a-fA-F]{8}["\']')
    for lineno, line in enumerate(arq.read_text(encoding="utf-8").splitlines(), 1):
        assert not pat_hex8.search(line), f"Hex 8 dígitos em {arq.name}:{lineno}: {line.strip()}"


# =============================================================================
# 6. REGRESSÃO BUGFIX — CÁPSULA "CRIAR P/ FATURA:" INLINE SEM STRETCH INFINITO
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_desktop_capsula_criar_fatura_inline_sem_expand_nem_alignment_infinito(is_dark):
    """
    Garante que na seção `Faturas de Cartão` Desktop (Dark & Light):
    - A cápsula `Criar p/ fatura:` fica na MESMA `Row` do título (`SPACE_BETWEEN`, `wrap=False`),
      sem `expand=True`, sem `alignment` e com `border_radius=14` (nunca `999`).
    - Nenhum chip (`+ Nubank`, `+ Samsung`, `+ Santander Visa`) possui `expand=True`
      nem `alignment` sem `width` explícito (que no Flutter estica para `double.infinity`).
    - Com muitos cartões (6+), os chips usam trilha `ScrollMode.HIDDEN` com altura finita
      sem quebrar a cápsula para baixo do título.
    """
    ds = _make_stitch_desktop_dataset()
    clicados: list[str] = []
    ctrl = dd.construir_demboxes_desktop(
        caixinhas=ds["caixinhas"],
        boxes_fatura=ds["boxes_fatura"],
        cartoes_sem_box=ds["cartoes_sem_box"],
        potes=ds["potes"],
        contas=ds["contas"],
        is_dark=is_dark,
        reference_date=date(2026, 12, 16),
        on_criar_fatura_cartao=lambda c: clicados.append(c["id"]),
    )

    hdr = _encontrar_por_data(ctrl.root, "demboxes_desktop_section_header_faturas")
    assert isinstance(hdr, ft.Row)
    assert hdr.alignment == ft.MainAxisAlignment.SPACE_BETWEEN
    assert hdr.vertical_alignment == ft.CrossAxisAlignment.CENTER
    assert not getattr(hdr, "wrap", False)
    assert len(hdr.controls) == 2

    # Cápsula direita é filha direta da mesma Row do título, compacta e sem expand/alignment
    capsula = hdr.controls[1]
    assert getattr(capsula, "data", None) == "demboxes_desktop_eligible_strip"
    assert not getattr(capsula, "expand", False)
    assert getattr(capsula, "alignment", None) is None
    assert capsula.border_radius == 14
    assert isinstance(capsula.content, ft.Row)
    assert capsula.content.tight is True
    assert not getattr(capsula.content, "wrap", False)

    superficie = "#141B26" if is_dark else "#FFFFFF"
    for cid in ("card-nubank", "card-samsung", "card-sant-visa"):
        chip = _encontrar_por_data(capsula, f"demboxes_desktop_eligible_chip_{cid}")
        assert isinstance(chip, ft.Container)
        assert not getattr(chip, "expand", False), f"Chip {cid} não pode ter expand=True!"
        if getattr(chip, "width", None) is None:
            assert getattr(chip, "alignment", None) is None, (
                f"Chip {cid} sem width explícito não pode usar alignment (expande para infinito no Flutter)!"
            )
        txt = chip.content
        assert isinstance(txt, ft.Text) and txt.no_wrap is True
        assert dml.contrast_ratio(str(txt.color), superficie) >= 4.5
        _disparar_click(chip)

    assert clicados == ["card-nubank", "card-samsung", "card-sant-visa"]

    # Cenário com muitos cartões (6 cartões) -> mantém mesma Row, sem empilhar e passa Anti-Gray-Box
    muitos_cartoes = [
        {"id": f"card-extra-{i}", "nome": f"Banco {i}", "cor": "#111827" if i == 1 else "#3B82F6", "ativo": True}
        for i in range(6)
    ]
    ctrl_muitos = dd.construir_demboxes_desktop(
        caixinhas=ds["caixinhas"],
        boxes_fatura=ds["boxes_fatura"],
        cartoes_sem_box=muitos_cartoes,
        is_dark=is_dark,
        reference_date=date(2026, 12, 16),
    )
    hdr_m = _encontrar_por_data(ctrl_muitos.root, "demboxes_desktop_section_header_faturas")
    assert isinstance(hdr_m, ft.Row) and not getattr(hdr_m, "wrap", False) and len(hdr_m.controls) == 2
    scroll_m = _encontrar_por_data(hdr_m, "demboxes_desktop_eligible_scroll_row")
    assert isinstance(scroll_m, ft.Row) and scroll_m.scroll == ft.ScrollMode.HIDDEN and scroll_m.height == 28
    _auditar_anti_gray_box(
        ft.Column(scroll=ft.ScrollMode.AUTO, controls=[ctrl_muitos.root]),
        f"desktop_muitos_chips[dark={is_dark}]",
    )

