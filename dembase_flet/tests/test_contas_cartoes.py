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
2. Gradientes Foscos Escuros, Luminância WCAG, Chip/Bandeira & Contraste Light Mode:
   - Presets Stitch exatos: Nubank, Santander, Itaú vs. Inter distintos,
     MercadoPago e Samsung;
   - Cartão legado com cor única neon/chapada (`#FF6B00`, `#EA580C`) recebe
     acabamento fosco escuro (nunca cor chapada berrante);
   - Cor do badge da conta `Santander` em vermelho/bordô (NUNCA azul);
   - Ausência de círculo branco sólido ao lado do chip e Mastercard com 2
     círculos sobrepostos em `ft.Stack`;
   - Gradiente escuro (`#0F172A -> #1E293B`) -> `#FFFFFF`;
   - Gradiente claro (`#FEF08A -> #FFFFFF -> #FBCFE8`) -> `#0F172A`;
   - Contraste Light Mode: botões/badges `#059669` usam texto `#FFFFFF`;
   - Zero literais hex de 8 dígitos (`#RRGGBBAA` / `#AARRGGBB`).
3. Paginação Limpa (ZERO scroll duplo):
   - Contas: 3 contas = 1 página (`has_overflow=False`); 4+ contas = 2 páginas
     (`has_overflow=True`, `< >` e bolinhas `• •`, navegação funcional entre página 1 e 2);
   - Cartões: 6 cartões = 1 página em grade 3×2; 7+ cartões = 2 páginas com
     navegação `< >` funcional; página com `<= 3` cartões renderiza 1 linha limpa;
   - Carrossel NÃO usa `on_scroll` (fim do scroll duplo) e possui
     `on_horizontal_drag_end` quando `total_pages > 1`;
   - Abas `Todos | Faturas Abertas | Faturas Fechadas` filtram corretamente;
   - Faixa `Melhor cartão para comprar hoje` é 1 única linha horizontal sem
     `Row(wrap=True)` com `expand`.
4. Compatibilidade de Dados Legados:
   - Cartão antigo sem `cor_secundaria`, `ultimos_digitos` e `conta_id` renderiza sem erro.
5. Validador Recursivo Anti-Gray-Box (Flet 1.0.1 / Flutter):
   - Árvore completa de `Contas & Cartões` em Dark e Light Mode (incluindo
     página 1 e página 2 de contas e cartões), com dados, vazio, loading,
     privacidade, mobile e saldos `0.0`, `< 0.0` e `> 0.0`;
   - Modal de cartão (`build_cartao_modal`) em Dark e Light Mode.
