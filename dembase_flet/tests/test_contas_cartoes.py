"""
=============================================================================
Suíte de QA & Verificação — Tela Unificada "Contas & Cartões" (Flet 1.0.1)
=============================================================================
Cobre obrigatoriamente:
1. Unificação & Vínculo:
   - Contagem correta de `cartoes_vinculados` por conta e pílula nos cards;
   - Exibição da conta vinculada dentro do cartão físico;
   - Rotas `/contas`, `/cartoes` e `/contas-cartoes` levando à tela unificada;
   - Sidebar desktop unificada (`Contas & Cartões`).
2. Luminância / Contraste Automático (WCAG):
   - Gradiente escuro (`#0F172A -> #1E293B`) -> texto claro (`#FFFFFF`);
   - Gradiente claro (`#FEF08A -> #FFFFFF -> #FBCFE8`) -> texto escuro (`#0F172A`);
   - Auto-sugestão de preset para Nubank, Santander, Itaú, Inter, MercadoPago, Samsung;
   - Contraste Light Mode: botões/badges `#059669` usam texto `#FFFFFF`.
3. Scroll Lateral & Overflow:
   - 3 contas não ativam overflow; 4+ contas ativam trilha horizontal rolável
     com setas `< >` e handler `on_scroll` no `GestureDetector`;
   - 6 cartões montam 3 colunas x 2 linhas; 7+ cartões criam 4ª coluna horizontal;
     filtro com 2 cartões monta apenas 1 linha limpa;
   - Abas `Todos | Faturas Abertas | Faturas Fechadas` filtram corretamente;
   - Faixa `Melhor cartão para comprar hoje` é 1 única linha horizontal sem
     `Row(wrap=True)` com `expand`.
4. Compatibilidade de Dados Legados:
   - Cartão antigo sem `cor_secundaria`, `ultimos_digitos` e `conta_id` renderiza sem erro.
5. Validador Recursivo Anti-Gray-Box (Flet 1.0.1 / Flutter):
   - Árvore completa de `Contas & Cartões` em Dark e Light Mode, com dados, vazio,
     4+ contas e 7+ cartões, loading, privacidade, mobile e saldos `0.0`, `< 0.0` e `> 0.0`;
   - Modal de cartão (`build_cartao_modal`) em Dark e Light Mode (criação, edição e legado).
"""
from __future__ import annotations

import math

import flet as ft
import pytest

from core import card_styles as cs
from core import constants as C
from core import router
from core import security
from views import contas_cartoes_view as ccv
from views import shell_view
from views.widgets.cartao_modal import build_cartao_modal
from views.widgets.horizontal_carousel import (
    create_horizontal_carousel,
    group_items_into_columns,
)
from views.widgets.physical_card import build_physical_card


# =============================================================================
# INFRAESTRUTURA DE ÁRVORE FLET & AUDITOR RECURSIVO ANTI-GRAY-BOX
# =============================================================================

def _percorrer_controles(ctrl):
    if ctrl is None:
        return
    yield ctrl
    for attr in ("content", "title", "subtitle", "leading", "trailing", "bottom_appbar", "floating_action_button"):
        filho = getattr(ctrl, attr, None)
        if isinstance(filho, ft.Control):
            yield from _percorrer_controles(filho)
    for attr_list in ("controls", "actions"):
        lista = getattr(ctrl, attr_list, None)
        if isinstance(lista, (list, tuple)):
            for c in lista:
                if isinstance(c, ft.Control):
                    yield from _percorrer_controles(c)


def _extrair_textos(ctrl) -> list[str]:
    achados: list[str] = []
    if ctrl is None:
        return achados
    if isinstance(ctrl, ft.Text) and ctrl.value is not None:
        achados.append(str(ctrl.value))
    content = getattr(ctrl, "content", None)
    if content is not None:
        if isinstance(content, str):
            achados.append(content)
        elif isinstance(content, ft.Control):
            achados.extend(_extrair_textos(content))
    for attr in ("title", "subtitle"):
        sub = getattr(ctrl, attr, None)
        if isinstance(sub, ft.Control):
            achados.extend(_extrair_textos(sub))
    for attr_list in ("controls", "actions"):
        lista = getattr(ctrl, attr_list, None)
        if isinstance(lista, (list, tuple)):
            for c in lista:
                if isinstance(c, ft.Control):
                    achados.extend(_extrair_textos(c))
    return achados


