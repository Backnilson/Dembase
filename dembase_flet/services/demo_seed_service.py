"""
=============================================================================
DemBase v3 — services/demo_seed_service.py
Fonte única de verdade para o ambiente demonstrativo ("Casal Lucas & Camila"):
  - Trava de segurança inviolável (Regra Zero: somente `demo@dembase.app`)
  - Trava anti-concorrência (evita duplo clique / corrupção simultânea)
  - Geração 100% relativa a `reference_date` (padrão: `date.today()`):
      * M-2 e M-1 fechados/pagos
      * M0 (mês atual) rico em itens pagos + pendentes + Sininho vivo
      * M+1 a M+6 futuros com recorrências, DemBoxes e parcelas de dívida íntegros
  - Avanço consistente de todas as datas da conta demo (+1 mês)

Nenhuma dependência de Flet neste módulo (separação rigorosa de camadas).
=============================================================================
"""
from __future__ import annotations

import calendar
import os
import threading
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Callable, Optional

from core import security as _sec
from services import alertas_service
from services import inbox_service
from services import potes_service
from services import supabase_client as db
from services import trabalho_service
from services.voice_ai.base import VoiceUserContext
from services.voice_ai.validator import validar_e_normalizar_rascunho

# =============================================================================
# REGRA ZERO — IDENTIFICADORES E ALLOWLIST INVIOLÁVEL (SEM SEGREDOS LITERAIS)
# =============================================================================
_DEFAULT_DEMO_EMAIL = "demo@dembase.app"
DEMO_EMAIL = (os.getenv("DEMBASE_DEMO_EMAIL") or _DEFAULT_DEMO_EMAIL).strip().lower()
DEMO_UID = (os.getenv("DEMBASE_DEMO_UID") or "").strip()
DEMO_PASSWORD = (os.getenv("DEMBASE_DEMO_PASSWORD") or "").strip()
DEMO_DISPLAY_NAME = "Lucas & Camila"

# Proteções opcionais via ambiente (nunca literais no código-fonte):
#   DEMBASE_PROTECTED_UIDS="uid1,uid2"
#   DEMBASE_PROTECTED_EMAILS="email1,email2"
#   DEMBASE_PROTECTED_OWNER_UID / DEMBASE_PROTECTED_OWNER_EMAIL (compatibilidade)
PROTECTED_OWNER_UID = (os.getenv("DEMBASE_PROTECTED_OWNER_UID") or "").strip()
PROTECTED_OWNER_EMAIL = (os.getenv("DEMBASE_PROTECTED_OWNER_EMAIL") or "").strip().lower()

_MIN_MESES_AVANCO = 1
_MAX_MESES_AVANCO = 24


def _obter_demo_email() -> str:
    env_val = (os.getenv("DEMBASE_DEMO_EMAIL") or "").strip().lower()
    if env_val:
        return env_val
    return (DEMO_EMAIL or _DEFAULT_DEMO_EMAIL).strip().lower()


def _obter_demo_uid() -> str:
    env_val = (os.getenv("DEMBASE_DEMO_UID") or "").strip().lower()
    if env_val:
        return env_val
    return (DEMO_UID or "").strip().lower()


def _obter_uids_protegidos() -> frozenset[str]:
    itens: set[str] = set()
    for raw in (
        os.getenv("DEMBASE_PROTECTED_UIDS", ""),
        os.getenv("DEMBASE_PROTECTED_OWNER_UID", ""),
        PROTECTED_OWNER_UID,
    ):
        for part in str(raw or "").split(","):
            val = part.strip().lower()
            if val:
                itens.add(val)
    return frozenset(itens)


def _obter_emails_protegidos() -> frozenset[str]:
    itens: set[str] = set()
    for raw in (
        os.getenv("DEMBASE_PROTECTED_EMAILS", ""),
        os.getenv("DEMBASE_PROTECTED_OWNER_EMAIL", ""),
        PROTECTED_OWNER_EMAIL,
    ):
        for part in str(raw or "").split(","):
            val = part.strip().lower()
            if val:
                itens.add(val)
    return frozenset(itens)

# Ordem de limpeza respeitando Foreign Keys sob RLS
TABELAS_LIMPEZA_DEMO: list[tuple[str, list[str]]] = [
    ("lancamentos_inbox", ["user_id"]),
    ("trabalho_fechamentos_diarios", ["user_id"]),
    ("trabalho_fontes", ["user_id"]),
    ("perfis_trabalho", ["user_id"]),
    ("dembox_fatura_movs", ["user_id"]),
    ("cofres_movimentacoes", ["user_id"]),
    ("cofres_investimento", ["user_id"]),
    ("cofres_config", ["user_id"]),
    ("caixinhas_teto_movimentacoes", ["user_id"]),
    ("lancamentos", ["user_id", "perfil_id"]),
    ("transacoes_recorrentes", ["user_id"]),
    ("caixinhas_teto", ["user_id"]),
    ("faturas", ["user_id"]),
    ("cartoes", ["user_id"]),
    ("subcategorias", ["user_id"]),
    ("categorias", ["user_id", "perfil_id"]),
    ("contas", ["user_id", "perfil_id"]),
    ("config_caixa_livre_mensal", ["user_id"]),
    ("potes_mensais", ["user_id"]),
    ("objetivos", ["user_id"]),
    ("destinos", ["perfil_id"]),
    ("visao_ativa", ["user_id"]),
]

# Trava global anti-concorrência (proteção contra duplo clique)
_DEMO_OP_LOCK = threading.Lock()


class DemoSecurityError(PermissionError):
    """Levantada imediatamente quando há tentativa de operar fora da conta demo oficial."""


class DemoOperationInProgressError(RuntimeError):
    """Levantada quando já existe um reset/avanço da conta demo em execução."""


# =============================================================================
# 1. GUARDAS DE SEGURANÇA & DETECÇÃO DA CONTA DEMO
# =============================================================================
def operacao_demo_em_andamento() -> bool:
    """Retorna True se há uma operação de reset/avanço demo em execução."""
    return _DEMO_OP_LOCK.locked()


def eh_usuario_demo(email: Optional[str] = None, uid: Optional[str] = None) -> bool:
    """
    Retorna True estritamente se o par (email, uid) pertencer à conta demo oficial.
    Nunca retorna True para contas protegidas, e-mail vazio ou qualquer outro e-mail.
    Se DEMBASE_DEMO_UID estiver configurado, exige correspondência exata do UID.
    """
    uid_n = str(uid or "").strip().lower()
    email_n = str(email or "").strip().lower()
    if uid is not None and not uid_n:
        return False
    if uid_n and uid_n in _obter_uids_protegidos():
        return False
    if not email_n or email_n in _obter_emails_protegidos():
        return False
    if email_n != _obter_demo_email():
        return False
    demo_uid = _obter_demo_uid()
    if demo_uid and uid_n != demo_uid:
        return False
    return True


def eh_conta_demo_atual() -> bool:
    """Verifica se a sessão atualmente autenticada no app é exclusivamente a conta demo."""
    try:
        user = db.usuario_atual()
        if not user:
            return False
        uid = str(getattr(user, "id", None) or "").strip()
        email = str(getattr(user, "email", None) or "").strip()
        if not uid or not email:
            return False
        return eh_usuario_demo(email=email, uid=uid)
    except Exception:
        return False


def assert_not_protected(uid: Optional[str], email: Optional[str], contexto: str = "") -> None:
    """Trava absoluta da Regra Zero: jamais operar sobre contas protegidas."""
    uid_n = str(uid or "").strip().lower()
    email_n = str(email or "").strip().lower()
    if (uid_n and uid_n in _obter_uids_protegidos()) or (
        email_n and email_n in _obter_emails_protegidos()
    ):
        raise DemoSecurityError(
            f"[REGRA ZERO] ABORTADO ({contexto}): Operação bloqueada em conta protegida."
        )


def validar_acesso_demo(
    uid: Optional[str],
    email: Optional[str],
    *,
    contexto: str = "demo_op",
) -> str:
    """
    Valida estritamente que (uid, email) e a sessão ativa (`db.usuario_atual()`)
    pertencem à conta demo oficial e retorna o `uid` verificado da sessão.
    """
    assert_not_protected(uid, email, contexto=contexto)
    uid_limpo = str(uid or "").strip()
    email_limpo = str(email or "").strip().lower()
    if not uid_limpo:
        raise DemoSecurityError(f"[REGRA ZERO] ABORTADO ({contexto}): user_id vazio ou inválido.")
    if not email_limpo or not eh_usuario_demo(email=email_limpo, uid=uid_limpo):
        raise DemoSecurityError(
            f"[REGRA ZERO] ABORTADO ({contexto}): Conta informada não é a conta demonstrativa oficial."
        )

    user = db.usuario_atual()
    if not user or not getattr(user, "id", None):
        raise DemoSecurityError(
            f"[REGRA ZERO] ABORTADO ({contexto}): Nenhuma sessão demonstrativa autenticada."
        )
    sess_uid = str(getattr(user, "id", "") or "").strip()
    sess_email = str(getattr(user, "email", "") or "").strip().lower()
    assert_not_protected(sess_uid, sess_email, contexto=contexto)
    if not sess_email or not eh_usuario_demo(email=sess_email, uid=sess_uid):
        raise DemoSecurityError(
            f"[REGRA ZERO] ABORTADO ({contexto}): Sessão ativa não pertence à conta demonstrativa oficial."
        )
    if uid_limpo.lower() != sess_uid.lower():
        raise DemoSecurityError(
            f"[REGRA ZERO] ABORTADO ({contexto}): user_id informado diverge da sessão demonstrativa autenticada."
        )
    return sess_uid


def _validar_sessao_demo_ativa(user_id: Optional[str] = None, contexto: str = "in_app") -> str:
    """
    Valida no backend/serviço que a sessão autenticada atual é a conta demo oficial.
    Se `user_id` for informado explicitamente, exige correspondência exata com a sessão
    (bloqueando qualquer tentativa de passar `user_id` de outra conta).
    """
    if user_id is not None:
        assert_not_protected(user_id, None, contexto=contexto)

    user = db.usuario_atual()
    if not user or not getattr(user, "id", None):
        raise DemoSecurityError(
            f"[REGRA ZERO] ABORTADO ({contexto}): Nenhuma sessão autenticada."
        )

    sess_uid = validar_acesso_demo(
        str(user.id),
        getattr(user, "email", None),
        contexto=contexto,
    )
    if user_id is not None and str(user_id).strip().lower() != sess_uid.lower():
        raise DemoSecurityError(
            f"[REGRA ZERO] ABORTADO ({contexto}): user_id informado diverge da sessão demo autenticada."
        )
    return sess_uid


# =============================================================================
# 2. HELPERS PUROS DE DATAS RELATIVAS (ZERO DATAS FIXAS)
# =============================================================================
def somar_meses_ym(ano: int, mes: int, delta_meses: int) -> tuple[int, int]:
    """Soma `delta_meses` a `(ano, mes)` retornando `(novo_ano, novo_mes)`."""
    total = ano * 12 + (mes - 1) + int(delta_meses)
    return total // 12, (total % 12) + 1


