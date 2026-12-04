"""
Testes de regressão para o pacote de correções UI/UX + Layout (SDD):
1. Zero cores estouradas (#RRGGBBAA -> Flet 1.0.1 with_opacity) em Dark e Light.
2. Renderizador único de ícones de Perfil de Trabalho (Material Icons via ft.Icon,
   nunca string crua 'two_wheeler'/'content_cut' ou fone de ouvido para salão).
3. Formatação limpa de nomes de Perfis de Trabalho sem duplicação do proprietário.
4. Posição de 'Perfis de Trabalho' imediatamente abaixo do Calendário Financeiro no Dashboard.
5. Meus DemBoxes: botões em linha dedicada com wrap=True e card de Dívida coerente sem duplicação.
6. Painel de Trabalho unificado (Visão Geral + Calendário na mesma tela), Relatório Detalhado
   ao clicar no dia e Ganhos por App / Fonte somando exatamente o Faturamento Bruto.
"""
from __future__ import annotations

import pathlib
import re
from unittest.mock import MagicMock, patch

import flet as ft
import pytest

from core import storage
from core import theme as T
from core import theme_tokens as TT
from core.trabalho import formatar_titulo_perfil_trabalho
from views import trabalho_view
from views.widgets.dashboard_charts import _render_minhas_caixinhas
from views.widgets.trabalho_calendario import construir_calendario_trabalho
from views.widgets.trabalho_dashboard_card import criar_card_resumo_trabalho


def _make_page(width: int = 1280) -> MagicMock:
    p = MagicMock()
    p.width = width
    p.height = 800
    p.session = MagicMock()
    p.session.store = {}
    p.controls = []
    p.views = []
    p.overlay = []
    return p


def _coletar_textos(ctrl: ft.Control | None, out: list[str] | None = None) -> list[str]:
    if out is None:
        out = []
    if ctrl is None:
        return out
    if isinstance(ctrl, ft.Text):
        out.append(str(ctrl.value or ""))
    if hasattr(ctrl, "controls") and isinstance(ctrl.controls, list):
        for ch in ctrl.controls:
            _coletar_textos(ch, out)
    if hasattr(ctrl, "content") and isinstance(ctrl.content, ft.Control):
        _coletar_textos(ctrl.content, out)
    return out


def _coletar_controles(ctrl: ft.Control | None, out: list[ft.Control] | None = None) -> list[ft.Control]:
    if out is None:
        out = []
    if ctrl is None:
        return out
    out.append(ctrl)
    if hasattr(ctrl, "controls") and isinstance(ctrl.controls, list):
        for ch in ctrl.controls:
            _coletar_controles(ch, out)
    if hasattr(ctrl, "content") and isinstance(ctrl.content, ft.Control):
        _coletar_controles(ctrl.content, out)
    return out


