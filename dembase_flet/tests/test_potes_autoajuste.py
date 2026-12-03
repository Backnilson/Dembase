"""
Testes unitários do Auto-Ajuste dos 6 Potes (Regra Contábil Inviolável)
e validação estrutural da Migration 043.
"""
from __future__ import annotations

import pathlib
import re

import pytest

from core.potes import calcular_arquitetura_unificada_potes


def _potes_base(g1=0.0, g2=0.0, g3=0.0, g4=0.0, g5=0.0, g6=0.0, ant2=0.0):
    return [
        {"id": "p1", "posicao": 1, "nome": "Contas Fixas", "percentual": 35, "gasto": g1, "qtd_transacoes": 1 if g1 else 0},
        {"id": "p2", "posicao": 2, "nome": "Dia a Dia",    "percentual": 15, "gasto": g2, "gasto_mes_anterior": ant2, "qtd_transacoes": 1 if g2 else 0},
        {"id": "p3", "posicao": 3, "nome": "Metas",        "percentual": 10, "gasto": g3, "qtd_transacoes": 1 if g3 else 0},
        {"id": "p4", "posicao": 4, "nome": "Prazeres",     "percentual": 20, "gasto": g4, "qtd_transacoes": 1 if g4 else 0},
        {"id": "p5", "posicao": 5, "nome": "Evolução",     "percentual": 5,  "gasto": g5, "qtd_transacoes": 1 if g5 else 0},
        {"id": "p6", "posicao": 6, "nome": "Liberdade",    "percentual": 15, "gasto": g6, "qtd_transacoes": 1 if g6 else 0},
    ]


def _por_pos(res: dict) -> dict[int, dict]:
    return {p["posicao"]: p for p in res["potes"]}


def test_quatro_prioritarios_cobertos_distribuem_sobra_entre_prazeres_e_liberdade():
    """Quando os 4 prioritários estão cobertos, toda sobra positiva vai para Prazeres e Liberdade."""
    res = calcular_arquitetura_unificada_potes(
        receitas=5000.0,
        potes=_potes_base(g1=1500.0, g2=600.0, g3=400.0, g4=200.0, g5=200.0, g6=300.0, ant2=800.0),
        slider_pct_investimento=60.0,
    )
    mapa = _por_pos(res)

    # Prioritários nunca negativos
    for pos in (1, 2, 3, 5):
        assert mapa[pos]["restante"] >= 0.0
        assert mapa[pos]["previsto"] >= mapa[pos]["gasto"]

    # Comprometido = 1500 + 800 (base ant Dia a Dia) + 400 + 200 = 2900 -> sobra = 2100
    assert res["caixa_livre"]["sobra_mes"] == pytest.approx(2100.0)
    # 60% Liberdade = 1260, 40% Prazeres = 840
    assert mapa[6]["previsto"] == pytest.approx(1260.0)
    assert mapa[4]["previsto"] == pytest.approx(840.0)
    assert mapa[4]["restante"] == pytest.approx(640.0)
    assert res["deficit_coberto_por_prazeres"] == pytest.approx(0.0)
    assert res["auto_ajuste_ativo"] is False


def test_estouro_dia_a_dia_e_manual_puxa_da_sobra_sem_negativar_prioritarios():
    """Se Dia a Dia e Metas (manual) estourarem seus tetos, eles expandem e nunca ficam negativos."""
    res = calcular_arquitetura_unificada_potes(
        receitas=4000.0,
        potes=_potes_base(g1=1200.0, g2=1100.0, g3=500.0, g4=100.0, g5=200.0, g6=0.0, ant2=800.0),
        slider_pct_investimento=50.0,
        modos_potes={"3": {"modo": "manual", "valor": 300.0}},
    )
    mapa = _por_pos(res)

    # P2 estourou 300 (1100 vs 800), P3 estourou 200 (500 vs 300) -> excedente_prioritarios = 500
    assert mapa[2]["previsto"] == pytest.approx(1100.0)
    assert mapa[2]["restante"] == pytest.approx(0.0)
    assert mapa[2]["excedente_coberto"] == pytest.approx(300.0)

    assert mapa[3]["previsto"] == pytest.approx(500.0)
    assert mapa[3]["restante"] == pytest.approx(0.0)
    assert mapa[3]["excedente_coberto"] == pytest.approx(200.0)

    for pos in (1, 2, 3, 5):
        assert mapa[pos]["restante"] >= 0.0

    assert res["excedente_prioritarios"] == pytest.approx(500.0)
    assert res["auto_ajuste_ativo"] is True
    # Comprometido = 1200 + 1100 + 500 + 200 = 3000 -> sobra = 1000 -> 500 Liberdade, 500 Prazeres
    assert mapa[6]["previsto"] == pytest.approx(500.0)
    assert mapa[4]["previsto"] == pytest.approx(500.0)
    assert mapa[4]["restante"] == pytest.approx(400.0)


def test_deficit_prioritarios_acima_da_receita_e_absorvido_exclusivamente_por_prazeres():
    """Quando os 4 prioritários superam a receita, apenas Prazeres fica negativo."""
    res = calcular_arquitetura_unificada_potes(
        receitas=2500.0,
        potes=_potes_base(g1=1500.0, g2=800.0, g3=300.0, g4=150.0, g5=200.0, g6=0.0, ant2=600.0),
        slider_pct_investimento=50.0,
    )
    mapa = _por_pos(res)

    # Comprometido = 1500 + 800 + 300 + 200 = 2800 (> 2500 -> déficit de 300)
    for pos in (1, 2, 3, 5):
        assert mapa[pos]["restante"] >= 0.0, f"Pote prioritário {pos} não pode ficar negativo"

    assert mapa[6]["previsto"] == pytest.approx(0.0)
    assert mapa[6]["restante"] == pytest.approx(0.0)

    # Prazeres absorve os 300 de déficit + seus 150 gastos = -450
    assert res["deficit_coberto_por_prazeres"] == pytest.approx(300.0)
    assert res["auto_ajuste_ativo"] is True
    assert mapa[4]["previsto"] == pytest.approx(0.0)
    assert mapa[4]["restante"] == pytest.approx(-450.0)
    assert mapa[4]["excedido_valor"] == pytest.approx(450.0)
    assert mapa[4]["excedido"] is True
    assert mapa[4]["deficit_coberto_por_prazeres"] == pytest.approx(300.0)
    assert res["caixa_livre"]["prazeres_restante"] == pytest.approx(-450.0)


