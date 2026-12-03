"""
=============================================================================
DemBase v3 — services/trabalho_service.py
Orquestração de Perfis de Trabalho, Fontes, Fechamento do Dia, Repasses e Painel.

Regras invioláveis:
  - Toda lógica pura de domínio (métricas, duplicidade, competência vs caixa)
    vive em `core/trabalho.py`.
  - Toda comunicação com Supabase ocorre exclusivamente via `services/supabase_client.py`.
  - Nunca grava cache vazio em caso de exceção RPC (anti-cache poisoning).
  - Desativar campos extras modulares nunca apaga dados históricos em
    `trabalho_fechamentos_diarios`.
=============================================================================
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from core import trabalho as TR
from services import supabase_client as db


def _obter_user_id() -> Optional[str]:
    try:
        user = db.usuario_atual()
        if user and getattr(user, "id", None):
            return str(user.id)
    except Exception:
        pass
    return None


def _invalidar_todos_caches_trabalho() -> None:
    for chave in (
        "lancamentos",
        "contas",
        "potes_resumo",
        "dashboard",
        "calendario",
        "perfis_trabalho",
    ):
        db.invalidar_cache(chave)


def _obter_perfil_trabalho_por_id(perfil_trabalho_id: str) -> Optional[dict[str, Any]]:
    pid = str(perfil_trabalho_id or "").strip()
    if not pid:
        return None

    # Tenta primeiro nos ativos/inativos em cache leve
    for apenas_ativos in (True, False):
        for item in listar_perfis_trabalho(apenas_ativos=apenas_ativos):
            if str(item.get("id") or "") == pid:
                return item

    try:
        resp = (
            db.supabase.table("perfis_trabalho")
            .select("*")
            .eq("id", pid)
            .limit(1)
            .execute()
        )
        if resp and resp.data:
            return dict(resp.data[0])
    except Exception as ex:
        print(f"[TrabalhoService] Aviso ao buscar perfil {pid}: {ex}")
    return None


# =============================================================================
# 1. CRUD DE PERFIS DE TRABALHO E CAMPOS EXTRAS MODULARES
# =============================================================================

def listar_perfis_trabalho(
    membro_id: str | None = None,
    apenas_ativos: bool = True,
) -> list[dict]:
    """Lista os Perfis de Trabalho do usuário (com cache RAM seguro)."""
    return db.listar_perfis_trabalho_cache(
        membro_id=membro_id,
        apenas_ativos=apenas_ativos,
    )


def criar_perfil_trabalho(
    membro_id: str,
    nome: str,
    tipo: str,
    categoria_ancora_id: str,
    subcategoria_ancora_id: str | None = None,
    cor: str | None = None,
    icone: str | None = None,
    conta_padrao_id: str | None = None,
    campos_extras_config: dict | None = None,
    fontes_iniciais: list[dict] | None = None,
) -> dict:
    """Cria um novo Perfil de Trabalho com âncora exclusiva e fontes iniciais opcionais."""
    modelo = TR.PerfilTrabalho(
        membro_id=membro_id,
        nome=nome,
        tipo=tipo,
        categoria_ancora_id=categoria_ancora_id,
        subcategoria_ancora_id=subcategoria_ancora_id,
        cor=cor,
        icone=icone,
        conta_padrao_id=conta_padrao_id,
        campos_extras_config=TR.normalizar_campos_extras_config(campos_extras_config),
        ativo=True,
    )
    payload = modelo.to_payload()
    uid = _obter_user_id()
    if uid:
        payload["user_id"] = uid

    resp = db.supabase.table("perfis_trabalho").insert(payload).execute()
    criado = dict(resp.data[0]) if (resp and resp.data) else dict(payload)

    perfil_id = str(criado.get("id") or "")
    fontes_criadas: list[dict] = []
    if perfil_id and fontes_iniciais:
        for idx, fonte in enumerate(fontes_iniciais):
            if not isinstance(fonte, dict) or not str(fonte.get("nome") or "").strip():
                continue
            f_criada = salvar_fonte_trabalho(
                perfil_trabalho_id=perfil_id,
                nome=str(fonte["nome"]).strip(),
                cor=fonte.get("cor"),
                prazo_repasse_dias=int(fonte.get("prazo_repasse_dias") or 0),
                conta_padrao_id=fonte.get("conta_padrao_id") or conta_padrao_id,
                ordem=int(fonte.get("ordem") if fonte.get("ordem") is not None else idx),
            )
            fontes_criadas.append(f_criada)

    if fontes_criadas:
        criado["fontes"] = fontes_criadas

    db.invalidar_cache_trabalho()
    return criado


def atualizar_perfil_trabalho(perfil_trabalho_id: str, dados: dict) -> dict:
    """Atualiza metadados de um Perfil de Trabalho sem apagar histórico."""
    pid = str(perfil_trabalho_id or "").strip()
    if not pid:
        raise ValueError("perfil_trabalho_id é obrigatório.")
    if not isinstance(dados, dict) or not dados:
        raise ValueError("Nenhum dado informado para atualização.")

    permitidos = {
        "membro_id",
        "nome",
        "tipo",
        "categoria_ancora_id",
        "subcategoria_ancora_id",
        "cor",
        "icone",
        "conta_padrao_id",
        "campos_extras_config",
        "ativo",
    }
    payload: dict[str, Any] = {}
    for k, v in dados.items():
        if k not in permitidos:
            continue
        if k == "tipo" and v not in TR.TIPOS_PERFIL_TRABALHO:
            raise ValueError(f"Tipo inválido: {v!r}.")
        if k == "nome":
            nome_limpo = str(v or "").strip()
            if not nome_limpo:
                raise ValueError("Nome do Perfil de Trabalho não pode ser vazio.")
            payload[k] = nome_limpo
        elif k == "campos_extras_config":
            atual = _obter_perfil_trabalho_por_id(pid) or {}
            payload[k] = TR.normalizar_campos_extras_config(
                v,
                atual=atual.get("campos_extras_config"),
            )
        else:
            payload[k] = v

    if not payload:
        raise ValueError("Nenhum campo válido informado para atualização.")

    resp = (
        db.supabase.table("perfis_trabalho")
        .update(payload)
        .eq("id", pid)
        .execute()
    )
    db.invalidar_cache_trabalho()
    if resp and resp.data:
        return dict(resp.data[0])
    return {"id": pid, **payload}


def desativar_perfil_trabalho(perfil_trabalho_id: str) -> bool:
    """Desativa (soft-delete) um Perfil de Trabalho preservando todo o histórico."""
    pid = str(perfil_trabalho_id or "").strip()
    if not pid:
        return False
    db.supabase.table("perfis_trabalho").update({"ativo": False}).eq("id", pid).execute()
    db.invalidar_cache_trabalho()
    return True


def salvar_campos_extras_perfil(
    perfil_trabalho_id: str,
    campos_extras_config: dict,
) -> dict:
    """
    Persiste a memória dos campos extras modulares do perfil.
    Desativar um módulo apenas salva sua flag como False e NUNCA apaga dados
    históricos em `trabalho_fechamentos_diarios`.
    """
    pid = str(perfil_trabalho_id or "").strip()
    if not pid:
        raise ValueError("perfil_trabalho_id é obrigatório.")

    atual = _obter_perfil_trabalho_por_id(pid) or {}
    config_norm = TR.normalizar_campos_extras_config(
        campos_extras_config,
        atual=atual.get("campos_extras_config"),
    )
    resp = (
        db.supabase.table("perfis_trabalho")
        .update({"campos_extras_config": config_norm})
        .eq("id", pid)
        .execute()
    )
    db.invalidar_cache_trabalho()
    if resp and resp.data:
        return dict(resp.data[0])
    return {"id": pid, "campos_extras_config": config_norm}


# =============================================================================
# 2. FONTES DE TRABALHO (APPS / CANAIS)
# =============================================================================

def listar_fontes_trabalho(
    perfil_trabalho_id: str,
    apenas_ativos: bool = True,
) -> list[dict]:
    """Lista as fontes/apps vinculadas a um Perfil de Trabalho."""
    pid = str(perfil_trabalho_id or "").strip()
    if not pid:
        return []

    subchave = f"{pid}|{1 if apenas_ativos else 0}"
    cached = db.obter_cache("trabalho_fontes", subchave=subchave)
    if cached is not None:
        return [dict(item) for item in cached]

    try:
        query = (
            db.supabase.table("trabalho_fontes")
            .select("*")
            .eq("perfil_trabalho_id", pid)
        )
        if apenas_ativos:
            query = query.eq("ativo", True)
        resp = query.order("ordem").order("nome").execute()
        dados = list(resp.data or [])
        db.salvar_cache("trabalho_fontes", dados, subchave=subchave, ttl=db.TTL_CADASTROS_BASE)
        return [dict(item) for item in dados]
    except Exception as ex:
        print(f"[TrabalhoService] Aviso ao listar fontes do perfil {pid} (cache não gravado): {ex}")
        return []


def salvar_fonte_trabalho(
    perfil_trabalho_id: str,
    nome: str,
    fonte_id: str | None = None,
    cor: str | None = None,
    prazo_repasse_dias: int = 0,
    conta_padrao_id: str | None = None,
    ordem: int = 0,
) -> dict:
    """Cria ou atualiza uma fonte/app de receita do Perfil de Trabalho."""
    modelo = TR.FonteTrabalho(
        id=fonte_id,
        perfil_trabalho_id=perfil_trabalho_id,
        nome=nome,
        cor=cor,
        prazo_repasse_dias=prazo_repasse_dias,
        conta_padrao_id=conta_padrao_id,
        ativo=True,
        ordem=ordem,
    )
    payload = modelo.to_payload()

    if fonte_id:
        fid = str(fonte_id).strip()
        payload.pop("id", None)
        resp = (
            db.supabase.table("trabalho_fontes")
            .update(payload)
            .eq("id", fid)
            .execute()
        )
        resultado = dict(resp.data[0]) if (resp and resp.data) else {"id": fid, **payload}
    else:
        uid = _obter_user_id()
        if uid:
            payload["user_id"] = uid
        resp = db.supabase.table("trabalho_fontes").insert(payload).execute()
        resultado = dict(resp.data[0]) if (resp and resp.data) else dict(payload)

    db.invalidar_cache_trabalho()
    return resultado


def desativar_fonte_trabalho(fonte_id: str) -> bool:
    """Desativa (soft-delete) uma fonte/app sem apagar lançamentos históricos."""
    fid = str(fonte_id or "").strip()
    if not fid:
        return False
    db.supabase.table("trabalho_fontes").update({"ativo": False}).eq("id", fid).execute()
    db.invalidar_cache_trabalho()
    return True


# =============================================================================
# 3. DETECÇÃO DE DESPESAS NA ÂNCORA E ALERTA ANTI-DUPLICIDADE
# =============================================================================

def obter_despesas_ancora_dia(
    perfil_trabalho_id: str,
    data_trabalho: str,
) -> list[dict]:
    """
    Detecta despesas já lançadas na categoria/subcategoria âncora (ou vinculadas
    ao perfil) na `data_trabalho`.
    Exclui `Provisionamento` de DemBox para evitar dupla contagem; inclui
    `Consumo Caixinha` como despesa operacional real.
    """
    perfil = _obter_perfil_trabalho_por_id(perfil_trabalho_id)
    if not perfil:
        return []

    data_iso = TR.normalizar_data_iso(data_trabalho)
    cat_ancora = str(perfil.get("categoria_ancora_id") or "")
    subcat_ancora = str(perfil["subcategoria_ancora_id"]) if perfil.get("subcategoria_ancora_id") else None
    pid = str(perfil["id"])

    try:
        query = (
            db.supabase.table("lancamentos")
            .select(
                "id, tipo, subtipo, descricao, valor, data, data_trabalho, status, "
                "forma_movimentacao, conta_id, cartao_id, caixinha_id, categoria_id, "
                "subcategoria_id, perfil_trabalho_id, subcategorias(nome)"
            )
            .eq("tipo", "Despesa")
        )
        if cat_ancora:
            query = query.eq("categoria_id", cat_ancora)
        else:
            query = query.eq("perfil_trabalho_id", pid)

        resp = query.execute()
        brutos = list(resp.data or [])
    except Exception as ex:
        print(f"[TrabalhoService] Aviso ao obter despesas âncora do dia {data_iso}: {ex}")
        return []

    despesas_dia: list[dict] = []
    for item in brutos:
        if not isinstance(item, dict):
            continue
        if not TR._eh_despesa_operacional_trabalho(item):
            continue

        # Verifica correspondência por data trabalhada (COALESCE(data_trabalho, data))
        d_raw = item.get("data_trabalho") or item.get("data")
        if not d_raw:
            continue
        try:
            d_comp = TR.normalizar_data_iso(d_raw)
        except ValueError:
            continue
        if d_comp != data_iso:
            continue

        # Se a âncora for específica de subcategoria, filtra pela subcategoria (ou vínculo explícito)
        if subcat_ancora:
            item_sub = str(item.get("subcategoria_id") or "")
            item_pt = str(item.get("perfil_trabalho_id") or "")
            if item_sub != subcat_ancora and item_pt != pid:
                continue

        despesas_dia.append(dict(item))

    return despesas_dia


def verificar_duplicidade_despesa_dia(
    perfil_trabalho_id: str,
    data_trabalho: str,
    valor: float,
    descricao: str = "",
) -> dict:
    """
    Verifica se uma despesa informada no Fechamento do Dia pode ser duplicada
    contra despesas já existentes na categoria âncora na mesma data.
    """
    existentes = obter_despesas_ancora_dia(perfil_trabalho_id, data_trabalho)
    return TR.verificar_duplicidade_despesa_unica(valor, descricao, existentes)


# =============================================================================
# 4. FECHAMENTO DO DIA & CONFIRMAÇÃO DE REPASSE
# =============================================================================

def registrar_fechamento_dia(
    perfil_trabalho_id: str,
    data_trabalho: str,
    receitas: list[dict],
    novas_despesas: list[dict] | None = None,
    metricas_extras: dict | None = None,
    observacao: str | None = None,
    ignorar_alerta_duplicidade: bool = False,
) -> dict:
    """
    Orquestra o Fechamento do Dia do trabalhador:
      1. Verifica despesas já lançadas na categoria âncora no dia.
      2. Se houver novas despesas e possível duplicidade (e `ignorar_alerta_duplicidade=False`),
         retorna alerta sem gravar duplicatas.
      3. Grava/atualiza `trabalho_fechamentos_diarios` preservando histórico.
      4. Grava receitas (`Pago` -> caixa hoje; `Pendente` -> caixa na data prevista de repasse)
         e novas despesas via `db.criar_lancamento` (motor oficial + 6 Potes).
      5. Invalida todos os caches afetados.
    """
    perfil = _obter_perfil_trabalho_por_id(perfil_trabalho_id)
    if not perfil:
        raise ValueError("Perfil de Trabalho não encontrado.")

    data_iso = TR.normalizar_data_iso(data_trabalho)
    despesas_existentes = obter_despesas_ancora_dia(perfil_trabalho_id, data_iso)

    alerta_duplicidade = TR.detectar_duplicidade_despesa_ancora(
        novas_despesas or [],
        despesas_existentes,
    )
    if alerta_duplicidade["tem_alerta"] and not ignorar_alerta_duplicidade:
        return {
            "salvo": False,
            "bloqueado_por_duplicidade": True,
            "alerta_duplicidade": alerta_duplicidade,
            "despesas_existentes_dia": despesas_existentes,
        }

    fontes = listar_fontes_trabalho(perfil_trabalho_id, apenas_ativos=False)
    fontes_por_id = {str(f["id"]): f for f in fontes if isinstance(f, dict) and f.get("id")}

    pacote = TR.montar_payloads_fechamento_dia(
        perfil=perfil,
        data_trabalho=data_iso,
        receitas=receitas,
        novas_despesas=novas_despesas,
        metricas_extras=metricas_extras,
        observacao=observacao,
        fontes_por_id=fontes_por_id,
    )

    # 1. Upsert do fechamento diário preservando métricas históricas já gravadas
    fech_payload = dict(pacote["fechamento_diario"])
    uid = _obter_user_id()
    if uid:
        fech_payload["user_id"] = uid

    # Remove campos None para não sobrescrever histórico prévio em caso de edição/re-fechamento
    fech_existente: Optional[dict[str, Any]] = None
    try:
        resp_ex = (
            db.supabase.table("trabalho_fechamentos_diarios")
            .select("*")
            .eq("perfil_trabalho_id", str(perfil["id"]))
            .eq("data_trabalho", data_iso)
            .limit(1)
            .execute()
        )
        if resp_ex and resp_ex.data:
            fech_existente = dict(resp_ex.data[0])
    except Exception:
        fech_existente = None

    if fech_existente:
        update_fech = {
            k: v for k, v in fech_payload.items()
            if k not in ("perfil_trabalho_id", "data_trabalho", "user_id") and v is not None
        }
        if update_fech:
            resp_fech = (
                db.supabase.table("trabalho_fechamentos_diarios")
                .update(update_fech)
                .eq("id", fech_existente["id"])
                .execute()
            )
            fech_salvo = dict(resp_fech.data[0]) if (resp_fech and resp_fech.data) else {**fech_existente, **update_fech}
        else:
            fech_salvo = fech_existente
    else:
        resp_fech = db.supabase.table("trabalho_fechamentos_diarios").insert(fech_payload).execute()
        fech_salvo = dict(resp_fech.data[0]) if (resp_fech and resp_fech.data) else fech_payload

    # 2. Cria receitas via motor oficial (db.criar_lancamento)
    receitas_criadas: list[dict] = []
    for rec_payload in pacote["lancamentos_receita"]:
        resp_r = db.criar_lancamento(dict(rec_payload))
        if resp_r and getattr(resp_r, "data", None):
            receitas_criadas.append(dict(resp_r.data[0]))
        else:
            receitas_criadas.append(dict(rec_payload))

    # 3. Cria novas despesas via motor oficial (db.criar_lancamento)
    despesas_criadas: list[dict] = []
    for desp_payload in pacote["lancamentos_despesa"]:
        resp_d = db.criar_lancamento(dict(desp_payload))
        if resp_d and getattr(resp_d, "data", None):
            despesas_criadas.append(dict(resp_d.data[0]))
        else:
            despesas_criadas.append(dict(desp_payload))

    _invalidar_todos_caches_trabalho()

    despesas_existentes_total = round(
        sum(float(d.get("valor") or 0.0) for d in despesas_existentes), 2
    )
    despesas_dia_total = round(
        despesas_existentes_total + pacote["resumo_preview"]["novas_despesas_total"], 2
    )
    lucro_dia = round(pacote["resumo_preview"]["receita_bruta"] - despesas_dia_total, 2)

    return {
        "salvo": True,
        "bloqueado_por_duplicidade": False,
        "alerta_duplicidade": alerta_duplicidade,
        "fechamento": fech_salvo,
        "receitas_criadas": receitas_criadas,
        "despesas_criadas": despesas_criadas,
        "despesas_existentes_dia": despesas_existentes,
        "resumo": {
            **pacote["resumo_preview"],
            "despesas_existentes_total": despesas_existentes_total,
            "despesas_totais_dia": despesas_dia_total,
            "lucro_liquido_dia": lucro_dia,
            "dia_negativo": lucro_dia < 0,
        },
    }


def confirmar_repasse_trabalho(
    lancamento_id: str,
    data_recebimento: str | None = None,
    conta_id: str | None = None,
) -> dict:
    """
    Confirma um repasse pendente (Pendente -> Pago), efetivando-o no saldo real
    da conta e invalidando todos os caches afetados.
    """
    lid = str(lancamento_id or "").strip()
    if not lid:
        raise ValueError("lancamento_id é obrigatório para confirmar repasse.")
    data_rec_iso = TR.normalizar_data_iso(data_recebimento) if data_recebimento else date.today().isoformat()
    return db.confirmar_repasse_trabalho_rpc(
        lancamento_id=lid,
        data_recebimento=data_rec_iso,
        conta_id=conta_id,
    )


# =============================================================================
# 5. PAINEL DO TRABALHADOR E RESUMO DISCRETO DO DASHBOARD
# =============================================================================

def obter_painel_trabalho_periodo(
    perfil_trabalho_id: str,
    data_inicio: str,
    data_fim: str,
) -> dict:
    """
    Retorna o Painel do Trabalhador consolidado para `[data_inicio, data_fim]`.
    Usa a RPC `get_painel_trabalho_periodo` (PostgreSQL) e enriquece o retorno
    com `core.trabalho.calcular_metricas_trabalho(...)` (`metricas_extras`,
    `modulos_ativos`, `kpis.margem_liquida_pct`, `kpis.dia_negativo` e espelho
    `serie_diaria = dias`). Nunca grava cache vazio em caso de falha RPC.
    """
    pid = str(perfil_trabalho_id or "").strip()
    if not pid:
        raise ValueError("perfil_trabalho_id é obrigatório.")
    di = TR.normalizar_data_iso(data_inicio)
    df = TR.normalizar_data_iso(data_fim)
    bruto = db.obter_painel_trabalho_periodo_rpc(pid, di, df)
    dados = dict(bruto) if isinstance(bruto, dict) else {}

    kpis = dict(dados.get("kpis") or {})
    perfil = (
        dados.get("perfil")
        if isinstance(dados.get("perfil"), dict)
        else (_obter_perfil_trabalho_por_id(pid) or {})
    )
    dias_periodo = max(1, (date.fromisoformat(df) - date.fromisoformat(di)).days + 1)

    metricas = TR.calcular_metricas_trabalho(
        receita_bruta=kpis.get("receita_bruta", 0.0),
        despesas_operacionais=kpis.get("despesas_operacionais", 0.0),
        campos_extras_config=perfil.get("campos_extras_config"),
        km_rodados=kpis.get("km_total"),
        horas_trabalhadas=kpis.get("horas_total"),
        qtd_corridas=kpis.get("corridas_total"),
        combustivel_litros=kpis.get("combustivel_litros_total"),
        dias_trabalhados=max(1, int(kpis.get("dias_trabalhados") or 1)),
        dias_periodo=dias_periodo,
        receita_recebida=kpis.get("receita_recebida"),
        receita_pendente=kpis.get("receita_pendente"),
    )

    kpis["margem_liquida_pct"] = metricas["margem_liquida_pct"]
    kpis["dia_negativo"] = metricas["dia_negativo"]
    dados["kpis"] = kpis
    dados["metricas_extras"] = {
        **metricas["extras"],
        "historico": dict(metricas["historico"]),
    }
    dados["historico_extras"] = dict(metricas["historico"])
    dados["modulos_ativos"] = list(metricas["modulos_ativos"])

    serie = list(dados.get("serie_diaria") or dados.get("dias") or [])
    dados["serie_diaria"] = serie
    dados.setdefault("dias", serie)
    return dados


def obter_resumo_trabalho_dashboard(
    data_inicio: str,
    data_fim: str,
) -> dict:
    """
    Retorna o payload leve para o Card Discreto de Trabalho no Dashboard.
    Isolamento CLT: se o usuário não tiver perfis de trabalho ativos, retorna
    payload vazio (`tem_perfis = False`, `perfis = []`) sem chamar RPC pesada.
    """
    di = TR.normalizar_data_iso(data_inicio)
    df = TR.normalizar_data_iso(data_fim)

    ativos = listar_perfis_trabalho(apenas_ativos=True)
    if not ativos:
        return {
            "tem_perfis": False,
            "perfis": [],
            "total_receita": 0.0,
            "total_despesa": 0.0,
            "total_lucro": 0.0,
            "total_pendente": 0.0,
        }

    return db.obter_resumo_trabalho_dashboard_rpc(di, df)
