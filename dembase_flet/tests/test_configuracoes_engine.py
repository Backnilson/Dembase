"""
=============================================================================
DemBase v3 — tests/test_configuracoes_engine.py
Testes unitários do motor puro `core/configuracoes_engine.py` (Fase 3):
  1. Resolução de deep-links / aliases para as 4 seções
  2. Recálculo dinâmico de Metas (Auto on/off, Dia a Dia, Simular receita,
     Usar mês anterior, presets 0%-100%, Restaurar Modo Auto Padrão)
  3. Filtro em tempo real e contagem de Categorias & Subcategorias
  4. Badges de tema e contagem de widgets
  5. Trava de isolamento do Modo Demo (teste@dembase.com)
=============================================================================
"""
from __future__ import annotations

from decimal import Decimal
import os
import sys
from types import SimpleNamespace

import pytest

DEMBASE_FLET_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if DEMBASE_FLET_DIR not in sys.path:
    sys.path.insert(0, DEMBASE_FLET_DIR)

from core import configuracoes_engine as E
from core import potes as P
from services import demo_generator as demo_gen


# =============================================================================
# 1. DEEP-LINKS & ALIASES
# =============================================================================
class TestDeepLinksConfig:
    @pytest.mark.parametrize(
        ("aba", "esperado"),
        [
            ("metas", "metas"),
            ("potes", "metas"),
            ("POTES", "metas"),
            ("categorias", "categorias"),
            ("Categoria", "categorias"),
            ("aparencia", "aparencia"),
            ("aparência", "aparencia"),
            ("tema", "aparencia"),
            ("graficos", "aparencia"),
            ("gráficos", "aparencia"),
            ("perfil", "conta"),
            ("demo", "conta"),
            ("conta", "conta"),
            ("vitrine", "conta"),
            ("caixinhas", "metas"),
            ("destinos", "metas"),
            ("", "metas"),
            (None, "metas"),
        ],
    )
    def test_resolver_secao_config(self, aba, esperado):
        assert E.resolver_secao_config(aba) == esperado

    def test_extrair_secao_de_rota_por_query_e_match(self):
        assert E.extrair_secao_de_rota("/configuracoes?aba=potes") == ("metas", True)
        assert E.extrair_secao_de_rota("/configuracoes?aba=graficos") == ("aparencia", True)
        assert E.extrair_secao_de_rota("/configuracoes") == ("metas", False)

        match = SimpleNamespace(query={"aba": "demo"})
        assert E.extrair_secao_de_rota("/configuracoes", match=match) == ("conta", True)