def test_estouro_direto_de_prazeres_nao_afeta_liberdade_nem_prioritarios():
    """Isolamento absoluto: estouro em Prazeres jamais desconta de Liberdade ou dos 4 prioritários."""
    res = calcular_arquitetura_unificada_potes(
        receitas=4000.0,
        potes=_potes_base(g1=1000.0, g2=500.0, g3=300.0, g4=1500.0, g5=200.0, g6=400.0, ant2=500.0),
        slider_pct_investimento=50.0,
    )
    mapa = _por_pos(res)

    # Comprometido = 2000 -> sobra = 2000 -> 1000 Liberdade, 1000 Prazeres
    assert mapa[6]["previsto"] == pytest.approx(1000.0)
    assert mapa[6]["restante"] == pytest.approx(600.0)
    assert mapa[4]["previsto"] == pytest.approx(1000.0)
    assert mapa[4]["restante"] == pytest.approx(-500.0)
    assert mapa[4]["excedido"] is True
    assert res["deficit_coberto_por_prazeres"] == pytest.approx(0.0)


def test_mes_fechado_com_deficit_reflete_em_prazeres_sem_negativar_prioritarios():
    """Em mês fechado, se prioritários + já investido > receita, apenas Prazeres absorve o déficit."""
    res = calcular_arquitetura_unificada_potes(
        receitas=2000.0,
        potes=_potes_base(g1=1200.0, g2=600.0, g3=200.0, g4=100.0, g5=100.0, g6=200.0),
        eh_mes_fechado=True,
    )
    mapa = _por_pos(res)

    for pos in (1, 2, 3, 5, 6):
        assert mapa[pos]["restante"] >= 0.0

    # Comprometido (2100) + g6 (200) - rec (2000) = 300 déficit; Prazeres = -300 - 100 = -400
    assert res["deficit_coberto_por_prazeres"] == pytest.approx(300.0)
    assert mapa[4]["restante"] == pytest.approx(-400.0)
    assert res["auto_ajuste_ativo"] is True


def test_receita_zero_com_gastos_prioritarios_mantem_prioritarios_nao_negativos():
    """Mesmo com receita R$ 0, os 4 prioritários permanecem >= 0 e Prazeres absorve o total."""
    res = calcular_arquitetura_unificada_potes(
        receitas=0.0,
        potes=_potes_base(g1=400.0, g2=200.0, g3=0.0, g4=50.0, g5=0.0, g6=0.0),
    )
    mapa = _por_pos(res)
    for pos in (1, 2, 3, 5):
        assert mapa[pos]["restante"] >= 0.0
    assert res["deficit_coberto_por_prazeres"] == pytest.approx(600.0)
    assert mapa[4]["restante"] == pytest.approx(-650.0)


def test_migration_043_integridade_sql_e_assinatura_unica_potes():
    """Verifica que a migration 043 é 100% aditiva e preserva assinatura única de get_potes_resumo."""
    mig_path = pathlib.Path(__file__).resolve().parent.parent / "migrations" / "043_perfis_trabalho_e_autoajuste_potes.sql"
    assert mig_path.exists(), "Migration 043 não encontrada"
    sql = mig_path.read_text(encoding="utf-8")

    # Zero comandos destrutivos ou travas MCP (checa SQL sem comentários de linha)
    sql_sem_comentarios = "\n".join(
        ln for ln in sql.splitlines() if not ln.lstrip().startswith("--")
    )
    assert not re.search(r"\bDROP\s+(TABLE|FUNCTION|TRIGGER|POLICY|INDEX)\b", sql_sem_comentarios, re.IGNORECASE)
    assert not re.search(r"\bDISABLE\s+TRIGGER\b", sql_sem_comentarios, re.IGNORECASE)

    # Assinatura canônica única de get_potes_resumo (exatamente 1 ocorrência de CREATE OR REPLACE FUNCTION)
    ocorrencias_potes = re.findall(r"CREATE\s+OR\s+REPLACE\s+FUNCTION\s+public\.get_potes_resumo\s*\(([^)]*)\)", sql, re.IGNORECASE | re.DOTALL)
    assert len(ocorrencias_potes) == 1
    assert "p_piso_fixos numeric DEFAULT 1150.00" in ocorrencias_potes[0]

    # Tabelas, trigger e RPCs obrigatórias
    for token in (
        "CREATE TABLE IF NOT EXISTS public.perfis_trabalho",
        "CREATE TABLE IF NOT EXISTS public.trabalho_fontes",
        "CREATE TABLE IF NOT EXISTS public.trabalho_fechamentos_diarios",
        "trg_b_vincular_perfil_trabalho",
        "public.get_painel_trabalho_periodo",
        "public.get_resumo_trabalho_dashboard",
        "public.confirmar_repasse_trabalho",
        "public.get_calendario_financeiro_mes",
        "eh_repasse_pendente",
        "deficit_coberto_por_prazeres",
    ):
        assert token in sql, f"Token obrigatório ausente na migration 043: {token}"