def somar_meses_data(dt: date, delta_meses: int) -> date:
    """Desloca uma data em `delta_meses` com clamping seguro de fim de mês."""
    ano, mes = somar_meses_ym(dt.year, dt.month, delta_meses)
    max_dia = calendar.monthrange(ano, mes)[1]
    return date(ano, mes, min(dt.day, max_dia))


def data_no_mes(ref: date, delta_meses: int, dia: int) -> date:
    """Retorna uma data no mês `ref + delta_meses` com o dia limitado ao mês."""
    ano, mes = somar_meses_ym(ref.year, ref.month, delta_meses)
    max_dia = calendar.monthrange(ano, mes)[1]
    return date(ano, mes, max(1, min(int(dia), max_dia)))


def meses_janela_demo(ref: date) -> list[tuple[int, int]]:
    """Retorna a janela de 9 meses: M-2, M-1, M0 (atual) e M+1..M+6 (futuros)."""
    return [somar_meses_ym(ref.year, ref.month, d) for d in range(-2, 7)]


def _shift_iso_str(valor: Any, delta_meses: int) -> Optional[str]:
    """Desloca uma string de data ISO `YYYY-MM-DD` (ou `YYYY-MM`) em `delta_meses`."""
    if not valor:
        return None
    s = str(valor).strip()
    if len(s) == 7 and s[4:5] == "-":
        try:
            ano, mes = int(s[:4]), int(s[5:7])
            na, nm = somar_meses_ym(ano, mes, delta_meses)
            return f"{na:04d}-{nm:02d}"
        except ValueError:
            return s
    if len(s) >= 10 and s[4:5] == "-" and s[7:8] == "-":
        try:
            dt = date.fromisoformat(s[:10])
            return somar_meses_data(dt, delta_meses).isoformat()
        except ValueError:
            return s[:10]
    return s


def _shift_fatura_str(valor: Any, delta_meses: int) -> Optional[str]:
    """Desloca string `'MM/YYYY'` em `delta_meses`."""
    if not valor:
        return None
    s = str(valor).strip()
    partes = s.split("/")
    if len(partes) == 2 and partes[0].isdigit() and partes[1].isdigit():
        mes, ano = int(partes[0]), int(partes[1])
        if 1 <= mes <= 12:
            na, nm = somar_meses_ym(ano, mes, delta_meses)
            return f"{nm:02d}/{na:04d}"
    return s


def _normalizar_reference_date(reference_date: Optional[date] = None) -> date:
    if isinstance(reference_date, datetime):
        return reference_date.date()
    if isinstance(reference_date, date):
        return reference_date
    return date.today()


def invalidar_todos_caches_demo() -> None:
    """Limpa todos os caches em RAM (supabase_client, alertas, inbox, trabalho, potes)."""
    try:
        db.invalidar_cache()
    except Exception:
        pass
    try:
        db.invalidar_cache_trabalho()
    except Exception:
        pass
    try:
        alertas_service.invalidar_cache_alertas()
    except Exception:
        pass
    try:
        inbox_service.invalidar_cache_inbox()
    except Exception:
        pass
    try:
        if hasattr(potes_service, "_CACHE_POTES_UI_MES"):
            potes_service._CACHE_POTES_UI_MES.clear()
    except Exception:
        pass


