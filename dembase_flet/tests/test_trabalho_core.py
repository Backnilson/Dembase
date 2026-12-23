"""
=============================================================================
DemBase v3 — tests/test_trabalho_core.py
Suíte completa pytest para Perfis de Trabalho (core/trabalho.py,
services/trabalho_service.py, supabase_client cache/RPC e integração /voz).
=============================================================================
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core import trabalho as TR
from services import inbox_service, supabase_client as db, trabalho_service as ts
from services.voice_ai.base import VoiceUserContext
from services.voice_ai.validator import rascunho_para_prefill, validar_e_normalizar_rascunho


# =============================================================================
# HELPERS DE FAKE SUPABASE PARA TESTES DE SERVIÇO (SEM I/O REAL)
# =============================================================================

class _FakeQuery:
    def __init__(self, store: dict[str, list[dict]], table_name: str):
        self._store = store
        self._table = table_name
        self._op = "select"
        self._payload = None
        self._filters: list[tuple[str, str, object]] = []
        self._limit: int | None = None

    def select(self, *_args, **_kwargs):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = dict(payload)
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = dict(payload)
        return self

    def eq(self, col, val):
        self._filters.append(("eq", col, val))
        return self

    def order(self, *_args, **_kwargs):
        return self

    def limit(self, n):
        self._limit = n
        return self

    def _matches(self, row: dict) -> bool:
        for op, col, val in self._filters:
            if op == "eq" and row.get(col) != val:
                return False
        return True

    def execute(self):
        rows = self._store.setdefault(self._table, [])
        if self._op == "insert":
            item = dict(self._payload)
            item.setdefault("id", f"{self._table}-{len(rows) + 1}")
            rows.append(item)
            return SimpleNamespace(data=[dict(item)])
        if self._op == "update":
            updated = []
            for r in rows:
                if self._matches(r):
                    r.update(self._payload)
                    updated.append(dict(r))
            return SimpleNamespace(data=updated)
        res = [dict(r) for r in rows if self._matches(r)]
        if self._limit is not None:
            res = res[: self._limit]
        return SimpleNamespace(data=res)


class _FakeSupabase:
    def __init__(self):
        self.store: dict[str, list[dict]] = {
            "perfis_trabalho": [],
            "trabalho_fontes": [],
            "trabalho_fechamentos_diarios": [],
            "lancamentos": [],
            "lancamentos_inbox": [],
        }
        self.rpc_calls: list[tuple[str, dict]] = []
        self.rpc_handlers: dict[str, object] = {}

    def table(self, name: str):
        return _FakeQuery(self.store, name)

    def rpc(self, name: str, params: dict):
        self.rpc_calls.append((name, dict(params)))
        handler = self.rpc_handlers.get(name)

        def _exec():
            if callable(handler):
                return SimpleNamespace(data=handler(params))
            return SimpleNamespace(data=handler if handler is not None else {})

        return SimpleNamespace(execute=_exec)


@pytest.fixture
def fake_env(monkeypatch):
    fake_sb = _FakeSupabase()
    monkeypatch.setattr(db, "supabase", fake_sb)
    monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id="user-1"))
    db.invalidar_cache(None)

    def _fake_criar_lancamento(dados: dict):
        db.invalidar_cache("lancamentos")
        item = dict(dados)
        item.setdefault("user_id", "user-1")
        item.setdefault("id", f"lanc-{len(fake_sb.store['lancamentos']) + 1}")
        fake_sb.store["lancamentos"].append(item)
        return SimpleNamespace(data=[dict(item)])

    monkeypatch.setattr(db, "criar_lancamento", _fake_criar_lancamento)
    return fake_sb


# =============================================================================
# 1. ISOLAMENTO CLT (0 PERFIS ATIVOS -> ZERO RUÍDO NO DASHBOARD)
# =============================================================================

def test_isolamento_clt_sem_perfis_ativos_puro():
    res = TR.montar_resumo_trabalho_dashboard_local([], [], "2026-04-01", "2026-04-30")
    assert res["tem_perfis"] is False
    assert res["perfis"] == []
    assert res["total_receita"] == 0.0
    assert res["total_despesa"] == 0.0
    assert res["total_lucro"] == 0.0


def test_isolamento_clt_com_perfil_desativado_nao_aparece():
    perfis = [{"id": "pt-1", "nome": "Moto Entregas", "tipo": "veiculo_app", "ativo": False}]
    res = TR.montar_resumo_trabalho_dashboard_local(perfis, [], "2026-04-01", "2026-04-30")
    assert res["tem_perfis"] is False
    assert res["perfis"] == []


def test_isolamento_clt_service_nao_chama_rpc_sem_perfis(fake_env):
    res = ts.obter_resumo_trabalho_dashboard("2026-04-01", "2026-04-30")
    assert res["tem_perfis"] is False
    assert res["perfis"] == []
    assert fake_env.rpc_calls == []


# =============================================================================
# 2. FLUXO COMPLETO: POSTO R$30 + PNEU R$20 + IFOOD R$150 PENDENTE P/ QUARTA + CONFIRMAÇÃO
# =============================================================================

def test_fluxo_completo_posto_pneu_ifood_pendente_e_confirmacao(fake_env):
    # Cria perfil Moto Entregas com âncora em Categoria "Trabalho Moto" e fonte iFood (7 dias)
    perfil = ts.criar_perfil_trabalho(
        membro_id="membro-1",
        nome="Moto Entregas",
        tipo="veiculo_app",
        categoria_ancora_id="cat-moto",
        conta_padrao_id="conta-inter",
        campos_extras_config={"km_rodados": True, "horas_trabalhadas": True, "qtd_corridas": True},
        fontes_iniciais=[{"nome": "iFood", "cor": "#EA1D2C", "prazo_repasse_dias": 2}],
    )
    perfil_id = perfil["id"]
    fonte_ifood_id = perfil["fontes"][0]["id"]

    # Durante a segunda-feira (2026-04-06), trabalhador abasteceu R$30 no Posto (lançado pelo modal ou /voz)
    db.criar_lancamento({
        "tipo": "Despesa",
        "descricao": "Posto Shell",
        "valor": 30.0,
        "data": "2026-04-06",
        "data_trabalho": "2026-04-06",
        "status": "Pago",
        "forma_movimentacao": "Pix",
        "conta_id": "conta-inter",
        "categoria_id": "cat-moto",
        "subcategoria_id": "sub-combustivel",
        "subcategoria_nome": "Combustível",
        "perfil_trabalho_id": perfil_id,
    })

    # No fechamento de segunda, o serviço detecta automaticamente o Posto R$30
    existentes = ts.obter_despesas_ancora_dia(perfil_id, "2026-04-06")
    assert len(existentes) == 1
    assert existentes[0]["valor"] == 30.0

    # Ao tentar fechar com Pneu R$20 + iFood R$150 Pendente p/ quarta (2026-04-08),
    # o anti-duplicidade dispara aviso porque já existe lançamento na categoria âncora na data!
    tentativa = ts.registrar_fechamento_dia(
        perfil_trabalho_id=perfil_id,
        data_trabalho="2026-04-06",
        receitas=[{
            "fonte_trabalho_id": fonte_ifood_id,
            "valor": 150.0,
            "status": "Pendente",
            "data_repasse_prevista": "2026-04-08",
        }],
        novas_despesas=[{
            "descricao": "Conserto Pneu",
            "valor": 20.0,
            "subcategoria_id": "sub-manutencao",
            "forma_movimentacao": "Pix",
        }],
        metricas_extras={"km_rodados": 100.0, "horas_trabalhadas": 5.0, "qtd_corridas": 10},
        ignorar_alerta_duplicidade=False,
    )
    assert tentativa["salvo"] is False
    assert tentativa["bloqueado_por_duplicidade"] is True
    assert tentativa["alerta_duplicidade"]["tem_alerta"] is True
    assert tentativa["alerta_duplicidade"]["nivel"] == "atencao"

    # Trabalhador confirma que Pneu R$20 NÃO é duplicado e finaliza o fechamento
    fech = ts.registrar_fechamento_dia(
        perfil_trabalho_id=perfil_id,
        data_trabalho="2026-04-06",
        receitas=[{
            "fonte_trabalho_id": fonte_ifood_id,
            "valor": 150.0,
            "status": "Pendente",
            "data_repasse_prevista": "2026-04-08",
        }],
        novas_despesas=[{
            "descricao": "Conserto Pneu",
            "valor": 20.0,
            "subcategoria_id": "sub-manutencao",
            "forma_movimentacao": "Pix",
        }],
        metricas_extras={"km_rodados": 100.0, "horas_trabalhadas": 5.0, "qtd_corridas": 10},
        ignorar_alerta_duplicidade=True,
    )
    assert fech["salvo"] is True
    assert len(fech["receitas_criadas"]) == 1
    assert len(fech["despesas_criadas"]) == 1

    # Regra Competência vs Caixa na receita iFood Pendente:
    rec_ifood = fech["receitas_criadas"][0]
    assert rec_ifood["status"] == "Pendente"
    assert rec_ifood["data"] == "2026-04-08"           # Caixa (Quarta)
    assert rec_ifood["data_trabalho"] == "2026-04-06"  # Competência (Segunda)

    # Resumo do dia: +150 - (30 + 20) = +100
    assert fech["resumo"]["receita_bruta"] == 150.0
    assert fech["resumo"]["receita_pendente"] == 150.0
    assert fech["resumo"]["receita_recebida"] == 0.0
    assert fech["resumo"]["despesas_totais_dia"] == 50.0
    assert fech["resumo"]["lucro_liquido_dia"] == 100.0
    assert fech["resumo"]["dia_negativo"] is False

    # Painel agregado para Segunda-feira (competência):
    painel_antes = TR.agregar_painel_trabalho_local(
        perfil=perfil,
        lancamentos=fake_env.store["lancamentos"],
        fechamentos=fake_env.store["trabalho_fechamentos_diarios"],
        data_inicio="2026-04-06",
        data_fim="2026-04-06",
        fontes=fake_env.store["trabalho_fontes"],
    )
    assert painel_antes["kpis"]["receita_bruta"] == 150.0
    assert painel_antes["kpis"]["receita_pendente"] == 150.0
    assert painel_antes["kpis"]["receita_recebida"] == 0.0
    assert painel_antes["kpis"]["despesas_operacionais"] == 50.0
    assert painel_antes["kpis"]["lucro_liquido"] == 100.0
    assert len(painel_antes["repasses_pendentes"]) == 1
    assert painel_antes["repasses_pendentes"][0]["data_repasse_prevista"] == "2026-04-08"

    # Confirma repasse na quarta-feira (Pendente -> Pago)
    def _confirmar_handler(params):
        for lanc in fake_env.store["lancamentos"]:
            if lanc["id"] == params["p_lancamento_id"]:
                lanc["status"] = "Pago"
                lanc["data_pagamento"] = params.get("p_data_recebimento")
        return {"lancamento_id": params["p_lancamento_id"], "status": "Pago"}

    fake_env.rpc_handlers["confirmar_repasse_trabalho"] = _confirmar_handler
    resp_conf = ts.confirmar_repasse_trabalho(rec_ifood["id"], data_recebimento="2026-04-08", conta_id="conta-inter")
    assert resp_conf["status"] == "Pago"

    painel_depois = TR.agregar_painel_trabalho_local(
        perfil=perfil,
        lancamentos=fake_env.store["lancamentos"],
        fechamentos=fake_env.store["trabalho_fechamentos_diarios"],
        data_inicio="2026-04-06",
        data_fim="2026-04-06",
        fontes=fake_env.store["trabalho_fontes"],
    )
    assert painel_depois["kpis"]["receita_recebida"] == 150.0
    assert painel_depois["kpis"]["receita_pendente"] == 0.0
    assert painel_depois["repasses_pendentes"] == []


# =============================================================================
# 3. ANTI-DUPLICIDADE (MESMO VALOR VS CATEGORIA ÂNCORA NO MESMO DIA)
# =============================================================================

def test_anti_duplicidade_mesmo_valor_nivel_alto():
    existentes = [{"id": "l-1", "descricao": "Posto Ipiranga", "valor": 30.0}]
    alerta = TR.verificar_duplicidade_despesa_unica(30.0, "Gasolina", existentes)
    assert alerta["tem_alerta"] is True
    assert alerta["nivel"] == "alto"
    assert alerta["alertas"][0]["tipo"] == "mesmo_valor"
    assert "30.00" in alerta["resumo_mensagem"]


def test_anti_duplicidade_categoria_ancora_valor_diferente_nivel_atencao():
    existentes = [{"id": "l-1", "descricao": "Posto Ipiranga", "valor": 30.0}]
    alerta = TR.verificar_duplicidade_despesa_unica(20.0, "Pneu", existentes)
    assert alerta["tem_alerta"] is True
    assert alerta["nivel"] == "atencao"
    assert alerta["alertas"][0]["tipo"] == "categoria_ancora_no_dia"


def test_anti_duplicidade_sem_existentes_nao_dispara():
    alerta = TR.verificar_duplicidade_despesa_unica(30.0, "Posto", [])
    assert alerta["tem_alerta"] is False
    assert alerta["nivel"] == "nenhum"
    assert alerta["alertas"] == []


# =============================================================================
# 4. DIA NEGATIVO (+150 - 250 = -100)
# =============================================================================

def test_dia_negativo_suportado_honestamente():
    metricas = TR.calcular_metricas_trabalho(
        receita_bruta=150.0,
        despesas_operacionais=250.0,
        campos_extras_config={"km_rodados": True, "horas_trabalhadas": True},
        km_rodados=100.0,
        horas_trabalhadas=5.0,
    )
    assert metricas["lucro_liquido"] == -100.0
    assert metricas["dia_negativo"] is True
    assert metricas["extras"]["km_rodados"]["r_por_km_bruto"] == 1.5
    assert metricas["extras"]["km_rodados"]["r_por_km_liquido"] == -1.0
    assert metricas["extras"]["horas_trabalhadas"]["r_por_hora_bruto"] == 30.0
    assert metricas["extras"]["horas_trabalhadas"]["r_por_hora_liquido"] == -20.0


# =============================================================================
# 5. CAMPOS EXTRAS MODULARES + MEMÓRIA PERSISTENTE + DESATIVAR SEM APAGAR HISTÓRICO
# =============================================================================

def test_todos_campos_extras_modulares_calculo_completo():
    cfg = {
        "km_rodados": True,
        "horas_trabalhadas": True,
        "qtd_corridas": True,
        "meta_diaria": True,
        "meta_diaria_valor": 200.0,
        "meta_semanal": True,
        "meta_semanal_valor": 1000.0,
        "aluguel_veiculo": True,
        "aluguel_veiculo_valor": 350.0,
        "aluguel_veiculo_periodicidade": "semanal",
        "manutencao_km": True,
        "manutencao_intervalo_km": 1000.0,
        "manutencao_ultimo_km": 0.0,
        "manutencao_custo_por_km": 0.15,
        "consumo_kml": True,
        "preco_litro_referencia": 6.0,
    }
    m = TR.calcular_metricas_trabalho(
        receita_bruta=300.0,
        despesas_operacionais=60.0,
        campos_extras_config=cfg,
        km_rodados=120.0,
        horas_trabalhadas=6.0,
        qtd_corridas=15,
        combustivel_litros=4.0,
        dias_trabalhados=1,
        dias_periodo=7,
        km_acumulado_manutencao=950.0,
    )
    assert m["lucro_liquido"] == 240.0
    assert m["extras"]["km_rodados"]["r_por_km_bruto"] == 2.5
    assert m["extras"]["km_rodados"]["r_por_km_liquido"] == 2.0
    assert m["extras"]["horas_trabalhadas"]["r_por_hora"] == 40.0
    assert m["extras"]["horas_trabalhadas"]["r_por_minuto"] == pytest.approx(240.0 / 360.0, abs=1e-4)
    assert m["extras"]["qtd_corridas"]["ticket_medio"] == 20.0
    assert m["extras"]["meta_diaria"]["progresso_pct"] == 150.0
    assert m["extras"]["meta_diaria"]["atingiu_meta"] is True
    assert m["extras"]["meta_semanal"]["progresso_pct"] == 30.0
    assert m["extras"]["aluguel_veiculo"]["rateado_periodo"] == 350.0
    assert m["extras"]["aluguel_veiculo"]["lucro_apos_aluguel"] == -110.0
    assert m["extras"]["manutencao_km"]["alerta_manutencao"] is True
    assert m["extras"]["manutencao_km"]["reserva_manutencao_km"] == 18.0
    assert m["extras"]["consumo_kml"]["consumo_kml"] == 30.0
    assert m["extras"]["consumo_kml"]["custo_combustivel_por_km"] == 0.2


def test_desativar_campos_extras_preserva_historico_e_memoria(fake_env):
    perfil = ts.criar_perfil_trabalho(
        membro_id="membro-1",
        nome="Uber Carro",
        tipo="veiculo_app",
        categoria_ancora_id="cat-uber",
        campos_extras_config={"km_rodados": True, "horas_trabalhadas": True, "meta_diaria": True, "meta_diaria_valor": 250.0},
    )
    pid = perfil["id"]

    # Registra dia com km e horas
    ts.registrar_fechamento_dia(
        perfil_trabalho_id=pid,
        data_trabalho="2026-04-10",
        receitas=[{"valor": 300.0, "status": "Pago"}],
        metricas_extras={"km_rodados": 150.0, "horas_trabalhadas": 8.0},
    )

    # Desativa km_rodados (memória persistente)
    atualizado = ts.salvar_campos_extras_perfil(pid, {"km_rodados": False})
    assert atualizado["campos_extras_config"]["km_rodados"] is False
    assert atualizado["campos_extras_config"]["horas_trabalhadas"] is True
    assert atualizado["campos_extras_config"]["meta_diaria_valor"] == 250.0

    # Histórico no banco NÃO foi apagado!
    assert fake_env.store["trabalho_fechamentos_diarios"][0]["km_rodados"] == 150.0

    # No painel, módulo km_rodados fica oculto, mas historico_extras preserva 150.0
    painel_oculto = TR.agregar_painel_trabalho_local(
        perfil=atualizado,
        lancamentos=fake_env.store["lancamentos"],
        fechamentos=fake_env.store["trabalho_fechamentos_diarios"],
        data_inicio="2026-04-01",
        data_fim="2026-04-30",
    )
    assert "km_rodados" not in painel_oculto["metricas_extras"]
    assert painel_oculto["historico_extras"]["km_rodados"] == 150.0

    # Reativar km_rodados recupera o cálculo histórico intacto!
    reativado = ts.salvar_campos_extras_perfil(pid, {"km_rodados": True})
    painel_reativado = TR.agregar_painel_trabalho_local(
        perfil=reativado,
        lancamentos=fake_env.store["lancamentos"],
        fechamentos=fake_env.store["trabalho_fechamentos_diarios"],
        data_inicio="2026-04-01",
        data_fim="2026-04-30",
    )
    assert painel_reativado["metricas_extras"]["km_rodados"]["r_por_km_bruto"] == 2.0


# =============================================================================
# 6. FILTROS DE PERÍODO E REGRA DEMBOX (CONSUMO SIM, PROVISIONAMENTO NÃO)
# =============================================================================

def test_filtros_periodo_e_dembox_sem_dupla_contagem():
    perfil = {
        "id": "pt-1",
        "nome": "Moto",
        "tipo": "veiculo_app",
        "categoria_ancora_id": "cat-moto",
        "campos_extras_config": {},
    }
    lancs = [
        # Mês anterior (fora do período de abril)
        {"id": "l0", "tipo": "Receita", "valor": 500.0, "status": "Pago", "data": "2026-03-31", "data_trabalho": "2026-03-31", "perfil_trabalho_id": "pt-1"},
        # Receita de 06/04 com repasse pendente em 10/04 -> entra na competência 06/04
        {"id": "l1", "tipo": "Receita", "valor": 200.0, "status": "Pendente", "data": "2026-04-10", "data_trabalho": "2026-04-06", "perfil_trabalho_id": "pt-1"},
        # Consumo Caixinha (DemBox combustível) -> CONTA como despesa operacional real
        {"id": "l2", "tipo": "Despesa", "subtipo": "Consumo Caixinha", "valor": 40.0, "status": "Pago", "data": "2026-04-06", "data_trabalho": "2026-04-06", "perfil_trabalho_id": "pt-1"},
        # Provisionamento DemBox -> EXCLUÍDO para não contar em dobro
        {"id": "l3", "tipo": "Despesa", "subtipo": "Provisionamento", "valor": 100.0, "status": "Pago", "data": "2026-04-06", "data_trabalho": "2026-04-06", "perfil_trabalho_id": "pt-1"},
    ]
    # Filtro 1 dia (06/04)
    p_dia = TR.agregar_painel_trabalho_local(perfil, lancs, [], "2026-04-06", "2026-04-06")
    assert p_dia["kpis"]["receita_bruta"] == 200.0
    assert p_dia["kpis"]["despesas_operacionais"] == 40.0
    assert p_dia["kpis"]["lucro_liquido"] == 160.0

    # Filtro 2 meses (01/03 a 30/04) inclui l0 + l1
    p_2m = TR.agregar_painel_trabalho_local(perfil, lancs, [], "2026-03-01", "2026-04-30")
    assert p_2m["kpis"]["receita_bruta"] == 700.0
    assert p_2m["kpis"]["despesas_operacionais"] == 40.0
    assert p_2m["kpis"]["lucro_liquido"] == 660.0


# =============================================================================
# 7. DETECÇÃO DE ÂNCORA NA VOZ (/voz) E INBOX
# =============================================================================

def test_voz_detecta_perfil_trabalho_por_categoria_e_subcategoria_ancora():
    ctx = VoiceUserContext(
        contas=[{"id": "c-1", "nome": "Inter"}],
        categorias=[
            {"id": "cat-moto", "nome": "Trabalho Moto", "tipo": "Despesa"},
            {"id": "cat-alim", "nome": "Alimentação", "tipo": "Despesa"},
        ],
        subcategorias=[
            {"id": "sub-comb", "nome": "Combustível", "categoria_id": "cat-moto"},
            {"id": "sub-dj", "nome": "Equipamento DJ", "categoria_id": "cat-moto"},
        ],
        potes=[{"id": "p-2", "nome": "Dia a Dia", "posicao": 2}],
        perfis_trabalho=[
            {
                "id": "pt-moto",
                "nome": "Moto Entregas",
                "tipo": "veiculo_app",
                "categoria_ancora_id": "cat-moto",
                "subcategoria_ancora_id": None,
                "ativo": True,
            },
            {
                "id": "pt-dj",
                "nome": "DJ Eventos",
                "tipo": "servicos",
                "categoria_ancora_id": "cat-moto",
                "subcategoria_ancora_id": "sub-dj",
                "ativo": True,
            },
        ],
        data_referencia="2026-04-06",
    )

    # 1. Categoria âncora geral -> detecta Moto Entregas
    res_moto = validar_e_normalizar_rascunho(
        {
            "tipo": "Despesa",
            "descricao": "Gasolina Posto",
            "valor": 30.0,
            "forma_movimentacao": "Pix",
            "conta_nome": "Inter",
            "categoria_nome": "Trabalho Moto",
            "subcategoria_nome": "Combustível",
            "pote_nome": "Dia a Dia",
        },
        ctx,
        transcricao="Gastei 30 reais de gasolina no pix",
    )
    assert res_moto.dados_estruturados["perfil_trabalho_id"] == "pt-moto"
    assert res_moto.dados_estruturados["perfil_trabalho_nome"] == "Moto Entregas"
    assert res_moto.dados_estruturados["_labels"]["perfil_trabalho_nome"] == "Moto Entregas"
    prefill = rascunho_para_prefill(res_moto.dados_estruturados)
    assert prefill["perfil_trabalho_id"] == "pt-moto"
    assert prefill["perfil_trabalho_nome"] == "Moto Entregas"

    # 2. Subcategoria âncora específica tem prioridade sobre âncora geral
    res_dj = validar_e_normalizar_rascunho(
        {
            "tipo": "Despesa",
            "descricao": "Cabo XLR",
            "valor": 80.0,
            "forma_movimentacao": "Pix",
            "conta_nome": "Inter",
            "categoria_nome": "Trabalho Moto",
            "subcategoria_nome": "Equipamento DJ",
            "pote_nome": "Dia a Dia",
        },
        ctx,
        transcricao="Comprei cabo XLR 80 reais",
    )
    assert res_dj.dados_estruturados["perfil_trabalho_id"] == "pt-dj"
    assert res_dj.dados_estruturados["perfil_trabalho_nome"] == "DJ Eventos"

    # 3. Categoria pessoal sem âncora -> None
    res_pessoal = validar_e_normalizar_rascunho(
        {
            "tipo": "Despesa",
            "descricao": "Almoço",
            "valor": 25.0,
            "forma_movimentacao": "Pix",
            "conta_nome": "Inter",
            "categoria_nome": "Alimentação",
            "pote_nome": "Dia a Dia",
        },
        ctx,
        transcricao="Almoço 25 reais",
    )
    assert res_pessoal.dados_estruturados["perfil_trabalho_id"] is None
    assert res_pessoal.dados_estruturados["perfil_trabalho_nome"] is None


def test_inbox_service_carrega_perfis_trabalho_e_preserva_metadado(fake_env, monkeypatch):
    monkeypatch.setattr(db, "listar_contas", lambda: [{"id": "c-1", "nome": "Inter"}])
    monkeypatch.setattr(db, "listar_cartoes", lambda: [])
    monkeypatch.setattr(db, "listar_categorias", lambda: [{"id": "cat-moto", "nome": "Trabalho Moto", "tipo": "Despesa"}])
    monkeypatch.setattr(db, "listar_subcategorias", lambda: [])
    monkeypatch.setattr(db, "listar_potes", lambda: [{"id": "p-2", "nome": "Dia a Dia", "posicao": 2}])
    monkeypatch.setattr(db, "listar_caixinhas_opcoes", lambda: [])
    monkeypatch.setattr(db, "listar_membros", lambda: [])

    fake_env.store["perfis_trabalho"].append({
        "id": "pt-moto",
        "user_id": "user-1",
        "nome": "Moto Entregas",
        "tipo": "veiculo_app",
        "categoria_ancora_id": "cat-moto",
        "subcategoria_ancora_id": None,
        "ativo": True,
    })

    ctx = inbox_service.carregar_contexto_leve_voz()
    assert len(ctx.perfis_trabalho) == 1
    assert ctx.perfis_trabalho[0]["id"] == "pt-moto"

    parse = validar_e_normalizar_rascunho(
        {
            "tipo": "Despesa",
            "descricao": "Gasolina",
            "valor": 30.0,
            "forma_movimentacao": "Pix",
            "conta_nome": "Inter",
            "categoria_nome": "Trabalho Moto",
            "pote_nome": "Dia a Dia",
        },
        ctx,
        transcricao="Gasolina 30 reais no pix",
    )
    salvo = inbox_service.salvar_rascunho_inbox(parse)
    assert salvo["dados_estruturados"]["perfil_trabalho_id"] == "pt-moto"
    assert salvo["dados_estruturados"]["perfil_trabalho_nome"] == "Moto Entregas"


# =============================================================================
# 8. ANTI-CACHE POISONING EM EXCEÇÃO RPC
# =============================================================================

def test_rpc_erro_nao_envenena_cache(fake_env):
    def _explodir(_params):
        raise RuntimeError("Timeout simulado na RPC")

    fake_env.rpc_handlers["get_painel_trabalho_periodo"] = _explodir
    fake_env.rpc_handlers["get_resumo_trabalho_dashboard"] = _explodir

    with pytest.raises(RuntimeError):
        db.obter_painel_trabalho_periodo_rpc("pt-1", "2026-04-01", "2026-04-30")
    assert db.obter_cache("trabalho_painel", subchave="pt-1|2026-04-01|2026-04-30") is None

    with pytest.raises(RuntimeError):
        db.obter_resumo_trabalho_dashboard_rpc("2026-04-01", "2026-04-30")
    assert db.obter_cache("trabalho_dashboard", subchave="2026-04-01|2026-04-30") is None


# =============================================================================
# 9. ENRIQUECIMENTO DO PAYLOAD REAL DA RPC `get_painel_trabalho_periodo`
# =============================================================================

def test_obter_painel_trabalho_periodo_enriquece_rpc_real(fake_env):
    payload_rpc_real = {
        "perfil": {
            "id": "pt-moto",
            "nome": "Moto Entregas",
            "tipo": "veiculo_app",
            "campos_extras_config": {
                "km_rodados": True,
                "horas_trabalhadas": True,
                "qtd_corridas": True,
                "consumo_kml": True,
                "meta_diaria": True,
                "meta_diaria_valor": 150.0,
            },
        },
        "data_inicio": "2026-04-06",
        "data_fim": "2026-04-06",
        "kpis": {
            "receita_bruta": 150.0,
            "receita_recebida": 0.0,
            "receita_pendente": 150.0,
            "despesas_operacionais": 50.0,
            "lucro_liquido": 100.0,
            "dias_trabalhados": 1,
            "km_total": 100.0,
            "horas_total": 5.0,
            "corridas_total": 10,
            "combustivel_litros_total": 4.0,
        },
        "por_fonte": [{"nome": "iFood", "receita_bruta": 150.0, "receita_pendente": 150.0}],
        "por_subcategoria": [{"nome": "Combustível", "total": 30.0}, {"nome": "Manutenção", "total": 20.0}],
        "dias": [
            {
                "data": "2026-04-06",
                "receita_bruta": 150.0,
                "receita_recebida": 0.0,
                "receita_pendente": 150.0,
                "despesas": 50.0,
                "lucro": 100.0,
                "tem_repasse_pendente": True,
            }
        ],
        "repasses_pendentes": [
            {
                "id": "lanc-ifood-1",
                "valor": 150.0,
                "data_trabalho": "2026-04-06",
                "data_repasse_prevista": "2026-04-08",
                "fonte_nome": "iFood",
            }
        ],
    }
    fake_env.rpc_handlers["get_painel_trabalho_periodo"] = payload_rpc_real

    painel = ts.obter_painel_trabalho_periodo("pt-moto", "2026-04-06", "2026-04-06")

    assert painel["kpis"]["margem_liquida_pct"] == pytest.approx(66.67, abs=0.01)
    assert painel["kpis"]["dia_negativo"] is False
    assert set(painel["modulos_ativos"]) == {
        "km_rodados",
        "horas_trabalhadas",
        "qtd_corridas",
        "consumo_kml",
        "meta_diaria",
    }
    assert painel["metricas_extras"]["km_rodados"]["r_por_km_bruto"] == 1.5
    assert painel["metricas_extras"]["km_rodados"]["r_por_km_liquido"] == 1.0
    assert painel["metricas_extras"]["horas_trabalhadas"]["r_por_hora"] == 20.0
    assert painel["metricas_extras"]["qtd_corridas"]["ticket_medio"] == 15.0
    assert painel["metricas_extras"]["consumo_kml"]["consumo_kml"] == 25.0
    assert painel["metricas_extras"]["meta_diaria"]["atingiu_meta"] is True
    assert painel["metricas_extras"]["historico"]["km_rodados"] == 100.0
    assert painel["serie_diaria"] == payload_rpc_real["dias"]
    assert len(painel["serie_diaria"]) == 1
