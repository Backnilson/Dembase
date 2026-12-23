"""
=============================================================================
DemBase v3 — services/potes_service.py
Orquestra a lógica de potes (core/potes.py) com a persistência
(services/supabase_client.py). Nenhum import de Flet aqui.
=============================================================================
"""
from __future__ import annotations

from datetime import date
import calendar
import time
from decimal import Decimal

from core import potes as P
from core import security as _sec
from services import supabase_client as db

_TTL_POTES_UI_MES = 300.0
_CACHE_POTES_UI_MES: dict[str, dict] = _sec.SessionDictProxy("potes_ui_cache")


def _cache_potes_ui_mes() -> dict[str, dict]:
    return _CACHE_POTES_UI_MES


def _chave_potes_ui(ano: int, mes: int) -> str:
    visao = getattr(_sec.obter_sessao_ativa(), "visao_membros_chave", "casa") or "casa"
    return f"{visao}|{int(ano):04d}-{int(mes):02d}"


def registrar_resumo_potes_ui_mes(ano: int, mes: int, resumo_ui: dict | None) -> None:
    """Registra em RAM (isolado por sessão e visão) o resumo final dos 6 Potes para o mês."""
    if not isinstance(resumo_ui, dict) or not resumo_ui.get("potes"):
        return
    try:
        chave = _chave_potes_ui(ano, mes)
        with _sec.obter_sessao_ativa().lock:
            cache_ui = _cache_potes_ui_mes()
            cache_ui[chave] = {
                "dados": dict(resumo_ui),
                "expira_em": time.monotonic() + _TTL_POTES_UI_MES,
            }
            _sec.touch_lru_key(cache_ui, chave)
            _sec.evict_lru_dict(cache_ui, _sec.MAX_SESSION_CACHE_ENTRIES_PERIOD)
    except Exception:
        pass


def obter_resumo_potes_cache_mes(ano: int, mes: int) -> dict | None:
    """
    Lê o resumo dos 6 Potes EXCLUSIVAMENTE da memória RAM da sessão ativa (0 requisições HTTP).
    Prioriza o snapshot mesclado do Dashboard (`potes_ui_cache`) e faz fallback
    para o cache `potes_resumo` do `supabase_client`.
    """
    agora = time.monotonic()
    with _sec.obter_sessao_ativa().lock:
        cache_ui = _cache_potes_ui_mes()
        # Se o cache central de potes_resumo foi invalidado (ex: após salvar lançamento), limpa o espelho UI
        cache_central = getattr(db, "_CACHE_RAM", {}).get("potes_resumo")
        if isinstance(cache_central, dict) and not cache_central and cache_ui:
            cache_ui.clear()

        chave = _chave_potes_ui(ano, mes)
        chave_legada = f"{int(ano):04d}-{int(mes):02d}"
        entrada = cache_ui.get(chave) or cache_ui.get(chave_legada)
        if entrada and agora < float(entrada.get("expira_em") or 0.0):
            dados = entrada.get("dados")
            if isinstance(dados, dict) and dados.get("potes"):
                if chave in cache_ui:
                    _sec.touch_lru_key(cache_ui, chave)
                return dict(dados)

        # Fallback: procura no cache RAM central `potes_resumo` por chave do mês correspondente
        if isinstance(cache_central, dict):
            visao = getattr(_sec.obter_sessao_ativa(), "visao_membros_chave", "casa") or "casa"
            prefixo_periodo = f"{int(ano):04d}-{int(mes):02d}-01_{int(ano):04d}-{int(mes):02d}-"
            for k, v in list(cache_central.items()):
                ks = str(k)
                if not (
                    ks.startswith(prefixo_periodo)
                    or (f"|{visao}|" in ks and prefixo_periodo in ks)
                ) or not isinstance(v, dict):
                    continue
                if agora < float(v.get("expira_em") or 0.0):
                    dados = v.get("dados")
                    if isinstance(dados, dict) and dados.get("potes"):
                        return dict(dados)
    return None