"""
from __future__ import annotations

import math
import pathlib
import re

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
    SmoothHorizontalCarousel,
    compute_drag_offset,
    compute_snap_page,
    create_paginated_carousel,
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
        ("Santander", "conta_corrente", None),  # legado sem cor -> auto-sugestão vermelho #EF4444
        ("Itaú", "conta_corrente", "#F59E0B"),
        ("MercadoPago", "conta_digital", "#3B82F6"),
        ("Inter", "conta_digital", "#F97316"),
        ("Nubank", "conta_digital", "#A855F7"),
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
        ("Santander SX", "4821", "visa", "conta-1", "#3F0A0E", "#88131A", None, 28, 7, 3000.0, 2100.0, 900.0),
        ("Itaú Click", "9910", "mastercard", "conta-2", "#172554", "#7C2D12", None, 15, 22, 4200.0, 4200.0, 0.0),
        ("Inter Black", "7744", "mastercard", "conta-4", "#1C1917", "#9A3412", None, 5, 12, 8000.0, 6500.0, 1500.0),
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
    contagem = ccv.contar_cartoes_por_conta(cartoes)
    assert contagem == {"conta-1": 2, "conta-2": 1}
    assert contagem.get("conta-3", 0) == 0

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
    labels_sidebar = [i["label"] for i in shell_view._NAV_ITEMS]
    assert "Contas & Cartões" in labels_sidebar
    assert "Contas" not in labels_sidebar
    assert "Cartões" not in labels_sidebar
    assert labels_sidebar == [
        "Início",
        "Contas & Cartões",
        "DemBoxes",
        "Investimentos",
        "Plano de Ondas",
        "Análises",
        "Relatórios",
    ]

    for rota in (router.ROTA_CONTAS_CARTOES, router.ROTA_CONTAS, router.ROTA_CARTOES):
        assert shell_view.resolver_titulo_topbar_desktop(rota, nome_curto="Denilson") == "Contas & Cartões"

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
# 2. GRADIENTES FOSCOS ESCUROS, LUMINÂNCIA, CHIP/BANDEIRA & CONTRASTE LIGHT
# =============================================================================

def test_gradientes_foscos_escuros_stitch_e_distincao_itau_vs_inter():
    esperados = {
        "Nubank": ("ultravioleta", ["#2E1065", "#5B21B6"]),
        "Santander": ("carmim", ["#3F0A0E", "#88131A"]),
        "Itaú": ("marinho_cobre", ["#172554", "#7C2D12"]),
        "Inter": ("grafite_laranja", ["#1C1917", "#9A3412"]),
        "MercadoPago": ("azul_royal", ["#0B1B3D", "#1D4ED8"]),
        "Samsung": ("carbono_black", ["#0F172A", "#1E293B"]),
    }
    for nome, (preset_id, cores_esperadas) in esperados.items():
        sug = cs.suggest_card_preset(nome)
        assert sug is not None, f"Preset não sugerido para {nome!r}"
        assert sug["id"] == preset_id
        assert sug["colors"] == cores_esperadas

    # Itaú e Inter devem ter gradientes completamente distintos
    assert cs.suggest_card_preset("Itaú")["colors"] != cs.suggest_card_preset("Inter")["colors"]
    assert cs.suggest_card_preset("Itaú")["cor_primaria"] != cs.suggest_card_preset("Inter")["cor_primaria"]
    assert cs.suggest_card_preset("Itaú")["cor_secundaria"] != cs.suggest_card_preset("Inter")["cor_secundaria"]


def test_cartao_legado_cor_neon_chapada_recebe_acabamento_fosco_escuro():
    # Cartão legado de banco conhecido -> usa gradiente fosco Stitch em vez da cor neon
    legado_itau = {"id": "leg-itau", "nome": "Itaú Click", "cor": "#FF6B00"}
    assert cs.resolve_card_gradient_colors(legado_itau) == ["#172554", "#7C2D12"]

    # Cartão legado de banco genérico com cor única neon/chapada -> mistura com #0F172A
    for neon in ("#FF6B00", "#EA580C"):
        legado_outro = {"id": f"leg-{neon}", "nome": "Cartão Genérico", "cor": neon}
        cores = cs.resolve_card_gradient_colors(legado_outro)
        assert len(cores) == 2
        assert neon not in cores, f"Cor chapada berrante {neon} não pode sair crua no gradiente!"
        assert cores[0] != cores[1]
        # Ambas as cores devem ser escuras/foscas (luminância baixa < 0.35)
        for c in cores:
            assert cs.relative_luminance(c) < 0.35, f"Cor {c} clara/berrante demais para acabamento fosco!"


def test_badge_conta_santander_vermelho_bordo_nunca_azul():
    # Mesmo passando cor_fallback azul, Santander DEVE ser vermelho/bordô!
    badge_santander = cs.get_bank_badge_colors("Santander", cor_fallback="#0284C7")
    assert badge_santander["icon"] in ("#EF4444", "#991B1B", "#DC2626")
    assert not badge_santander["icon"].startswith("#02") and not badge_santander["icon"].startswith("#3B")
    assert "," in badge_santander["bg"]
    assert len(badge_santander["icon"]) == 7

    # Na árvore renderizada, o card Santander usa o ícone vermelho/bordô
    body = ccv.build_contas_cartoes_content(
        contas=_make_contas(3),
        cartoes=_make_cartoes(3),
        faturas=_make_faturas(),
        mes=12,
        ano=2026,
        is_dark=True,
    )
    card_santander = _encontrar_por_data(body, "conta_card_conta-1")
    assert card_santander is not None
    icones_banco = [
        c for c in _percorrer_controles(card_santander)
        if isinstance(c, ft.Icon) and c.icon == ft.Icons.ACCOUNT_BALANCE_OUTLINED
    ]
    assert len(icones_banco) == 1
    assert str(icones_banco[0].color).upper() == "#EF4444"


def test_chip_sem_circulo_branco_solido_e_mastercard_stack_dois_circulos():
    card_mc = build_physical_card(_make_cartoes(1)[0], is_dark=True)

    # 1) Nenhum Container circular branco sólido (#FFFFFF) no topo ao lado do chip
    for c in _percorrer_controles(card_mc):
        if isinstance(c, ft.Container):
            bg = str(getattr(c, "bgcolor", "") or "").upper()
            br = getattr(c, "border_radius", None)
            if isinstance(br, (int, float)) and br >= 999:
                assert bg != "#FFFFFF", "Encontrado círculo branco sólido proibido no cartão físico!"

    # 2) Ícone contactless presente sem fundo sólido
    contactless_icons = [
        c for c in _percorrer_controles(card_mc)
        if isinstance(c, ft.Icon)
        and c.icon in (getattr(ft.Icons, "CONTACTLESS_OUTLINED", None), getattr(ft.Icons, "WIFI", None))
    ]
    assert len(contactless_icons) == 1

    # 3) Mastercard renderizado como ft.Stack com 2 círculos sobrepostos (#EB001B e #F79E1B)
    stacks = [c for c in _percorrer_controles(card_mc) if isinstance(c, ft.Stack)]
    assert len(stacks) == 1
    circulos = [ch for ch in stacks[0].controls if isinstance(ch, ft.Container)]
    assert len(circulos) == 2
    bgs = [str(ch.bgcolor or "").upper() for ch in circulos]
    assert any(bg.startswith("#EB001B") for bg in bgs)
    assert any(bg.startswith("#F79E1B") for bg in bgs)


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

    for data_id in ("btn_novo_cartao", "tab_cartoes_todos", "badge_melhor_cartao_prazo"):
        ctrl = _encontrar_por_data(body_light, data_id)
        assert ctrl is not None, f"Controle {data_id} não encontrado no Light Mode"
        assert str(ctrl.bgcolor).upper() == "#059669"
        for sub in _percorrer_controles(ctrl):
            if isinstance(sub, ft.Text):
                assert str(sub.color).upper() == "#FFFFFF"

    dlg_light = build_cartao_modal(None, contas=contas, is_dark=False)
    achou_btn_modal = False
    for c in _percorrer_controles(dlg_light):
        if isinstance(c, ft.Container) and str(getattr(c, "bgcolor", "") or "").upper() == "#059669":
            for t in _percorrer_controles(c):
                if isinstance(t, ft.Text):
                    assert str(t.color).upper() == "#FFFFFF"
                    achou_btn_modal = True
    assert achou_btn_modal


def test_zero_hex_8_digitos_nos_modulos_contas_cartoes():
    root = pathlib.Path(__file__).resolve().parent.parent
    pat_hex8 = re.compile(r'["\']#[0-9a-fA-F]{8}["\']')
    alvos = [
        root / "core" / "card_styles.py",
        root / "views" / "widgets" / "physical_card.py",
        root / "views" / "widgets" / "horizontal_carousel.py",
        root / "views" / "widgets" / "cartao_modal.py",
        root / "views" / "widgets" / "contas_cartoes_mobile.py",
        root / "views" / "contas_cartoes_view.py",
    ]
    achados = []
    for p in alvos:
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if pat_hex8.search(line):
                achados.append(f"{p.name}:{i}: {line.strip()}")
    assert achados == [], f"Literais hex 8 dígitos encontrados:\n" + "\n".join(achados)


# =============================================================================
# 3. PAGINAÇÃO LIMPA (ZERO SCROLL DUPLO), ABAS E FAIXA MELHOR CARTÃO
# =============================================================================

def test_paginacao_contas_3_vs_4_sem_on_scroll_e_com_drag_horizontal():
    # 3 contas -> 1 página, sem overflow, sem setas/bolinhas, sem on_scroll
    itens_3 = [ft.Container(height=156.0, content=ft.Text(f"Conta {i + 1}")) for i in range(3)]
    b3 = create_paginated_carousel(itens_3, items_per_page=3, columns_per_row=3, row_height=156.0, is_dark=True)
    assert b3.has_overflow is False
    assert b3.total_pages == 1
    assert b3.nav_controls.visible is False
    for ctrl in _percorrer_controles(b3.track):
        assert getattr(ctrl, "on_scroll", None) is None, "Proibido usar on_scroll no carrossel paginado!"

    # 4 contas -> 2 páginas, setas < > + bolinhas • •, SmoothHorizontalCarousel com drag 1:1 e snap
    itens_4 = [ft.Container(height=156.0, content=ft.Text(f"Conta {i + 1}")) for i in range(4)]
    b4 = create_paginated_carousel(
        itens_4, items_per_page=3, columns_per_row=3, row_height=156.0, viewport_width=900.0, is_dark=True
    )
    assert b4.has_overflow is True
    assert b4.total_pages == 2
    assert b4.nav_controls.visible is True
    assert b4.current_page == 0
    assert isinstance(b4.carousel, SmoothHorizontalCarousel)

    # Verifica ausência total de on_scroll e on_tap (preserva clique nos cards) e presença dos 3 handlers de drag
    gds = [c for c in _percorrer_controles(b4.track) if isinstance(c, ft.GestureDetector)]
    assert len(gds) >= 1
    gd = gds[0]
    assert callable(getattr(gd, "on_horizontal_drag_start", None))
    assert callable(getattr(gd, "on_horizontal_drag_update", None))
    assert callable(getattr(gd, "on_horizontal_drag_end", None))
    assert getattr(gd, "on_tap", None) is None
    for ctrl in _percorrer_controles(b4.track):
        assert getattr(ctrl, "on_scroll", None) is None, "Proibido usar on_scroll no carrossel paginado!"

    # Navegação para página 2 e volta para página 1 via setas (< >)
    b4.next_page()
    assert b4.current_page == 1
    assert b4.carousel._sliding_track.left == pytest.approx(-900.0)
    _auditar_arvore_flet_anti_gray_box(b4.track, "contas_pagina_2")

    b4.prev_page()
    assert b4.current_page == 0
    assert b4.carousel._sliding_track.left == pytest.approx(0.0)


def test_paginacao_cartoes_6_em_3x2_7_em_2_paginas_e_2_em_1_linha_limpa():
    # 6 cartões -> 1 página em grade 3×2 (2 linhas), sem overflow
    cards_6 = [build_physical_card(c, width=None, height=172.0, is_dark=True) for c in _make_cartoes(6)]
    b6 = create_paginated_carousel(cards_6, items_per_page=6, columns_per_row=3, row_height=172.0, row_spacing=14.0, is_dark=True)
    assert b6.has_overflow is False
    assert b6.total_pages == 1
    assert b6.track.height == pytest.approx(172.0 * 2 + 14.0)

    # 7 cartões -> 2 páginas com SmoothHorizontalCarousel, navegação < > funcional
    cards_7 = [build_physical_card(c, width=None, height=172.0, is_dark=True) for c in _make_cartoes(7)]
    b7 = create_paginated_carousel(
        cards_7, items_per_page=6, columns_per_row=3, row_height=172.0, row_spacing=14.0, viewport_width=960.0, is_dark=True
    )
    assert b7.has_overflow is True
    assert b7.total_pages == 2
    assert b7.nav_controls.visible is True
    assert isinstance(b7.carousel, SmoothHorizontalCarousel)
    for ctrl in _percorrer_controles(b7.track):
        assert getattr(ctrl, "on_scroll", None) is None

    b7.next_page()
    assert b7.current_page == 1
    assert b7.carousel._sliding_track.left == pytest.approx(-960.0)
    assert len(b7.get_page_items(1)) == 1
    _auditar_arvore_flet_anti_gray_box(b7.track, "cartoes_pagina_2")

    # 2 cartões -> apenas 1 linha limpa (altura == row_height, sem buraco embaixo)
    cards_2 = [build_physical_card(c, width=None, height=172.0, is_dark=True) for c in _make_cartoes(2)]
    b2 = create_paginated_carousel(cards_2, items_per_page=6, columns_per_row=3, row_height=172.0, row_spacing=14.0, is_dark=True)
    assert b2.has_overflow is False
    assert b2.total_pages == 1
    assert b2.track.height == pytest.approx(172.0)


def test_abas_cartoes_filtram_corretamente():
    cartoes = _make_cartoes(3)
    faturas = _make_faturas(mes=12, ano=2026)

    todos = ccv.filtrar_cartoes_por_aba(cartoes, faturas, "todos", mes=12, ano=2026)
    abertas = ccv.filtrar_cartoes_por_aba(cartoes, faturas, "abertas", mes=12, ano=2026)
    fechadas = ccv.filtrar_cartoes_por_aba(cartoes, faturas, "fechadas", mes=12, ano=2026)

    assert [c["id"] for c in todos] == ["card-1", "card-2", "card-3"]
    assert [c["id"] for c in abertas] == ["card-1"]
    assert [c["id"] for c in fechadas] == ["card-2", "card-3"]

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
    assert banner is not None
    textos_banner = " | ".join(_extrair_textos(banner))
    assert "Melhor cartão para comprar hoje:" in textos_banner
    assert "dias de prazo" in textos_banner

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
    assert "#7C3AED" not in cores_1  # cor chapada foi escurecida/dessaturada para acabamento fosco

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
# 5. AUDITORIA RECURSIVA ANTI-GRAY-BOX (DARK & LIGHT, PÁGINA 1 E 2, MODAL)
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

    # Desktop: ausência absoluta de on_scroll; Mobile: scroll nativo 60fps SEM GestureDetector
    if mobile:
        for ctrl in _percorrer_controles(raiz):
            assert not isinstance(ctrl, ft.GestureDetector), "GestureDetector proibido no Mobile!"
            assert getattr(ctrl, "on_horizontal_drag_update", None) is None
            assert getattr(ctrl, "on_horizontal_drag_end", None) is None
            if getattr(ctrl, "on_scroll", None) is not None:
                assert isinstance(ctrl, ft.Row)
                assert ctrl.scroll == ft.ScrollMode.HIDDEN
                assert (ctrl.scroll_interval or 0) >= 100
    else:
        for ctrl in _percorrer_controles(raiz):
            assert getattr(ctrl, "on_scroll", None) is None, "Detectado on_scroll residual no Desktop!"

    if cenario == "privacidade":
        assert "R$ ••••" in " | ".join(_extrair_textos(raiz))


@pytest.mark.parametrize("is_dark", [True, False])
def test_auditoria_recursiva_anti_gray_box_pagina_1_e_2_dark_e_light(is_dark):
    contas_cards = [ft.Container(height=156.0, content=ft.Text(f"Banco {i + 1}")) for i in range(4)]
    bc = create_paginated_carousel(contas_cards, items_per_page=3, columns_per_row=3, row_height=156.0, is_dark=is_dark)
    _auditar_arvore_flet_anti_gray_box(bc.track, f"contas_p1[dark={is_dark}]")
    _auditar_arvore_flet_anti_gray_box(bc.nav_controls, f"contas_nav_p1[dark={is_dark}]")
    bc.next_page()
    _auditar_arvore_flet_anti_gray_box(bc.track, f"contas_p2[dark={is_dark}]")

    cartoes_cards = [build_physical_card(c, width=None, height=172.0, is_dark=is_dark) for c in _make_cartoes(7)]
    bk = create_paginated_carousel(cartoes_cards, items_per_page=6, columns_per_row=3, row_height=172.0, is_dark=is_dark)
    _auditar_arvore_flet_anti_gray_box(bk.track, f"cartoes_p1[dark={is_dark}]")
    _auditar_arvore_flet_anti_gray_box(bk.nav_controls, f"cartoes_nav_p1[dark={is_dark}]")
    bk.next_page()
    _auditar_arvore_flet_anti_gray_box(bk.track, f"cartoes_p2[dark={is_dark}]")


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


# =============================================================================
# 6. HOTFIX "CONTAS COLORIDAS" — ZERO CORTE NO RODAPÉ, TONS SUAVES E MODAL CONTA
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_zero_corte_rodape_contas_e_altura_confortavel_kpis(is_dark):
    contas = _make_contas(4)
    cartoes = _make_cartoes(4)
    body = ccv.build_contas_cartoes_content(
        contas=contas,
        cartoes=cartoes,
        faturas=_make_faturas(),
        mes=12,
        ano=2026,
        is_dark=is_dark,
    )

    # 1) Cards de contas: height is None ou >= 195, gradiente vertical 3 cores e rodapé completo visível
    for cid in ("conta-1", "conta-2", "conta-3"):
        card = _encontrar_por_data(body, f"conta_card_{cid}")
        assert card is not None, f"Card {cid} não encontrado"
        assert card.height is None or card.height >= 195, (
            f"Card {cid} tem height={card.height} apertado demais (risco de cortar rodapé)"
        )
        grad = getattr(card, "gradient", None)
        assert isinstance(grad, ft.LinearGradient), f"Card {cid} deveria ter LinearGradient vertical"
        assert grad.begin == ft.Alignment(0, -1)
        assert grad.end == ft.Alignment(0, 1)
        assert len(grad.colors) == 3
        assert grad.stops == [0.0, 0.48, 1.0]
        txts = " | ".join(_extrair_textos(card))
        assert "Ver extrato ›" in txts
        assert ("cartão vinculado" in txts) or ("cartões vinculados" in txts) or ("Sem cartões" in txts)

    # 2) create_paginated_carousel com row_height=None: 1 página sem altura fixa; 2+ páginas com min_viewport_height folgado
    itens_3 = [ft.Container(content=ft.Text(f"Conta {i}")) for i in range(3)]
    bundle_3 = create_paginated_carousel(itens_3, items_per_page=3, columns_per_row=3, row_height=None, is_dark=is_dark)
    assert bundle_3.track.height is None
    assert bundle_3.has_overflow is False
    _auditar_arvore_flet_anti_gray_box(bundle_3.track, f"contas_row_height_none_1p[dark={is_dark}]")

    itens_4 = [ft.Container(content=ft.Text(f"Conta {i}")) for i in range(4)]
    bundle_4 = create_paginated_carousel(itens_4, items_per_page=3, columns_per_row=3, row_height=None, is_dark=is_dark)
    assert bundle_4.has_overflow is True
    assert bundle_4.track.height is None or bundle_4.track.height >= 220.0
    _auditar_arvore_flet_anti_gray_box(bundle_4.track, f"contas_row_height_none_2p[dark={is_dark}]")

    # 3) 4 KPIs do topo com altura confortável (>= 112 ou dinâmica)
    kpi_titulos = ("Saldo em Contas", "Limite Disponível", "Faturas Abertas", "Movimentação do Mês")
    kpis_encontrados = 0
    for c in _percorrer_controles(body):
        if isinstance(c, ft.Container) and getattr(c, "height", None) is not None:
            txts = " | ".join(_extrair_textos(c))
            if any(tit in txts for tit in kpi_titulos) and len(txts) < 120:
                assert c.height >= 112, f"KPI com altura apertada: {c.height}"
                kpis_encontrados += 1
    assert kpis_encontrados >= 4


@pytest.mark.parametrize("is_dark", [True, False])
def test_contas_coloridas_tons_suaves_neutro_e_legado(is_dark):
    assert len(cs.ACCOUNT_COLOR_PRESETS) == 10
    assert any(p["id"] == "neutro" and p["hex"] is None for p in cs.ACCOUNT_COLOR_PRESETS)

    st_santander = cs.get_account_card_style({"nome": "Santander", "cor": None}, is_dark=is_dark)
    st_itau = cs.get_account_card_style({"nome": "Itaú", "cor": None}, is_dark=is_dark)
    st_mp = cs.get_account_card_style({"nome": "MercadoPago", "cor": None}, is_dark=is_dark)

    # Gradientes suaves verticais de 3 cores (morrendo em 0.48) distintos para Santander, Itaú e MercadoPago
    expected_alpha = "0.13" if is_dark else "0.09"
    expected_surface = "#141B26" if is_dark else "#FFFFFF"
    for st in (st_santander, st_itau, st_mp):
        assert st["is_neutral"] is False
        assert isinstance(st["gradient_colors"], list) and len(st["gradient_colors"]) == 3
        assert st["gradient_colors"] == [
            f"{st['base_color']},{expected_alpha}",
            expected_surface,
            expected_surface,
        ]
        assert st["gradient_stops"] == [0.0, 0.48, 1.0]
        assert st["border_color"] == f"{st['base_color']},0.20"

    assert st_santander["base_color"] == "#EF4444"
    assert st_itau["base_color"] == "#F59E0B"
    assert st_mp["base_color"] == "#3B82F6"
    assert len({st_santander["gradient_colors"][0], st_itau["gradient_colors"][0], st_mp["gradient_colors"][0]}) == 3

    # Card neutro explícito
    st_neutro = cs.get_account_card_style({"nome": "Santander", "cor": "neutro"}, is_dark=is_dark)
    assert st_neutro["is_neutral"] is True
    assert st_neutro["gradient_colors"] is None
    assert st_neutro["base_color"] is None

    # Legado sem cor e sem banco conhecido -> cai no neutro
    st_gen = cs.get_account_card_style({"nome": "Carteira Física", "cor": None}, is_dark=is_dark)
    assert st_gen["is_neutral"] is True
    assert st_gen["gradient_colors"] is None


@pytest.mark.parametrize("is_dark", [True, False])
def test_modal_conta_cor_preview_auto_sugestao_e_persistencia(is_dark):
    import services.supabase_client as db

    # Normalização de persistência de cor no backend
    assert db._normalizar_cor_conta(None) == "neutro"
    assert db._normalizar_cor_conta("") == "neutro"
    assert db._normalizar_cor_conta("Neutro") == "neutro"
    assert db._normalizar_cor_conta("#ef4444") == "#EF4444"
    assert db._normalizar_cor_conta("3b82f6") == "#3B82F6"

    # Modal "+ Nova Conta" (criação)
    dlg_novo = ccv.build_conta_modal(None, is_dark=is_dark)
    _auditar_arvore_flet_anti_gray_box(dlg_novo, f"conta_modal_novo[dark={is_dark}]")
    assert _encontrar_por_data(dlg_novo, "conta_modal_preview") is not None
    assert _encontrar_por_data(dlg_novo, "conta_modal_presets") is not None
    assert _encontrar_por_data(dlg_novo, "conta_modal_hex") is not None
    assert "Cor do Card (tom suave)" in " | ".join(_extrair_textos(dlg_novo))

    # Auto-sugestão ao digitar nome do banco no campo Nome
    tf_nome = next(
        (c for c in _percorrer_controles(dlg_novo) if isinstance(c, ft.TextField) and "Nome" in str(c.label or "")),
        None,
    )
    assert tf_nome is not None and callable(tf_nome.on_change)
    tf_nome.value = "Nubank"
    tf_nome.on_change(type("E", (), {"control": tf_nome})())
    tf_hex = _encontrar_por_data(dlg_novo, "conta_modal_hex")
    assert str(tf_hex.value or "").upper() == "#A855F7"

    # Modal "Editar Conta" com conta legada (cor=None) e conta colorida
    for conta_sample in (
        {"id": "c-leg", "nome": "Santander", "tipo": "corrente", "cor": None, "saldo_inicial": 100.0},
        {"id": "c-neu", "nome": "Carteira", "tipo": "dinheiro", "cor": "neutro", "saldo_inicial": 50.0},
    ):
        dlg_ed = ccv.build_conta_modal(None, conta_edicao=conta_sample, is_dark=is_dark)
        _auditar_arvore_flet_anti_gray_box(dlg_ed, f"conta_modal_edit_{conta_sample['id']}[dark={is_dark}]")


# =============================================================================
# 7. UX POLIMENTO "DRAG & PEEK" — SMOOTH HORIZONTAL CAROUSEL
# =============================================================================

def test_drag_peek_logica_pura_offset_elastico_e_snap():
    # 1) compute_drag_offset dentro dos limites -> 1:1
    assert compute_drag_offset(0.0, -120.0, -960.0, 0.0) == pytest.approx(-120.0)
    # 2) Resistência elástica e teto de overscroll além da 1ª e última página
    over_left = compute_drag_offset(0.0, 200.0, -960.0, 0.0, resistance=0.28)
    assert 0.0 < over_left < 200.0
    huge_over_left = compute_drag_offset(0.0, 5000.0, -960.0, 0.0, resistance=0.28)
    assert huge_over_left <= 120.0
    huge_over_right = compute_drag_offset(-960.0, -5000.0, -960.0, 0.0, resistance=0.28)
    assert huge_over_right >= -960.0 - 120.0

    # 3) compute_snap_page: drag curto (< 15%) e velocidade baixa -> espiar e voltar
    assert compute_snap_page(0, 3, -80.0, 1000.0, primary_velocity=0.0) == 0
    assert compute_snap_page(1, 3, 100.0, 1000.0, primary_velocity=50.0) == 1

    # 4) Drag >= 15% ou velocidade rápida -> avança/volta clamped em [0, total_pages - 1]
    assert compute_snap_page(0, 3, -180.0, 1000.0, primary_velocity=0.0) == 1
    assert compute_snap_page(1, 3, 200.0, 1000.0, primary_velocity=0.0) == 0
    assert compute_snap_page(0, 3, -20.0, 1000.0, primary_velocity=-500.0) == 1
    assert compute_snap_page(1, 3, 20.0, 1000.0, primary_velocity=500.0) == 0
    # Clamp nas bordas
    assert compute_snap_page(0, 2, 400.0, 1000.0, primary_velocity=800.0) == 0
    assert compute_snap_page(1, 2, -400.0, 1000.0, primary_velocity=-800.0) == 1


def test_drag_peek_simulacao_real_eventos_animacao_e_resize():
    itens = [ft.Container(height=172.0, content=ft.Text(f"Item {i + 1}")) for i in range(4)]
    bundle = create_paginated_carousel(
        itens, items_per_page=3, columns_per_row=3, row_height=172.0, viewport_width=1000.0, is_dark=True
    )
    car = bundle.carousel
    assert isinstance(car, SmoothHorizontalCarousel)
    assert car.current_page == 0
    assert car._sliding_track.left == pytest.approx(0.0)

    # 1) Espiar curto (< 15%) -> desliga animação no start, acompanha 1:1 no update, volta a 0 animado no end
    bundle.on_drag_start(type("E", (), {})())
    assert car._sliding_track.animate_position is None
    bundle.on_drag_update(type("E", (), {"delta_x": -80.0})())
    assert car._sliding_track.left == pytest.approx(-80.0)
    bundle.on_drag_end(type("E", (), {"primary_velocity": 0.0})())
    assert car.current_page == 0
    assert car._sliding_track.left == pytest.approx(0.0)
    assert isinstance(car._sliding_track.animate_position, ft.Animation)
    assert car._sliding_track.animate_position.duration == 260
    assert car._sliding_track.animate_position.curve == ft.AnimationCurve.EASE_OUT_CUBIC

    # 2) Arraste > 15% para a esquerda -> avança para página 1 com snap animado
    bundle.on_drag_start(type("E", (), {})())
    bundle.on_drag_update(type("E", (), {"delta_x": -220.0})())
    assert car._sliding_track.left == pytest.approx(-220.0)
    bundle.on_drag_end(type("E", (), {"primary_velocity": -100.0})())
    assert car.current_page == 1
    assert car._sliding_track.left == pytest.approx(-1000.0)

    # 3) Redimensionamento via set_viewport_width mantém alinhamento exato da página atual
    bundle.set_viewport_width(1200.0)
    assert bundle.viewport_width == pytest.approx(1200.0)
    assert car._sliding_track.left == pytest.approx(-1200.0)

    # 4) Bolinha/go_to_page(0) volta animado para 0
    bundle.go_to_page(0)
    assert car.current_page == 0
    assert car._sliding_track.left == pytest.approx(0.0)
    assert car._sliding_track.animate_position.duration == 260


def test_drag_peek_ativacao_condicional_contas_e_cartoes_e_clique_preservado():
    cliques_cartao: list[str] = []
    cliques_conta: list[str] = []

    # Caso 1: 3 contas e 3 cartões -> sem overflow em ambos
    root_3 = ccv.build_contas_cartoes_content(
        contas=_make_contas(3),
        cartoes=_make_cartoes(3),
        faturas=_make_faturas(),
        mes=12,
        ano=2026,
        is_dark=True,
        viewport_width=1024.0,
    )
    assert root_3._bundle_contas.has_overflow is False
    assert root_3._bundle_cartoes.has_overflow is False

    # Caso 2: 4 contas e 7 cartões -> SmoothHorizontalCarousel ativo em ambos + clique preservado + zero on_scroll
    root_ov = ccv.build_contas_cartoes_content(
        contas=_make_contas(4),
        cartoes=_make_cartoes(7),
        faturas=_make_faturas(),
        mes=12,
        ano=2026,
        is_dark=False,
        viewport_width=1024.0,
        on_click_cartao=lambda c: cliques_cartao.append(str(c.get("id"))),
        on_click_conta_extrato=lambda c: cliques_conta.append(str(c.get("id"))),
    )
    assert root_ov._bundle_contas.has_overflow is True
    assert root_ov._bundle_cartoes.has_overflow is True
    assert isinstance(root_ov._bundle_contas.carousel, SmoothHorizontalCarousel)
    assert isinstance(root_ov._bundle_cartoes.carousel, SmoothHorizontalCarousel)
    assert root_ov._bundle_contas.viewport_width == pytest.approx(1024.0)
    assert root_ov._bundle_cartoes.viewport_width == pytest.approx(1024.0)

    for ctrl in _percorrer_controles(root_ov):
        assert getattr(ctrl, "on_scroll", None) is None
        if isinstance(ctrl, ft.GestureDetector):
            assert getattr(ctrl, "on_tap", None) is None

    # Dispara clique em um cartão físico dentro do carrossel
    card_ctrl = next(
        (c for c in _percorrer_controles(root_ov) if isinstance(c, ft.Container) and isinstance(getattr(c, "data", None), dict) and c.data.get("cartao_id") == "card-1"),
        None,
    )
    assert card_ctrl is not None and callable(card_ctrl.on_click)
    card_ctrl.on_click(None)
    assert cliques_cartao == ["card-1"]

    _auditar_arvore_flet_anti_gray_box(root_ov, "drag_peek_overflow_light")


# =============================================================================
# 8. MOBILE CONTAS & CARTÕES (WIDTH < 1024PX — DARK & LIGHT, DRAG & PEEK,
#    LISTA VERTICAL, AÇÕES RÁPIDAS, FILTRO VINCULADO, URGÊNCIA, SHELL E E2E)
# =============================================================================

class _DummySession:
    def __init__(self) -> None:
        self._store: dict = {}

    @property
    def store(self):
        return self

    def get(self, key: str, default=None):
        return self._store.get(key, default)

    def set(self, key: str, value) -> None:
        self._store[key] = value

    def remove(self, key: str) -> None:
        self._store.pop(key, None)


class _DummyPage:
    def __init__(self, *, width: float = 390.0, is_dark: bool = True) -> None:
        self.width = width
        self.height = 844.0
        self.route = "/contas-cartoes"
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.session = _DummySession()
        self.session.set("preferencia_tema", "dark" if is_dark else "light")
        self.overlay: list = []
        self.views: list = []
        self.loop = None
        self.on_resize = None
        self.updated = False

    def update(self) -> None:
        self.updated = True

    def show_dialog(self, dlg) -> None:
        self.overlay.append(dlg)

    def pop_dialog(self) -> None:
        if self.overlay:
            self.overlay.pop()


@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_1_conta_largura_total_sem_peek_e_sem_indicador(is_dark):
    from views.widgets.contas_cartoes_mobile import (
        MobileBankCarousel,
        build_contas_cartoes_mobile_content,
    )

    root = build_contas_cartoes_mobile_content(
        contas=_make_contas(1),
        cartoes=_make_cartoes(2),
        faturas=_make_faturas(),
        mes=12,
        ano=2026,
        is_dark=is_dark,
        viewport_width=358.0,
    )
    _auditar_arvore_flet_anti_gray_box(root, f"mobile_1_conta[dark={is_dark}]")

    car = root._bundle_contas
    assert isinstance(car, MobileBankCarousel)
    assert car.total_cards == 1
    assert car.has_peek is False
    assert car.card_width == pytest.approx(358.0)
    assert car.indicator.visible is False
    assert car.track.height == pytest.approx(218.0)
    assert car.track.clip_behavior == ft.ClipBehavior.HARD_EDGE
    # 1 única conta não usa GestureDetector de arraste horizontal
    assert [c for c in _percorrer_controles(car.track) if isinstance(c, ft.GestureDetector)] == []


@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_3_contas_scroll_nativo_60fps_indicador_e_navegacao(is_dark):
    from views.widgets.contas_cartoes_mobile import (
        MobileBankCarousel,
        build_contas_cartoes_mobile_content,
    )

    root = build_contas_cartoes_mobile_content(
        contas=_make_contas(3),
        cartoes=_make_cartoes(3),
        faturas=_make_faturas(),
        mes=12,
        ano=2026,
        is_dark=is_dark,
        viewport_width=358.0,
    )
    _auditar_arvore_flet_anti_gray_box(root, f"mobile_3_contas[dark={is_dark}]")

    car = root._bundle_contas
    assert isinstance(car, MobileBankCarousel)
    assert car.total_cards == 3
    assert car.has_peek is True
    # ~88% de largura útil -> peek entre 20px e 36px à direita
    assert 358.0 * 0.85 <= car.card_width <= 358.0 * 0.90
    peek_px = 358.0 - car.card_width - car.gap
    assert 20.0 <= peek_px <= 36.0
    assert car.track.height == pytest.approx(218.0)
    assert car.track.clip_behavior == ft.ClipBehavior.HARD_EDGE
    assert car.step_px == pytest.approx(car.card_width + car.gap)

    # Scroll horizontal nativo Flutter 60fps: ft.Row(scroll=HIDDEN, scroll_interval>=100), ZERO GestureDetector
    assert isinstance(car.scroll_row, ft.Row)
    assert car.scroll_row.scroll == ft.ScrollMode.HIDDEN
    assert (car.scroll_row.scroll_interval or 0) >= 100
    assert callable(car.scroll_row.on_scroll)
    for ctrl in _percorrer_controles(root):
        assert not isinstance(ctrl, ft.GestureDetector), "GestureDetector proibido na árvore Mobile!"
        assert getattr(ctrl, "on_horizontal_drag_update", None) is None
        assert getattr(ctrl, "on_horizontal_drag_end", None) is None

    # Cada slot de conta possui largura e altura finitas explícitas (sem expand dentro de scroll)
    for slot in car._card_slots:
        assert slot.width == pytest.approx(car.card_width)
        assert slot.height == pytest.approx(218.0)
        assert not getattr(slot, "expand", False)

    # Indicador 1/3 · deslize para o lado + setas < > + bolinhas acionando scroll_to
    counter = _encontrar_por_data(root, "mobile_bank_carousel_counter")
    assert counter is not None
    assert "1/3" in str(counter.value)
    assert "deslize para o lado" in str(counter.value)

    scroll_calls: list[dict] = []
    indicator_updates = [0]
    car.scroll_row.scroll_to = lambda **kw: scroll_calls.append(kw)
    car.indicator.update = lambda: indicator_updates.__setitem__(0, indicator_updates[0] + 1)

    # Navegação via seta > (next)
    btn_next = _encontrar_por_data(root, "mobile_bank_next")
    btn_prev = _encontrar_por_data(root, "mobile_bank_prev")
    assert btn_next is not None and callable(btn_next.on_click)
    assert btn_prev is not None and callable(btn_prev.on_click)

    btn_next.on_click(None)
    assert car.current_index == 1
    assert "2/3" in str(counter.value)
    assert len(scroll_calls) == 1
    assert scroll_calls[0]["offset"] == pytest.approx(car.step_px)
    assert scroll_calls[0]["duration"] == 260
    assert scroll_calls[0]["curve"] == ft.AnimationCurve.EASE_OUT_CUBIC
    assert indicator_updates[0] == 1

    # Navegação via bolinha (terceira conta -> index 2)
    dots = car._dots_row.controls
    assert len(dots) == 3 and callable(dots[2].on_click)
    dots[2].on_click(None)
    assert car.current_index == 2
    assert "3/3" in str(counter.value)
    assert scroll_calls[-1]["offset"] == pytest.approx(2.0 * car.step_px)

    # Navegação via seta < (prev)
    btn_prev.on_click(None)
    assert car.current_index == 1
    assert "2/3" in str(counter.value)
    assert scroll_calls[-1]["offset"] == pytest.approx(car.step_px)

    # Redimensionamento atualiza largura dos slots e mantém alinhamento
    car.set_viewport_width(400.0)
    assert car.viewport_width == pytest.approx(400.0)
    assert car.card_width == pytest.approx(round(400.0 * 0.88, 1))
    assert all(slot.width == pytest.approx(car.card_width) for slot in car._card_slots)
    _auditar_arvore_flet_anti_gray_box(root, f"mobile_3_contas_after_nav[dark={is_dark}]")


def test_mobile_calcular_indice_scroll_horizontal_e_on_scroll_noop(monkeypatch):
    import asyncio
    import inspect
    from views.widgets.contas_cartoes_mobile import (
        MobileBankCarousel,
        calcular_indice_scroll_horizontal,
    )

    # 1) Função pura: bordas, metade do passo, passo completo, overflow e inválidos
    cw, sp, total = 315.0, 12.0, 3
    step = cw + sp  # 327.0
    assert calcular_indice_scroll_horizontal(0.0, cw, sp, total) == 0
    assert calcular_indice_scroll_horizontal(-50.0, cw, sp, total) == 0
    assert calcular_indice_scroll_horizontal(step * 0.49, cw, sp, total) == 0
    assert calcular_indice_scroll_horizontal(step * 0.51, cw, sp, total) == 1
    assert calcular_indice_scroll_horizontal(step, cw, sp, total) == 1
    assert calcular_indice_scroll_horizontal(step * 2.0, cw, sp, total) == 2
    assert calcular_indice_scroll_horizontal(step * 10.0, cw, sp, total) == 2  # clamp superior
    assert calcular_indice_scroll_horizontal(200.0, cw, sp, 1) == 0  # total <= 1
    assert calcular_indice_scroll_horizontal(200.0, cw, sp, 0) == 0
    assert calcular_indice_scroll_horizontal(200.0, 0.0, 0.0, 3) == 0  # step <= 0
    assert calcular_indice_scroll_horizontal(float("nan"), cw, sp, 3) == 0
    assert calcular_indice_scroll_horizontal(float("inf"), cw, sp, 3) == 0

    # 2) on_scroll: no-op absoluto (zero .update()) quando índice não muda;
    #    quando muda, atualiza EXCLUSIVAMENTE indicator (jamais page.update() / track / scroll_row)
    cards = [ft.Container(content=ft.Text(f"Banco {i + 1}")) for i in range(3)]
    car = MobileBankCarousel(cards, viewport_width=358.0, is_dark=True)

    counts = {"indicator": 0, "track": 0, "scroll_row": 0, "page": 0}
    scheduled_tasks: list[tuple] = []

    class _FakePageRunTask:
        def update(self):
            counts["page"] += 1

        def run_task(self, fn, *args):
            scheduled_tasks.append((fn, args))

    fake_page = _FakePageRunTask()
    monkeypatch.setattr(ft.Row, "page", property(lambda _self: fake_page))

    car.indicator.update = lambda: counts.__setitem__("indicator", counts["indicator"] + 1)
    car.track.update = lambda: counts.__setitem__("track", counts["track"] + 1)
    car.scroll_row.update = lambda: counts.__setitem__("scroll_row", counts["scroll_row"] + 1)

    # Eventos dentro do mesmo card (índice 0) -> ZERO .update()
    for px in (0.0, 20.0, 80.0, 140.0):
        idx = car.on_scroll(type("SE", (), {"pixels": px})())
        assert idx == 0
    assert counts == {"indicator": 0, "track": 0, "scroll_row": 0, "page": 0}

    # Evento cruzando metade do passo -> muda para índice 1 e chama APENAS indicator.update()
    idx_new = car.on_scroll(type("SE", (), {"pixels": car.step_px})())
    assert idx_new == 1
    assert car.current_index == 1
    assert counts == {"indicator": 1, "track": 0, "scroll_row": 0, "page": 0}

    # Novo evento ainda no índice 1 -> no-op novamente
    assert car.on_scroll(type("SE", (), {"pixels": car.step_px + 30.0})()) == 1
    assert counts == {"indicator": 1, "track": 0, "scroll_row": 0, "page": 0}

    # 3) Compatibilidade async com scroll_to corrotina nativa do Flet 1.0.1 via page.run_task
    assert inspect.iscoroutinefunction(ft.Row.scroll_to)
    car_async = MobileBankCarousel(cards, viewport_width=358.0, is_dark=True)
    car_async.go_to(2)
    assert len(scheduled_tasks) == 1
    assert scheduled_tasks[0][0] == car_async._scroll_to_offset_async
    assert scheduled_tasks[0][1] == (pytest.approx(2.0 * car_async.step_px),)
    assert counts["page"] == 0

    # Executa a corrotina agendada contra um mock async de scroll_to
    async_calls: list[dict] = []

    async def _mock_async_scroll_to(**kw):
        async_calls.append(kw)

    car_async.scroll_row.scroll_to = _mock_async_scroll_to
    asyncio.run(scheduled_tasks[0][0](*scheduled_tasks[0][1]))
    assert len(async_calls) == 1
    assert async_calls[0]["offset"] == pytest.approx(2.0 * car_async.step_px)
    assert async_calls[0]["duration"] == 260


def test_desktop_carousel_anti_flood_throttle_min_delta_e_anti_freeze_cancel():
    now_t = [100.0]
    itens = [ft.Container(height=172.0, content=ft.Text(f"Item {i + 1}")) for i in range(6)]
    car = SmoothHorizontalCarousel(
        itens,
        items_per_page=3,
        columns_per_row=3,
        row_height=172.0,
        viewport_width=1000.0,
        is_dark=True,
        clock=lambda: now_t[0],
    )

    # 1) Parâmetros anti-flood & wiring de on_horizontal_drag_cancel
    assert car.min_update_interval_ms >= 45.0
    assert car.min_delta_px >= 3.0
    gd = car._gesture_detector
    assert gd is not None
    assert (gd.drag_interval or 0) >= 45
    assert callable(getattr(gd, "on_horizontal_drag_cancel", None))
    assert getattr(gd, "on_tap", None) is None

    track_updates = [0]
    outer_updates = [0]
    car._sliding_track.update = lambda: track_updates.__setitem__(0, track_updates[0] + 1)
    car.track.update = lambda: outer_updates.__setitem__(0, outer_updates[0] + 1)

    car.on_drag_start(type("E", (), {})())
    assert car.is_dragging is True
    assert track_updates[0] == 1
    assert outer_updates[0] == 0

    # 2) Micro-variação (< 3px) descartada para UI (0 updates), mas acumulada em offset_px
    car.on_drag_update(type("E", (), {"delta_x": -1.5})())
    assert car.offset_px == pytest.approx(-1.5)
    assert track_updates[0] == 1
    assert car._sliding_track.left == pytest.approx(0.0)

    # 3) Acumulando >= 3px -> emite 1 frame em t=100.000
    car.on_drag_update(type("E", (), {"delta_x": -3.0})())
    assert car.offset_px == pytest.approx(-4.5)
    assert track_updates[0] == 2
    assert car._sliding_track.left == pytest.approx(-4.5)

    # 4) Flood dentro da janela de throttle (< 50ms) -> suprimido na UI mesmo com delta grande
    now_t[0] = 100.015
    car.on_drag_update(type("E", (), {"delta_x": -20.0})())
    now_t[0] = 100.035
    car.on_drag_update(type("E", (), {"delta_x": -25.0})())
    assert car.offset_px == pytest.approx(-49.5)
    assert track_updates[0] == 2  # nenhum flood emitido!
    assert outer_updates[0] == 0   # nunca atualiza container externo/página

    # 5) Após >= 50ms -> novo frame emitido exclusivamente na trilha interna
    now_t[0] = 100.055
    car.on_drag_update(type("E", (), {"delta_x": -10.5})())
    assert car.offset_px == pytest.approx(-60.0)
    assert track_updates[0] == 3
    assert car._sliding_track.left == pytest.approx(-60.0)
    assert outer_updates[0] == 0

    # 6) Anti-Freeze: on_drag_cancel (ex: mouse saiu da janela) reseta dragging e restaura página atual
    page_after_cancel = car.on_drag_cancel(type("E", (), {})())
    assert page_after_cancel == 0
    assert car.is_dragging is False
    assert car.current_page == 0
    assert car.offset_px == pytest.approx(0.0)
    assert car._sliding_track.left == pytest.approx(0.0)
    assert isinstance(car._sliding_track.animate_position, ft.Animation)
    assert gd.mouse_cursor == ft.MouseCursor.GRAB
    assert track_updates[0] == 4
    assert outer_updates[0] == 0


@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_7_cartoes_empilhados_verticalmente_e_padding_bottom(is_dark):
    root = ccv.build_contas_cartoes_content(
        contas=_make_contas(3),
        cartoes=_make_cartoes(7),
        faturas=_make_faturas(),
        mes=12,
        ano=2026,
        is_dark=is_dark,
        is_mobile_view=True,
        viewport_width=358.0,
    )
    _auditar_arvore_flet_anti_gray_box(root, f"mobile_7_cartoes[dark={is_dark}]")

    assert root._bundle_cartoes is None
    lista_cartoes = _encontrar_por_data(root, "mobile_cartoes_lista")
    assert isinstance(lista_cartoes, ft.Column)
    assert lista_cartoes.spacing == 12
    assert len(lista_cartoes.controls) == 7

    for card_ctrl in lista_cartoes.controls:
        assert isinstance(card_ctrl, ft.Container)
        assert card_ctrl.width is None
        assert card_ctrl.height is None
        assert isinstance(card_ctrl.data, dict) and card_ctrl.data.get("cartao_id")
        txts = " | ".join(_extrair_textos(card_ctrl))
        assert "Ver fatura ›" in txts
        assert "Lançar despesa" in txts

    spacer = _encontrar_por_data(root, "mobile_bottom_spacer")
    assert spacer is not None
    assert float(spacer.height) >= 96.0


@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("saldo_mode", ["zero", "negativo", "positivo", "vazio"])
def test_mobile_estados_vazios_e_saldos_extremos_dark_e_light(is_dark, saldo_mode):
    if saldo_mode == "vazio":
        contas, cartoes, faturas = [], [], []
    else:
        contas = _make_contas(3, saldo_mode=saldo_mode)
        cartoes = _make_cartoes(3)
        if saldo_mode == "zero":
            for c in cartoes:
                c["limite_total"] = 0.0
                c["limite_disponivel"] = 0.0
                c["fatura_atual"] = 0.0
            faturas = []
        elif saldo_mode == "negativo":
            cartoes[0]["limite_disponivel"] = -180.0
            faturas = _make_faturas()
        else:
            faturas = _make_faturas()

    root = ccv.build_contas_cartoes_content(
        contas=contas,
        cartoes=cartoes,
        faturas=faturas,
        mes=12,
        ano=2026,
        is_dark=is_dark,
        is_mobile_view=True,
        viewport_width=358.0,
    )
    _auditar_arvore_flet_anti_gray_box(root, f"mobile_{saldo_mode}[dark={is_dark}]")

    if saldo_mode == "vazio":
        assert _encontrar_por_data(root, "empty_contas") is not None
        assert _encontrar_por_data(root, "empty_cartoes") is not None
    else:
        assert _encontrar_por_data(root, "empty_contas") is None
        assert _encontrar_por_data(root, "empty_cartoes") is None
        for kpi_id in ("kpi_saldo_contas", "kpi_limite_disponivel", "kpi_faturas_abertas", "kpi_movimentacao_mes"):
            assert _encontrar_por_data(root, kpi_id) is not None


def test_mobile_quick_actions_lancar_despesa_e_transferir():
    despesas_chamadas: list[str] = []
    transferencias_chamadas: list[str] = []
    extratos_chamados: list[str] = []
    faturas_chamadas: list[str] = []

    root = ccv.build_contas_cartoes_content(
        contas=_make_contas(3),
        cartoes=_make_cartoes(3),
        faturas=_make_faturas(),
        mes=12,
        ano=2026,
        is_dark=True,
        is_mobile_view=True,
        viewport_width=358.0,
        on_lancar_despesa_cartao=lambda c: despesas_chamadas.append(str(c.get("id"))),
        on_transferir_conta=lambda c: transferencias_chamadas.append(str(c.get("id"))),
        on_click_conta_extrato=lambda c: extratos_chamados.append(str(c.get("id"))),
        on_click_cartao=lambda c: faturas_chamadas.append(str(c.get("id"))),
    )

    btn_desp_2 = _encontrar_por_data(root, "cartao_lancar_despesa_card-2")
    assert btn_desp_2 is not None and callable(btn_desp_2.on_click)
    btn_desp_2.on_click(None)
    assert despesas_chamadas == ["card-2"]

    btn_transf_1 = _encontrar_por_data(root, "conta_transferir_conta-1")
    assert btn_transf_1 is not None and callable(btn_transf_1.on_click)
    btn_transf_1.on_click(None)
    assert transferencias_chamadas == ["conta-1"]

    btn_ext_1 = _encontrar_por_data(root, "conta_extrato_conta-1")
    assert btn_ext_1 is not None and callable(btn_ext_1.on_click)
    btn_ext_1.on_click(None)
    assert extratos_chamados == ["conta-1"]

    btn_fat_2 = _encontrar_por_data(root, "cartao_fatura_card-2")
    assert btn_fat_2 is not None and callable(btn_fat_2.on_click)
    btn_fat_2.on_click(None)
    assert faturas_chamadas == ["card-2"]


def test_mobile_filtro_cartoes_vinculados_chip_removivel_e_restauracao():
    contas = _make_contas(3)
    cartoes = _make_cartoes(4)
    # card-1 e card-2 -> conta-1; card-3 -> conta-2; card-4 -> conta-4
    filtro_atual: list[str | None] = [None]

    def _render():
        return ccv.build_contas_cartoes_content(
            contas=contas,
            cartoes=cartoes,
            faturas=_make_faturas(),
            conta_filtro_id=filtro_atual[0],
            mes=12,
            ano=2026,
            is_dark=True,
            is_mobile_view=True,
            viewport_width=358.0,
            on_filtrar_por_conta=lambda cid: filtro_atual.__setitem__(0, cid),
        )

    # Inicialmente 4 cartões e sem chip de filtro ativo
    root_all = _render()
    lista_all = _encontrar_por_data(root_all, "mobile_cartoes_lista")
    assert len(lista_all.controls) == 4
    assert _encontrar_por_data(root_all, "chip_filtro_conta_ativo") is None

    # Clica na pílula "2 cartões vinculados" da conta-1 (Santander)
    pilula_vinc = _encontrar_por_data(root_all, "conta_vinculados_conta-1")
    assert pilula_vinc is not None and callable(pilula_vinc.on_click)
    assert "2 cartões vinculados" in " | ".join(_extrair_textos(pilula_vinc))
    pilula_vinc.on_click(None)
    assert filtro_atual[0] == "conta-1"

    # Re-renderiza filtrado: apenas card-1 e card-2 + chip removível "Banco: Santander ×"
    root_filt = _render()
    _auditar_arvore_flet_anti_gray_box(root_filt, "mobile_filtrado_conta_1")
    lista_filt = _encontrar_por_data(root_filt, "mobile_cartoes_lista")
    ids_visiveis = sorted(c.data["cartao_id"] for c in lista_filt.controls)
    assert ids_visiveis == ["card-1", "card-2"]

    chip = _encontrar_por_data(root_filt, "chip_filtro_conta_ativo")
    assert chip is not None and callable(chip.on_click)
    assert "Santander" in " | ".join(_extrair_textos(chip))
    assert "×" in " | ".join(_extrair_textos(chip))

    # Clica no chip para limpar o filtro e restaura todos os 4 cartões
    chip.on_click(None)
    assert filtro_atual[0] is None
    root_restored = _render()
    assert len(_encontrar_por_data(root_restored, "mobile_cartoes_lista").controls) == 4
    assert _encontrar_por_data(root_restored, "chip_filtro_conta_ativo") is None


def test_mobile_urgencia_vencimento_helper_e_destaque_visual_na_pilula():
    from datetime import date
    from views.widgets.contas_cartoes_mobile import calcular_urgencia_vencimento

    hoje_ref = date(2026, 12, 10)

    # 1) Vencida (dias < 0) com saldo pendente -> vencida (coral)
    u_venc = calcular_urgencia_vencimento(
        {"id": "c1", "dia_vencimento": 7, "fatura_atual": 500.0},
        {"valor_total": 500.0, "valor_pago": 0.0, "status": "fechada"},
        mes=12, ano=2026, hoje=hoje_ref,
    )
    assert u_venc["status_urgencia"] == "vencida"
    assert u_venc["dias_restantes"] == -3
    assert u_venc["is_urgente"] is True

    # 2) Próximo (0 <= dias <= 5) -> proximo (âmbar)
    u_prox = calcular_urgencia_vencimento(
        {"id": "c2", "dia_vencimento": 13, "fatura_atual": 300.0},
        {"valor_total": 300.0, "valor_pago": 0.0, "status": "aberta"},
        mes=12, ano=2026, hoje=hoje_ref,
    )
    assert u_prox["status_urgencia"] == "proximo"
    assert u_prox["dias_restantes"] == 3
    assert u_prox["is_urgente"] is True

    # 3) Normal (dias > 5)
    u_norm = calcular_urgencia_vencimento(
        {"id": "c3", "dia_vencimento": 22, "fatura_atual": 800.0},
        {"valor_total": 800.0, "valor_pago": 0.0, "status": "aberta"},
        mes=12, ano=2026, hoje=hoje_ref,
    )
    assert u_norm["status_urgencia"] == "normal"
    assert u_norm["dias_restantes"] == 12
    assert u_norm["is_urgente"] is False

    # 4) Fatura paga mesmo vencida -> normal (sem falso alerta)
    u_paga = calcular_urgencia_vencimento(
        {"id": "c4", "dia_vencimento": 5, "fatura_atual": 400.0},
        {"valor_total": 400.0, "valor_pago": 400.0, "status": "paga"},
        mes=12, ano=2026, hoje=hoje_ref,
    )
    assert u_paga["status_urgencia"] == "normal"
    assert u_paga["is_urgente"] is False

    # 5) Renderização na UI: pílulas recebem destaque âmbar (#F59E0B) e coral (#EF4444)
    cartoes = _make_cartoes(3)
    cartoes[0]["dia_vencimento"] = 13  # +3 dias -> proximo (âmbar)
    cartoes[1]["dia_vencimento"] = 7   # -3 dias -> vencida (coral)
    cartoes[2]["dia_vencimento"] = 25  # +15 dias -> normal
    faturas = [
        {"cartao_id": "card-1", "mes": 12, "ano": 2026, "valor_total": 1200.0, "valor_pago": 0.0, "status": "aberta"},
        {"cartao_id": "card-2", "mes": 12, "ano": 2026, "valor_total": 900.0, "valor_pago": 0.0, "status": "fechada"},
        {"cartao_id": "card-3", "mes": 12, "ano": 2026, "valor_total": 450.0, "valor_pago": 0.0, "status": "aberta"},
    ]
    root = ccv.build_contas_cartoes_content(
        contas=_make_contas(2),
        cartoes=cartoes,
        faturas=faturas,
        mes=12,
        ano=2026,
        hoje=hoje_ref,
        is_dark=True,
        is_mobile_view=True,
        viewport_width=358.0,
    )
    _auditar_arvore_flet_anti_gray_box(root, "mobile_urgencia_vencimento")

    pill_prox = _encontrar_por_data(root, "cartao_pill_card-1")
    pill_venc = _encontrar_por_data(root, "cartao_pill_card-2")
    pill_norm = _encontrar_por_data(root, "cartao_pill_card-3")
    assert pill_prox is not None and str(pill_prox.bgcolor).startswith("#F59E0B")
    assert pill_venc is not None and str(pill_venc.bgcolor).startswith("#EF4444")
    assert pill_norm is not None and not str(pill_norm.bgcolor).startswith(("#F59E0B", "#EF4444"))


@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_privacidade_mascara_todos_valores_financeiros(is_dark):
    root = ccv.build_contas_cartoes_content(
        contas=_make_contas(3),
        cartoes=_make_cartoes(3),
        faturas=_make_faturas(),
        mes=12,
        ano=2026,
        is_dark=is_dark,
        is_mobile_view=True,
        ocultar_valores=True,
        viewport_width=358.0,
    )
    _auditar_arvore_flet_anti_gray_box(root, f"mobile_privacidade[dark={is_dark}]")

    textos = " | ".join(_extrair_textos(root))
    assert "R$ ••••" in textos
    # Nenhum valor monetário real pode vazar quando privacidade está ativa
    for valor_real in ("1.845,50", "920,00", "1.200,00", "5.000,00", "3.800,00", "2.500,00"):
        assert valor_real not in textos, f"Valor real {valor_real} vazou no modo privacidade Mobile!"


def test_mobile_light_mode_contraste_e_paleta_stitch():
    root_light = ccv.build_contas_cartoes_content(
        contas=_make_contas(3),
        cartoes=_make_cartoes(3),
        faturas=_make_faturas(),
        aba_cartoes="todos",
        mes=12,
        ano=2026,
        is_dark=False,
        is_mobile_view=True,
        viewport_width=358.0,
    )
    _auditar_arvore_flet_anti_gray_box(root_light, "mobile_light_contraste")

    # KPIs Light Mode: fundo #FFFFFF, borda #E5E7EB
    for kpi_id in ("kpi_saldo_contas", "kpi_limite_disponivel", "kpi_faturas_abertas", "kpi_movimentacao_mes"):
        kpi = _encontrar_por_data(root_light, kpi_id)
        assert kpi is not None
        assert str(kpi.bgcolor).upper() == "#FFFFFF"
        assert str(kpi.border.top.color).upper() == "#E5E7EB"

    # Botões/badges sólidos primários: #059669 com texto/ícone #FFFFFF
    for data_id in ("btn_novo_cartao", "tab_cartoes_todos", "badge_melhor_cartao_prazo"):
        ctrl = _encontrar_por_data(root_light, data_id)
        assert ctrl is not None
        assert str(ctrl.bgcolor).upper() == "#059669"
        for sub in _percorrer_controles(ctrl):
            if isinstance(sub, ft.Text):
                assert str(sub.color).upper() == "#FFFFFF"
            elif isinstance(sub, ft.Icon):
                assert str(sub.color).upper() == "#FFFFFF"


@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_e2e_shell_e_view_unificada_sem_duplicacao_e_com_wiring_modal(monkeypatch, is_dark):
    import services.supabase_client as db
    from views.widgets import lancamento_sheet

    monkeypatch.setattr(
        db,
        "obter_lista_contas_resumo",
        lambda *_a, **_kw: {"contas": _make_contas(3), "resumo": {"saldo_total_atual": 3075.75}},
    )
    monkeypatch.setattr(db, "listar_cartoes", lambda *_a, **_kw: _make_cartoes(4))
    monkeypatch.setattr(db, "listar_faturas", lambda *_a, **_kw: _make_faturas())
    monkeypatch.setattr(db, "obter_resumo_cartoes", lambda *_a, **_kw: {"total_faturas_abertas": 2100.0})
    monkeypatch.setattr(db, "listar_membros", lambda *_a, **_kw: [])
    if hasattr(db, "contar_notificacoes_nao_lidas"):
        monkeypatch.setattr(db, "contar_notificacoes_nao_lidas", lambda *_a, **_kw: 0)

    chamadas_lancamento: list[dict] = []

    def _fake_abrir_lancamento(page, **kwargs):
        chamadas_lancamento.append(kwargs)

    monkeypatch.setattr(lancamento_sheet, "abrir_lancamento", _fake_abrir_lancamento)

    page = _DummyPage(width=390.0, is_dark=is_dark)
    assert shell_view.is_mobile_contas_cartoes(page) is True
    assert shell_view.is_mobile_contas_cartoes(_DummyPage(width=900.0, is_dark=is_dark)) is True
    assert shell_view.is_mobile_contas_cartoes(_DummyPage(width=1024.0, is_dark=is_dark)) is False
    assert shell_view.is_mobile_contas_cartoes(_DummyPage(width=1280.0, is_dark=is_dark)) is False

    view = ccv.criar_view_contas_cartoes(page)
    assert isinstance(view, ft.View)
    if not is_dark:
        assert str(view.bgcolor).upper() == "#F4F6F9"
    else:
        assert str(view.bgcolor).upper() == "#0B0F17"

    # Auditoria Anti-Gray-Box na árvore COMPLETA da ft.View (Top Bar + Corpo + Bottom Nav + FAB)
    for root_ctrl in view.controls:
        _auditar_arvore_flet_anti_gray_box(root_ctrl, f"e2e_mobile_view[dark={is_dark}]")
    if view.bottom_appbar is not None:
        _auditar_arvore_flet_anti_gray_box(view.bottom_appbar, f"e2e_mobile_bottom_nav[dark={is_dark}]")

    # Top Bar Mobile única (sem cabeçalho duplicado) com logo oficial ft.Image
    topbars = [c for root_c in view.controls for c in _percorrer_controles(root_c) if getattr(c, "data", None) == "topbar_mobile"]
    assert len(topbars) == 1
    logo_box = _encontrar_por_data(topbars[0], "mobile_topbar_logo")
    assert logo_box is not None
    imgs = [c for c in _percorrer_controles(logo_box) if isinstance(c, ft.Image)]
    assert len(imgs) == 1 and "icon-192.png" in str(imgs[0].src)
    assert _encontrar_por_data(topbars[0], "mobile_topbar_title") is not None
    assert _encontrar_por_data(topbars[0], "mobile_topbar_subtitle") is not None
    assert _encontrar_por_data(topbars[0], "mobile_btn_privacidade") is not None
    assert _encontrar_por_data(topbars[0], "mobile_btn_tema") is not None
    assert _encontrar_por_data(topbars[0], "topbar_btn_sininho") is not None
    assert _encontrar_por_data(topbars[0], "topbar_seletor_mes_mobile_cc") is not None

    # Bottom Nav Mobile Unificada em Contas & Cartões: Início, Cartões, +, Análises, Mais
    assert view.bottom_appbar is not None
    assert view.floating_action_button is not None
    for tab_id in ("bottom_tab_início", "bottom_tab_cartões", "bottom_tab_análises", "bottom_tab_mais"):
        assert _encontrar_por_data(view.bottom_appbar, tab_id) is not None
    assert _encontrar_por_data(view.bottom_appbar, "bottom_tab_relatórios") is None
    assert getattr(view, "_dembase_pull_to_refresh", None) is not None

    # Corpo Mobile montado + wiring real de Transferir e + Lançar despesa
    body_root = next(
        (_encontrar_por_data(rc, "contas_cartoes_mobile_root") for rc in view.controls),
        None,
    )
    assert body_root is not None

    btn_transf = _encontrar_por_data(body_root, "conta_transferir_conta-1")
    assert btn_transf is not None and callable(btn_transf.on_click)
    btn_transf.on_click(None)
    assert len(chamadas_lancamento) == 1
    assert chamadas_lancamento[0]["tipo_inicial"] == "Transferencia"
    assert chamadas_lancamento[0]["conta_inicial"] == "conta-1"
    assert chamadas_lancamento[0]["conta_origem_id"] == "conta-1"

    btn_desp = _encontrar_por_data(body_root, "cartao_lancar_despesa_card-2")
    assert btn_desp is not None and callable(btn_desp.on_click)
    btn_desp.on_click(None)
    assert len(chamadas_lancamento) == 2
    assert chamadas_lancamento[1]["tipo_inicial"] == "Despesa"
    assert chamadas_lancamento[1]["cartao_inicial"] == "card-2"


def test_desktop_1280_sem_regressao_nao_usa_corpo_mobile(monkeypatch):
    import services.supabase_client as db

    monkeypatch.setattr(
        db,
        "obter_lista_contas_resumo",
        lambda *_a, **_kw: {"contas": _make_contas(4), "resumo": {"saldo_total_atual": 3500.0}},
    )
    monkeypatch.setattr(db, "listar_cartoes", lambda *_a, **_kw: _make_cartoes(7))
    monkeypatch.setattr(db, "listar_faturas", lambda *_a, **_kw: _make_faturas())
    monkeypatch.setattr(db, "obter_resumo_cartoes", lambda *_a, **_kw: {"total_faturas_abertas": 2100.0})
    monkeypatch.setattr(db, "listar_membros", lambda *_a, **_kw: [])
    if hasattr(db, "contar_notificacoes_nao_lidas"):
        monkeypatch.setattr(db, "contar_notificacoes_nao_lidas", lambda *_a, **_kw: 0)

    page_desk = _DummyPage(width=1280.0, is_dark=True)
    view_desk = ccv.criar_view_contas_cartoes(page_desk)
    assert isinstance(view_desk, ft.View)
    assert view_desk.bottom_appbar is None
    for rc in view_desk.controls:
        assert _encontrar_por_data(rc, "contas_cartoes_mobile_root") is None
        _auditar_arvore_flet_anti_gray_box(rc, "e2e_desktop_1280_view")