def _encontrar_por_data(raiz, data_id: str):
    for c in _percorrer_controles(raiz):
        if getattr(c, "data", None) == data_id:
            return c
    return None


def _auditar_arvore_flet_anti_gray_box(root: ft.Control, caminho: str = "root") -> None:
    """
    Auditor recursivo estrito baseado nas 5 regras Anti-Gray-Box de regras_dembase.md:
    1) ZERO expand=True ou expand=<int> dentro de Row(wrap=True) / Column(wrap=True)
    2) ZERO expand dentro de Row/Column com scroll ativo (AUTO/ADAPTIVE/ALWAYS)
    3) ZERO expand numérico <= 0 ou float
    4) ZERO None dentro de .controls ou .actions
    5) ProgressBar.value obrigatoriamente em [0.0, 1.0] (finito) ou None
    6) Dimensões (width, height, spacing, run_spacing, border_radius numérico) finitas e >= 0
    7) ListView com height finito quando presente
    """
    if root is None:
        raise AssertionError(f"Controle raiz None em {caminho}")

    nome_cls = type(root).__name__
    caminho_atual = f"{caminho}/{nome_cls}"

    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        if isinstance(exp, float):
            raise AssertionError(f"expand float proibido ({exp!r}) em {caminho_atual}")
        if isinstance(exp, int) and exp <= 0:
            raise AssertionError(f"expand numérico <= 0 proibido ({exp!r}) em {caminho_atual}")

    for attr_dim in ("width", "height", "spacing", "run_spacing"):
        val_dim = getattr(root, attr_dim, None)
        if isinstance(val_dim, (int, float)) and not isinstance(val_dim, bool):
            if not math.isfinite(val_dim) or val_dim < 0:
                raise AssertionError(f"{attr_dim} inválido ({val_dim!r}) em {caminho_atual}")

    br = getattr(root, "border_radius", None)
    if isinstance(br, (int, float)) and not isinstance(br, bool):
        if not math.isfinite(br) or br < 0:
            raise AssertionError(f"border_radius inválido ({br!r}) em {caminho_atual}")

    if isinstance(root, ft.ProgressBar):
        val_pb = getattr(root, "value", None)
        if val_pb is not None:
            if not isinstance(val_pb, (int, float)) or isinstance(val_pb, bool):
                raise AssertionError(f"ProgressBar.value não-numérico ({val_pb!r}) em {caminho_atual}")
            if not math.isfinite(val_pb) or not (0.0 <= float(val_pb) <= 1.0):
                raise AssertionError(f"ProgressBar.value fora de [0.0, 1.0] ({val_pb!r}) em {caminho_atual}")

    if isinstance(root, ft.ListView):
        lv_h = getattr(root, "height", None)
        if lv_h is not None:
            if not isinstance(lv_h, (int, float)) or not math.isfinite(lv_h) or lv_h <= 0:
                raise AssertionError(f"ListView.height inválido ({lv_h!r}) em {caminho_atual}")

    filhos = getattr(root, "controls", None)
    if filhos is not None:
        eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
        scroll_mode = getattr(root, "scroll", None)
        tem_scroll = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in (
            ft.ScrollMode.AUTO,
            ft.ScrollMode.ADAPTIVE,
            ft.ScrollMode.ALWAYS,
            "auto",
            "adaptive",
            "always",
        )
        for idx, filho in enumerate(filhos):
            if filho is None:
                raise AssertionError(f"None encontrado em .controls[{idx}] de {caminho_atual}")
            exp_filho = getattr(filho, "expand", None)
            exp_ativo = (isinstance(exp_filho, bool) and exp_filho) or (
                isinstance(exp_filho, (int, float)) and not isinstance(exp_filho, bool)
            )
            if eh_wrap and exp_ativo:
                raise AssertionError(
                    f"ParentDataWidget inválido: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(wrap=True) em {caminho_atual}[{idx}]"
                )
            if tem_scroll and exp_ativo:
                raise AssertionError(
                    f"Unbounded BoxConstraints: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(scroll={scroll_mode!r}) em {caminho_atual}[{idx}]"
                )
            if isinstance(filho, ft.Control):
                _auditar_arvore_flet_anti_gray_box(filho, f"{caminho_atual}[{idx}]")

    for attr_single in ("content", "title", "subtitle", "leading", "trailing", "bottom_appbar", "floating_action_button"):
        sub = getattr(root, attr_single, None)
        if isinstance(sub, ft.Control):
            _auditar_arvore_flet_anti_gray_box(sub, f"{caminho_atual}.{attr_single}")

    for attr_list in ("actions",):
        lista = getattr(root, attr_list, None)
        if isinstance(lista, (list, tuple)):
            for idx, item in enumerate(lista):
                if item is None:
                    raise AssertionError(f"None encontrado em .{attr_list}[{idx}] de {caminho_atual}")
                if isinstance(item, ft.Control):
                    _auditar_arvore_flet_anti_gray_box(item, f"{caminho_atual}.{attr_list}[{idx}]")