def carregar_resumo_potes_mes_bg(ano: int, mes: int, piso_custos_fixos: float = 1150.0) -> dict | None:
    """
    Carrega o resumo dos 6 Potes de um mês específico (usado em background no modal
    apenas quando o usuário troca a data/fatura para um mês ainda não presente em RAM).
    """
    cached = obter_resumo_potes_cache_mes(ano, mes)
    if cached:
        return cached
    try:
        ultimo_dia = calendar.monthrange(int(ano), int(mes))[1]
        di = f"{int(ano):04d}-{int(mes):02d}-01"
        df = f"{int(ano):04d}-{int(mes):02d}-{ultimo_dia:02d}"
        resumo = db.obter_resumo_potes(di, df, piso_custos_fixos=float(piso_custos_fixos)) or {}
        if isinstance(resumo, dict) and resumo.get("potes"):
            resumo = dict(resumo)
            resumo.setdefault("mes_referencia", int(mes))
            resumo.setdefault("ano_referencia", int(ano))
            registrar_resumo_potes_ui_mes(ano, mes, resumo)
            return resumo
    except Exception:
        pass
    return None


def carregar_potes(mes: int | None = None, ano: int | None = None) -> list[P.Pote]:
    return P.potes_de_registros(db.listar_potes(mes=mes, ano=ano))


def carregar_potes_com_meta_mes(mes: int | None = None, ano: int | None = None) -> tuple[list[P.Pote], bool]:
    """
    Retorna `(lista_potes, herdado)` para o mês/ano informado.
    `herdado=True` indica que este mês ainda não possui snapshot próprio salvo
    e está herdando as porcentagens do mês anterior configurado (ou padrão base).
    """
    regs = db.listar_potes(mes=mes, ano=ano)
    herdado = bool(regs and any(bool(r.get("herdado")) for r in regs if isinstance(r, dict)))
    return P.potes_de_registros(regs), herdado


def carregar_contexto_mes(data_inicio: str, data_fim: str, piso_custos_fixos: float = 1150.0) -> dict:
    """
    Espelho dos números do Dashboard para o período: usa exatamente a mesma consulta
    (`obter_resumo_potes`, com o mesmo cache) para que Configuração e Dashboard nunca divirjam.
    Retorna {renda, gastos{posicao: R$}, gastos_mes_anterior{posicao: R$}, media_3m_dia_a_dia,
             qtd{posicao: n}, tem_receita, receitas_periodo, config_dinamica, eh_mes_fechado}.
    """
    resumo = db.obter_resumo_potes(data_inicio, data_fim, piso_custos_fixos=float(piso_custos_fixos)) or {}
    renda = float(resumo.get("renda") or 0.0)
    gastos: dict[int, float] = {}
    gastos_ant: dict[int, float] = {}
    qtd: dict[int, int] = {}
    raw_ant = resumo.get("gastos_mes_anterior") if isinstance(resumo.get("gastos_mes_anterior"), dict) else {}
    for k, v in raw_ant.items():
        try:
            gastos_ant[int(k)] = float(v or 0.0)
        except (TypeError, ValueError):
            pass
    for p in resumo.get("potes") or []:
        try:
            pos = int(p.get("posicao"))
        except (TypeError, ValueError):
            continue
        gastos[pos] = float(p.get("gasto") or 0.0)
        qtd[pos] = int(p.get("qtd_transacoes") or 0)
        if pos not in gastos_ant and p.get("gasto_mes_anterior") is not None:
            gastos_ant[pos] = float(p.get("gasto_mes_anterior") or 0.0)
    return {
        "renda": renda,
        "gastos": gastos,
        "gastos_mes_anterior": gastos_ant,
        "media_3m_dia_a_dia": float(resumo.get("media_3m_dia_a_dia") or 0.0),
        "qtd": qtd,
        "tem_receita": renda > 0,
        "receitas_periodo": resumo.get("receitas_periodo") or [],
        "config_dinamica": resumo.get("config_dinamica") or {},
        "eh_mes_fechado": bool(resumo.get("eh_mes_fechado", False)),
    }


def obter_config_dinamica_db(mes: int, ano: int) -> dict:
    """Retorna a configuração dinâmica do mês/ano salva no banco (com cache)."""
    try:
        cfg = db.obter_config_caixa_livre_mes(mes, ano)
        if isinstance(cfg, dict):
            return cfg
    except Exception:
        pass
    return {}