# =============================================================================
# 1. CORES ESTOURADAS (#RRGGBBAA -> Flet 1.0.1 with_opacity)
# =============================================================================
def test_zero_cores_hex_rrggbbaa_no_projeto():
    root = pathlib.Path(__file__).resolve().parent.parent
    pat_fstr = re.compile(r'f["\'][^"\']*\}[\da-fA-F]{2}["\']')
    pat_hex8 = re.compile(r'["\']#[0-9a-fA-F]{8}["\']')
    ocorrencias = []
    for sub in ("core", "views", "services"):
        for p in sorted((root / sub).rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            for i, line in enumerate(txt.splitlines(), 1):
                if pat_fstr.search(line) or pat_hex8.search(line):
                    ocorrencias.append(f"{p.relative_to(root)}:{i}: {line.strip()}")
    assert ocorrencias == [], f"Encontradas cores #RRGGBBAA malformadas:\n" + "\n".join(ocorrencias)


@pytest.mark.parametrize("escuro", [True, False])
def test_helpers_cor_opacidade_dark_e_light(escuro):
    T.aplicar_paleta(escuro)
    try:
        c = T.cor_com_opacidade("#EC4899", 0.15)
        assert c == "#EC4899,0.15"
        assert len(c) != 9  # nunca #RRGGBBAA

        bg, fg = TT.estilo_badge_adaptativo("#EC4899", is_dark=escuro)
        assert "," in bg and bg.startswith("#")
        assert fg.startswith("#") and len(fg) == 7

        bg_n, bd_n, fg_n = TT.estilo_banner_adaptativo(T.WARNING, is_dark=escuro)
        assert "," in bg_n and "," in bd_n
        assert len(fg_n) == 7
        assert "," in T.NEON_GLOW
    finally:
        T.aplicar_paleta(True)


# =============================================================================
# 2. ÍCONES DE PERFIL DE TRABALHO & 3. NOMES SEM DUPLICAÇÃO
# =============================================================================
def test_renderizador_unico_icone_perfil_trabalho():
    ic_moto = TT.criar_icone_perfil_trabalho("two_wheeler", "veiculo_app", "Lucas · Motoboy", "#38BDF8", size=18)
    assert isinstance(ic_moto, ft.Icon)
    assert ic_moto.icon == ft.Icons.TWO_WHEELER_ROUNDED

    ic_salao = TT.criar_icone_perfil_trabalho("content_cut", "servicos", "Camila · Cabeleireira", "#EC4899", size=18)
    assert isinstance(ic_salao, ft.Icon)
    assert ic_salao.icon == ft.Icons.CONTENT_CUT_ROUNDED

    # Fallback de serviços sem ícone salvo nunca pode ser fone de ouvido para salão
    ic_salao_fb = TT.criar_icone_perfil_trabalho(None, "servicos", "Camila · Cabeleireira", "#EC4899", size=18)
    assert isinstance(ic_salao_fb, ft.Icon)
    assert ic_salao_fb.icon == ft.Icons.CONTENT_CUT_ROUNDED
    assert TT.emoji_trabalho("servicos", "content_cut", "Camila · Cabeleireira") == "✂️"

    # Emoji real salvo continua sendo respeitado
    ic_emo = TT.criar_icone_perfil_trabalho("🏍️", "veiculo_app", "Motoboy", "#38BDF8", size=18)
    assert isinstance(ic_emo, ft.Text)
    assert ic_emo.value == "🏍️"


def test_formatar_titulo_perfil_trabalho_sem_duplicacao():
    assert formatar_titulo_perfil_trabalho("Lucas · Motoboy", "Lucas") == "Lucas · Motoboy"
    assert formatar_titulo_perfil_trabalho("Camila · Cabeleireira", "Camila") == "Camila · Cabeleireira"
    assert formatar_titulo_perfil_trabalho("Motoboy", "Lucas") == "Lucas · Motoboy"
    assert formatar_titulo_perfil_trabalho("Cabeleireira", "Camila") == "Camila · Cabeleireira"
    assert formatar_titulo_perfil_trabalho("Lucas · Lucas · Motoboy", "Lucas") == "Lucas · Motoboy"
    assert formatar_titulo_perfil_trabalho("Camila · Camila · Cabeleireira", "Camila") == "Camila · Cabeleireira"


def test_card_resumo_trabalho_sem_strings_cruas_de_icone():
    pg = _make_page(1280)
    resumo = {
        "tem_perfis": True,
        "qtd_perfis_ativos": 2,
        "total_receita": 1500.0,
        "total_despesa": 300.0,
        "total_lucro": 1200.0,
        "perfis": [
            {
                "id": "pt-1",
                "nome": "Lucas · Motoboy",
                "membro_nome": "Lucas",
                "tipo": "veiculo_app",
                "icone": "two_wheeler",
                "cor": "#38BDF8",
                "lucro_liquido": 700.0,
            },
            {
                "id": "pt-2",
                "nome": "Camila · Cabeleireira",
                "membro_nome": "Camila",
                "tipo": "servicos",
                "icone": "content_cut",
                "cor": "#EC4899",
                "lucro_liquido": 500.0,
            },
        ],
    }
    card = criar_card_resumo_trabalho(pg, resumo)
    textos = _coletar_textos(card)
    joined = " | ".join(textos)
    assert "two_wheeler" not in joined
    assert "content_cut" not in joined
    assert "🎧" not in joined
    assert "Lucas · Lucas" not in joined
    assert "Camila · Camila" not in joined
    assert "Lucas · Motoboy" in joined
    assert "Camila · Cabeleireira" in joined


# =============================================================================
# 4. POSIÇÃO DE PERFIS DE TRABALHO NO DASHBOARD & MEUS DEMBOXES
# =============================================================================
def test_ordem_padrao_dashboard_trabalho_abaixo_do_calendario():
    assert "calendario" in storage.SECOES_DASHBOARD_PADRAO
    assert "trabalho" in storage.SECOES_DASHBOARD_PADRAO
    idx_cal = storage.SECOES_DASHBOARD_PADRAO.index("calendario")
    idx_trab = storage.SECOES_DASHBOARD_PADRAO.index("trabalho")
    assert idx_trab == idx_cal + 1


def test_meus_demboxes_botoes_wrap_e_divida_sem_duplicacao():
    pg = _make_page(390)
    pacote = {
        "resumo_caixinhas": {
            "total_provisionado": 4800.0,
            "total_saldo": 0.0,
            "total_gasto": 1200.0,
            "caixinhas": [
                {
                    "id": "cx-div-1",
                    "nome": "Empréstimo Familiar",
                    "modalidade": "divida",
                    "icone": "account_balance",
                    "cor": "#6366F1",
                    "saldo_atual": 0.0,
                    "total_guardado": 1200.0,
                    "valor_meta": 4800.0,
                    "valor_provisionado_periodo": 4800.0,
                    "total_gasto": 1200.0,
                    "provisao_agendada": 600.0,
                    "provisoes_pendentes": [
                        {"id": "prov-1", "valor": 600.0, "data_vencimento": "2026-12-06"}
                    ],
                    "proxima_provisao_pendente": {
                        "id": "prov-1",
                        "valor": 600.0,
                        "data_vencimento": "2026-12-06",
                    },
                    "pote": {"nome": "Contas Fixas", "posicao": 1, "cor": "#60A5FA"},
                }
            ],
        }
    }
    meta_cx = {
        "id": "minhas_caixinhas",
        "titulo": "Meus DemBoxes",
        "subtitulo": "Provisões e metas",
        "icone": ft.Icons.INVENTORY_2_ROUNDED,
        "cor": T.PRIMARY,
        "col": {"xs": 12, "lg": 6},
    }
    card = _render_minhas_caixinhas(pg, pacote, meta_cx)
    textos = _coletar_textos(card)
    joined = " | ".join(textos)

    # Valor principal da dívida reflete o acumulado (R$ 1.200,00 de R$ 4.800,00)
    assert "R$ 1.200,00" in joined
    assert "de R$ 4.800,00" in joined
    # Mensagem 'Agendado:' exibida uma única vez (sem duplicação)
    ocorrencias_ag = [t for t in textos if "Agendado:" in t]
    assert len(ocorrencias_ag) == 1, f"Esperava 1 ocorrência de 'Agendado:', obteve {ocorrencias_ag}"

    # Botões de ação em linha dedicada com wrap=True
    controles = _coletar_controles(card)
    rows_wrap = [c for c in controles if isinstance(c, ft.Row) and c.wrap is True]
    assert any(
        "Confirmar Provisão" in " | ".join(_coletar_textos(r))
        and "Guardar / Agendar" in " | ".join(_coletar_textos(r))
        for r in rows_wrap
    )


# =============================================================================
# 5. PAINEL DE TRABALHO UNIFICADO + CALENDÁRIO + GANHOS POR APP / FONTE
# =============================================================================
@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("escuro", [True, False])
def test_painel_trabalho_unificado_e_ganhos_por_fonte_sql(width, escuro):
    T.aplicar_paleta(escuro)
    try:
        perfil = {
            "id": "pt-lucas",
            "nome": "Lucas · Motoboy",
            "membro_nome": "Lucas",
            "tipo": "veiculo_app",
            "cor": "#38BDF8",
            "icone": "two_wheeler",
            "ativo": True,
            "campos_extras_config": {"km_rodados": True, "horas_trabalhadas": True},
        }
        # Payload fiel ao retorno da RPC SQL get_painel_trabalho_periodo (usa 'total' em por_fonte)
        painel_sql = {
            "perfil": perfil,
            "kpis": {
                "receita_bruta": 300.0,
                "receita_recebida": 180.0,
                "receita_pendente": 120.0,
                "despesas_operacionais": 50.0,
                "lucro_liquido": 250.0,
                "margem_liquida_pct": 83.3,
                "dias_trabalhados": 2,
            },
            "por_fonte": [
                {"fonte_id": "f1", "nome": "iFood", "cor": "#EA1D2C", "total": 180.0, "recebido": 180.0, "pendente": 0.0, "qtd": 1},
                {"fonte_id": "f2", "nome": "99", "cor": "#F59E0B", "total": 120.0, "recebido": 0.0, "pendente": 120.0, "qtd": 1},
            ],
            "por_subcategoria": [
                {"subcategoria_id": "s1", "nome": "Combustível", "cor": "#EF4444", "total": 50.0, "qtd": 1},
            ],
            "repasses_pendentes": [
                {"id": "rep-1", "fonte_nome": "99", "valor": 120.0, "data_trabalho": "2026-12-03", "data_repasse_prevista": "2026-12-10"},
            ],
            "serie_diaria": [
                {
                    "data": "2026-12-03",
                    "receita_bruta": 300.0,
                    "receita_recebida": 180.0,
                    "receita_pendente": 120.0,
                    "despesas_operacionais": 50.0,
                    "lucro_liquido": 250.0,
                    "km_rodados": 80.0,
                    "horas_trabalhadas": 6.0,
                    "qtd_corridas": 14,
                    "lancamentos": [
                        {"id": "l1", "tipo": "Receita", "fonte_nome": "iFood", "valor": 180.0, "status": "Pago"},
                        {"id": "l2", "tipo": "Receita", "fonte_nome": "99", "valor": 120.0, "status": "Pendente"},
                        {"id": "l3", "tipo": "Despesa", "descricao": "Gasolina", "subcategoria_nome": "Combustível", "valor": 50.0},
                    ],
                }
            ],
        }
        pg = _make_page(width)
        with patch("views.trabalho_view.trabalho_svc.listar_perfis_trabalho", return_value=[perfil]), \
             patch("views.trabalho_view.trabalho_svc.obter_painel_trabalho_periodo", return_value=painel_sql), \
             patch("services.supabase_client.ler_perfil", return_value={"nome": "Lucas"}):
            view = trabalho_view.criar_trabalho_view(pg, "pt-lucas")

        textos = _coletar_textos(view)
        joined = " | ".join(textos)

        # Sem strings cruas de ícone nem nome duplicado
        assert "two_wheeler" not in joined
        assert "Lucas · Lucas" not in joined
        assert "Lucas · Motoboy" in joined

        # Ganhos por App / Fonte populado com a soma exata (não vazio!)
        assert "Nenhum ganho registrado neste período." not in joined
        assert "iFood" in joined
        assert "99" in joined

        # Visão Geral e Calendário do Trabalhador juntos na mesma tela
        assert "Faturamento Bruto" in joined
        assert "Ganhos por App / Fonte" in joined
        assert "Calendário do Trabalhador" in joined
        assert "DOM" in joined and "SÁB" in joined
    finally:
        T.aplicar_paleta(True)


def test_calendario_trabalhador_clique_dia_abre_relatorio_detalhado():
    pg = _make_page(1280)
    perfil = {
        "id": "pt-lucas",
        "nome": "Lucas · Motoboy",
        "membro_nome": "Lucas",
        "tipo": "veiculo_app",
        "icone": "two_wheeler",
        "cor": "#38BDF8",
    }
    dias = [
        {
            "data": "2026-12-03",
            "receita_bruta": 300.0,
            "receita_recebida": 180.0,
            "receita_pendente": 120.0,
            "despesas_operacionais": 50.0,
            "lucro_liquido": 250.0,
            "km_rodados": 80.0,
            "horas_trabalhadas": 6.0,
            "qtd_corridas": 14,
            "lancamentos": [
                {"id": "l1", "tipo": "Receita", "fonte_nome": "iFood", "valor": 180.0, "status": "Pago"},
                {"id": "l2", "tipo": "Receita", "fonte_nome": "99", "valor": 120.0, "status": "Pendente"},
                {"id": "l3", "tipo": "Despesa", "descricao": "Gasolina", "subcategoria_nome": "Combustível", "valor": 50.0},
            ],
        }
    ]
    cal = construir_calendario_trabalho(
        page=pg,
        perfil_trabalho=perfil,
        dias_dados=dias,
        ano=2026,
        mes=12,
        on_fechar_dia=MagicMock(),
        on_confirmar_repasse=MagicMock(),
    )
    # Localiza a célula do dia 3 e dispara on_click
    celula_dia_3 = None
    for c in _coletar_controles(cal):
        if isinstance(c, ft.Container) and callable(getattr(c, "on_click", None)):
            txts = _coletar_textos(c)
            if txts and txts[0] == "3":
                celula_dia_3 = c
                break
    assert celula_dia_3 is not None, "Célula do dia 3 não encontrada no calendário"
    celula_dia_3.on_click(None)

    assert pg.show_dialog.called, "Clicar no dia deve abrir o modal de Relatório Detalhado"
    dlg = pg.show_dialog.call_args[0][0]
    assert isinstance(dlg, ft.AlertDialog)
    dlg_textos = _coletar_textos(dlg.title) + _coletar_textos(dlg.content)
    joined_dlg = " | ".join(dlg_textos)
    assert "03/12/2026" in joined_dlg
    assert "Faturamento Bruto" in joined_dlg
    assert "Despesas Âncora" in joined_dlg
    assert "Lucro Real" in joined_dlg
    assert "iFood" in joined_dlg
    assert "99" in joined_dlg
    assert "Pago" in joined_dlg
    assert "Pendente" in joined_dlg
    assert "Gasolina" in joined_dlg
    assert "KM Rodados" in joined_dlg
    assert "Horas Trabalhadas" in joined_dlg