# =============================================================================
# FIXTURES DE DADOS REALISTAS
# =============================================================================

def _make_contas(n: int = 3, *, saldo_mode: str = "positivo") -> list[dict]:
    nomes = [
        ("Santander", "conta_corrente", "#E11D48"),
        ("Itaú", "conta_corrente", "#EA580C"),
        ("MercadoPago", "conta_digital", "#0284C7"),
        ("Inter", "conta_digital", "#F97316"),
        ("Nubank", "conta_digital", "#7C3AED"),
    ]
    saldos_map = {
        "positivo": [1845.50, 920.00, 310.25, 450.00, 1200.00],
        "zero": [0.0, 0.0, 0.0, 0.0, 0.0],
        "negativo": [-350.75, -120.00, -45.50, -80.00, -10.00],
    }
    saldos = saldos_map[saldo_mode]
    contas = []
    for i in range(n):
        nome, tipo, cor = nomes[i % len(nomes)]
        if i >= len(nomes):
            nome = f"{nome} {i + 1}"
        contas.append(
            {
                "id": f"conta-{i + 1}",
                "nome": nome,
                "tipo": tipo,
                "cor": cor,
                "saldo_atual": saldos[i % len(saldos)],
                "saldo_inicial": 0.0,
                "entradas_periodo": 2500.0 if saldo_mode == "positivo" else 0.0,
                "saidas_periodo": 654.50 if saldo_mode != "zero" else 0.0,
            }
        )
    return contas


def _make_cartoes(n: int = 3) -> list[dict]:
    modelos = [
        ("Nubank Ultravioleta", "0362", "mastercard", "conta-1", "#2E1065", "#5B21B6", None, 10, 17, 5000.0, 3800.0, 1200.0),
        ("Santander SX", "4821", "visa", "conta-1", "#450A0A", "#991B1B", None, 28, 7, 3000.0, 2100.0, 900.0),
        ("Itaú Click", "9910", "mastercard", "conta-2", "#172554", "#9A3412", None, 15, 22, 4200.0, 4200.0, 0.0),
        ("Inter Black", "7744", "mastercard", "conta-4", "#18181B", "#C2410C", None, 5, 12, 8000.0, 6500.0, 1500.0),
        ("MercadoPago Visa", "1122", "visa", "conta-3", "#0B1B3D", "#1D4ED8", None, 20, 27, 2500.0, 2000.0, 500.0),
        ("Samsung Itaucard", "5566", "visa", None, "#0F172A", "#1E293B", None, 2, 10, 3500.0, 3100.0, 400.0),
        ("DemBase Esmeralda", "8899", "elo", "conta-2", "#064E3B", "#059669", None, 12, 19, 6000.0, 5400.0, 600.0),
        ("C6 Carbon", "3344", "mastercard", None, "#1C1917", "#92400E", None, 18, 25, 10000.0, 8200.0, 1800.0),
    ]
    cartoes = []
    for i in range(n):
        m = modelos[i % len(modelos)]
        cartoes.append(
            {
                "id": f"card-{i + 1}",
                "nome": m[0] if i < len(modelos) else f"{m[0]} {i + 1}",
                "ultimos_digitos": m[1],
                "bandeira": m[2],
                "conta_id": m[3],
                "cor_primaria": m[4],
                "cor_secundaria": m[5],
                "cor_terciaria": m[6],
                "dia_fechamento": m[7],
                "dia_vencimento": m[8],
                "limite_total": m[9],
                "limite_disponivel": m[10],
                "fatura_atual": m[11],
                "ativo": True,
            }
        )
    return cartoes