# =============================================================================
# 2. RECÁLCULO DINÂMICO DE METAS (6 POTES)
# =============================================================================
class TestMotorMetasConfig:
    def _potes_base(self) -> list[P.Pote]:
        return P.potes_de_registros([
            {"id": "p1", "posicao": 1, "nome": "Contas Fixas", "percentual": 35, "cor": "#3B82F6"},
            {"id": "p2", "posicao": 2, "nome": "Dia a Dia",    "percentual": 15, "cor": "#EC4899"},
            {"id": "p3", "posicao": 3, "nome": "Metas",        "percentual": 10, "cor": "#A855F7"},
            {"id": "p4", "posicao": 4, "nome": "Prazeres",     "percentual": 20, "cor": "#F97316"},
            {"id": "p5", "posicao": 5, "nome": "Evolução",     "percentual": 5,  "cor": "#FACC15"},
            {"id": "p6", "posicao": 6, "nome": "Liberdade",    "percentual": 15, "cor": "#6366F1"},
        ])

    def _ctx_base(self) -> dict:
        return {
            "renda": 5000.0,
            "gastos": {1: 1150.0, 2: 800.0, 3: 350.0, 4: 200.0, 5: 250.0, 6: 0.0},
            "gastos_mes_anterior": {2: 1200.0},
            "media_3m_dia_a_dia": 1100.0,
            "qtd": {1: 4, 2: 12, 3: 1, 4: 3, 5: 1, 6: 0},
            "eh_mes_fechado": False,
        }

    def test_auto_on_off_e_manual_potes(self):
        state = E.ConfiguracoesState(mes_metas=(2026, 12), pct_investimento=50.0)
        potes = self._potes_base()
        ctx = self._ctx_base()

        snap_auto = E.recalcular_metas_snapshot(state, potes, ctx)
        assert snap_auto["por_pos"][1]["previsto"] == pytest.approx(1150.0)
        assert snap_auto["por_pos"][3]["previsto"] == pytest.approx(350.0)
        assert snap_auto["por_pos"][5]["previsto"] == pytest.approx(250.0)

        # Desliga Auto de Contas Fixas (pos 1) e define manual R$ 1500
        E.alternar_pote_auto(state, 1, auto_on=False, gasto_real=1150.0)
        assert "Contas Fixas" in state.potes_manuais
        E.definir_valor_manual_pote(state, 1, 1500.0)

        snap_man = E.recalcular_metas_snapshot(state, potes, ctx)
        assert snap_man["por_pos"][1]["previsto"] == pytest.approx(1500.0)
        assert snap_man["caixa_livre"] < snap_auto["caixa_livre"]

    def test_dia_a_dia_manual_e_usar_mes_anterior(self):
        state = E.ConfiguracoesState(mes_metas=(2026, 12))
        potes = self._potes_base()
        ctx = self._ctx_base()

        E.definir_dia_a_dia_manual(state, 900.0)
        snap1 = E.recalcular_metas_snapshot(state, potes, ctx)
        assert snap1["por_pos"][2]["previsto"] == pytest.approx(900.0)
        assert snap1["por_pos"][2]["restante"] == pytest.approx(100.0)

        val_ant = E.usar_mes_anterior_dia_a_dia(state, 1200.0)
        assert val_ant == pytest.approx(1200.0)
        assert state.dia_a_dia_teto_manual is None
        snap2 = E.recalcular_metas_snapshot(state, potes, ctx)
        assert snap2["por_pos"][2]["previsto"] == pytest.approx(1200.0)

    def test_simular_receita_on_off(self):
        state = E.ConfiguracoesState(mes_metas=(2026, 12))
        potes = self._potes_base()
        ctx = self._ctx_base()

        E.alternar_simulacao_receita(state, True, receita_real_fallback=5000.0)
        E.definir_receita_simulada(state, "8.000,00")
        snap_sim = E.recalcular_metas_snapshot(state, potes, ctx)
        assert snap_sim["receita_base"] == pytest.approx(8000.0)
        assert snap_sim["fonte_renda"] == "simulada"

        E.alternar_simulacao_receita(state, False)
        snap_real = E.recalcular_metas_snapshot(state, potes, ctx)
        assert snap_real["receita_base"] == pytest.approx(5000.0)
        assert snap_real["fonte_renda"] == "real"

    @pytest.mark.parametrize("preset", [0.0, 20.0, 30.0, 50.0, 70.0, 100.0])
    def test_presets_guardar_e_soma_100(self, preset):
        state = E.ConfiguracoesState(mes_metas=(2026, 12))
        E.definir_pct_guardar(state, preset)
        snap = E.recalcular_metas_snapshot(state, self._potes_base(), self._ctx_base())
        assert snap["pct_guardar"] == pytest.approx(preset)
        assert snap["pct_prazeres"] == pytest.approx(100.0 - preset)
        assert sum(snap["percentuais_salvar"]) == Decimal("100.00")

    def test_restaurar_modo_auto_padrao_e_avancar_mes(self):
        state = E.ConfiguracoesState(mes_metas=(2026, 12), pct_investimento=20.0, dia_a_dia_teto_manual=950.0)
        state.potes_manuais.update({"Contas Fixas", "Metas"})
        state.valores_manuais_potes[1] = 1500.0

        E.restaurar_modo_auto_padrao(state)
        assert state.potes_manuais == set()
        assert state.valores_manuais_potes == {}
        assert state.dia_a_dia_teto_manual is None
        assert state.pct_investimento == 50.0

        assert E.avancar_mes_metas(state, 1) == (2027, 1)
        assert E.avancar_mes_metas(state, -1) == (2026, 12)