def salvar_config_dinamica_db(
    mes: int,
    ano: int,
    *,
    pct_investimento: float | None = None,
    dia_a_dia_teto_manual: float | None = None,
    limpar_dia_a_dia_manual: bool = False,
    modos_potes: dict | None = None,
    pct_renda_extra: float | None = None,
    dias_aporte_preferidos: list[int] | None = None,
    extras_dispensados: list[str] | None = None,
) -> dict:
    """Persiste as configurações dinâmicas dos potes e Caixa Livre no banco."""
    if pct_investimento is not None:
        pct_investimento = round(
            _sec.validar_valor_monetario(
                pct_investimento,
                permitir_zero=True,
                permitir_negativo=False,
                maximo=100.0,
                nome_campo="Percentual de investimento",
            ),
            1,
        )
    if dia_a_dia_teto_manual is not None:
        dia_a_dia_teto_manual = _sec.validar_valor_monetario(
            dia_a_dia_teto_manual,
            permitir_zero=True,
            permitir_negativo=False,
            nome_campo="Teto manual Dia a Dia",
        )
    if pct_renda_extra is not None:
        pct_renda_extra = round(
            _sec.validar_valor_monetario(
                pct_renda_extra,
                permitir_zero=True,
                permitir_negativo=False,
                maximo=100.0,
                nome_campo="Percentual de renda extra",
            ),
            1,
        )
    try:
        res = db.salvar_config_dinamica_potes_mes(
            mes,
            ano,
            pct_investimento=pct_investimento,
            dia_a_dia_teto_manual=dia_a_dia_teto_manual,
            limpar_dia_a_dia_manual=limpar_dia_a_dia_manual,
            modos_potes=modos_potes,
            pct_renda_extra=pct_renda_extra,
            dias_aporte_preferidos=dias_aporte_preferidos,
            extras_dispensados=extras_dispensados,
        )
        db.invalidar_cache("dashboard")
        return res
    except Exception:
        return {}


def obter_pct_investimento_db(mes: int, ano: int) -> tuple[float | None, bool]:
    """Percentual do slider do Caixa Livre salvo no banco para o mês: (pct, personalizado_no_mes)."""
    try:
        cfg = db.obter_config_caixa_livre_mes(mes, ano)
        if isinstance(cfg, dict) and "pct_investimento" in cfg:
            return float(cfg["pct_investimento"]), bool(cfg.get("personalizado_no_mes", False))
    except Exception:
        pass
    return None, False


def salvar_pct_investimento_db(mes: int, ano: int, pct_investimento: float) -> None:
    """Persiste no banco a proporção do Caixa Livre (Liberdade vs Prazeres) para o mês."""
    pct_validado = _sec.validar_valor_monetario(
        pct_investimento,
        permitir_zero=True,
        permitir_negativo=False,
        maximo=100.0,
        nome_campo="Percentual de investimento",
    )
    try:
        db.salvar_config_caixa_livre_mes(mes, ano, round(pct_validado, 1))
        db.invalidar_cache("dashboard")
    except Exception:
        pass


def salvar_configuracao(
    itens: list[dict],
    mes: int | None = None,
    ano: int | None = None,
) -> list[P.Pote]:
    """
    Valida (soma == 100, nomes únicos...) e só então persiste de forma atômica,
    aplicando exclusivamente ao mês/ano informado (quando fornecido).
    itens: [{"id", "nome", "percentual"}]. Levanta P.ErroPotes se inválido.
    """
    P.exigir_configuracao_valida(itens)
    percs_dec = [P.para_decimal(i["percentual"]).quantize(P.CENTAVO) for i in itens]
    diff = P.TOTAL_PERCENTUAL - sum(percs_dec, Decimal("0"))
    if diff != Decimal("0") and abs(diff) <= Decimal("0.05") and percs_dec:
        # Ajusta resíduo de arredondamento (<= 0.05%) no maior pote para fechar 100.00 exato no PostgreSQL
        idx_maior = max(range(len(percs_dec)), key=lambda idx: percs_dec[idx])
        percs_dec[idx_maior] = (percs_dec[idx_maior] + diff).quantize(P.CENTAVO)
    payload = [
        {
            "id": i["id"],
            "nome": str(i["nome"]).strip(),
            "percentual": float(p_dec),
        }
        for i, p_dec in zip(itens, percs_dec)
    ]
    try:
        res = P.potes_de_registros(db.salvar_potes(payload, mes=mes, ano=ano))
        db.invalidar_cache("potes")
        db.invalidar_cache("dashboard")
        return res
    except Exception as ex:
        # Última barreira: o banco também rejeita configurações divergentes
        raise P.ErroPotes([_mensagem_banco(ex)]) from ex