def _make_faturas(mes: int = 12, ano: int = 2026) -> list[dict]:
    return [
        {"cartao_id": "card-1", "mes": mes, "ano": ano, "valor_total": 1200.0, "valor_pago": 0.0, "status": "aberta"},
        {"cartao_id": "card-2", "mes": mes, "ano": ano, "valor_total": 900.0, "valor_pago": 0.0, "status": "fechada"},
        {"cartao_id": "card-3", "mes": mes, "ano": ano, "valor_total": 450.0, "valor_pago": 450.0, "status": "paga"},
    ]


# =============================================================================
# 1. UNIFICAÇÃO & VÍNCULO (CONTAS <-> CARTÕES, ROTAS E SIDEBAR)
# =============================================================================

def test_unificacao_contagem_vinculos_e_exibicao_no_cartao():
    contas = _make_contas(3)
    cartoes = _make_cartoes(3)
    # card-1 -> conta-1, card-2 -> conta-1, card-3 -> conta-2
    contagem = ccv.contar_cartoes_por_conta(cartoes)
    assert contagem == {"conta-1": 2, "conta-2": 1}
    assert contagem.get("conta-3", 0) == 0

    # Verifica exibição da conta vinculada dentro do cartão físico
    card_ui = build_physical_card(
        cartoes[1],
        conta_nome="Santander",
        is_best_card=False,
        is_dark=True,
    )
    textos_card = " | ".join(_extrair_textos(card_ui))
    assert "Conta Santander" in textos_card
    assert "Vence 07" in textos_card
    assert "•••• 4821" in textos_card

    # Verifica pílula de cartões vinculados no card da conta na tela unificada
    body = ccv.build_contas_cartoes_content(
        contas=contas,
        cartoes=cartoes,
        faturas=_make_faturas(),
        mes=12,
        ano=2026,
        is_dark=True,
    )
    card_conta_1 = _encontrar_por_data(body, "conta_card_conta-1")
    card_conta_2 = _encontrar_por_data(body, "conta_card_conta-2")
    assert card_conta_1 is not None
    assert card_conta_2 is not None
    assert "2 cartões vinculados" in " | ".join(_extrair_textos(card_conta_1))
    assert "1 cartão vinculado" in " | ".join(_extrair_textos(card_conta_2))