# =============================================================================
# 3. LIMPEZA IDEMPOTENTE E SEED COMPLETO RELATIVO A `reference_date`
# =============================================================================
def limpar_dados_usuario_demo(
    uid: str,
    *,
    email: Optional[str] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> None:
    """Limpa 100% dos registros da conta demo respeitando FKs e triggers."""
    uid_ok = validar_acesso_demo(uid, email, contexto="limpar_dados_usuario_demo")
    if progress_cb:
        progress_cb("Limpando dados anteriores da conta demo...")

    try:
        db.supabase.table("faturas").update({"pagamento_lancamento_id": None}).eq("user_id", uid_ok).execute()
    except Exception:
        pass

    for tabela, cols in TABELAS_LIMPEZA_DEMO:
        for col in cols:
            try:
                q = db.supabase.table(tabela).delete().eq(col, uid_ok)
                if col != "user_id" and "user_id" in cols:
                    q = q.eq("user_id", uid_ok)
                q.execute()
            except Exception:
                pass

    # Preserva o membro principal por causa de trg_membros_guarda
    try:
        db.supabase.table("membros").delete().eq("user_id", uid_ok).eq("principal", False).execute()
    except Exception:
        pass

    invalidar_todos_caches_demo()


def _inserir_lancamento_seguro(
    payload: dict[str, Any],
    *,
    uid_ok: Optional[str] = None,
) -> dict[str, Any]:
    uid_verificado = _validar_sessao_demo_ativa(user_id=uid_ok, contexto="_inserir_lancamento_seguro")
    dados = dict(payload)
    dados["user_id"] = uid_verificado
    dados["perfil_id"] = uid_verificado
    resp = db.criar_lancamento(dados)
    if resp and getattr(resp, "data", None):
        return dict(resp.data[0])
    return dados


def _garantir_status_data(
    lanc_id: str,
    status: str,
    data_iso: str,
    data_pag: Optional[str] = None,
    *,
    uid_ok: Optional[str] = None,
) -> None:
    uid_verificado = _validar_sessao_demo_ativa(user_id=uid_ok, contexto="_garantir_status_data")
    upd: dict[str, Any] = {"status": status, "data": data_iso}
    if status == "Pago":
        upd["data_pagamento"] = data_pag or data_iso
    else:
        upd["data_pagamento"] = None
    (
        db.supabase.table("lancamentos")
        .update(upd)
        .eq("id", lanc_id)
        .eq("user_id", uid_verificado)
        .execute()
    )


def _executar_seed_demo_interno(
    uid: str,
    *,
    reference_date: Optional[date] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> dict[str, Any]:
    """Motor interno de população da conta Casal Lucas & Camila ancorado em `reference_date`."""
    uid_ok = _validar_sessao_demo_ativa(user_id=uid, contexto="seed_casal_lucas_e_camila")
    sess_email = str(getattr(db.usuario_atual(), "email", "") or "").strip().lower()
    ref = _normalizar_reference_date(reference_date)
    meses_seed = meses_janela_demo(ref)
    ym_atual = (ref.year, ref.month)
    ym_m2 = meses_seed[0]
    ym_m1 = meses_seed[1]

    def _log(msg: str) -> None:
        if progress_cb:
            try:
                progress_cb(msg)
            except Exception:
                pass

    limpar_dados_usuario_demo(uid_ok, email=sess_email, progress_cb=progress_cb)

    # -------------------------------------------------------------------------
    # [2/9] PERFIL, MEMBROS DO CASAL & 6 POTES CALIBRADOS
    # -------------------------------------------------------------------------
    _log("Configurando Casal Lucas & Camila e 6 Potes...")
    db.supabase.table("perfis").upsert({
        "id": uid_ok,
        "nome": DEMO_DISPLAY_NAME,
        "renda_referencia": 6500.00,
    }).execute()

    membros_ex = db.supabase.table("membros").select("id, principal").eq("user_id", uid_ok).execute().data or []
    lucas_id: Optional[str] = None
    for m in membros_ex:
        if m.get("principal"):
            lucas_id = str(m["id"])
            db.supabase.table("membros").update({
                "nome": "Lucas",
                "cor": "#3B82F6",
                "icone": "person",
                "ativo": True,
                "ordem": 0,
            }).eq("id", lucas_id).eq("user_id", uid_ok).execute()
            break

    if not lucas_id:
        lucas_id = str(uuid.uuid4())
        db.supabase.table("membros").insert({
            "id": lucas_id,
            "user_id": uid_ok,
            "nome": "Lucas",
            "cor": "#3B82F6",
            "icone": "person",
            "principal": True,
            "ativo": True,
            "ordem": 0,
        }).execute()

    camila_id = str(uuid.uuid4())
    db.supabase.table("membros").insert({
        "id": camila_id,
        "user_id": uid_ok,
        "nome": "Camila",
        "cor": "#EC4899",
        "icone": "favorite",
        "principal": False,
        "ativo": True,
        "ordem": 1,
    }).execute()

    db.supabase.table("visao_ativa").upsert({
        "user_id": uid_ok,
        "membro_ids": None,
    }).execute()

    try:
        db.supabase.rpc("seed_potes_usuario", {"p_user": uid_ok}).execute()
    except Exception:
        pass

    potes_ex = db.listar_potes(forcar_atualizacao=True) or []
    potes_por_pos: dict[int, str] = {int(row["posicao"]): str(row["id"]) for row in potes_ex}
    potes_config = [
        (1, "Contas Fixas", 35.00),
        (2, "Dia a Dia", 25.00),
        (3, "Metas", 15.00),
        (4, "Prazeres", 10.00),
        (5, "Evolução", 5.00),
        (6, "Liberdade", 10.00),
    ]
    itens_potes = [
        {"id": potes_por_pos[pos], "nome": nome_p, "percentual": pct}
        for pos, nome_p, pct in potes_config
        if pos in potes_por_pos
    ]
    if len(itens_potes) == 6:
        potes_service.salvar_configuracao(itens_potes)
    potes_ex = db.listar_potes(forcar_atualizacao=True) or []
    potes_por_pos = {int(row["posicao"]): str(row["id"]) for row in potes_ex}

    pote_fixo = potes_por_pos[1]
    pote_dia = potes_por_pos[2]
    pote_metas = potes_por_pos[3]
    pote_prazer = potes_por_pos[4]
    pote_evol = potes_por_pos[5]
    pote_lib = potes_por_pos[6]

    # -------------------------------------------------------------------------
    # [3/9] CONTAS BANCÁRIAS & CARTÕES DE CRÉDITO (M-2 -> M+6)
    # -------------------------------------------------------------------------
    _log("Criando contas bancárias e cartões de crédito...")
    cta_nubank_id = str(uuid.uuid4())
    cta_itau_id = str(uuid.uuid4())
    cta_mp_id = str(uuid.uuid4())

    db.supabase.table("contas").insert([
        {
            "id": cta_nubank_id,
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": lucas_id,
            "nome": "Nubank",
            "tipo_conta": "corrente",
            "banco": "Nubank",
            "cor": "#820AD1",
            "icone": "account_balance_wallet",
            "saldo_inicial": 1950.00,
            "saldo_atual": 1950.00,
            "saldo_previsto": 1950.00,
            "ativo": True,
        },
        {
            "id": cta_itau_id,
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": camila_id,
            "nome": "Itaú",
            "tipo_conta": "corrente",
            "banco": "Itaú",
            "cor": "#EC7000",
            "icone": "account_balance",
            "saldo_inicial": 1580.00,
            "saldo_atual": 1580.00,
            "saldo_previsto": 1580.00,
            "ativo": True,
        },
        {
            "id": cta_mp_id,
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": lucas_id,
            "nome": "Mercado Pago",
            "tipo_conta": "corrente",
            "banco": "Mercado Pago",
            "cor": "#009EE3",
            "icone": "savings",
            "saldo_inicial": 780.00,
            "saldo_atual": 780.00,
            "saldo_previsto": 780.00,
            "ativo": True,
        },
    ]).execute()

    card_nu_id = str(uuid.uuid4())
    card_inter_id = str(uuid.uuid4())
    db.supabase.table("cartoes").insert([
        {
            "id": card_nu_id,
            "user_id": uid_ok,
            "membro_id": lucas_id,
            "nome": "Cartão Nubank",
            "bandeira": "mastercard",
            "cor": "#820AD1",
            "icone": "credit_card",
            "limite_total": 6500.00,
            "limite_disponivel": 6500.00,
            "dia_fechamento": 20,
            "dia_vencimento": 27,
            "conta_debito_id": cta_nubank_id,
            "ativo": True,
        },
        {
            "id": card_inter_id,
            "user_id": uid_ok,
            "membro_id": camila_id,
            "nome": "Cartão Inter",
            "bandeira": "mastercard",
            "cor": "#FF7A00",
            "icone": "credit_card",
            "limite_total": 4500.00,
            "limite_disponivel": 4500.00,
            "dia_fechamento": 10,
            "dia_vencimento": 17,
            "conta_debito_id": cta_itau_id,
            "ativo": True,
        },
    ]).execute()

    faturas_nu: dict[tuple[int, int], str] = {}
    faturas_inter: dict[tuple[int, int], str] = {}
    faturas_rows: list[dict[str, Any]] = []
    for ano, mes in meses_seed:
        fid_nu = str(uuid.uuid4())
        faturas_nu[(ano, mes)] = fid_nu
        faturas_rows.append({
            "id": fid_nu,
            "cartao_id": card_nu_id,
            "user_id": uid_ok,
            "mes": mes,
            "ano": ano,
            "valor_total": 0.0,
            "valor_pago": 0.0,
            "data_fechamento": f"{ano:04d}-{mes:02d}-20",
            "data_vencimento": f"{ano:04d}-{mes:02d}-27",
            "status": "aberta",
        })
        fid_in = str(uuid.uuid4())
        faturas_inter[(ano, mes)] = fid_in
        faturas_rows.append({
            "id": fid_in,
            "cartao_id": card_inter_id,
            "user_id": uid_ok,
            "mes": mes,
            "ano": ano,
            "valor_total": 0.0,
            "valor_pago": 0.0,
            "data_fechamento": f"{ano:04d}-{mes:02d}-10",
            "data_vencimento": f"{ano:04d}-{mes:02d}-17",
            "status": "aberta",
        })
    db.supabase.table("faturas").insert(faturas_rows).execute()
    db.invalidar_cache()

    # -------------------------------------------------------------------------
    # [4/9] CATEGORIAS & SUBCATEGORIAS (INCLUINDO ÂNCORAS DE TRABALHO)
    # -------------------------------------------------------------------------
    _log("Criando categorias e subcategorias...")
    cats: dict[str, str] = {}
    cat_defs = [
        ("Moradia", "home", "#3B82F6"),
        ("Alimentação", "restaurant", "#F59E0B"),
        ("Transporte", "directions_car", "#6366F1"),
        ("Lazer", "sports_esports", "#EC4899"),
        ("Saúde", "local_hospital", "#EF4444"),
        ("Educação", "school", "#8B5CF6"),
        ("Salário & Renda", "payments", "#10B981"),
        ("Trabalho", "work", "#0284C7"),
        ("Investimento", "trending_up", "#14B8A6"),
        ("Dívidas & Metas", "flag", "#800080"),
        ("Outros", "more_horiz", "#64748B"),
    ]
    cat_rows = []
    for nome_c, icone_c, cor_c in cat_defs:
        cid = str(uuid.uuid4())
        cats[nome_c] = cid
        cat_rows.append({
            "id": cid,
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "nome": nome_c,
            "icone": icone_c,
            "cor": cor_c,
            "tipo": "ambos",
            "ativo": True,
        })
    db.supabase.table("categorias").insert(cat_rows).execute()

    subs: dict[str, str] = {}
    sub_defs = [
        ("Moradia", "Aluguel", "#3B82F6"),
        ("Moradia", "Energia/Água", "#3B82F6"),
        ("Moradia", "Internet & Streaming", "#3B82F6"),
        ("Alimentação", "Supermercado", "#F59E0B"),
        ("Alimentação", "Restaurantes & Delivery", "#F59E0B"),
        ("Transporte", "Combustível", "#6366F1"),
        ("Transporte", "Seguro Moto", "#6366F1"),
        ("Transporte", "Estacionamento Moto", "#6366F1"),
        ("Transporte", "Manutenção Moto", "#6366F1"),
        ("Lazer", "Cinema & Passeios", "#EC4899"),
        ("Saúde", "Farmácia", "#EF4444"),
        ("Saúde", "Academia", "#EF4444"),
        ("Educação", "Cursos & Livros", "#8B5CF6"),
        ("Salário & Renda", "Salário CLT", "#10B981"),
        ("Trabalho", "Moto App", "#0284C7"),
        ("Trabalho", "Cabeleireira", "#7C3AED"),
        ("Investimento", "Reserva & Renda Fixa", "#14B8A6"),
        ("Dívidas & Metas", "Empréstimo Familiar", "#800080"),
        ("Outros", "Equipamentos & Casa", "#64748B"),
    ]
    sub_rows = []
    for cat_nome, sub_nome, cor_s in sub_defs:
        sid = str(uuid.uuid4())
        subs[sub_nome] = sid
        sub_rows.append({
            "id": sid,
            "categoria_id": cats[cat_nome],
            "user_id": uid_ok,
            "nome": sub_nome,
            "cor": cor_s,
            "ativo": True,
        })
    db.supabase.table("subcategorias").insert(sub_rows).execute()
    db.invalidar_cache()

    # Datas-chave dinâmicas ancoradas em `ref` (garantem Sininho sempre vivo!)
    dt_m0_inicio = date(ref.year, ref.month, 1)
    dt_m0_hoje_ou_ontem = max(dt_m0_inicio, ref - timedelta(days=1))
    dt_m0_dois_dias_atras = max(dt_m0_inicio, ref - timedelta(days=2))
    dt_m0_tres_dias_atras = max(dt_m0_inicio, ref - timedelta(days=3))

    dt_prov_aluguel_m0 = ref + timedelta(days=1)
    dt_prov_divida_m0 = ref + timedelta(days=2)
    dt_celular_m0 = ref + timedelta(days=2)
    dt_energia_m0 = ref + timedelta(days=3)
    dt_repasse_ifood = ref + timedelta(days=2)
    dt_trabalho_ifood_pend = ref - timedelta(days=5)

    dia_aluguel_prov = dt_prov_aluguel_m0.day
    dia_divida_prov = dt_prov_divida_m0.day
    dt_m2_inicio_aluguel = data_no_mes(ref, -2, dia_aluguel_prov)
    dt_m1_aluguel = data_no_mes(ref, -1, dia_aluguel_prov)
    dt_m2_moto = data_no_mes(ref, -2, 5)
    dt_m1_moto = data_no_mes(ref, -1, 5)
    dt_m2_divida = data_no_mes(ref, -2, dia_divida_prov)
    dt_m1_divida = data_no_mes(ref, -1, dia_divida_prov)
    dt_m5_alvo_divida = data_no_mes(ref, 5, dia_divida_prov)

    # -------------------------------------------------------------------------
    # [5/9] DEMBOXES (MENSAL, FATURA, DÍVIDA/ACUMULATIVO) — ZERO ÓRFÃOS
    # -------------------------------------------------------------------------
    _log("Criando DemBoxes (Aluguel & Casa, Moto Trabalho, Fatura e Empréstimo)...")

    # 5.1 DemBox Mensal — Aluguel & Casa (Pote Contas Fixas)
    cx_aluguel = db.criar_caixinha({
        "nome": "Aluguel & Casa",
        "modalidade": "provisao_mensal",
        "valor_meta": 1400.00,
        "data_provisao": dt_m2_inicio_aluguel.isoformat(),
        "cor": "#3B82F6",
        "icone": "home",
        "categoria_id": cats["Moradia"],
        "subcategoria_id": subs["Aluguel"],
        "pote_id": pote_fixo,
        "conta_id": cta_nubank_id,
        "membro_id": lucas_id,
        "tipo_provisao": "despesa",
        "recorrente": True,
        "dia_recorrencia": dia_aluguel_prov,
        "ativo": True,
    })
    cx_aluguel_id = str(cx_aluguel["id"])
    db.supabase.rpc("fn_sincronizar_provisoes_caixinha", {"p_caixinha_id": cx_aluguel_id, "p_meses": 9}).execute()

    provs_aluguel = (
        db.supabase.table("lancamentos")
        .select("id, data, status")
        .eq("user_id", uid_ok)
        .eq("caixinha_id", cx_aluguel_id)
        .eq("subtipo", "Provisionamento")
        .order("data")
        .execute()
        .data or []
    )
    prefixo_m1 = f"{ym_m1[0]:04d}-{ym_m1[1]:02d}"
    prefixo_m0 = f"{ym_atual[0]:04d}-{ym_atual[1]:02d}"
    tem_m1_aluguel = any(str(p.get("data") or "").startswith(prefixo_m1) for p in provs_aluguel)
    tem_m0_aluguel = False
    for pr in provs_aluguel:
        dt_pr = str(pr.get("data") or "")[:10]
        if dt_pr < dt_m0_inicio.isoformat() and pr.get("status") != "Pago":
            db.pagar_provisao_caixinha(
                caixinha_id=cx_aluguel_id,
                lancamento_id=str(pr["id"]),
                conta_id=cta_nubank_id,
                pote_id=pote_fixo,
                data_pagamento=dt_pr,
            )
        elif dt_pr.startswith(prefixo_m0):
            tem_m0_aluguel = True
            # Garante que a provisão de M0 esteja agendada para amanhã (ref + 1 dia)
            db.supabase.table("lancamentos").update({
                "data": dt_prov_aluguel_m0.isoformat(),
                "data_vencimento": dt_prov_aluguel_m0.isoformat(),
                "status": "Pendente",
                "data_pagamento": None,
            }).eq("id", str(pr["id"])).eq("user_id", uid_ok).execute()
    if not tem_m1_aluguel:
        db.injetar_saldo_caixinha(
            caixinha_id=cx_aluguel_id,
            valor=1400.00,
            descricao="Provisão DemBox · Aluguel & Casa",
            conta_id=cta_nubank_id,
            pote_id=pote_fixo,
            data_aporte=dt_m1_aluguel.isoformat(),
            gerar_despesa=True,
            status_despesa="Pago",
        )
    if not tem_m0_aluguel:
        l_pa0 = _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": lucas_id,
            "tipo": "Despesa",
            "subtipo": "Provisionamento",
            "forma_movimentacao": "Pix",
            "conta_id": cta_nubank_id,
            "caixinha_id": cx_aluguel_id,
            "categoria_id": cats["Moradia"],
            "subcategoria_id": subs["Aluguel"],
            "pote_id": pote_fixo,
            "regra": "Essencial",
            "valor": 1400.00,
            "data": dt_prov_aluguel_m0.isoformat(),
            "data_vencimento": dt_prov_aluguel_m0.isoformat(),
            "descricao": "Provisão DemBox · Aluguel & Casa",
            "status": "Pendente",
        })
        if l_pa0.get("id"):
            _garantir_status_data(str(l_pa0["id"]), "Pendente", dt_prov_aluguel_m0.isoformat())

    # Despesas recorrentes vinculadas à DemBox Aluguel & Casa (M-2 -> M+6)
    serie_aluguel = str(uuid.uuid4())
    serie_energia = str(uuid.uuid4())
    for idx_m, (ano, mes) in enumerate(meses_seed):
        eh_passado = (ano, mes) < ym_atual
        st = "Pago" if eh_passado else "Pendente"
        dt_alu = f"{ano:04d}-{mes:02d}-10"
        if (ano, mes) == ym_atual:
            dt_ene = dt_energia_m0.isoformat()
        else:
            dt_ene = data_no_mes(date(ano, mes, 1), 0, dt_energia_m0.day).isoformat()

        l_alu = _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": lucas_id,
            "tipo": "Despesa",
            "subtipo": "Consumo Caixinha",
            "forma_movimentacao": "Caixinha",
            "conta_id": None,
            "caixinha_id": cx_aluguel_id,
            "categoria_id": cats["Moradia"],
            "subcategoria_id": subs["Aluguel"],
            "pote_id": pote_fixo,
            "regra": "Essencial",
            "valor": 1150.00,
            "data": dt_alu,
            "data_vencimento": dt_alu,
            "data_pagamento": dt_alu if eh_passado else None,
            "descricao": "Aluguel",
            "status": st,
            "serie_id": serie_aluguel,
            "tipo_recorrencia": "fixa",
        })
        if l_alu.get("id"):
            _garantir_status_data(str(l_alu["id"]), st, dt_alu)

        val_ene = 218.40 if idx_m == 0 else (234.90 if idx_m == 1 else 230.00)
        l_ene = _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": camila_id,
            "tipo": "Despesa",
            "subtipo": "Consumo Caixinha",
            "forma_movimentacao": "Caixinha",
            "conta_id": None,
            "caixinha_id": cx_aluguel_id,
            "categoria_id": cats["Moradia"],
            "subcategoria_id": subs["Energia/Água"],
            "pote_id": pote_fixo,
            "regra": "Essencial",
            "valor": val_ene,
            "data": dt_ene,
            "data_vencimento": dt_ene,
            "data_pagamento": dt_ene if eh_passado else None,
            "descricao": "Energia/Água",
            "status": st,
            "serie_id": serie_energia,
            "tipo_recorrencia": "fixa",
        })
        if l_ene.get("id"):
            _garantir_status_data(str(l_ene["id"]), st, dt_ene)

    # 5.2 DemBox Mensal — Moto Trabalho (Pote Dia a Dia)
    cx_moto = db.criar_caixinha({
        "nome": "Moto Trabalho",
        "modalidade": "provisao_mensal",
        "valor_meta": 420.00,
        "data_provisao": dt_m2_moto.isoformat(),
        "cor": "#0EA5E9",
        "icone": "two_wheeler",
        "categoria_id": cats["Transporte"],
        "subcategoria_id": subs["Manutenção Moto"],
        "pote_id": pote_dia,
        "conta_id": cta_nubank_id,
        "membro_id": lucas_id,
        "tipo_provisao": "despesa",
        "recorrente": True,
        "dia_recorrencia": 5,
        "ativo": True,
    })
    cx_moto_id = str(cx_moto["id"])
    db.supabase.rpc("fn_sincronizar_provisoes_caixinha", {"p_caixinha_id": cx_moto_id, "p_meses": 9}).execute()

    provs_moto = (
        db.supabase.table("lancamentos")
        .select("id, data, status")
        .eq("user_id", uid_ok)
        .eq("caixinha_id", cx_moto_id)
        .eq("subtipo", "Provisionamento")
        .order("data")
        .execute()
        .data or []
    )
    tem_m1_moto = any(str(p.get("data") or "").startswith(prefixo_m1) for p in provs_moto)
    tem_m0_moto = False
    dt_m1_prox = data_no_mes(ref, 1, 1)
    for pr in provs_moto:
        dt_pr = str(pr.get("data") or "")[:10]
        if dt_pr < dt_m1_prox.isoformat() and pr.get("status") != "Pago":
            eh_m0 = dt_pr.startswith(prefixo_m0)
            if eh_m0:
                tem_m0_moto = True
            dt_efet = dt_m0_dois_dias_atras.isoformat() if eh_m0 else dt_pr
            db.pagar_provisao_caixinha(
                caixinha_id=cx_moto_id,
                lancamento_id=str(pr["id"]),
                conta_id=cta_nubank_id,
                pote_id=pote_dia,
                data_pagamento=dt_efet,
            )
        elif dt_pr.startswith(prefixo_m0):
            tem_m0_moto = True
    if not tem_m1_moto:
        db.injetar_saldo_caixinha(
            caixinha_id=cx_moto_id,
            valor=420.00,
            descricao="Provisão DemBox · Moto Trabalho",
            conta_id=cta_nubank_id,
            pote_id=pote_dia,
            data_aporte=dt_m1_moto.isoformat(),
            gerar_despesa=True,
            status_despesa="Pago",
        )
    if not tem_m0_moto:
        db.injetar_saldo_caixinha(
            caixinha_id=cx_moto_id,
            valor=420.00,
            descricao="Provisão DemBox · Moto Trabalho",
            conta_id=cta_nubank_id,
            pote_id=pote_dia,
            data_aporte=dt_m0_dois_dias_atras.isoformat(),
            gerar_despesa=True,
            status_despesa="Pago",
        )

    # Despesas recorrentes vinculadas à DemBox Moto Trabalho (M-2 -> M+6, 100% com caixinha_id)
    serie_seguro = str(uuid.uuid4())
    serie_estac = str(uuid.uuid4())
    for ano, mes in meses_seed:
        eh_passado = (ano, mes) < ym_atual
        st = "Pago" if eh_passado else "Pendente"
        dt_seg = f"{ano:04d}-{mes:02d}-12"
        dt_est = f"{ano:04d}-{mes:02d}-15"

        l_seg = _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": lucas_id,
            "tipo": "Despesa",
            "subtipo": "Consumo Caixinha",
            "forma_movimentacao": "Caixinha",
            "conta_id": None,
            "caixinha_id": cx_moto_id,
            "categoria_id": cats["Transporte"],
            "subcategoria_id": subs["Seguro Moto"],
            "pote_id": pote_dia,
            "regra": "Essencial",
            "valor": 185.00,
            "data": dt_seg,
            "data_vencimento": dt_seg,
            "data_pagamento": dt_seg if eh_passado else None,
            "descricao": "Seguro Moto",
            "status": st,
            "serie_id": serie_seguro,
            "tipo_recorrencia": "fixa",
        })
        if l_seg.get("id"):
            _garantir_status_data(str(l_seg["id"]), st, dt_seg)

        l_est = _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": lucas_id,
            "tipo": "Despesa",
            "subtipo": "Consumo Caixinha",
            "forma_movimentacao": "Caixinha",
            "conta_id": None,
            "caixinha_id": cx_moto_id,
            "categoria_id": cats["Transporte"],
            "subcategoria_id": subs["Estacionamento Moto"],
            "pote_id": pote_dia,
            "regra": "Essencial",
            "valor": 140.00,
            "data": dt_est,
            "data_vencimento": dt_est,
            "data_pagamento": dt_est if eh_passado else None,
            "descricao": "Estacionamento Moto",
            "status": st,
            "serie_id": serie_estac,
            "tipo_recorrencia": "fixa",
        })
        if l_est.get("id"):
            _garantir_status_data(str(l_est["id"]), st, dt_est)

    # Manutenção paga em M0 vinculada à DemBox Moto Trabalho
    _inserir_lancamento_seguro({
        "perfil_id": uid_ok,
        "user_id": uid_ok,
        "membro_id": lucas_id,
        "tipo": "Despesa",
        "subtipo": "Consumo Caixinha",
        "forma_movimentacao": "Caixinha",
        "conta_id": None,
        "caixinha_id": cx_moto_id,
        "categoria_id": cats["Transporte"],
        "subcategoria_id": subs["Manutenção Moto"],
        "pote_id": pote_dia,
        "regra": "Essencial",
        "valor": 65.00,
        "data": dt_m0_dois_dias_atras.isoformat(),
        "data_vencimento": dt_m0_dois_dias_atras.isoformat(),
        "data_pagamento": dt_m0_dois_dias_atras.isoformat(),
        "descricao": "Troca de óleo",
        "status": "Pago",
    })

    # 5.3 DemBox Fatura — Cartão Nubank (parcialmente abastecida em M0)
    cx_fatura_nu = db.criar_box_fatura(card_nu_id)
    cx_fatura_nu_id = str(cx_fatura_nu["id"])
    db.aportar_box_fatura(cx_fatura_nu_id, 450.00, data=dt_m0_hoje_ou_ontem.isoformat(), agendado=False)

    # 5.4 DemBox Dívida / Acumulativo — Empréstimo Familiar (R$ 4.800,00 — Pote Metas)
    cx_divida = db.criar_caixinha({
        "nome": "Empréstimo Familiar",
        "modalidade": "divida",
        "credor": "Tio Roberto",
        "valor_meta": 4800.00,
        "data_provisao": dt_m2_divida.isoformat(),
        "data_alvo": dt_m5_alvo_divida.isoformat(),
        "cor": "#800080",
        "icone": "handshake",
        "categoria_id": cats["Dívidas & Metas"],
        "subcategoria_id": subs["Empréstimo Familiar"],
        "pote_id": pote_metas,
        "conta_id": cta_itau_id,
        "membro_id": camila_id,
        "tipo_provisao": "despesa",
        "recorrente": False,
        "ativo": True,
    })
    cx_divida_id = str(cx_divida["id"])

    db.agendar_provisao_divida(
        caixinha_id=cx_divida_id,
        valor=600.00,
        data_inicio=dt_m2_divida.isoformat(),
        conta_id=cta_itau_id,
        pote_id=pote_metas,
        recorrente=True,
        dia_vencimento=dia_divida_prov,
        abater_ao_confirmar=True,
        substituir_pendentes=True,
        descricao="Parcela Empréstimo Familiar",
    )

    provs_div = (
        db.supabase.table("lancamentos")
        .select("id, data, status, valor")
        .eq("user_id", uid_ok)
        .eq("caixinha_id", cx_divida_id)
        .eq("subtipo", "Provisionamento")
        .order("data")
        .execute()
        .data or []
    )
    prefixo_m2 = f"{ym_m2[0]:04d}-{ym_m2[1]:02d}"
    ym_m_plus2 = meses_seed[4]  # M+2
    prefixo_m_plus2 = f"{ym_m_plus2[0]:04d}-{ym_m_plus2[1]:02d}"
    parcela_m_plus2_id: Optional[str] = None

    for pr in provs_div:
        dt_pr = str(pr.get("data") or "")[:10]
        if dt_pr.startswith(prefixo_m2) or dt_pr.startswith(prefixo_m1):
            db.pagar_provisao_caixinha(
                caixinha_id=cx_divida_id,
                lancamento_id=str(pr["id"]),
                conta_id=cta_itau_id,
                pote_id=pote_metas,
                data_pagamento=dt_pr,
                abater_ao_confirmar=True,
            )
        elif dt_pr.startswith(prefixo_m0):
            db.supabase.table("lancamentos").update({
                "data": dt_prov_divida_m0.isoformat(),
                "data_vencimento": dt_prov_divida_m0.isoformat(),
                "status": "Pendente",
                "data_pagamento": None,
            }).eq("id", str(pr["id"])).eq("user_id", uid_ok).execute()
        elif dt_pr.startswith(prefixo_m_plus2):
            parcela_m_plus2_id = str(pr["id"])

    if parcela_m_plus2_id:
        db.rebalancear_parcela_divida(
            caixinha_id=cx_divida_id,
            lancamento_id=parcela_m_plus2_id,
            novo_valor=900.00,
            mes_referencia=prefixo_m_plus2,
        )

    # -------------------------------------------------------------------------
    # [6/9] SALÁRIOS CLT + DESPESAS COTIDIANAS + CARTÕES DE CRÉDITO
    # -------------------------------------------------------------------------
    _log("Populando salários CLT, contas recorrentes e cartões...")
    serie_sal_lucas = str(uuid.uuid4())
    serie_sal_camila = str(uuid.uuid4())
    serie_stream = str(uuid.uuid4())
    serie_academia = str(uuid.uuid4())
    serie_celular = str(uuid.uuid4())

    for ano, mes in meses_seed:
        eh_passado = (ano, mes) < ym_atual
        st = "Pago" if eh_passado else "Pendente"
        dt_05 = f"{ano:04d}-{mes:02d}-05"
        if (ano, mes) == ym_atual:
            dt_cel = dt_celular_m0.isoformat()
        else:
            dt_cel = data_no_mes(date(ano, mes, 1), 0, dt_celular_m0.day).isoformat()
        dt_10 = f"{ano:04d}-{mes:02d}-10"
        fatura_str = f"{mes:02d}/{ano:04d}"

        # Salário Lucas (em M0, se dia 5 já passou, marca Pago; se futuro, Pendente — NUNCA dispara alerta)
        st_sal = "Pago" if (eh_passado or ((ano, mes) == ym_atual and ref.day >= 5)) else "Pendente"
        l_sl = _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": lucas_id,
            "tipo": "Receita",
            "subtipo": "Receita",
            "forma_movimentacao": "Pix",
            "conta_id": cta_nubank_id,
            "categoria_id": cats["Salário & Renda"],
            "subcategoria_id": subs["Salário CLT"],
            "pote_id": pote_fixo,
            "regra": None,
            "valor": 3600.00,
            "data": dt_05,
            "data_vencimento": dt_05,
            "data_pagamento": dt_05 if st_sal == "Pago" else None,
            "descricao": "Salário Lucas",
            "status": st_sal,
            "serie_id": serie_sal_lucas,
            "tipo_recorrencia": "fixa",
        })
        if l_sl.get("id"):
            _garantir_status_data(str(l_sl["id"]), st_sal, dt_05)

        l_sc = _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": camila_id,
            "tipo": "Receita",
            "subtipo": "Receita",
            "forma_movimentacao": "Pix",
            "conta_id": cta_itau_id,
            "categoria_id": cats["Salário & Renda"],
            "subcategoria_id": subs["Salário CLT"],
            "pote_id": pote_fixo,
            "regra": None,
            "valor": 2900.00,
            "data": dt_05,
            "data_vencimento": dt_05,
            "data_pagamento": dt_05 if st_sal == "Pago" else None,
            "descricao": "Salário Camila",
            "status": st_sal,
            "serie_id": serie_sal_camila,
            "tipo_recorrencia": "fixa",
        })
        if l_sc.get("id"):
            _garantir_status_data(str(l_sc["id"]), st_sal, dt_05)

        l_cel = _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": lucas_id,
            "tipo": "Despesa",
            "subtipo": "Despesa",
            "forma_movimentacao": "Pix",
            "conta_id": cta_nubank_id,
            "categoria_id": cats["Moradia"],
            "subcategoria_id": subs["Internet & Streaming"],
            "pote_id": pote_fixo,
            "regra": "Essencial",
            "valor": 89.90,
            "data": dt_cel,
            "data_vencimento": dt_cel,
            "data_pagamento": dt_cel if eh_passado else None,
            "descricao": "Plano Celular Casal",
            "status": st,
            "serie_id": serie_celular,
            "tipo_recorrencia": "fixa",
        })
        if l_cel.get("id"):
            _garantir_status_data(str(l_cel["id"]), st, dt_cel)

        st_ac = "Pago" if (eh_passado or ((ano, mes) == ym_atual and ref.day > 10)) else "Pendente"
        l_ac = _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": camila_id,
            "tipo": "Despesa",
            "subtipo": "Despesa",
            "forma_movimentacao": "Débito",
            "conta_id": cta_itau_id,
            "categoria_id": cats["Saúde"],
            "subcategoria_id": subs["Academia"],
            "pote_id": pote_dia,
            "regra": "Essencial",
            "valor": 119.90,
            "data": dt_10,
            "data_vencimento": dt_10,
            "data_pagamento": dt_10 if st_ac == "Pago" else None,
            "descricao": "Academia Smart",
            "status": st_ac,
            "serie_id": serie_academia,
            "tipo_recorrencia": "fixa",
        })
        if l_ac.get("id"):
            _garantir_status_data(str(l_ac["id"]), st_ac, dt_10)

        _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": lucas_id,
            "tipo": "Despesa",
            "subtipo": "Despesa",
            "forma_movimentacao": "Crédito",
            "conta_id": None,
            "cartao_id": card_nu_id,
            "fatura_id": faturas_nu[(ano, mes)],
            "fatura": fatura_str,
            "categoria_id": cats["Moradia"],
            "subcategoria_id": subs["Internet & Streaming"],
            "pote_id": pote_fixo,
            "regra": "Essencial",
            "valor": 129.90,
            "data": f"{ano:04d}-{mes:02d}-04",
            "data_vencimento": f"{ano:04d}-{mes:02d}-27",
            "descricao": "Streaming & Internet Fibra",
            "status": "Pago" if eh_passado else "Pendente",
            "serie_id": serie_stream,
            "tipo_recorrencia": "fixa",
        })

    # Compras parceladas Cartão Nubank:
    # 1) Monitor Ultrawide 27" — 6x R$ 215,00 (M-2=1/6 .. M+3=6/6 -> M0 = 3/6!)
    serie_monitor = str(uuid.uuid4())
    for idx, (ano, mes) in enumerate(meses_seed[:6], start=1):
        eh_passado = (ano, mes) < ym_atual
        _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": lucas_id,
            "tipo": "Despesa",
            "subtipo": "Despesa",
            "forma_movimentacao": "Crédito",
            "conta_id": None,
            "cartao_id": card_nu_id,
            "fatura_id": faturas_nu[(ano, mes)],
            "fatura": f"{mes:02d}/{ano:04d}",
            "parcela_atual": idx,
            "total_parcelas": 6,
            "serie_id": serie_monitor,
            "categoria_id": cats["Educação"],
            "subcategoria_id": subs["Cursos & Livros"],
            "pote_id": pote_evol,
            "regra": "Investimento",
            "valor": 215.00,
            "data": f"{ano:04d}-{mes:02d}-12",
            "data_vencimento": f"{ano:04d}-{mes:02d}-27",
            "descricao": f"Monitor Ultrawide 27 ({idx}/6)",
            "status": "Pago" if eh_passado else "Pendente",
        })

    # 2) Capacete + Jaqueta Moto — 8x R$ 118,50 (M-1=1/8 .. M+6=8/8 -> M0 = 2/8!)
    serie_cap = str(uuid.uuid4())
    for idx, (ano, mes) in enumerate(meses_seed[1:9], start=1):
        eh_passado = (ano, mes) < ym_atual
        _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": lucas_id,
            "tipo": "Despesa",
            "subtipo": "Despesa",
            "forma_movimentacao": "Crédito",
            "conta_id": None,
            "cartao_id": card_nu_id,
            "fatura_id": faturas_nu[(ano, mes)],
            "fatura": f"{mes:02d}/{ano:04d}",
            "parcela_atual": idx,
            "total_parcelas": 8,
            "serie_id": serie_cap,
            "categoria_id": cats["Transporte"],
            "subcategoria_id": subs["Manutenção Moto"],
            "pote_id": pote_dia,
            "regra": "Essencial",
            "valor": 118.50,
            "data": f"{ano:04d}-{mes:02d}-14",
            "data_vencimento": f"{ano:04d}-{mes:02d}-27",
            "descricao": f"Capacete + Jaqueta Moto ({idx}/8)",
            "status": "Pago" if eh_passado else "Pendente",
        })

    # Compra parcelada Cartão Inter (Camila):
    # Secador e Chapinha Profissional — 6x R$ 165,00 (M-1=1/6 .. M+4=6/6 -> M0 = 2/6!)
    serie_salao = str(uuid.uuid4())
    for idx, (ano, mes) in enumerate(meses_seed[1:7], start=1):
        eh_passado = (ano, mes) < ym_atual
        _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": camila_id,
            "tipo": "Despesa",
            "subtipo": "Despesa",
            "forma_movimentacao": "Crédito",
            "conta_id": None,
            "cartao_id": card_inter_id,
            "fatura_id": faturas_inter[(ano, mes)],
            "fatura": f"{mes:02d}/{ano:04d}",
            "parcela_atual": idx,
            "total_parcelas": 6,
            "serie_id": serie_salao,
            "categoria_id": cats["Outros"],
            "subcategoria_id": subs["Equipamentos & Casa"],
            "pote_id": pote_evol,
            "regra": "Investimento",
            "valor": 165.00,
            "data": f"{ano:04d}-{mes:02d}-08",
            "data_vencimento": f"{ano:04d}-{mes:02d}-17",
            "descricao": f"Secador e Chapinha Profissional ({idx}/6)",
            "status": "Pago" if eh_passado else "Pendente",
        })

    # Gastos cotidianos (M-2, M-1 e início de M0)
    gastos_cotidianos = [
        # M-2
        (data_no_mes(ref, -2, 8).isoformat(), lucas_id, "Débito", cta_nubank_id, None, None, "Alimentação", "Supermercado", pote_dia, "Essencial", 540.00, "Supermercado Assaí", "Pago"),
        (data_no_mes(ref, -2, 16).isoformat(), camila_id, "Pix", cta_itau_id, None, None, "Alimentação", "Supermercado", pote_dia, "Essencial", 310.50, "Feira e Hortifruti", "Pago"),
        (data_no_mes(ref, -2, 18).isoformat(), lucas_id, "Crédito", None, card_nu_id, ym_m2, "Alimentação", "Restaurantes & Delivery", pote_prazer, "Estilo de Vida", 168.00, "Pizzaria Fim de Semana", "Pago"),
        (data_no_mes(ref, -2, 21).isoformat(), camila_id, "Crédito", None, card_inter_id, ym_m2, "Lazer", "Cinema & Passeios", pote_prazer, "Estilo de Vida", 98.00, "Cinema Shopping", "Pago"),
        (data_no_mes(ref, -2, 24).isoformat(), lucas_id, "Pix", cta_mp_id, None, None, "Investimento", "Reserva & Renda Fixa", pote_lib, "Investimento", 500.00, "Aporte Reserva Tesouro Selic", "Pago"),
        # M-1
        (data_no_mes(ref, -1, 7).isoformat(), lucas_id, "Débito", cta_nubank_id, None, None, "Alimentação", "Supermercado", pote_dia, "Essencial", 565.00, "Supermercado Atacadão", "Pago"),
        (data_no_mes(ref, -1, 14).isoformat(), camila_id, "Pix", cta_itau_id, None, None, "Saúde", "Farmácia", pote_dia, "Essencial", 94.60, "Farmácia São Paulo", "Pago"),
        (data_no_mes(ref, -1, 19).isoformat(), lucas_id, "Crédito", None, card_nu_id, ym_m1, "Alimentação", "Restaurantes & Delivery", pote_prazer, "Estilo de Vida", 184.50, "Jantar Aniversário", "Pago"),
        (data_no_mes(ref, -1, 22).isoformat(), camila_id, "Crédito", None, card_inter_id, ym_m1, "Alimentação", "Supermercado", pote_dia, "Essencial", 142.30, "Padaria e Mercado", "Pago"),
        (data_no_mes(ref, -1, 25).isoformat(), camila_id, "Pix", cta_itau_id, None, None, "Educação", "Cursos & Livros", pote_evol, "Investimento", 149.00, "Workshop Colorimetria", "Pago"),
        (data_no_mes(ref, -1, 26).isoformat(), lucas_id, "Pix", cta_mp_id, None, None, "Investimento", "Reserva & Renda Fixa", pote_lib, "Investimento", 550.00, "Aporte CDB Liquidez Diária", "Pago"),
        # M0 (mês atual — sempre ancorado em `ref`)
        (dt_m0_tres_dias_atras.isoformat(), lucas_id, "Débito", cta_nubank_id, None, None, "Alimentação", "Supermercado", pote_dia, "Essencial", 412.80, "Supermercado do Mês", "Pago"),
        (dt_m0_dois_dias_atras.isoformat(), camila_id, "Crédito", None, card_inter_id, ym_atual, "Saúde", "Farmácia", pote_dia, "Essencial", 76.40, "Drogasil Farmácia", "Pendente"),
        (dt_m0_hoje_ou_ontem.isoformat(), lucas_id, "Crédito", None, card_nu_id, ym_atual, "Alimentação", "Restaurantes & Delivery", pote_prazer, "Estilo de Vida", 142.00, "Hamburgueria Artesanal", "Pendente"),
        (dt_m0_hoje_ou_ontem.isoformat(), camila_id, "Crédito", None, card_inter_id, ym_atual, "Lazer", "Cinema & Passeios", pote_prazer, "Estilo de Vida", 88.00, "Ingressos Cinema", "Pendente"),
        (ref.isoformat(), lucas_id, "Pix", cta_mp_id, None, None, "Investimento", "Reserva & Renda Fixa", pote_lib, "Investimento", 350.00, "Aporte Reserva do Mês", "Pago"),
    ]
    for dt_g, mem_id, forma, cta_id, crd_id, fat_key, cat_n, sub_n, p_id, reg, val, desc, st_g in gastos_cotidianos:
        fat_id = None
        fat_txt = None
        dt_venc = dt_g
        if crd_id and fat_key:
            fat_id = faturas_nu[fat_key] if crd_id == card_nu_id else faturas_inter[fat_key]
            fat_txt = f"{fat_key[1]:02d}/{fat_key[0]:04d}"
            dia_v = 27 if crd_id == card_nu_id else 17
            dt_venc = f"{fat_key[0]:04d}-{fat_key[1]:02d}-{dia_v:02d}"
        _inserir_lancamento_seguro({
            "perfil_id": uid_ok,
            "user_id": uid_ok,
            "membro_id": mem_id,
            "tipo": "Despesa",
            "subtipo": "Despesa",
            "forma_movimentacao": forma,
            "conta_id": cta_id,
            "cartao_id": crd_id,
            "fatura_id": fat_id,
            "fatura": fat_txt,
            "categoria_id": cats[cat_n],
            "subcategoria_id": subs[sub_n],
            "pote_id": p_id,
            "regra": reg,
            "valor": val,
            "data": dt_g,
            "data_vencimento": dt_venc,
            "data_pagamento": dt_g if st_g == "Pago" else None,
            "descricao": desc,
            "status": st_g,
        })

    # Recalcula totais das faturas e liquida faturas fechadas de M-2 e M-1
    todas_faturas_ids = list(faturas_nu.values()) + list(faturas_inter.values())
    db.supabase.rpc("fn_recalcular_totais_faturas", {"p_faturas_ids": todas_faturas_ids}).execute()

    for fat_id, cta_pg, dt_pg in [
        (faturas_nu[ym_m2], cta_nubank_id, data_no_mes(ref, -2, 27).isoformat()),
        (faturas_nu[ym_m1], cta_nubank_id, data_no_mes(ref, -1, 27).isoformat()),
        (faturas_inter[ym_m2], cta_itau_id, data_no_mes(ref, -2, 17).isoformat()),
        (faturas_inter[ym_m1], cta_itau_id, data_no_mes(ref, -1, 17).isoformat()),
    ]:
        fat_row = db.obter_fatura_por_id(fat_id)
        if fat_row and float(fat_row.get("valor_total") or 0) > 0:
            db.supabase.table("faturas").update({"status": "fechada", "valor_pago": 0.0}).eq("id", fat_id).eq("user_id", uid_ok).execute()
            db.liquidar_pagamento_fatura(
                fatura_id=fat_id,
                valor_pago=float(fat_row["valor_total"]),
                conta_id=cta_pg,
                data_pagamento=dt_pg,
            )

    # -------------------------------------------------------------------------
    # [7/9] PERFIS DE TRABALHO (CARD #3 — LUCAS MOTOBOY & CAMILA CABELEIREIRA)
    # -------------------------------------------------------------------------
    _log("Populando Perfis de Trabalho (Lucas · Motoboy & Camila · Cabeleireira)...")

    perfil_lucas = trabalho_service.criar_perfil_trabalho(
        membro_id=lucas_id,
        nome="Lucas · Motoboy",
        tipo="veiculo_app",
        categoria_ancora_id=cats["Trabalho"],
        subcategoria_ancora_id=subs["Moto App"],
        cor="#0284C7",
        icone="two_wheeler",
        conta_padrao_id=cta_mp_id,
        campos_extras_config={
            "km_rodados": True,
            "horas_trabalhadas": True,
            "qtd_corridas": True,
            "meta_semanal": True,
            "meta_semanal_valor": 450.00,
            "manutencao_km": True,
            "manutencao_intervalo_km": 1000.0,
            "manutencao_ultimo_km": 0.0,
            "manutencao_custo_por_km": 0.18,
        },
        fontes_iniciais=[
            {"nome": "iFood", "cor": "#EA1D2C", "prazo_repasse_dias": 7, "conta_padrao_id": cta_mp_id, "ordem": 1},
            {"nome": "Uber Flash", "cor": "#111827", "prazo_repasse_dias": 0, "conta_padrao_id": cta_mp_id, "ordem": 2},
            {"nome": "99 Entrega", "cor": "#F59E0B", "prazo_repasse_dias": 0, "conta_padrao_id": cta_mp_id, "ordem": 3},
        ],
    )
    pt_lucas_id = str(perfil_lucas["id"])
    fontes_lucas = {f["nome"]: str(f["id"]) for f in trabalho_service.listar_fontes_trabalho(pt_lucas_id)}

    # Turnos relativos a `ref` (soma KM = 945 km -> 94.5% de 1000 km -> alerta real no Sininho!)
    dt_l_m0_1 = max(dt_m0_inicio, ref - timedelta(days=2))
    dt_l_m0_2 = max(dt_m0_inicio, ref - timedelta(days=1))
    if dt_l_m0_1 == dt_l_m0_2:
        dt_l_m0_1 = dt_m0_inicio - timedelta(days=1)

    turnos_lucas = [
        (data_no_mes(ref, -2, 10).isoformat(), [("iFood", 148.00, "Pago", None), ("Uber Flash", 72.00, "Pago", None)], [("Gasolina turno sábado", 32.00)], 92.0, 6.5, 19, "Sábado movimentado no centro"),
        (data_no_mes(ref, -2, 11).isoformat(), [("iFood", 165.00, "Pago", None), ("99 Entrega", 58.00, "Pago", None)], [("Gasolina domingo", 30.00)], 88.0, 6.0, 18, "Domingo chuvoso com taxa extra"),
        (data_no_mes(ref, -2, 24).isoformat(), [("iFood", 152.00, "Pago", None), ("Uber Flash", 84.00, "Pago", None)], [("Gasolina posto", 34.00)], 96.0, 7.0, 21, "Sábado forte"),
        (data_no_mes(ref, -2, 25).isoformat(), [("iFood", 138.00, "Pago", None), ("99 Entrega", 64.00, "Pago", None)], [("Gasolina + água", 28.00)], 84.0, 5.5, 16, "Domingo tranquilo"),
        (data_no_mes(ref, -1, 7).isoformat(), [("iFood", 174.00, "Pago", None), ("Uber Flash", 68.00, "Pago", None)], [("Gasolina sábado", 35.00)], 98.0, 7.0, 22, "Pico de pedidos almoço/jantar"),
        (data_no_mes(ref, -1, 8).isoformat(), [("iFood", 142.00, "Pago", None), ("99 Entrega", 54.00, "Pago", None)], [("Gasolina domingo", 29.00)], 82.0, 5.5, 15, "Turno normal"),
        # DIA NEGATIVO EM M-1 (prejuízo real: R$ 115 receita vs R$ 245 troca pneu + kit relação = -R$ 130!)
        (data_no_mes(ref, -1, 15).isoformat(), [("Uber Flash", 70.00, "Pago", None), ("99 Entrega", 45.00, "Pago", None)], [("Troca pneu traseiro + kit relação", 215.00), ("Gasolina", 30.00)], 65.0, 4.5, 11, "Pneu furou e precisou trocar kit relação"),
        (data_no_mes(ref, -1, 21).isoformat(), [("iFood", 182.00, "Pago", None), ("Uber Flash", 76.00, "Pago", None)], [("Gasolina sábado", 36.00)], 102.0, 7.5, 24, "Ótimo sábado"),
        # REPASSE PENDENTE IFOOD (trabalhado em ref - 5 dias, repasse previsto para ref + 2 dias!)
        (dt_trabalho_ifood_pend.isoformat(), [("iFood", 196.00, "Pendente", dt_repasse_ifood.isoformat()), ("Uber Flash", 62.00, "Pago", None)], [("Gasolina turno", 34.00)], 98.0, 6.5, 21, f"Repasse iFood previsto em {dt_repasse_ifood.strftime('%d/%m')}"),
        (dt_l_m0_1.isoformat(), [("Uber Flash", 94.00, "Pago", None), ("99 Entrega", 68.00, "Pago", None)], [("Gasolina turno noite", 31.00)], 72.0, 4.5, 14, "Extra à noite pós-CLT"),
        (dt_l_m0_2.isoformat(), [("Uber Flash", 86.00, "Pago", None), ("99 Entrega", 52.00, "Pago", None)], [("Gasolina", 26.00)], 68.0, 4.0, 12, "Extra noturno"),
    ]

    for dt_t, recs, desps, km, hrs, ent, obs in turnos_lucas:
        recs_payload = []
        for fonte_n, val, st_r, dt_rep in recs:
            recs_payload.append({
                "fonte_trabalho_id": fontes_lucas[fonte_n],
                "valor": val,
                "status": st_r,
                "data_repasse_prevista": dt_rep or dt_t,
                "conta_id": cta_mp_id,
                "forma_movimentacao": "Pix",
                "descricao": f"Ganhos {fonte_n}",
            })
        desps_payload = [
            {
                "descricao": d_desc,
                "valor": d_val,
                "conta_id": cta_mp_id,
                "forma_movimentacao": "Débito",
                "pote_id": pote_dia,
                "regra": "Essencial",
                "status": "Pago",
            }
            for d_desc, d_val in desps
        ]
        trabalho_service.registrar_fechamento_dia(
            perfil_trabalho_id=pt_lucas_id,
            data_trabalho=dt_t,
            receitas=recs_payload,
            novas_despesas=desps_payload,
            metricas_extras={
                "km_rodados": km,
                "horas_trabalhadas": hrs,
                "qtd_corridas": ent,
            },
            observacao=obs,
            ignorar_alerta_duplicidade=True,
        )

    # 7.2 Camila · Cabeleireira (Renda Extra / Serviços)
    perfil_camila = trabalho_service.criar_perfil_trabalho(
        membro_id=camila_id,
        nome="Camila · Cabeleireira",
        tipo="servicos",
        categoria_ancora_id=cats["Trabalho"],
        subcategoria_ancora_id=subs["Cabeleireira"],
        cor="#7C3AED",
        icone="content_cut",
        conta_padrao_id=cta_itau_id,
        campos_extras_config={
            "horas_trabalhadas": True,
            "qtd_corridas": True,
            "meta_semanal": True,
            "meta_semanal_valor": 500.00,
        },
        fontes_iniciais=[
            {"nome": "Clientes Pix", "cor": "#10B981", "prazo_repasse_dias": 0, "conta_padrao_id": cta_itau_id, "ordem": 1},
            {"nome": "Clientes Dinheiro", "cor": "#8B5CF6", "prazo_repasse_dias": 0, "conta_padrao_id": cta_itau_id, "ordem": 2},
        ],
    )
    pt_camila_id = str(perfil_camila["id"])
    fontes_camila = {f["nome"]: str(f["id"]) for f in trabalho_service.listar_fontes_trabalho(pt_camila_id)}

    turnos_camila = [
        (data_no_mes(ref, -2, 10).isoformat(), [("Clientes Pix", 260.00, "Progressiva + Corte"), ("Clientes Dinheiro", 90.00, "Escova")], [("Tintas e Oxidante", 68.00)], 6.0, 3, "Sábado agenda cheia"),
        (data_no_mes(ref, -2, 24).isoformat(), [("Clientes Pix", 220.00, "Corte + Escova + Hidratação"), ("Clientes Dinheiro", 110.00, "Hidratação Profunda")], [("Produtos de Salão", 54.00)], 5.5, 4, "Ótimo retorno de clientes"),
        (data_no_mes(ref, -1, 7).isoformat(), [("Clientes Pix", 310.00, "Progressiva Orgânica + Escova")], [("Máscara Reconstrutora", 75.00)], 6.5, 3, "Clientes fixas do bairro"),
        (data_no_mes(ref, -1, 14).isoformat(), [("Clientes Pix", 180.00, "Corte + Escova"), ("Clientes Dinheiro", 120.00, "Coloração")], [("Tintas e Oxidante", 62.00)], 5.0, 3, "Sábado produtivo"),
        (data_no_mes(ref, -1, 28).isoformat(), [("Clientes Pix", 290.00, "Mechas + Hidratação"), ("Clientes Dinheiro", 85.00, "Escova Modelada")], [("Pó Descolorante e Luvas", 78.00)], 7.0, 4, "Agenda aquecida"),
        (dt_m0_hoje_ou_ontem.isoformat(), [("Clientes Pix", 210.00, "Corte + Escova + Hidratação")], [("Produtos de Salão", 45.00)], 4.0, 2, "Atendimentos da semana"),
    ]

    for dt_t, recs, desps, hrs, atend, obs in turnos_camila:
        recs_payload = [
            {
                "fonte_trabalho_id": fontes_camila[fonte_n],
                "valor": val,
                "status": "Pago",
                "data_repasse_prevista": dt_t,
                "conta_id": cta_itau_id,
                "forma_movimentacao": "Pix" if "Pix" in fonte_n else "Dinheiro",
                "descricao": desc_r,
            }
            for fonte_n, val, desc_r in recs
        ]
        desps_payload = [
            {
                "descricao": d_desc,
                "valor": d_val,
                "conta_id": cta_itau_id,
                "forma_movimentacao": "Débito",
                "pote_id": pote_dia,
                "regra": "Essencial",
                "status": "Pago",
            }
            for d_desc, d_val in desps
        ]
        trabalho_service.registrar_fechamento_dia(
            perfil_trabalho_id=pt_camila_id,
            data_trabalho=dt_t,
            receitas=recs_payload,
            novas_despesas=desps_payload,
            metricas_extras={
                "horas_trabalhadas": hrs,
                "qtd_corridas": atend,
            },
            observacao=obs,
            ignorar_alerta_duplicidade=True,
        )

    # -------------------------------------------------------------------------
    # [8/9] RASCUNHOS DE /VOZ NA ABA "PARA APROVAR" (INBOX)
    # -------------------------------------------------------------------------
    _log("Preparando rascunhos de /voz no Sininho...")
    ctx_voz = VoiceUserContext(
        contas=[
            {"id": cta_nubank_id, "nome": "Nubank", "membro_id": lucas_id, "ativo": True},
            {"id": cta_itau_id, "nome": "Itaú", "membro_id": camila_id, "ativo": True},
            {"id": cta_mp_id, "nome": "Mercado Pago", "membro_id": lucas_id, "ativo": True},
        ],
        cartoes=[
            {"id": card_nu_id, "nome": "Cartão Nubank", "membro_id": lucas_id, "ativo": True},
            {"id": card_inter_id, "nome": "Cartão Inter", "membro_id": camila_id, "ativo": True},
        ],
        categorias=[{"id": cid, "nome": nome_c, "tipo": "ambos", "ativo": True} for nome_c, cid in cats.items()],
        subcategorias=[
            {"id": subs[sub_n], "categoria_id": cats[cat_n], "nome": sub_n, "ativo": True}
            for cat_n, sub_n, _ in sub_defs
        ],
        potes=[
            {"id": potes_por_pos[pos], "posicao": pos, "nome": nome_p, "percentual": pct}
            for pos, nome_p, pct in potes_config
            if pos in potes_por_pos
        ],
        caixinhas=[],
        membros=[
            {"id": lucas_id, "nome": "Lucas", "principal": True, "ativo": True},
            {"id": camila_id, "nome": "Camila", "principal": False, "ativo": True},
        ],
        perfis_trabalho=[perfil_lucas, perfil_camila],
        fontes_trabalho=[],
        historico_recente=[],
        data_referencia=ref.isoformat(),
    )

    res_1 = validar_e_normalizar_rascunho(
        {
            "tipo": "Despesa",
            "valor": 35.00,
            "descricao": "Gasolina moto",
            "forma_movimentacao": "Débito",
            "conta_id": cta_nubank_id,
            "categoria_id": cats["Trabalho"],
            "subcategoria_id": subs["Moto App"],
            "pote_id": pote_dia,
            "regra": "Essencial",
            "membro_id": lucas_id,
            "perfil_trabalho_id": pt_lucas_id,
            "data": ref.isoformat(),
            "status": "Pago",
        },
        ctx_voz,
        transcricao="Abasteci 35 reais na moto no Nubank",
    )
    inbox_service.salvar_rascunho_inbox(res_1, origem="voz")

    res_2 = validar_e_normalizar_rascunho(
        {
            "tipo": "Despesa",
            "valor": 85.00,
            "descricao": "Escova e tintas salão",
            "forma_movimentacao": "Débito",
            "conta_id": cta_itau_id,
            "categoria_id": cats["Trabalho"],
            "subcategoria_id": subs["Cabeleireira"],
            "pote_id": pote_dia,
            "regra": "Essencial",
            "membro_id": camila_id,
            "perfil_trabalho_id": pt_camila_id,
            "data": ref.isoformat(),
            "status": "Pago",
        },
        ctx_voz,
        transcricao="Comprei escova e tintas 85 reais no Itaú",
    )
    inbox_service.salvar_rascunho_inbox(res_2, origem="voz")

    # -------------------------------------------------------------------------
    # [9/9] RECÁLCULO FINAL DE SALDOS, FATURAS E DEMBOXES
    # -------------------------------------------------------------------------
    _log("Recalculando saldos, faturas e DemBoxes...")
    db.supabase.rpc("fn_recalcular_saldos_usuario", {"p_user_id": uid_ok}).execute()
    db.supabase.rpc("fn_recalcular_totais_faturas", {"p_faturas_ids": todas_faturas_ids}).execute()
    for cid in (cx_aluguel_id, cx_moto_id, cx_divida_id):
        db.recalcular_saldo_caixinha(cid)

    invalidar_todos_caches_demo()

    return {
        "uid": uid_ok,
        "email": _obter_demo_email(),
        "reference_date": ref.isoformat(),
        "meses": [f"{a:04d}-{m:02d}" for a, m in meses_seed],
        "membros": {"Lucas": lucas_id, "Camila": camila_id},
        "contas": {"Nubank": cta_nubank_id, "Itaú": cta_itau_id, "Mercado Pago": cta_mp_id},
        "cartoes": {"Cartão Nubank": card_nu_id, "Cartão Inter": card_inter_id},
        "demboxes": {
            "Aluguel & Casa": cx_aluguel_id,
            "Moto Trabalho": cx_moto_id,
            "Fatura Cartão Nubank": cx_fatura_nu_id,
            "Empréstimo Familiar": cx_divida_id,
        },
        "perfis_trabalho": {
            "Lucas · Motoboy": pt_lucas_id,
            "Camila · Cabeleireira": pt_camila_id,
        },
        "rascunhos_voz_completos": [res_1.completo, res_2.completo],
    }