# =============================================================================
# 3. CATEGORIAS: BUSCA & CONTAGEM
# =============================================================================
class TestCategoriasFiltro:
    def test_filtro_e_contagem(self):
        cats = [
            {"id": "c1", "nome": "Alimentação"},
            {"id": "c2", "nome": "Transporte"},
        ]
        subs = [
            {"id": "s1", "categoria_id": "c1", "nome": "Supermercado"},
            {"id": "s2", "categoria_id": "c1", "nome": "Café & Lanches"},
            {"id": "s3", "categoria_id": "c2", "nome": "Combustível"},
        ]

        res_all = E.filtrar_categorias_e_subcategorias(cats, subs, "")
        assert res_all["total_categorias"] == 2
        assert res_all["total_subcategorias"] == 3
        assert res_all["badge_texto"] == "2 categorias · 3 subcategorias"

        # Busca por subcategoria sem acento
        res_sub = E.filtrar_categorias_e_subcategorias(cats, subs, "cafe")
        assert res_sub["total_categorias"] == 1
        assert res_sub["total_subcategorias"] == 1
        assert res_sub["badge_texto"] == "1 categoria · 1 subcategoria"

        # Sem resultados
        res_vazio = E.filtrar_categorias_e_subcategorias(cats, subs, "inexistente")
        assert res_vazio["total_categorias"] == 0
        assert res_vazio["badge_texto"] == "0 categorias · 0 subcategorias"

    def test_particionar_subcategorias_ver_mais_e_busca(self):
        subs = [{"id": f"s{i}", "nome": f"Sub {i}"} for i in range(1, 11)]

        vis, ocultas = E.particionar_subcategorias_visiveis(subs, expandida=False, tem_busca=False)
        assert 1 <= len(vis) <= E.LIMITE_SUBCATEGORIAS_VISIVEIS
        assert len(vis) + ocultas == 10
        assert ocultas > 0

        # Nomes longos que estourariam 2 linhas mesmo com <= 6 itens ativam Ver mais
        subs_longas = [
            {"id": "l1", "nome": "Reserva de Emergência"},
            {"id": "l2", "nome": "Renda Fixa & Tesouro"},
            {"id": "l3", "nome": "Ações / FIIs / Cripto"},
            {"id": "l4", "nome": "Parcelamento de Fatura"},
            {"id": "l5", "nome": "Empréstimos e Juros"},
        ]
        vis_l, ocultas_l = E.particionar_subcategorias_visiveis(subs_longas, expandida=False, tem_busca=False)
        assert ocultas_l > 0
        assert len(vis_l) + ocultas_l == 5

        vis_exp, ocultas_exp = E.particionar_subcategorias_visiveis(subs, expandida=True, tem_busca=False)
        assert len(vis_exp) == 10
        assert ocultas_exp == 0

        # Com busca ativa, nunca oculta subcategorias encontradas
        vis_busca, ocultas_busca = E.particionar_subcategorias_visiveis(subs, expandida=False, tem_busca=True)
        assert len(vis_busca) == 10
        assert ocultas_busca == 0

        # Toggle de expansão no state
        st = E.ConfiguracoesState()
        assert E.alternar_categoria_expandida(st, "c1") is True
        assert "c1" in st.categorias_expandidas
        assert E.alternar_categoria_expandida(st, "c1") is False
        assert "c1" not in st.categorias_expandidas


# =============================================================================
# 4. APARÊNCIA, WIDGETS & TRAVA MODO DEMO
# =============================================================================
class TestAparenciaETravaDemo:
    def test_badges_tema_e_widgets(self):
        assert E.obter_badge_tema_ativo("system") == "Sistema ativo"
        assert E.obter_badge_tema_ativo("dark") == "Modo Escuro ativo"
        assert E.obter_badge_tema_ativo("light") == "Modo Claro ativo"

        cat = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
        assert E.contar_widgets_ativos(cat, ["a", "c"]) == (2, 3, "2 de 3 ativos")

    def test_trava_isolamento_modo_demo(self, monkeypatch):
        from types import SimpleNamespace
        from services import supabase_client as db

        demo_uid = "99999999-9999-9999-9999-999999999999"
        real_uid = "22222222-2222-2222-2222-222222222222"
        monkeypatch.setenv("DEMBASE_PROTECTED_UIDS", real_uid)

        monkeypatch.setattr(
            db, "usuario_atual", lambda: SimpleNamespace(id=demo_uid, email=demo_gen.DEMO_USER_EMAIL)
        )
        ok_demo, _ = E.verificar_permissao_modo_demo(demo_uid, demo_gen.DEMO_USER_EMAIL)
        assert ok_demo is True

        monkeypatch.setattr(
            db, "usuario_atual", lambda: SimpleNamespace(id=real_uid, email="usuario@exemplo.com")
        )
        ok_real, msg_real = E.verificar_permissao_modo_demo(real_uid, "usuario@exemplo.com")
        assert ok_real is False
        assert "demonstração" in msg_real.lower() or "trava de segurança" in msg_real.lower()

        monkeypatch.setattr(
            db, "usuario_atual", lambda: SimpleNamespace(id="11111111-1111-1111-1111-111111111111", email="outro@empresa.com")
        )
        ok_outro, _ = E.verificar_permissao_modo_demo("11111111-1111-1111-1111-111111111111", "outro@empresa.com")
        assert ok_outro is False

        monkeypatch.setattr(db, "usuario_atual", lambda: None)
        ok_vazio, _ = E.verificar_permissao_modo_demo(None, None)
        assert ok_vazio is False