def test_rotas_unificadas_e_sidebar_desktop():
    # Sidebar desktop unificada na ordem oficial
    labels_sidebar = [i["label"] for i in shell_view._NAV_ITEMS]
    assert "Contas & Cartões" in labels_sidebar
    assert "Contas" not in labels_sidebar
    assert "Cartões" not in labels_sidebar
    assert labels_sidebar == [
        "Início",
        "DemBoxes",
        "Plano de Ondas",
        "Contas & Cartões",
        "Calendário",
        "Relatórios",
    ]

    # Topbar resolve "Contas & Cartões" para todas as 3 rotas unificadas
    for rota in (router.ROTA_CONTAS_CARTOES, router.ROTA_CONTAS, router.ROTA_CARTOES):
        assert shell_view.resolver_titulo_topbar_desktop(rota, nome_curto="Denilson") == "Contas & Cartões"

    # Roteador resolve /contas-cartoes, /contas e /cartoes para builders válidos da tela unificada
    assert C.ROTA_CONTAS_CARTOES == "/contas-cartoes"
    for rota in ("/contas-cartoes", "/contas", "/cartoes"):
        res = router.resolver_rota(rota)
        assert res is not None, f"Rota {rota} não resolvida pelo roteador"
        rota_def, _match = res
        assert callable(rota_def.builder)

    from views import cartoes_view, contas_view
    assert callable(contas_view.criar_view_contas)
    assert callable(cartoes_view.criar_view_cartoes)


# =============================================================================
# 2. LUMINÂNCIA WCAG, AUTO-SUGESTÃO DE PRESET E CONTRASTE LIGHT MODE
# =============================================================================

def test_luminancia_contraste_automatico_escuro_e_claro():
    fg_dark = cs.get_card_foreground_colors(["#0F172A", "#1E293B"])
    assert fg_dark["is_light"] is False
    assert fg_dark["luminance"] < 0.55
    assert fg_dark["primary"] == "#FFFFFF"
    assert fg_dark["secondary"] == "#E2E8F0"

    fg_light = cs.get_card_foreground_colors(["#FEF08A", "#FFFFFF", "#FBCFE8"])
    assert fg_light["is_light"] is True
    assert fg_light["luminance"] >= 0.55
    assert fg_light["primary"] == "#0F172A"
    assert fg_light["secondary"] == "#334155"


@pytest.mark.parametrize(
    "nome_digitado,expected_preset_id",
    [
        ("Nubank", "ultravioleta"),
        ("nubank ultravioleta", "ultravioleta"),
        ("Santander", "carmim"),
        ("SANTANDER SX", "carmim"),
        ("Itaú", "marinho_cobre"),
        ("itau click", "marinho_cobre"),
        ("Inter", "grafite_laranja"),
        ("Banco Inter Black", "grafite_laranja"),
        ("MercadoPago", "azul_royal"),
        ("Mercado Pago Visa", "azul_royal"),
        ("Samsung", "azul_royal"),
        ("Samsung Itaucard", "azul_royal"),
    ],
)
def test_auto_sugestao_preset_por_nome(nome_digitado, expected_preset_id):
    sugestao = cs.suggest_card_preset(nome_digitado)
    assert sugestao is not None, f"Esperava preset para {nome_digitado!r}"
    assert sugestao["id"] == expected_preset_id
    assert len(sugestao["colors"]) >= 2


def test_contraste_light_mode_botoes_e_badges_primary():
    contas = _make_contas(3)
    cartoes = _make_cartoes(3)
    body_light = ccv.build_contas_cartoes_content(
        contas=contas,
        cartoes=cartoes,
        faturas=_make_faturas(),
        aba_cartoes="todos",
        mes=12,
        ano=2026,
        is_dark=False,
    )

    # Verifica botão "+ Novo Cartão", aba ativa "Todos" e badge "+N dias de prazo"
    ids_primary_esperados = ("btn_novo_cartao", "tab_cartoes_todos", "badge_melhor_cartao_prazo")
    for data_id in ids_primary_esperados:
        ctrl = _encontrar_por_data(body_light, data_id)
        assert ctrl is not None, f"Controle {data_id} não encontrado no Light Mode"
        assert str(ctrl.bgcolor).upper() == "#059669"
        for sub in _percorrer_controles(ctrl):
            if isinstance(sub, ft.Text):
                assert str(sub.color).upper() == "#FFFFFF", f"Texto em {data_id} deve ser #FFFFFF no Light Mode"

    # Verifica todo Container com bgcolor #059669 na tela inteira (inclui badge +N dias de prazo)
    achou_badge_prazo = False
    for c in _percorrer_controles(body_light):
        if isinstance(c, ft.Container) and str(getattr(c, "bgcolor", "") or "").upper() == "#059669":
            txts = [sub for sub in _percorrer_controles(c) if isinstance(sub, ft.Text)]
            for t in txts:
                assert str(t.color).upper() == "#FFFFFF", (
                    f"Container #059669 no Light Mode com texto {t.value!r} cor {t.color!r} != #FFFFFF"
                )
                if "dias de prazo" in str(t.value or ""):
                    achou_badge_prazo = True
    assert achou_badge_prazo, "Badge '+N dias de prazo' com fundo #059669 e texto #FFFFFF não encontrado"

    # Verifica também botão primário no modal de cartão em Light Mode
    dlg_light = build_cartao_modal(None, contas=contas, is_dark=False)
    achou_btn_modal = False
    for c in _percorrer_controles(dlg_light):
        if isinstance(c, ft.Container) and str(getattr(c, "bgcolor", "") or "").upper() == "#059669":
            for t in _percorrer_controles(c):
                if isinstance(t, ft.Text):
                    assert str(t.color).upper() == "#FFFFFF"
                    achou_btn_modal = True
    assert achou_btn_modal, "Botão primário #059669 com texto #FFFFFF não encontrado no modal Light Mode"