def _extrair_mes_ano_data(data_str: str | None) -> tuple[int | None, int | None]:
    if not data_str:
        return None, None
    try:
        partes = str(data_str)[:10].split("-")
        if len(partes) >= 2:
            return int(partes[1]), int(partes[0])
    except Exception:
        pass
    return None, None


def registrar_receita(dados_lancamento: dict) -> dict:
    """
    Entrada de receita com distribuição automática entre os 6 potes do mês da receita.

    1. Lê a configuração dos potes do mês/ano do lançamento e distribui o valor (centavos exatos).
    2. Insere o lançamento (tipo Receita; pote_id fica NULL).
    3. Grava a distribuição atomicamente via RPC. Se falhar, desfaz o lançamento
       (compensação) para nunca deixar receita sem distribuição.

    Retorna {"lancamento": {...}, "distribuicao": [{pote_id, percentual, valor}]}.
    """
    try:
        valor_num = _sec.validar_valor_monetario(
            dados_lancamento.get("valor"),
            permitir_zero=False,
            permitir_negativo=False,
            nome_campo="Valor da receita",
        )
    except ValueError as ex:
        raise P.ErroPotes([str(ex)]) from ex
    valor = P.para_decimal(valor_num)
    if valor <= Decimal("0"):
        raise P.ErroPotes(["O valor da receita deve ser maior que zero."])

    m_rec, a_rec = _extrair_mes_ano_data(dados_lancamento.get("data"))
    potes = carregar_potes(mes=m_rec, ano=a_rec)
    distribuicao = P.distribuir_valor(valor, potes)  # valida soma == 100

    dados = dict(dados_lancamento)
    dados["tipo"] = "Receita"
    dados["valor"] = float(valor.quantize(P.CENTAVO))
    dados["regra"] = None
    dados["pote_id"] = None

    resp = db.criar_lancamento(dados)
    if not resp.data:
        raise P.ErroPotes(["Não foi possível registrar a receita."])
    lancamento = resp.data[0]

    try:
        db.registrar_distribuicao_receita(lancamento["id"], distribuicao)
    except Exception as ex:
        try:
            db.deletar_lancamento(lancamento["id"])
        finally:
            raise P.ErroPotes([_mensagem_banco(ex)]) from ex

    return {"lancamento": lancamento, "distribuicao": distribuicao}


def _mensagem_banco(ex: Exception) -> str:
    texto = str(ex or "")
    for marcador in ("POTES_INVALIDOS:",):
        if marcador in texto:
            trecho = texto.split(marcador, 1)[1]
            msg = trecho.split('"')[0].split("'")[0].strip().rstrip("}").strip()
            if msg:
                return _sec.sanitizar_mensagem_log(msg, limite=180)
    return _sec.mensagem_erro_amigavel(
        ex,
        fallback="Não foi possível salvar a configuração dos potes. Tente novamente.",
    )


def ler_renda_referencia() -> Decimal:
    return P.para_decimal(db.ler_renda_referencia(), Decimal("0"))


def salvar_renda_referencia(valor) -> Decimal:
    try:
        val_num = _sec.validar_valor_monetario(
            valor,
            permitir_zero=True,
            permitir_negativo=False,
            nome_campo="Renda de referência",
        )
    except ValueError as ex:
        raise P.ErroPotes([str(ex)]) from ex
    renda = P.para_decimal(val_num).quantize(P.CENTAVO)
    db.salvar_renda_referencia(float(renda))
    return renda


def redistribuir_receita(lancamento_id: str, valor, data: str | None = None) -> list[dict]:
    """Recalcula e regrava a distribuição de uma receita editada (valor novo)."""
    try:
        valor_num = _sec.validar_valor_monetario(
            valor,
            permitir_zero=False,
            permitir_negativo=False,
            nome_campo="Valor da receita",
        )
    except ValueError as ex:
        raise P.ErroPotes([str(ex)]) from ex
    m_rec, a_rec = _extrair_mes_ano_data(data)
    distribuicao = P.distribuir_valor(valor_num, carregar_potes(mes=m_rec, ano=a_rec))
    try:
        db.registrar_distribuicao_receita(lancamento_id, distribuicao)
    except Exception as ex:
        raise P.ErroPotes([_mensagem_banco(ex)]) from ex
    return distribuicao
