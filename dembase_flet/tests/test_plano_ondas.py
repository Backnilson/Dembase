"""
=============================================================================
Suíte de Testes — Plano de Ondas (4 Semanas Fixas) + Anti-Duplicidade +
Home Limpa + Blindagem Anti-Gray-Box Flet 1.0.1.
=============================================================================
Cobre:
1. Home limpa (`plano_ondas` e `Entregador / Trabalho` removidos da Tela Inicial
   Mobile e Desktop; rota `/ondas` preservada no Menu Lateral/Drawer/Router).
2. 4 Semanas fixas (`01–07`, `08–14`, `15–21`, `22–31`), agrupamento de entradas
   em `04/12` + `07/12` na Semana 1 e rollover `saldo_inicio -> saldo_fim`.
3. Cenário real Dezembro/2026 anti-duplicidade (prova ao centavo):
   - DemBox Moto (400.00) + cobertura + despesas internas -> exatamente 400.00
   - DemBox Aluguel (1150.00) + provisão -> exatamente 1150.00
   - Fatura Santander Visa (18.07) + compras no cartão -> exatamente 18.07
   - MercadoPago (110.16), Itaú (383.89) e Inter (120.90) cobertos em DemBox Fatura
     (incluindo SituacaoBox dataclass) -> Já guardado no DemBox, Pendente == 0.00
   - Invariante final: saldo_fim(Semana 4) == Salario_Puro_Projetado_do_Mes e
     Pendente_Total == 18.07.
4. Radar de cobertura, Cascata Reversa + Travar pelo Pior Dia, DemBox Ponte
   (anti-dupla-trava), Reatribuição Manual (`semana_1`..`semana_4`) e Ponte da Virada.
5. Limpeza visual de labels em `ondas_view.py` (zero duplicação `Pago Pago` ou
   `Já guardado no DemBox Já guardado no DemBox`) + badge `Semana atual` + `⇄`.
6. Blindagem Anti-Gray-Box (validador recursivo de árvore Flet 1.0.1) em Dark/Light
   nos estados `livre_hoje == 0` / `salario_puro < 0`, `livre_hoje > 0` e vazio.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest

from core import security
from core import theme as T
from core.constants import ROTA_ONDAS
from core.dembox_fatura import SituacaoBox
from core.potes import (
    calcular_arquitetura_unificada_potes,
    calcular_cronograma_aportes,
    calcular_teto_seguro_gastavel,
    detectar_rendas_extras,
)
from core.router import ROTAS_TABELA
from services.ondas_service import (
    abastecer_dembox_direto,
    calcular_plano_ondas,
    reservar_em_dembox_ponte,
    salvar_alocacao_manual_onda,
    salvar_config_ponte_virada,
    unificar_trava_pior_dia,
)
from views.dashboard_view import CATALOGO_SECOES_DASHBOARD
from views.ondas_view import (
    _rotulo_status_item,
    _texto_secundario_item,
    construir_card_plano_ondas,
)
from views.widgets.dashboard_widgets import (
    DASHBOARD_WIDGET_REGISTRY,
    obter_config_padrao_widgets,
)
from views.widgets.sobra_card import PainelGestaoSobra


BASE_DIR = Path(__file__).resolve().parent.parent


def _potes_base(g1=0.0, g2=0.0, g3=0.0, g4=0.0, g5=0.0, g6=0.0, ant2=0.0):
    return [
        {"id": "p1", "posicao": 1, "nome": "Contas Fixas", "percentual": 35, "gasto": g1, "qtd_transacoes": 1 if g1 else 0},
        {"id": "p2", "posicao": 2, "nome": "Dia a Dia", "percentual": 15, "gasto": g2, "gasto_mes_anterior": ant2, "qtd_transacoes": 1 if g2 else 0},
        {"id": "p3", "posicao": 3, "nome": "Metas", "percentual": 10, "gasto": g3, "qtd_transacoes": 1 if g3 else 0},
        {"id": "p4", "posicao": 4, "nome": "Prazeres", "percentual": 20, "gasto": g4, "qtd_transacoes": 1 if g4 else 0},
        {"id": "p5", "posicao": 5, "nome": "Evolução", "percentual": 5, "gasto": g5, "qtd_transacoes": 1 if g5 else 0},
        {"id": "p6", "posicao": 6, "nome": "Liberdade", "percentual": 15, "gasto": g6, "qtd_transacoes": 1 if g6 else 0},
    ]


def _extrair_textos(ctrl) -> list[str]:
    achados: list[str] = []
    if ctrl is None:
        return achados
    if isinstance(ctrl, ft.Text) and ctrl.value is not None:
        achados.append(str(ctrl.value))
    if hasattr(ctrl, "content") and ctrl.content is not None:
        if isinstance(ctrl.content, str):
            achados.append(ctrl.content)
        else:
            achados.extend(_extrair_textos(ctrl.content))
    if hasattr(ctrl, "controls") and ctrl.controls:
        for c in ctrl.controls:
            achados.extend(_extrair_textos(c))
    return achados


# =============================================================================
# 1. HOME LIMPA (MOBILE + DESKTOP) + ROTA /ondas ACESSÍVEL
# =============================================================================

class TestHomeLimpaERotaOndas:
    def test_plano_ondas_e_trabalho_removidos_da_home_mobile_e_desktop(self):
        # Home Mobile: nem plano_ondas nem trabalho/entregador no registro nem na config padrão
        for proibido in ("plano_ondas", "trabalho", "entregador", "painel_trabalho", "resumo_entregador"):
            assert proibido not in DASHBOARD_WIDGET_REGISTRY
        ids_padrao = [w["id"] for w in obter_config_padrao_widgets()]
        assert "plano_ondas" not in ids_padrao
        assert "trabalho" not in ids_padrao
        assert "painel_trabalho" not in ids_padrao
        assert DASHBOARD_WIDGET_REGISTRY["hero_livre_gastar"].locked is True

        # Dashboard Desktop: CATALOGO_SECOES_DASHBOARD sem plano_ondas nem trabalho
        ids_desk = [s["id"] for s in CATALOGO_SECOES_DASHBOARD]
        assert "plano_ondas" not in ids_desk
        assert "trabalho" not in ids_desk

        # Rota /ondas 100% acessível no Router, Sidebar Desktop e Drawer Mobile
        assert ROTA_ONDAS == "/ondas"
        rota_ondas = next((r for r in ROTAS_TABELA if r.template == "/ondas"), None)
        assert rota_ondas is not None
        assert rota_ondas.requer_login is True

        src_shell = (BASE_DIR / "views" / "shell_view.py").read_text(encoding="utf-8")
        src_drawer = (BASE_DIR / "views" / "widgets" / "mobile_drawer.py").read_text(encoding="utf-8")
        assert "ROTA_ONDAS" in src_shell
        assert '"/ondas"' in src_drawer

        # ALLOW_PUBLIC_SIGNUP permanece False
        assert security.ALLOW_PUBLIC_SIGNUP is False


# =============================================================================
# 2. 4 SEMANAS FIXAS + AGRUPAMENTO SEMANA 1 + ROLLOVER
# =============================================================================

class TestQuatroSemanasFixas:
    def test_entradas_04_12_e_07_12_agrupam_juntas_na_semana_1_sem_onda_separada(self):
        plano = calcular_plano_ondas(
            ano=2026,
            mes=12,
            receitas=[
                {"id": "r1", "descricao": "Salário", "valor": 2605.08, "data": "2026-12-04", "status": "Pago"},
                {"id": "r2", "descricao": "Extra", "valor": 86.00, "data": "2026-12-07", "status": "Pago"},
            ],
            hoje=date(2026, 12, 6),
        )

        assert plano["tem_receitas"] is True
        ondas = plano["ondas"]
        assert len(ondas) == 4
        assert [o["onda_id"] for o in ondas] == ["semana_1", "semana_2", "semana_3", "semana_4"]
        assert ondas[0]["titulo"] == "Semana 1 (01–07)"
        assert ondas[1]["titulo"] == "Semana 2 (08–14)"
        assert ondas[2]["titulo"] == "Semana 3 (15–21)"
        assert ondas[3]["titulo"] == "Semana 4 (22–31)"

        # Ambas as receitas (04/12 e 07/12) entram juntas na Semana 1
        assert ondas[0]["entrada_total"] == pytest.approx(2691.08)
        assert len(ondas[0]["receitas"]) == 2
        assert ondas[1]["entrada_total"] == pytest.approx(0.0)
        assert ondas[2]["entrada_total"] == pytest.approx(0.0)
        assert ondas[3]["entrada_total"] == pytest.approx(0.0)

        # Rollover propaga o saldo da Semana 1 até a Semana 4
        assert ondas[0]["eh_onda_atual"] is True
        assert ondas[0]["saldo_fim"] == pytest.approx(2691.08)
        assert ondas[1]["saldo_inicio"] == pytest.approx(2691.08)
        assert ondas[3]["saldo_fim"] == pytest.approx(2691.08)
        assert plano["resumo"]["total_entradas"] == pytest.approx(2691.08)

    def test_entradas_espalhadas_no_mes_respeitam_4_semanas_fixas_com_rollover(self):
        plano = calcular_plano_ondas(
            ano=2026,
            mes=12,
            receitas=[
                {"id": "r1", "descricao": "Salário", "valor": 2000.0, "data": "2026-12-05", "status": "Pago"},
                {"id": "r2", "descricao": "Vale", "valor": 600.0, "data": "2026-12-20", "status": "Pendente"},
                {"id": "r3", "descricao": "Bônus", "valor": 400.0, "data": "2026-12-30", "status": "Pendente"},
            ],
            despesas=[
                {"id": "d1", "descricao": "Aluguel", "valor": 1200.0, "data": "2026-12-10", "status": "Pendente"},
            ],
            hoje=date(2026, 12, 6),
        )

        ondas = plano["ondas"]
        assert len(ondas) == 4
        assert (ondas[0]["janela_inicio"], ondas[0]["janela_fim"]) == ("2026-12-01", "2026-12-07")
        assert (ondas[1]["janela_inicio"], ondas[1]["janela_fim"]) == ("2026-12-08", "2026-12-14")
        assert (ondas[2]["janela_inicio"], ondas[2]["janela_fim"]) == ("2026-12-15", "2026-12-21")
        assert (ondas[3]["janela_inicio"], ondas[3]["janela_fim"]) == ("2026-12-22", "2026-12-31")
        assert ondas[0]["saldo_fim"] == pytest.approx(2000.0)
        assert ondas[1]["saldo_inicio"] == pytest.approx(2000.0)
        assert ondas[1]["saldo_fim"] == pytest.approx(800.0)
        assert ondas[2]["saldo_fim"] == pytest.approx(1400.0)
        assert ondas[3]["saldo_fim"] == pytest.approx(1800.0)
        assert ondas[3]["saldo_fim"] == pytest.approx(plano["resumo"]["salario_puro_projetado"])

    def test_sem_entradas_retorna_estrutura_vazia_sem_quebrar(self):
        plano = calcular_plano_ondas(
            ano=2026,
            mes=12,
            receitas=[],
            despesas=[
                {"id": "d1", "descricao": "Internet", "valor": 100.0, "data": "2026-12-10", "status": "Pendente"},
            ],
            hoje=date(2026, 12, 5),
        )

        assert plano["tem_receitas"] is False
        assert plano["ondas"] == []
        assert plano["resumo"]["total_entradas"] == pytest.approx(0.0)
        assert plano["resumo"]["retido_proximas_ondas_hoje"] == pytest.approx(0.0)
        assert plano["resumo"]["todas_futuras_cobertas"] is True


# =============================================================================
# 3. CENÁRIO REAL DEZEMBRO/2026 ANTI-DUPLICIDADE (PROVA AO CENTAVO)
# =============================================================================

class TestCenarioRealDezembro2026AntiDuplicidade:
    def test_dezembro_2026_zero_dupla_contagem_ao_centavo(self):
        receitas = [
            {"id": "r-sal", "descricao": "Salário", "valor": 2605.08, "data": "2026-12-04", "status": "Pago"},
            {"id": "r-ext", "descricao": "Renda Extra", "valor": 86.00, "data": "2026-12-07", "status": "Pago"},
        ]

        # Despesas que ANTES causavam dupla/quádrupla contagem:
        despesas = [
            # DemBox Moto: cobertura técnica + gastos internos com caixinha_id="bx-moto"
            {
                "id": "d-cob-moto",
                "descricao": "Cobertura de saldo DemBox",
                "valor": 400.00,
                "data": "2026-12-05",
                "status": "Pago",
                "subtipo": "Provisionamento",
                "caixinha_id": "bx-moto",
            },
            {
                "id": "d-oleo",
                "descricao": "Troca de óleo",
                "valor": 74.00,
                "data": "2026-12-06",
                "status": "Pago",
                "caixinha_id": "bx-moto",
            },
            {
                "id": "d-garagem",
                "descricao": "Garagem Moto",
                "valor": 110.00,
                "data": "2026-12-10",
                "status": "Pendente",
                "caixinha_id": "bx-moto",
            },
            {
                "id": "d-seguro",
                "descricao": "Seguro - Moto",
                "valor": 57.54,
                "data": "2026-12-12",
                "status": "Pendente",
                "caixinha_id": "bx-moto",
            },
            # DemBox Aluguel: provisão técnica paga com caixinha_id="bx-aluguel"
            {
                "id": "d-prov-alug",
                "descricao": "Provisão Caixinha · Aluguel",
                "valor": 1150.00,
                "data": "2026-12-05",
                "status": "Pago",
                "subtipo": "Provisionamento",
                "caixinha_id": "bx-aluguel",
            },
            # Compras individuais no cartão Santander Visa (NÃO podem somar com a fatura!)
            {
                "id": "d-uber",
                "descricao": "Uber",
                "valor": 17.94,
                "data": "2026-12-06",
                "status": "Pago",
                "cartao_id": "card-santander",
                "forma_movimentacao": "Cartão de Crédito",
            },
            {
                "id": "d-ajuste",
                "descricao": "Ajuste de Fatura",
                "valor": 0.13,
                "data": "2026-12-06",
                "status": "Pago",
                "cartao_id": "card-santander",
                "fatura_id": "fat-santander",
                "forma_movimentacao": "Crédito",
            },
        ]

        demboxes = [
            {
                "id": "bx-moto",
                "nome": "Moto",
                "modalidade": "provisao_mensal",
                "valor_meta": 400.00,
                "saldo_atual": 400.00,
                "valor_provisionado_periodo": 400.00,
                "data_provisao": "2026-12-05",
                "ativo": True,
            },
            {
                "id": "bx-aluguel",
                "nome": "Aluguel",
                "modalidade": "provisao_mensal",
                "valor_meta": 1150.00,
                "saldo_atual": 1150.00,
                "valor_provisionado_periodo": 1150.00,
                "data_provisao": "2026-12-05",
                "ativo": True,
            },
        ]

        faturas = [
            {
                "id": "fat-santander",
                "cartao_id": "card-santander",
                "cartao_nome": "Santander Visa",
                "data_vencimento": "2026-12-19",
                "valor_total": 18.07,
                "valor_pago": 0.0,
                "status": "aberta",
            },
            {
                "id": "fat-mp",
                "cartao_id": "card-mp",
                "cartao_nome": "MercadoPago",
                "data_vencimento": "2026-12-15",
                "valor_total": 110.16,
                "valor_pago": 0.0,
                "status": "aberta",
            },
            {
                "id": "fat-itau",
                "cartao_id": "card-itau",
                "cartao_nome": "Itau",
                "data_vencimento": "2026-12-18",
                "valor_total": 383.89,
                "valor_pago": 0.0,
                "status": "aberta",
            },
            {
                "id": "fat-inter",
                "cartao_id": "card-inter",
                "cartao_nome": "Inter",
                "data_vencimento": "2026-12-20",
                "valor_total": 120.90,
                "valor_pago": 0.0,
                "status": "aberta",
            },
        ]

        # Testando com SituacaoBox dataclass real (causa raiz do Bug 1) + dict
        demboxes_fatura = [
            {
                "id": "bf-mp",
                "cartao_id": "card-mp",
                "nome": "Fatura MercadoPago",
                "data_provisao": "2026-12-05",
                "situacao": SituacaoBox(
                    guardado=110.16,
                    fatura=110.16,
                    falta=0.0,
                    pct=1.0,
                    vencimento=date(2026, 12, 15),
                    dias_ate_vencimento=9,
                    status="coberto",
                    rotulo="Coberto",
                    agendado_pendente=0.0,
                    fatura_id="fat-mp",
                    neutro=False,
                ),
            },
            {
                "id": "bf-itau",
                "cartao_id": "card-itau",
                "nome": "Fatura Itau",
                "data_provisao": "2026-12-05",
                "situacao": SituacaoBox(
                    guardado=383.89,
                    fatura=383.89,
                    falta=0.0,
                    pct=1.0,
                    vencimento=date(2026, 12, 18),
                    dias_ate_vencimento=12,
                    status="coberto",
                    rotulo="Coberto",
                    agendado_pendente=0.0,
                    fatura_id="fat-itau",
                    neutro=False,
                ),
            },
            {
                "id": "bf-inter",
                "cartao_id": "card-inter",
                "nome": "Fatura Inter",
                "data_provisao": "2026-12-05",
                "situacao": {"fatura": {"id": "fat-inter"}, "guardado": 120.90},
            },
        ]

        plano = calcular_plano_ondas(
            ano=2026,
            mes=12,
            receitas=receitas,
            despesas=despesas,
            faturas=faturas,
            demboxes=demboxes,
            demboxes_fatura=demboxes_fatura,
            hoje=date(2026, 12, 6),
        )

        # Total esperado de compromissos:
        # Moto (400.00) + Aluguel (1150.00) + Santander (18.07)
        # + MercadoPago (110.16) + Itau (383.89) + Inter (120.90) = 2183.02
        esperado_compromissos = round(400.00 + 1150.00 + 18.07 + 110.16 + 383.89 + 120.90, 2)
        esperado_entradas = round(2605.08 + 86.00, 2)
        esperado_salario_puro = round(esperado_entradas - esperado_compromissos, 2)

        assert plano["resumo"]["total_entradas"] == pytest.approx(esperado_entradas)
        assert plano["resumo"]["total_compromissos"] == pytest.approx(esperado_compromissos)
        assert plano["resumo"]["total_pendente"] == pytest.approx(18.07)
        assert plano["resumo"]["total_coberto"] == pytest.approx(round(esperado_compromissos - 18.07, 2))
        assert plano["resumo"]["salario_puro_projetado"] == pytest.approx(esperado_salario_puro)

        # Invariante final: saldo_fim(Semana 4) == Salario_Puro_Projetado_do_Mes
        assert len(plano["ondas"]) == 4
        assert plano["ondas"][-1]["saldo_fim"] == pytest.approx(plano["resumo"]["salario_puro_projetado"])

        # Coleta todos os itens não-informativos do mês para validar ausência de duplicidade
        todos_itens = [it for o in plano["ondas"] for it in o["itens"]]
        titulos_todos = [it["titulo"] for it in todos_itens]

        # Nenhuma compra individual no cartão ou despesa interna de DemBox vazou
        for proibido in ("Uber", "Ajuste de Fatura", "Troca de óleo", "Garagem Moto", "Seguro - Moto", "Cobertura de saldo DemBox", "Provisão Caixinha"):
            assert all(proibido not in t for t in titulos_todos), f"Item duplicado/vazado: {proibido}"

        # Faturas cobertas aparecem como "Já guardado no DemBox" com valor_faltando == 0.00
        for nome_f in ("MercadoPago", "Itau", "Inter"):
            itens_f = [it for it in todos_itens if nome_f in it["titulo"] and it.get("tipo_item") == "fatura"]
            assert len(itens_f) == 1, f"Esperada 1 fatura de {nome_f}, achado: {itens_f}"
            assert itens_f[0]["status_label"] == "Já guardado no DemBox"
            assert itens_f[0]["valor_faltando"] == pytest.approx(0.0)


# =============================================================================
# 4. RADAR DE COBERTURA + CASCATA REVERSA + DEMBOX PONTE + MANUAL + PONTE VIRADA
# =============================================================================

class TestMotorSemanasIntegracao:
    def test_dembox_parcialmente_guardada_consome_apenas_diferenca(self):
        plano = calcular_plano_ondas(
            ano=2026,
            mes=12,
            receitas=[
                {"id": "r1", "descricao": "Salário", "valor": 1500.0, "data": "2026-12-05", "status": "Pago"},
                {"id": "r2", "descricao": "Vale", "valor": 600.0, "data": "2026-12-20", "status": "Pendente"},
            ],
            demboxes=[
                {
                    "id": "bx-mercado",
                    "nome": "Mercado",
                    "modalidade": "provisao_mensal",
                    "valor_meta": 400.0,
                    "saldo_atual": 150.0,
                    "data_provisao": "2026-12-21",
                    "ativo": True,
                },
            ],
            hoje=date(2026, 12, 6),
        )

        # Dia 21 cai na Semana 3 (15-21)
        sem3 = plano["ondas"][2]
        assert sem3["onda_id"] == "semana_3"
        assert sem3["total_pendente"] == pytest.approx(250.0)
        assert sem3["total_coberto_dembox_ou_pago"] == pytest.approx(150.0)
        assert len(sem3["itens_pendentes"]) == 1
        assert sem3["itens_pendentes"][0]["valor_faltando"] == pytest.approx(250.0)
        assert plano["ondas"][-1]["saldo_fim"] == pytest.approx(plano["resumo"]["salario_puro_projetado"])

    def test_cascata_reversa_retem_deficit_futuro_e_unifica_caixa_livre(self):
        # Sem 1 (01-07): entrada 2000, desp 1000 -> saldo_fim 1000
        # Sem 2 (08-14): entrada 0, desp 0 -> saldo_fim 1000
        # Sem 3 (15-21): entrada 600, desp 750 -> déficit próprio 150 -> S1 retém 150!
        # Sem 4 (22-31): entrada 0, desp 0 -> saldo_fim 850
        plano = calcular_plano_ondas(
            ano=2026,
            mes=12,
            receitas=[
                {"id": "r1", "descricao": "Salário", "valor": 2000.0, "data": "2026-12-05", "status": "Pago"},
                {"id": "r2", "descricao": "Vale", "valor": 600.0, "data": "2026-12-20", "status": "Pendente"},
            ],
            despesas=[
                {"id": "d1", "descricao": "Aluguel", "valor": 1000.0, "data": "2026-12-06", "status": "Pendente"},
                {"id": "d3", "descricao": "Condomínio", "valor": 750.0, "data": "2026-12-20", "status": "Pendente"},
            ],
            hoje=date(2026, 12, 6),
        )

        s1, _s2, s3, s4 = plano["ondas"]
        assert s1["retido_para_proximas_ondas"] == pytest.approx(150.0)
        assert plano["resumo"]["retido_proximas_ondas_hoje"] == pytest.approx(150.0)
        assert plano["resumo"]["sobra_real_hoje"] == pytest.approx(850.0)
        assert s4["saldo_fim"] == pytest.approx(850.0)
        assert s4["saldo_fim"] == pytest.approx(plano["resumo"]["salario_puro_projetado"])

        # Unificação com Travar pelo Pior Dia
        trava = unificar_trava_pior_dia(
            protecao_fluxo={"menor_saldo_futuro": 850.0},
            plano_ondas=plano,
            sobra_disponivel_bruta=1000.0,
            travar_ativo=True,
        )
        assert trava["retencao_aplicada"] == pytest.approx(150.0)
        assert trava["sobra_disponivel_liquida"] == pytest.approx(850.0)

        arq = calcular_arquitetura_unificada_potes(
            receitas=2600.0,
            potes=_potes_base(g1=1750.0),
            slider_pct_investimento=0.0,
            protecao_fluxo={"menor_saldo_futuro": 310.0},
            travar_pelo_teto_seguro=True,
            plano_ondas=plano,
        )
        assert arq["blindagem"]["retido_proximas_ondas_hoje"] == pytest.approx(150.0)
        assert arq["caixa_livre"]["prazeres_disponivel_hoje"] == pytest.approx(310.0)

    def test_dembox_ponte_zera_deficit_sem_dupla_trava(self):
        plano = calcular_plano_ondas(
            ano=2026,
            mes=12,
            receitas=[
                {"id": "r1", "descricao": "Salário", "valor": 2000.0, "data": "2026-12-05", "status": "Pago"},
                {"id": "r2", "descricao": "Vale", "valor": 600.0, "data": "2026-12-20", "status": "Pendente"},
            ],
            despesas=[
                {"id": "d1", "descricao": "Aluguel", "valor": 1000.0, "data": "2026-12-06", "status": "Pendente"},
                {
                    "id": "prov-ponte",
                    "descricao": "Ponte · Semana 3",
                    "valor": 150.0,
                    "data": "2026-12-06",
                    "status": "Pago",
                    "subtipo": "Provisionamento",
                    "caixinha_id": "bx-ponte-s3",
                },
                {"id": "d3", "descricao": "Condomínio", "valor": 750.0, "data": "2026-12-20", "status": "Pendente"},
            ],
            demboxes=[
                {
                    "id": "bx-ponte-s3",
                    "nome": "Ponte · Semana 3",
                    "modalidade": "provisao_mensal",
                    "origem_sistema": "ponte_onda:2026-12:semana_3",
                    "valor_meta": 150.0,
                    "saldo_atual": 150.0,
                    "ativo": True,
                },
            ],
            hoje=date(2026, 12, 6),
        )

        s1, _s2, s3, _s4 = plano["ondas"]
        assert s3["cobertura_dembox_ponte"] == pytest.approx(150.0)
        assert s3["deficit_liquido"] == pytest.approx(0.0)
        assert s1["retido_para_proximas_ondas"] == pytest.approx(0.0)
        assert plano["resumo"]["cobertura_dembox_ponte_total"] == pytest.approx(150.0)

        teto = calcular_teto_seguro_gastavel(
            sobra_projetada=850.0,
            menor_saldo_futuro=700.0,
            pct_investimento=0.0,
            travar_pelo_pior_dia=True,
            plano_ondas=plano,
        )
        assert teto["teto_seguro_gasto"] == pytest.approx(850.0)

    def test_wrappers_reservar_ponte_e_abastecer_direto_delegam_ao_db_e_invalidam_cache(self):
        chamadas = []

        class _FakeDB:
            def garantir_dembox_ponte(self, **kwargs):
                chamadas.append(("garantir_dembox_ponte", kwargs))
                return {"sucesso": True, "caixinha_id": "bx-ponte", "valor": kwargs["valor"]}

            def injetar_saldo_caixinha(self, **kwargs):
                chamadas.append(("injetar_saldo_caixinha", kwargs))
                return {"ok": True}

            def invalidar_cache(self, tipo):
                chamadas.append(("invalidar_cache", tipo))

        db = _FakeDB()
        r_ponte = reservar_em_dembox_ponte(
            db, ano=2026, mes=12, onda_destino_id="semana_3", label_data="15–21", valor=150.0, conta_id="c1"
        )
        assert r_ponte["sucesso"] is True
        assert chamadas[0][0] == "garantir_dembox_ponte"

        r_dir = abastecer_dembox_direto(db, caixinha_id="bf-20", valor=150.0, conta_id="c1")
        assert r_dir["sucesso"] is True
        assert any(c[0] == "injetar_saldo_caixinha" and c[1]["status"] == "Pago" for c in chamadas)
        assert any(c[0] == "invalidar_cache" and c[1] == "potes_resumo" for c in chamadas)

    def test_mover_conta_entre_semanas_e_ponte_da_virada(self):
        receitas = [
            {"id": "r1", "descricao": "Salário", "valor": 2000.0, "data": "2026-12-05", "status": "Pago"},
            {"id": "r2", "descricao": "Vale", "valor": 800.0, "data": "2026-12-20", "status": "Pendente"},
        ]
        despesas = [
            {"id": "d-luz", "descricao": "Luz", "valor": 200.0, "data": "2026-12-24", "status": "Pendente"},
        ]
        itens_prox = [
            {"id": "pm-1", "descricao": "Aluguel Janeiro", "valor": 500.0, "data": "2027-01-01", "status": "Pendente"},
            {"id": "pm-5", "descricao": "Academia Janeiro", "valor": 120.0, "data": "2027-01-05", "status": "Pendente"},
        ]

        plano = calcular_plano_ondas(
            ano=2026,
            mes=12,
            receitas=receitas,
            despesas=despesas,
            alocacoes_manuais={"lanc:d-luz": "semana_1"},
            ponte_virada_ativa=True,
            ponte_virada_dias=3,
            itens_proximo_mes=itens_prox,
            hoje=date(2026, 12, 6),
        )

        sem1 = plano["ondas"][0]
        sem4 = plano["ondas"][3]

        # Luz movida manualmente da Semana 4 para a Semana 1
        item_luz = next(it for it in sem1["itens"] if it["item_chave"] == "lanc:d-luz")
        assert item_luz["alocado_manualmente"] is True
        assert item_luz["onda_id"] == "semana_1"
        assert sem1["total_pendente"] == pytest.approx(200.0)

        # Ponte da Virada puxou apenas dia 01/01 (janela 3d), preservando data real
        itens_ponte = [it for it in sem4["itens"] if it["ponte_virada"]]
        assert len(itens_ponte) == 1
        assert itens_ponte[0]["titulo"] == "Aluguel Janeiro"
        assert itens_ponte[0]["data"] == "2027-01-01"
        assert all("Academia" not in it["titulo"] for it in sem4["itens"])
        assert sem4["saldo_fim"] == pytest.approx(plano["resumo"]["salario_puro_projetado"])

    def test_persistencia_alocacao_manual_e_ponte_virada_com_reset(self):
        estado = {"alocacoes_manuais": {}, "ponte_virada_ativa": False, "ponte_virada_dias": 3}

        class _FakeDB:
            def obter_ondas_config_mes(self, ano, mes, page=None):
                return dict(estado)

            def salvar_ondas_config_mes(self, ano, mes, **kwargs):
                for k in ("alocacoes_manuais", "ponte_virada_ativa", "ponte_virada_dias"):
                    if k in kwargs and kwargs[k] is not None:
                        estado[k] = kwargs[k]

        db = _FakeDB()
        assert salvar_alocacao_manual_onda(db, 2026, 12, "lanc:d1", "semana_1") is True
        assert estado["alocacoes_manuais"] == {"lanc:d1": "semana_1"}

        assert salvar_alocacao_manual_onda(db, 2026, 12, "lanc:d1", "padrao") is True
        assert estado["alocacoes_manuais"] == {}

        assert salvar_config_ponte_virada(db, 2026, 12, ativa=True, dias=9) is True
        assert estado["ponte_virada_ativa"] is True
        assert estado["ponte_virada_dias"] == 5

    def test_radar_renda_extra_melhores_dias_e_migration_052_intactos(self):
        extras = detectar_rendas_extras(
            receitas_periodo=[
                {
                    "id": "ext-1",
                    "descricao": "Freela Design",
                    "valor": 500.0,
                    "data": "2026-12-10",
                    "status": "Pago",
                    "tipo_recorrencia": "unica",
                }
            ],
            pct_sugestao=30.0,
        )
        assert len(extras) == 1
        assert extras[0]["valor_sugerido"] == pytest.approx(150.0)

        cronograma = calcular_cronograma_aportes(
            falta_guardar=400.0,
            receitas_periodo=[
                {"id": "r1", "descricao": "Salário", "valor": 2000.0, "data": "2026-12-05", "status": "Pago"},
                {"id": "r2", "descricao": "Vale", "valor": 1000.0, "data": "2026-12-20", "status": "Pendente"},
            ],
            acumulados_por_dia={
                "2026-12-05": {"saldo_acumulado": 1200.0},
                "2026-12-20": {"saldo_acumulado": 1500.0},
            },
            data_referencia="2026-12-04",
        )
        assert cronograma["total_alocado"] == pytest.approx(400.0)
        assert hasattr(PainelGestaoSobra, "_atualizar_radar_renda_extra")
        assert hasattr(PainelGestaoSobra, "_atualizar_gps_aportes")

        mig = BASE_DIR / "migrations" / "052_plano_ondas_e_dembox_ponte.sql"
        assert mig.exists()
        sql = mig.read_text(encoding="utf-8")
        sql_sem_comentarios = "\n".join(
            linha for linha in sql.splitlines() if not linha.lstrip().startswith("--")
        ).upper()
        assert "DROP TABLE" not in sql_sem_comentarios
        assert "DISABLE TRIGGER" not in sql_sem_comentarios
        assert "CREATE TABLE IF NOT EXISTS PUBLIC.ONDAS_CONFIG_MENSAL" in sql_sem_comentarios
        assert "ENABLE ROW LEVEL SECURITY" in sql_sem_comentarios


# =============================================================================
# 5. LIMPEZA VISUAL DE LABELS EM ondas_view.py
# =============================================================================

class TestLimpezaVisualOndasView:
    def test_sem_labels_duplicados_e_preserva_informacao_util(self):
        tk = T.PALETA_DARK

        # Pago + subtitulo "Pago" -> texto secundário vazio (zero "Pago  Pago")
        it_pago = {"status_cobertura": "pago", "status_label": "Pago", "subtitulo": "Pago"}
        st_p, _, _ = _rotulo_status_item(it_pago, tk)
        assert st_p == "Pago"
        assert _texto_secundario_item(it_pago, st_p, "Pago", "05/12", "", False) == ""

        # Já guardado no DemBox + "Guardado na Sem. 1 · Já guardado no DemBox" -> só "Guardado na Sem. 1"
        it_dembox = {
            "status_cobertura": "coberto",
            "status_label": "Já guardado no DemBox",
            "subtitulo": "Guardado na Sem. 1 · Já guardado no DemBox",
        }
        st_d, _, _ = _rotulo_status_item(it_dembox, tk)
        assert st_d == "Já guardado no DemBox"
        assert _texto_secundario_item(
            it_dembox, st_d, it_dembox["subtitulo"], "15/12", "", False
        ) == "Guardado na Sem. 1"

        # Já guardado no DemBox sem info extra -> texto secundário vazio
        assert _texto_secundario_item(
            it_dembox, st_d, "Já guardado no DemBox", "15/12", "", False
        ) == ""

        # Pendente com data -> "Vence em 19/12"
        it_pend = {"status_cobertura": "pendente", "status_label": "Pendente"}
        st_pe, _, _ = _rotulo_status_item(it_pend, tk)
        assert st_pe == "Pendente"
        assert _texto_secundario_item(it_pend, st_pe, "", "19/12", "", False) == "Vence em 19/12"

        # Parcialmente coberto
        it_parc = {"status_cobertura": "pendente", "status_label": "Parcialmente coberto", "valor_coberto": 150.0, "valor_faltando": 250.0}
        st_pa, _, _ = _rotulo_status_item(it_parc, tk)
        assert st_pa == "Parcialmente coberto"

        # Ponte da Virada
        it_pv = {"status_cobertura": "pendente", "status_label": "Pendente", "ponte_virada": True}
        assert "Ponte da Virada" in _texto_secundario_item(it_pv, "Pendente", "", "01/01", "", False)


# =============================================================================
# 6. BLINDAGEM ANTI-GRAY-BOX (VALIDADOR RECURSIVO DE ÁRVORE FLET 1.0.1)
# =============================================================================

def _validar_arvore_flet_anti_gray_box(root: ft.Control, caminho: str = "root") -> None:
    """
    Percorre recursivamente todos os Controls Flet e falha ao detectar qualquer
    violação conhecida que causa Gray Box of Death (ErrorWidget) no Flutter.
    """
    import math

    if root is None:
        raise AssertionError(f"Controle raiz None em {caminho}")

    nome_cls = type(root).__name__
    caminho_atual = f"{caminho}/{nome_cls}"

    # 1) Validar expand do próprio controle (nunca <= 0 nem float)
    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        if isinstance(exp, float):
            raise AssertionError(f"expand float proibido ({exp!r}) em {caminho_atual}")
        if isinstance(exp, int) and exp <= 0:
            raise AssertionError(f"expand numérico <= 0 proibido ({exp!r}) em {caminho_atual}")

    # 2) Validar width / height (nunca negativos ou não-finitos)
    for attr_dim in ("width", "height"):
        val_dim = getattr(root, attr_dim, None)
        if isinstance(val_dim, (int, float)):
            if not math.isfinite(val_dim) or val_dim < 0:
                raise AssertionError(f"{attr_dim} inválido ({val_dim!r}) em {caminho_atual}")

    # 3) Validar ft.ProgressBar(value=...) em [0.0, 1.0] e finito
    if isinstance(root, ft.ProgressBar):
        val_pb = getattr(root, "value", None)
        if val_pb is not None:
            if not isinstance(val_pb, (int, float)) or not math.isfinite(val_pb) or not (0.0 <= float(val_pb) <= 1.0):
                raise AssertionError(f"ProgressBar.value inválido ({val_pb!r}) em {caminho_atual}")

    # 4) Validar filhos diretos em .controls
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
                    f"é filho direto de {nome_cls}(wrap=True) em {caminho_atual}[{idx}]"
                )
            if tem_scroll and exp_ativo:
                raise AssertionError(
                    f"Unbounded BoxConstraints: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"é filho direto de {nome_cls}(scroll={scroll_mode!r}) em {caminho_atual}[{idx}]"
                )
            if isinstance(filho, ft.Control):
                _validar_arvore_flet_anti_gray_box(filho, f"{caminho_atual}[{idx}]")

    # 5) Percorrer sub-controles em atributos únicos ou listas auxiliares
    for attr_single in ("content", "title", "subtitle", "leading", "trailing"):
        sub = getattr(root, attr_single, None)
        if isinstance(sub, ft.Control):
            _validar_arvore_flet_anti_gray_box(sub, f"{caminho_atual}.{attr_single}")
    for attr_list in ("actions",):
        subs = getattr(root, attr_list, None)
        if isinstance(subs, (list, tuple)):
            for idx, sub in enumerate(subs):
                if isinstance(sub, ft.Control):
                    _validar_arvore_flet_anti_gray_box(sub, f"{caminho_atual}.{attr_list}[{idx}]")


class TestBlindagemAntiGrayBox:
    def _planos_cenarios(self) -> dict[str, dict]:
        # Cenário 1: livre_hoje == 0 e salario_puro < 0
        plano_deficit = calcular_plano_ondas(
            ano=2026,
            mes=12,
            receitas=[
                {"id": "r1", "descricao": "Salário", "valor": 1200.0, "data": "2026-12-05", "status": "Pago"},
                {"id": "r2", "descricao": "Vale", "valor": 500.0, "data": "2026-12-20", "status": "Pendente"},
            ],
            despesas=[
                {"id": "d1", "descricao": "Aluguel", "valor": 1500.0, "data": "2026-12-10", "status": "Pendente"},
                {"id": "d2", "descricao": "Fatura", "valor": 981.33, "data": "2026-12-22", "status": "Pendente"},
            ],
            hoje=date(2026, 12, 6),
        )
        assert plano_deficit["resumo"]["sobra_real_hoje"] == pytest.approx(0.0)
        assert plano_deficit["resumo"]["salario_puro_projetado"] < 0.0

        # Cenário 2: livre_hoje > 0
        plano_positivo = calcular_plano_ondas(
            ano=2026,
            mes=12,
            receitas=[
                {"id": "r1", "descricao": "Salário", "valor": 3000.0, "data": "2026-12-05", "status": "Pago"},
                {"id": "r2", "descricao": "Vale", "valor": 1000.0, "data": "2026-12-20", "status": "Pendente"},
            ],
            despesas=[
                {"id": "d1", "descricao": "Aluguel", "valor": 1200.0, "data": "2026-12-10", "status": "Pendente"},
                {"id": "d2", "descricao": "Internet", "valor": 150.0, "data": "2026-12-22", "status": "Pendente"},
            ],
            hoje=date(2026, 12, 6),
        )
        assert plano_positivo["resumo"]["sobra_real_hoje"] > 0.0

        # Cenário 3: estado vazio
        plano_vazio = calcular_plano_ondas(
            ano=2026,
            mes=12,
            receitas=[],
            despesas=[],
            hoje=date(2026, 12, 6),
        )
        assert plano_vazio["tem_receitas"] is False

        return {
            "livre_zero_e_salario_negativo": plano_deficit,
            "livre_positivo": plano_positivo,
            "estado_vazio": plano_vazio,
        }

    def test_ondas_view_usa_tokens_tema_e_card_dark_light_limpo(self):
        src_ondas = (BASE_DIR / "views" / "ondas_view.py").read_text(encoding="utf-8")
        assert "T.obter_tokens_tema(page)" in src_ondas

        cenarios = self._planos_cenarios()
        for nome_cen, plano in cenarios.items():
            ctx = {
                "plano_ondas": plano,
                "privacidade_oculta": False,
                "on_abrir_ondas": lambda _e=None: None,
            }
            for tema, tokens in (("dark", T.PALETA_DARK), ("light", T.PALETA_LIGHT)):
                for desktop in (False, True):
                    card = construir_card_plano_ondas(ctx, tokens, desktop=desktop)
                    assert isinstance(card, ft.Container)
                    assert card.bgcolor == tokens["SURFACE"]
                    _validar_arvore_flet_anti_gray_box(
                        card, f"card[{nome_cen}|{tema}|desk={desktop}]"
                    )

    def test_criar_view_ondas_arvore_completa_limpa_todos_cenarios_dark_e_light(self, monkeypatch):
        import asyncio
        from services import ondas_service
        from services import supabase_client as db
        from views import ondas_view

        cenarios = self._planos_cenarios()
        monkeypatch.setattr(db, "listar_contas", lambda: [{"id": "c1", "nome": "Nubank"}])

        for nome_cen, plano in cenarios.items():
            monkeypatch.setattr(
                ondas_service,
                "carregar_plano_ondas_mes",
                lambda _db, _a, _m, _p=None, _pl=plano: _pl,
            )
            for tema_mode in (ft.ThemeMode.DARK, ft.ThemeMode.LIGHT):
                for largura in (390, 1280):
                    tasks_capturadas = []

                    class _FakePage:
                        width = largura
                        height = 844
                        theme_mode = tema_mode
                        route = "/ondas"
                        views = []
                        overlay = []
                        data = {}
                        session = SimpleNamespace(
                            store=SimpleNamespace(get=lambda *a, **k: None, set=lambda *a, **k: None)
                        )

                        def run_task(self, coro_fn, *args, **kwargs):
                            tasks_capturadas.append((coro_fn, args, kwargs))

                        def update(self):
                            pass

                        def navigate(self, rota):
                            pass

                    fake_page = _FakePage()
                    view = ondas_view.criar_view_ondas(fake_page)
                    for coro_fn, args, kwargs in tasks_capturadas:
                        asyncio.run(coro_fn(*args, **kwargs))

                    _validar_arvore_flet_anti_gray_box(
                        view,
                        f"ondas_view[{nome_cen}|{tema_mode.name}|w={largura}]",
                    )

                    if nome_cen == "livre_positivo":
                        txts = " | ".join(_extrair_textos(view))
                        if largura >= 1024:
                            assert "Onda 1 · 01–07" in txts
                            assert "Onda 4 · 22–31" in txts
                            assert "Curva das 4 Ondas" in txts
                            assert "Semana atual" in txts
                            assert "Saldo anterior" in txts
                            assert "Saldo final da Onda 1" in txts
                            assert "Use ⇄ para mover entre ondas" in txts
                        else:
                            assert "Semana 1 (01–07)" in txts
                            assert "Semana 4 (22–31)" in txts
                            assert "Semana atual" in txts
                            assert "Saldo anterior" in txts
                            assert "Saldo final da semana" in txts
                            assert "⇄" in txts