# =============================================================================
# 3. SCROLL LATERAL, OVERFLOW, COLUNAS 3x2, ABAS E FAIXA MELHOR CARTÃO
# =============================================================================

def test_scroll_lateral_contas_3_sem_overflow_e_4_com_overflow():
    itens_3 = [ft.Container(width=360, height=196) for _ in range(3)]
    bundle_3 = create_horizontal_carousel(itens_3, height=204.0, item_width=360.0, visible_capacity=3, is_dark=True)
    assert bundle_3.has_overflow is False
    assert bundle_3.nav_controls.visible is False
    assert not isinstance(bundle_3.track.content, ft.GestureDetector)

    itens_4 = [ft.Container(width=360, height=196) for _ in range(4)]
    bundle_4 = create_horizontal_carousel(itens_4, height=204.0, item_width=360.0, visible_capacity=3, is_dark=True)
    assert bundle_4.has_overflow is True
    assert bundle_4.nav_controls.visible is True
    assert isinstance(bundle_4.track.content, ft.GestureDetector)
    assert callable(bundle_4.track.content.on_scroll)
    assert len(bundle_4.nav_controls.controls) == 2


def test_cartoes_colunas_6_vs_7_vs_2_cartoes():
    # 6 cartões -> 3 colunas x 2 linhas, sem overflow horizontal
    cards_6 = [build_physical_card(c, is_dark=True) for c in _make_cartoes(6)]
    cols_6, alt_6 = group_items_into_columns(cards_6, item_width=356.0, item_height=198.0, rows_per_column=2, row_spacing=16.0)
    assert len(cols_6) == 3
    assert alt_6 == pytest.approx(198.0 * 2 + 16.0)
    bundle_6 = create_horizontal_carousel(cols_6, height=alt_6, item_width=356.0, visible_capacity=3, is_dark=True)
    assert bundle_6.has_overflow is False

    # 7 cartões -> 4 colunas (3x2 + 4ª coluna à direita), ativa overflow horizontal + on_scroll
    cards_7 = [build_physical_card(c, is_dark=True) for c in _make_cartoes(7)]
    cols_7, alt_7 = group_items_into_columns(cards_7, item_width=356.0, item_height=198.0, rows_per_column=2, row_spacing=16.0)
    assert len(cols_7) == 4
    assert alt_7 == pytest.approx(198.0 * 2 + 16.0)
    bundle_7 = create_horizontal_carousel(cols_7, height=alt_7, item_width=356.0, visible_capacity=3, is_dark=True)
    assert bundle_7.has_overflow is True
    assert bundle_7.nav_controls.visible is True
    assert isinstance(bundle_7.track.content, ft.GestureDetector)
    assert callable(bundle_7.track.content.on_scroll)

    # Filtro com 2 cartões -> apenas 1 linha limpa (altura == item_height, sem buraco embaixo)
    cards_2 = [build_physical_card(c, is_dark=True) for c in _make_cartoes(2)]
    cols_2, alt_2 = group_items_into_columns(cards_2, item_width=356.0, item_height=198.0, rows_per_column=2, row_spacing=16.0)
    assert len(cols_2) == 2
    assert alt_2 == pytest.approx(198.0)