# =============================================================================
# 4. API PÚBLICA SEGURA (CONSUMIDA PELA UI E PELO CLI)
# =============================================================================
def resetar_conta_demo(
    *,
    user_id: Optional[str] = None,
    reference_date: Optional[date] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> dict[str, Any]:
    """
    Restaura do zero a conta demonstrativa `demo@dembase.app` ancorada em `reference_date`.
    - Exige sessão autenticada estritamente em `demo@dembase.app`.
    - Recusa imediatamente qualquer tentativa de passar `user_id` de outra conta.
    - Bloqueia execuções simultâneas via trava `_DEMO_OP_LOCK`.
    """
    uid_ok = _validar_sessao_demo_ativa(user_id=user_id, contexto="resetar_conta_demo")
    if _sec.eh_modo_web():
        _sec.DEMO_RATE_LIMITER.consumir(f"demo:reset:{uid_ok}")

    if not _DEMO_OP_LOCK.acquire(blocking=False):
        raise DemoOperationInProgressError(
            "Já existe uma atualização da conta demo em andamento. Aguarde concluir."
        )
    try:
        return _executar_seed_demo_interno(
            uid_ok,
            reference_date=reference_date,
            progress_cb=progress_cb,
        )
    finally:
        _DEMO_OP_LOCK.release()


def avancar_datas_demo(
    *,
    meses: int = 1,
    user_id: Optional[str] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> dict[str, Any]:
    """
    Desloca consistentemente todas as datas da conta demo em `+meses` (padrão +1 mês):
      - Faturas (ordem decrescente para evitar colisão de UNIQUE cartao_id+ano+mes)
      - Lançamentos (data, data_vencimento, data_pagamento, competencia_mes, data_trabalho, fatura)
      - DemBoxes (data_provisao, data_alvo, meses_pulados) e movimentações
      - Movimentações de DemBox Fatura (data_prevista)
      - Fechamentos diários de Perfis de Trabalho (ordem decrescente para evitar colisão de UNIQUE)
      - Rascunhos pendentes na Inbox (/voz)
      - Recálculo final de saldos, faturas e DemBoxes + invalidação total de caches
    """
    if isinstance(meses, bool):
        raise ValueError(
            f"O deslocamento de meses deve ser um inteiro entre {_MIN_MESES_AVANCO} e {_MAX_MESES_AVANCO}."
        )
    try:
        delta = int(meses)
    except (TypeError, ValueError) as ex:
        raise ValueError(
            f"O deslocamento de meses deve ser um inteiro entre {_MIN_MESES_AVANCO} e {_MAX_MESES_AVANCO}."
        ) from ex
    if delta < _MIN_MESES_AVANCO or delta > _MAX_MESES_AVANCO:
        raise ValueError(
            f"O deslocamento de meses deve estar entre {_MIN_MESES_AVANCO} e {_MAX_MESES_AVANCO}."
        )

    uid_ok = _validar_sessao_demo_ativa(user_id=user_id, contexto="avancar_datas_demo")
    if _sec.eh_modo_web():
        _sec.DEMO_RATE_LIMITER.consumir(f"demo:avancar:{uid_ok}")

    if not _DEMO_OP_LOCK.acquire(blocking=False):
        raise DemoOperationInProgressError(
            "Já existe uma atualização da conta demo em andamento. Aguarde concluir."
        )

    def _log(msg: str) -> None:
        if progress_cb:
            try:
                progress_cb(msg)
            except Exception:
                pass

    try:
        contadores = {
            "faturas": 0,
            "lancamentos": 0,
            "caixinhas": 0,
            "caixinhas_movs": 0,
            "fatura_movs": 0,
            "fechamentos_trabalho": 0,
            "inbox": 0,
        }

        # 1. Faturas (ordem decrescente se delta > 0, crescente se delta < 0 -> zero colisão UNIQUE)
        _log("Avançando faturas de cartão...")
        faturas = (
            db.supabase.table("faturas")
            .select("id, ano, mes, data_fechamento, data_vencimento, data_pagamento")
            .eq("user_id", uid_ok)
            .execute()
            .data or []
        )
        faturas_ord = sorted(faturas, key=lambda r: (int(r["ano"]), int(r["mes"])), reverse=(delta > 0))
        faturas_ids: list[str] = []
        for fat in faturas_ord:
            fid = str(fat["id"])
            faturas_ids.append(fid)
            na, nm = somar_meses_ym(int(fat["ano"]), int(fat["mes"]), delta)
            upd_fat: dict[str, Any] = {
                "ano": na,
                "mes": nm,
                "data_fechamento": _shift_iso_str(fat.get("data_fechamento"), delta),
                "data_vencimento": _shift_iso_str(fat.get("data_vencimento"), delta),
            }
            if fat.get("data_pagamento"):
                upd_fat["data_pagamento"] = _shift_iso_str(fat.get("data_pagamento"), delta)
            db.supabase.table("faturas").update(upd_fat).eq("id", fid).eq("user_id", uid_ok).execute()
            contadores["faturas"] += 1

        # 2. Lançamentos (preserva status, caixinha_id, fatura_id e vínculos)
        _log("Avançando lançamentos, provisões e parcelas...")
        lancs = (
            db.supabase.table("lancamentos")
            .select("id, data, data_vencimento, data_pagamento, competencia_mes, data_trabalho, fatura, status")
            .eq("user_id", uid_ok)
            .execute()
            .data or []
        )
        # Ordem decrescente quando delta > 0 para evitar colisão em índices UNIQUE (ex: idx_lancamentos_rec_data)
        lancs_ord = sorted(lancs, key=lambda r: str(r.get("data") or ""), reverse=(delta > 0))
        for lc in lancs_ord:
            lid = str(lc["id"])
            upd_l: dict[str, Any] = {
                "data": _shift_iso_str(lc.get("data"), delta),
                "status": lc.get("status"),
            }
            if lc.get("data_vencimento"):
                upd_l["data_vencimento"] = _shift_iso_str(lc.get("data_vencimento"), delta)
            if lc.get("data_pagamento"):
                upd_l["data_pagamento"] = _shift_iso_str(lc.get("data_pagamento"), delta)
            if lc.get("competencia_mes"):
                upd_l["competencia_mes"] = _shift_iso_str(lc.get("competencia_mes"), delta)
            if lc.get("data_trabalho"):
                upd_l["data_trabalho"] = _shift_iso_str(lc.get("data_trabalho"), delta)
            if lc.get("fatura"):
                upd_l["fatura"] = _shift_fatura_str(lc.get("fatura"), delta)
            db.supabase.table("lancamentos").update(upd_l).eq("id", lid).eq("user_id", uid_ok).execute()
            contadores["lancamentos"] += 1

        # 3. Caixinhas / DemBoxes
        _log("Avançando DemBoxes e cronograma de dívida...")
        cxs = (
            db.supabase.table("caixinhas_teto")
            .select("id, data_provisao, data_alvo, meses_pulados, tipo_box")
            .eq("user_id", uid_ok)
            .execute()
            .data or []
        )
        cxs_padrao_ids: list[str] = []
        for cx in cxs:
            cid = str(cx["id"])
            if str(cx.get("tipo_box") or "padrao") != "fatura":
                cxs_padrao_ids.append(cid)
            upd_cx: dict[str, Any] = {}
            if cx.get("data_provisao"):
                upd_cx["data_provisao"] = _shift_iso_str(cx.get("data_provisao"), delta)
            if cx.get("data_alvo"):
                upd_cx["data_alvo"] = _shift_iso_str(cx.get("data_alvo"), delta)
            pulados = cx.get("meses_pulados")
            if isinstance(pulados, list) and pulados:
                upd_cx["meses_pulados"] = [_shift_iso_str(m, delta) for m in pulados]
            if upd_cx:
                db.supabase.table("caixinhas_teto").update(upd_cx).eq("id", cid).eq("user_id", uid_ok).execute()
                contadores["caixinhas"] += 1

        # 4. Movimentações de Caixinhas e DemBox Fatura
        cx_movs = (
            db.supabase.table("caixinhas_teto_movimentacoes")
            .select("id, data")
            .eq("user_id", uid_ok)
            .execute()
            .data or []
        )
        for mv in cx_movs:
            if mv.get("data"):
                db.supabase.table("caixinhas_teto_movimentacoes").update({
                    "data": _shift_iso_str(mv["data"], delta)
                }).eq("id", str(mv["id"])).eq("user_id", uid_ok).execute()
                contadores["caixinhas_movs"] += 1

        fat_movs = (
            db.supabase.table("dembox_fatura_movs")
            .select("id, data_prevista")
            .eq("user_id", uid_ok)
            .execute()
            .data or []
        )
        for fm in fat_movs:
            if fm.get("data_prevista"):
                db.supabase.table("dembox_fatura_movs").update({
                    "data_prevista": _shift_iso_str(fm["data_prevista"], delta)
                }).eq("id", str(fm["id"])).eq("user_id", uid_ok).execute()
                contadores["fatura_movs"] += 1

        # 5. Fechamentos diários de Perfis de Trabalho (ordem decrescente -> zero colisão UNIQUE)
        _log("Avançando turnos de Perfis de Trabalho...")
        fechs = (
            db.supabase.table("trabalho_fechamentos_diarios")
            .select("id, data_trabalho")
            .eq("user_id", uid_ok)
            .execute()
            .data or []
        )
        fechs_ord = sorted(fechs, key=lambda r: str(r.get("data_trabalho") or ""), reverse=(delta > 0))
        for fc in fechs_ord:
            if fc.get("data_trabalho"):
                db.supabase.table("trabalho_fechamentos_diarios").update({
                    "data_trabalho": _shift_iso_str(fc["data_trabalho"], delta)
                }).eq("id", str(fc["id"])).eq("user_id", uid_ok).execute()
                contadores["fechamentos_trabalho"] += 1

        # 6. Rascunhos pendentes na Inbox (/voz)
        inboxes = (
            db.supabase.table("lancamentos_inbox")
            .select("id, dados_estruturados")
            .eq("user_id", uid_ok)
            .eq("status", "pendente")
            .execute()
            .data or []
        )
        for ib in inboxes:
            dados = dict(ib.get("dados_estruturados") or {})
            mudou = False
            for campo_dt in ("data", "data_trabalho", "competencia_mes"):
                if dados.get(campo_dt):
                    dados[campo_dt] = _shift_iso_str(dados[campo_dt], delta)
                    mudou = True
            if mudou:
                db.supabase.table("lancamentos_inbox").update({
                    "dados_estruturados": dados
                }).eq("id", str(ib["id"])).eq("user_id", uid_ok).execute()
                contadores["inbox"] += 1

        # 7. Recálculo final de saldos, faturas e DemBoxes
        _log("Recalculando saldos, faturas e DemBoxes...")
        db.supabase.rpc("fn_recalcular_saldos_usuario", {"p_user_id": uid_ok}).execute()
        if faturas_ids:
            db.supabase.rpc("fn_recalcular_totais_faturas", {"p_faturas_ids": faturas_ids}).execute()
        for cid in cxs_padrao_ids:
            db.recalcular_saldo_caixinha(cid)

        invalidar_todos_caches_demo()
        return {
            "uid": uid_ok,
            "email": _obter_demo_email(),
            "meses_avancados": delta,
            "contadores": contadores,
        }
    finally:
        _DEMO_OP_LOCK.release()