def test_abas_cartoes_filtram_corretamente():
    cartoes = _make_cartoes(3)
    faturas = _make_faturas(mes=12, ano=2026)

    todos = ccv.filtrar_cartoes_por_aba(cartoes, faturas, "todos", mes=12, ano=2026)
    abertas = ccv.filtrar_cartoes_por_aba(cartoes, faturas, "abertas", mes=12, ano=2026)
    fechadas = ccv.filtrar_cartoes_por_aba(cartoes, faturas, "fechadas", mes=12, ano=2026)

    assert [c["id"] for c in todos] == ["card-1", "card-2", "card-3"]
    assert [c["id"] for c in abertas] == ["card-1"]
    assert [c["id"] for c in fechadas] == ["card-2", "card-3"]

    # Filtro combinado por conta vinculada
    por_conta_1 = ccv.filtrar_cartoes_por_aba(cartoes, faturas, "todos", mes=12, ano=2026, conta_id_filtro="conta-1")
    assert [c["id"] for c in por_conta_1] == ["card-1", "card-2"]


def test_faixa_melhor_cartao_unica_linha_horizontal_sem_wrap_com_expand():
    body = ccv.build_contas_cartoes_content(
        contas=_make_contas(3),
        cartoes=_make_cartoes(3),
        faturas=_make_faturas(),
        mes=12,
        ano=2026,
        is_dark=True,
    )
    banner = _encontrar_por_data(body, "faixa_melhor_cartao")
    assert banner is not None, "Banner 'Melhor cartão para comprar hoje' não encontrado"
    textos_banner = " | ".join(_extrair_textos(banner))
    assert "Melhor cartão para comprar hoje:" in textos_banner
    assert "dias de prazo" in textos_banner

    # Deve ser 1 única linha horizontal (ft.Row com wrap=False) sem Row(wrap=True) com expand
    assert isinstance(banner.content, ft.Row)
    assert not bool(getattr(banner.content, "wrap", False))
    for ctrl in _percorrer_controles(banner):
        if isinstance(ctrl, ft.Row) and bool(getattr(ctrl, "wrap", False)):
            for ch in (ctrl.controls or []):
                assert not getattr(ch, "expand", False)


# =============================================================================
# 4. COMPATIBILIDADE DE DADOS LEGADOS
# =============================================================================

def test_compatibilidade_cartao_legado_sem_novas_colunas():
    cartao_legado_com_cor = {
        "id": "legacy-1",
        "nome": "Cartão Antigo",
        "cor": "#7C3AED",
        "dia_fechamento": 10,
        "dia_vencimento": 17,
        "limite_total": 2000.0,
        "limite_disponivel": 1500.0,
    }
    cartao_legado_sem_cor = {
        "id": "legacy-2",
        "nome": "Cartão Sem Cor",
        "dia_fechamento": 5,
        "dia_vencimento": 12,
        "limite_total": 0.0,
        "limite_disponivel": 0.0,
    }

    cores_1 = cs.resolve_card_gradient_colors(cartao_legado_com_cor)
    assert len(cores_1) == 2
    assert cores_1[1] == "#7C3AED"

    cores_2 = cs.resolve_card_gradient_colors(cartao_legado_sem_cor)
    assert cores_2 == ["#0F172A", "#1E293B"]

    for legado in (cartao_legado_com_cor, cartao_legado_sem_cor):
        card_ctrl = build_physical_card(legado, is_dark=True)
        _auditar_arvore_flet_anti_gray_box(card_ctrl)
        textos = " | ".join(_extrair_textos(card_ctrl))
        assert legado["nome"] in textos
        assert "••••" not in textos

        dlg = build_cartao_modal(None, cartao_edicao=legado, contas=_make_contas(2), is_dark=False)
        _auditar_arvore_flet_anti_gray_box(dlg)


# =============================================================================
# 5. AUDITORIA RECURSIVA ANTI-GRAY-BOX (DARK & LIGHT, ESTADOS EXTREMOS, MODAL)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize(
    "cenario",
    [
        "padrao_positivo",
        "saldo_zero",
        "saldo_negativo",
        "vazio",
        "overflow_4_contas_7_cartoes",
        "loading",
        "privacidade",
        "mobile",
    ],
)
def test_auditoria_recursiva_anti_gray_box_contas_cartoes(is_dark, cenario):
    if cenario == "vazio":
        contas, cartoes, faturas = [], [], []
        is_loading, ocultar, mobile = False, False, False
    elif cenario == "saldo_zero":
        contas = _make_contas(3, saldo_mode="zero")
        cartoes = _make_cartoes(3)
        for c in cartoes:
            c["limite_total"] = 0.0
            c["limite_disponivel"] = 0.0
            c["fatura_atual"] = 0.0
        faturas = []
        is_loading, ocultar, mobile = False, False, False
    elif cenario == "saldo_negativo":
        contas = _make_contas(3, saldo_mode="negativo")
        cartoes = _make_cartoes(3)
        cartoes[0]["limite_disponivel"] = -250.0
        faturas = _make_faturas()
        is_loading, ocultar, mobile = False, False, False
    elif cenario == "overflow_4_contas_7_cartoes":
        contas = _make_contas(5, saldo_mode="positivo")
        cartoes = _make_cartoes(8)
        faturas = _make_faturas()
        is_loading, ocultar, mobile = False, False, False
    elif cenario == "loading":
        contas, cartoes, faturas = [], [], []
        is_loading, ocultar, mobile = True, False, False
    elif cenario == "privacidade":
        contas = _make_contas(3, saldo_mode="positivo")
        cartoes = _make_cartoes(3)
        faturas = _make_faturas()
        is_loading, ocultar, mobile = False, True, False
    elif cenario == "mobile":
        contas = _make_contas(4, saldo_mode="positivo")
        cartoes = _make_cartoes(4)
        faturas = _make_faturas()
        is_loading, ocultar, mobile = False, False, True
    else:
        contas = _make_contas(3, saldo_mode="positivo")
        cartoes = _make_cartoes(3)
        faturas = _make_faturas()
        is_loading, ocultar, mobile = False, False, False

    raiz = ccv.build_contas_cartoes_content(
        contas=contas,
        cartoes=cartoes,
        faturas=faturas,
        mes=12,
        ano=2026,
        is_dark=is_dark,
        is_mobile_view=mobile,
        ocultar_valores=ocultar,
        is_loading=is_loading,
    )
    _auditar_arvore_flet_anti_gray_box(raiz, f"contas_cartoes[{cenario}|dark={is_dark}]")

    if cenario == "privacidade":
        assert "R$ ••••" in " | ".join(_extrair_textos(raiz))


@pytest.mark.parametrize("is_dark", [True, False])
def test_auditoria_recursiva_anti_gray_box_modal_cartao(is_dark):
    contas = _make_contas(3)
    cartao = _make_cartoes(1)[0]

    dlg_novo = build_cartao_modal(None, contas=contas, is_dark=is_dark)
    _auditar_arvore_flet_anti_gray_box(dlg_novo, f"modal_novo[dark={is_dark}]")

    dlg_edit = build_cartao_modal(None, cartao_edicao=cartao, contas=contas, is_dark=is_dark)
    _auditar_arvore_flet_anti_gray_box(dlg_edit, f"modal_edit[dark={is_dark}]")


def test_seguranca_allow_public_signup_desabilitado():
    assert security.ALLOW_PUBLIC_SIGNUP is False
    assert security.allow_public_signup() is False
