"""

=============================================================================

DemBase v3 — core/router.py  (Flet 1.0.1)

Roteador declarativo com parser de query string, suporte a parâmetros de rota

(ft.TemplateRoute sem vazamento de query) e pilha hierárquica de ft.View.

=============================================================================

"""

from __future__ import annotations



from dataclasses import dataclass, field

import inspect

from typing import Callable

from urllib.parse import parse_qs, urlencode, urlsplit

import flet as ft



from core.constants import ROTA_CONTAS_CARTOES, ROTA_NOTIFICACOES, ROTA_ONDAS, ROTA_VOZ, session_get, session_set

from core import storage

from core import security

from core.report_context import ReportContext

from services import supabase_client as db



# ── Constantes de rota ────────────────────────────────────────────────────────

ROTA_AUTH                  = "/auth"

ROTA_DASHBOARD             = "/dashboard"

ROTA_LANCAMENTO            = "/lancamento"

ROTA_CONTAS                = "/contas"

ROTA_CONTA_DETALHE         = "/contas/:conta_id"

ROTA_CARTOES               = "/cartoes"

ROTA_CARTAO_DETALHE        = "/cartoes/:cartao_id"

ROTA_CATEGORIAS            = "/categorias"

ROTA_ANALISES              = "/analises"

ROTA_CALENDARIO            = "/calendario"

ROTA_RELATORIOS            = "/relatorios"

ROTA_RELATORIO_LANCAMENTOS = "/relatorios/lancamentos"

ROTA_RELATORIO_CATEGORIA   = "/relatorios/categoria/:categoria_id"

ROTA_RELATORIO_REGRA       = "/relatorios/regra/:regra"

ROTA_RELATORIO_FLUXO       = "/relatorios/fluxo"

ROTA_CONFIG                = "/configuracoes"

ROTA_CAIXINHAS             = "/caixinhas"
ROTA_INVESTIMENTOS         = "/investimentos"
ROTA_COFRE                 = "/cofre"
ROTA_TRABALHO              = "/trabalho/:perfil_trabalho_id"



_ROTAS_SEM_SHELL = {ROTA_AUTH, ROTA_VOZ}





@dataclass

class RouteMatch:

    path: str

    params_path: dict[str, str] = field(default_factory=dict)

    query: dict[str, str] = field(default_factory=dict)

    rota_completa: str = "/dashboard"

    template: str = "/dashboard"



    def get(self, key: str, default=None):

        if key in self.params_path:

            return self.params_path[key]

        if key in self.query:

            return self.query[key]

        return default



    def __getitem__(self, key: str):

        val = self.get(key)

        if val is None:

            raise KeyError(key)

        return val



    def __contains__(self, key: str):

        return key in self.params_path or key in self.query





@dataclass

class RotaDef:

    template: str

    builder: Callable[[ft.Page, RouteMatch], ft.View]

    pai: str | Callable[[RouteMatch], str | None] | None = None

    requer_login: bool = True





def separar_rota(rota_completa: str | None) -> tuple[str, dict[str, str]]:

    """

    Separa o path limpo e os parâmetros de query string antes de usar TemplateRoute.

    Resolve o comportamento do Flet 1.0.1 onde TemplateRoute não remove '?query'.

    """

    bruta = (rota_completa or "/").strip()

    if not bruta.startswith("/"):

        bruta = "/" + bruta

    partes = urlsplit(bruta)

    path = partes.path.rstrip("/") or "/"

    params: dict[str, str] = {}

    for k, vals in parse_qs(partes.query, keep_blank_values=False).items():

        if vals:

            params[k] = vals[0]

    return path, params





def normalizar_rota_completa(rota_completa: str | None) -> str:

    path, params = separar_rota(rota_completa)

    if not params:

        return path

    return f"{path}?{urlencode(params)}"





def navegar(page: ft.Page, rota: str):

    """Navega para uma rota no Flet 1.0.1 usando page.navigate."""

    try:
        from core import storage
        rota_atual_base = str(getattr(page, "route", "") or "").split("?", 1)[0].rstrip("/") or "/"
        rota_dest_base = str(rota or "").split("?", 1)[0].rstrip("/") or "/"
        if rota_dest_base != rota_atual_base:
            if rota_dest_base in (ROTA_DASHBOARD, "/"):
                storage.salvar_sidebar_recolhida_sync(page, False)
            elif rota_dest_base not in (ROTA_AUTH, ROTA_LANCAMENTO):
                storage.salvar_sidebar_recolhida_sync(page, True)
    except Exception:
        pass

    page.navigate(rota)





def reconstruir_rota_atual(page: ft.Page):

    """Reconstrói todas as views da pilha atual (ex: ao trocar tema Claro/Escuro)."""

    fn = getattr(page, "_reconstruir_rota", None)

    if callable(fn):

        fn(forcar_rebuild=True)

    else:

        page.update()





# =============================================================================

# BUILDERS DAS ROTAS (Lazy imports para evitar ciclos e acelerar startup)

# =============================================================================

def _build_auth(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.auth_view import criar_view_auth

    v = criar_view_auth(page)

    v.route = ROTA_AUTH

    v.can_pop = False

    return v





def _build_dashboard(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.dashboard_view import criar_view_dashboard

    v = criar_view_dashboard(page)

    v.route = ROTA_DASHBOARD

    v.can_pop = False

    return v





def _build_lancamento(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.lancamento_view import criar_view_lancamento

    v = criar_view_lancamento(page)

    v.route = match.rota_completa

    return v





def _build_contas_cartoes(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.contas_cartoes_view import criar_view_contas_cartoes

    v = criar_view_contas_cartoes(page, match)

    v.route = match.rota_completa

    return v





def _build_contas(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.contas_cartoes_view import criar_view_contas_cartoes

    v = criar_view_contas_cartoes(page, match)

    v.route = match.rota_completa

    return v





def _build_conta_detalhe(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.relatorios.conta_report import criar_view_relatorio_conta

    ctx = ReportContext.from_query(match.query, page)

    conta_id = match.params_path.get("conta_id", "")

    ctx = ctx.com(conta_id=conta_id)

    v = criar_view_relatorio_conta(page, match, ctx)

    v.route = match.rota_completa

    return v





def _build_cartoes(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.contas_cartoes_view import criar_view_contas_cartoes

    v = criar_view_contas_cartoes(page, match, secao_foco="cartoes")

    v.route = match.rota_completa

    return v





def _build_cartao_detalhe(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.relatorios.cartao_report import criar_view_relatorio_cartao

    ctx = ReportContext.from_query(match.query, page)

    cartao_id = match.params_path.get("cartao_id", "")

    ctx = ctx.com(cartao_id=cartao_id)

    v = criar_view_relatorio_cartao(page, match, ctx)

    v.route = match.rota_completa

    return v





def _build_categorias(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.categorias_view import criar_view_categorias

    v = criar_view_categorias(page)

    v.route = match.rota_completa

    return v





def _build_analises(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.calendario_view import criar_view_analises

    v = criar_view_analises(page, match=match)

    v.route = match.rota_completa

    return v


def _build_calendario(page: ft.Page, match: RouteMatch) -> ft.View:

    return _build_analises(page, match)





def _build_config(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.config_view import criar_view_config

    v = criar_view_config(page, match=match)

    v.route = match.rota_completa

    return v





def _build_caixinhas(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.caixinhas_view import criar_view_caixinhas

    v = criar_view_caixinhas(page, match=match)

    v.route = match.rota_completa

    return v


def _build_investimentos(page: ft.Page, match: RouteMatch) -> ft.View:
    from views.investimentos_view import criar_view_investimentos
    v = criar_view_investimentos(page, match=match)
    v.route = match.rota_completa
    return v


def _build_trabalho(page: ft.Page, match: RouteMatch) -> ft.View:
    from views.trabalho_view import criar_trabalho_view
    raw_id = match.params_path.get("perfil_trabalho_id") or ""
    try:
        pt_id = security.validar_uuid(raw_id, obrigatorio=False) or ""
    except ValueError:
        pt_id = ""
    v = criar_trabalho_view(page, pt_id)
    v.route = match.rota_completa
    return v


def _build_voz(page: ft.Page, match: RouteMatch) -> ft.View:
    from views.voz_view import construir_view_voz
    sig = inspect.signature(construir_view_voz)
    if len(sig.parameters) >= 2:
        v = construir_view_voz(page, match)
    else:
        v = construir_view_voz(page)
    v.route = match.rota_completa
    v.can_pop = False
    return v


def _build_notificacoes(page: ft.Page, match: RouteMatch) -> ft.View:
    from views.notificacoes_view import criar_view_notificacoes
    v = criar_view_notificacoes(page, match=match)
    v.route = match.rota_completa
    return v


def _build_ondas(page: ft.Page, match: RouteMatch) -> ft.View:
    from views.ondas_view import criar_view_ondas
    v = criar_view_ondas(page, match=match)
    v.route = match.rota_completa
    return v





def _build_relatorios_hub_ou_atalho(page: ft.Page, match: RouteMatch) -> ft.View:
    """
    Rota principal /relatorios (com ou sem query params de filtro):
    abre diretamente a tela unificada Relatórios & Auditoria com os filtros
    pré-aplicados a partir do ReportContext (ponte nativa para Fase 2 Análises).
    As sub-rotas dedicadas (/relatorios/lancamentos, /contas/:id, /cartoes/:id,
    /relatorios/categoria/:id, /relatorios/regra/:regra, /relatorios/fluxo)
    continuam preservadas em suas próprias entradas de ROTAS_TABELA.
    """
    from views.relatorios.hub_view import criar_view_hub_relatorios

    ctx = ReportContext.from_query(match.query, page)
    v = criar_view_hub_relatorios(page, match, ctx)
    v.route = match.rota_completa
    return v





def _build_relatorio_lancamentos(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.relatorios.lancamentos_report import criar_view_relatorio_lancamentos

    ctx = ReportContext.from_query(match.query, page)

    v = criar_view_relatorio_lancamentos(page, match, ctx)

    v.route = match.rota_completa

    return v





def _build_relatorio_categoria(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.relatorios.categoria_report import criar_view_relatorio_categoria

    ctx = ReportContext.from_query(match.query, page)

    cat_id = match.params_path.get("categoria_id") or match.params_path.get("cat_id") or ""

    ctx = ctx.com(categoria_id=cat_id)

    v = criar_view_relatorio_categoria(page, match, ctx)

    v.route = match.rota_completa

    return v





def _build_relatorio_regra(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.relatorios.regra5030_report import criar_view_relatorio_regra

    ctx = ReportContext.from_query(match.query, page)

    regra_param = match.params_path.get("regra", "")

    ctx = ctx.com(regra=regra_param)

    v = criar_view_relatorio_regra(page, match, ctx)

    v.route = match.rota_completa

    return v





def _build_relatorio_fluxo(page: ft.Page, match: RouteMatch) -> ft.View:

    from views.relatorios.fluxo_mensal_report import criar_view_relatorio_fluxo

    ctx = ReportContext.from_query(match.query, page)

    v = criar_view_relatorio_fluxo(page, match, ctx)

    v.route = match.rota_completa

    return v





def _pai_relatorio_dinamico(match: RouteMatch) -> str:

    origem = (match.query.get("origem") or "").strip().lower()

    if origem == "dashboard":

        return ROTA_DASHBOARD

    if origem == "contas" and match.query.get("conta"):
        try:
            cid = security.validar_uuid(match.query["conta"], obrigatorio=False)
        except ValueError:
            cid = None
        if cid:
            return f"/contas/{cid}"

    if origem == "cartoes" and match.query.get("cartao"):
        try:
            cart_id = security.validar_uuid(match.query["cartao"], obrigatorio=False)
        except ValueError:
            cart_id = None
        if cart_id:
            return f"/cartoes/{cart_id}"

    if origem in ("analises", "calendario"):

        return ROTA_ANALISES

    return ROTA_RELATORIOS





# =============================================================================

# TABELA DECLARATIVA DE ROTAS (Mais específicas primeiro)

# =============================================================================

ROTAS_TABELA: list[RotaDef] = [

    RotaDef(ROTA_AUTH,                  _build_auth,                  pai=None,                     requer_login=False),

    RotaDef(ROTA_DASHBOARD,             _build_dashboard,             pai=None),

    RotaDef("/",                        _build_dashboard,             pai=None),

    RotaDef(ROTA_VOZ,                   _build_voz,                   pai=None,                     requer_login=True),

    RotaDef(ROTA_NOTIFICACOES,          _build_notificacoes,          pai=ROTA_DASHBOARD,           requer_login=True),

    RotaDef(ROTA_LANCAMENTO,            _build_lancamento,            pai=ROTA_DASHBOARD),

    RotaDef(ROTA_CONTAS_CARTOES,        _build_contas_cartoes,        pai=ROTA_DASHBOARD),

    RotaDef(ROTA_CONTA_DETALHE,         _build_conta_detalhe,         pai=ROTA_CONTAS_CARTOES),

    RotaDef(ROTA_CONTAS,                _build_contas,                pai=ROTA_DASHBOARD),

    RotaDef(ROTA_CARTAO_DETALHE,        _build_cartao_detalhe,        pai=ROTA_CONTAS_CARTOES),

    RotaDef(ROTA_CARTOES,               _build_cartoes,               pai=ROTA_DASHBOARD),

    RotaDef(ROTA_CATEGORIAS,            _build_categorias,            pai=ROTA_DASHBOARD),

    RotaDef(ROTA_ANALISES,              _build_analises,              pai=ROTA_DASHBOARD),

    RotaDef(ROTA_CALENDARIO,            _build_analises,              pai=ROTA_DASHBOARD),

    RotaDef(ROTA_ONDAS,                 _build_ondas,                 pai=ROTA_DASHBOARD,           requer_login=True),

    RotaDef(ROTA_CONFIG,                _build_config,                pai=ROTA_DASHBOARD),

    RotaDef(ROTA_CAIXINHAS,             _build_caixinhas,             pai=ROTA_DASHBOARD),

    RotaDef(ROTA_INVESTIMENTOS,         _build_investimentos,         pai=ROTA_DASHBOARD),

    RotaDef(ROTA_COFRE,                 _build_investimentos,         pai=ROTA_DASHBOARD),

    RotaDef(ROTA_TRABALHO,              _build_trabalho,              pai=ROTA_DASHBOARD),

    RotaDef(ROTA_RELATORIO_LANCAMENTOS, _build_relatorio_lancamentos, pai=_pai_relatorio_dinamico),

    RotaDef(ROTA_RELATORIO_CATEGORIA,   _build_relatorio_categoria,   pai=_pai_relatorio_dinamico),

    RotaDef("/relatorios/categoria/:cat_id", _build_relatorio_categoria, pai=_pai_relatorio_dinamico),

    RotaDef(ROTA_RELATORIO_REGRA,       _build_relatorio_regra,       pai=_pai_relatorio_dinamico),

    RotaDef(ROTA_RELATORIO_FLUXO,       _build_relatorio_fluxo,       pai=_pai_relatorio_dinamico),

    RotaDef("/relatorios/fluxo-mensal", _build_relatorio_fluxo,       pai=_pai_relatorio_dinamico),

    RotaDef(ROTA_RELATORIOS,            _build_relatorios_hub_ou_atalho, pai=ROTA_DASHBOARD),

]





def _extrair_nomes_parametros(template: str) -> list[str]:

    nomes = []

    for seg in template.split("/"):

        if seg.startswith(":") and len(seg) > 1:

            nomes.append(seg[1:])

    return nomes





def resolver_rota(rota_completa: str | None, logado: bool = False) -> tuple[RotaDef | None, RouteMatch]:

    """

    Faz o match da rota completa contra ROTAS_TABELA usando ft.TemplateRoute

    apenas no path limpo (sem query string). Protege rotas de acordo com o status de autenticação.

    """

    path, query = separar_rota(rota_completa)

    rota_norm = normalizar_rota_completa(rota_completa)

    # Anti-/admin, anti-signup/register e rotas proibidas ou malformadas
    if security.eh_rota_proibida(path) or path == "/login":
        destino = ROTA_DASHBOARD if (logado and path != "/login") else ROTA_AUTH
        fb = RouteMatch(
            path=destino,
            params_path={},
            query={},
            rota_completa=destino,
            template=destino,
        )
        return None, fb

    # Tratamento da rota raiz "/"

    if path == "/":

        path = ROTA_DASHBOARD if logado else ROTA_AUTH

        rota_norm = path



    tr = ft.TemplateRoute(path)



    for defn in ROTAS_TABELA:

        if tr.match(defn.template):

            nomes = _extrair_nomes_parametros(defn.template)

            params_path = {

                nome: str(getattr(tr, nome))

                for nome in nomes

                if getattr(tr, nome, None) is not None

            }

            match = RouteMatch(

                path=path,

                params_path=params_path,

                query=query,

                rota_completa=rota_norm,

                template=defn.template,

            )

            return defn, match



    # Fallback para rota desconhecida: direciona para Login se não autenticado

    fb_path = ROTA_DASHBOARD if logado else ROTA_AUTH

    fallback_match = RouteMatch(

        path=fb_path,

        params_path={},

        query={},

        rota_completa=fb_path,

        template=fb_path,

    )

    return None, fallback_match





def montar_pilha(rota_completa: str | None, logado: bool = False) -> list[str]:

    """

    Deriva a pilha hierárquica de rotas a partir da URL alvo.

    Se não autenticado, retorna estritamente a tela de Login [ROTA_AUTH].

    """

    if not logado:

        return [ROTA_AUTH]



    defn, match = resolver_rota(rota_completa, logado=True)

    if defn is None or defn.template == ROTA_AUTH:

        return [ROTA_DASHBOARD]



    cadeia: list[str] = [match.rota_completa]

    visitados: set[str] = {match.path}



    atual_defn = defn

    atual_match = match



    while atual_defn and atual_defn.pai is not None:

        pai_raw = atual_defn.pai(atual_match) if callable(atual_defn.pai) else atual_defn.pai

        if not pai_raw:

            break



        pai_path, pai_q = separar_rota(pai_raw)

        if pai_path in visitados:

            break

        visitados.add(pai_path)



        # Propaga ini/fim para pais intermediários (/contas, /relatorios)

        if pai_path not in (ROTA_DASHBOARD, ROTA_AUTH):

            for k_per in ("ini", "fim"):

                if k_per in match.query and k_per not in pai_q:

                    pai_q[k_per] = match.query[k_per]



        pai_completo = normalizar_rota_completa(

            f"{pai_path}?{urlencode(pai_q)}" if pai_q else pai_path

        )

        cadeia.insert(0, pai_completo)

        atual_defn, atual_match = resolver_rota(pai_completo, logado=True)



    return cadeia





# =============================================================================

# CONFIGURAÇÃO DO ROTEADOR NA PÁGINA

# =============================================================================

def configurar_rotas(page: ft.Page):

    def _logado() -> bool:

        """

        Guarda estrito de autenticação: verifica se há sessão ativa com usuário logado

        em memória nesta execução. NUNCA ressuscita tokens salvos em disco automaticamente.

        """

        try:

            sessao = db.sessao_atual()

            if sessao and getattr(sessao, "user", None):

                return True

            user = db.usuario_atual()

            return user is not None

        except Exception:

            return False



    def _construir_view(rota_str: str) -> ft.View:

        logado = _logado()

        defn, match = resolver_rota(rota_str, logado=logado)

        if not logado:

            return _build_auth(page, RouteMatch(path=ROTA_AUTH, rota_completa=ROTA_AUTH, template=ROTA_AUTH))

        if defn is None:

            return _build_dashboard(page, match)

        try:
            return defn.builder(page, match)
        except Exception as ex:
            # Fallback: nunca deixa a tela em branco e nunca expõe detalhes técnicos ao usuário
            print(f"[Router] Falha ao construir {rota_str}: {security.sanitizar_mensagem_log(ex)}")
            from core.guard import view_erro_retry

            def _retry(_=None):
                try:
                    page._reconstruir_rota(forcar_rebuild=True)
                except Exception as ex2:
                    print(f"[Router] Retry falhou: {security.sanitizar_mensagem_log(ex2)}")

            msg_segura = security.mensagem_erro_amigavel(
                ex,
                fallback="Não foi possível carregar esta tela. Verifique sua conexão e tente novamente.",
            )
            return view_erro_retry(rota_str, msg_segura, _retry)



    def _tentar_recuperar_sessao() -> bool:
        """
        Recupera de forma transparente uma sessão que o servidor perdeu (ex.: queda
        transitória) usando o refresh_token guardado desta página. No máximo 1 tentativa
        a cada 20 s para não bloquear a navegação.
        """
        import time as _t
        agora = _t.monotonic()
        if agora - float(getattr(page, "_dembase_ult_recuperacao", 0.0) or 0.0) < 20.0:
            return False
        try:
            page._dembase_ult_recuperacao = agora
        except Exception:
            pass
        try:
            acc, ref = storage.obter_tokens_sessao(page)
            if not ref:
                return False
            novos = db.restaurar_sessao_resiliente(acc, ref)
            if novos and novos.get("access_token") and novos.get("refresh_token"):
                storage.salvar_sessao_autenticada_sync(
                    page, novos["access_token"], novos["refresh_token"],
                    email=novos.get("email") or "", persistir=None,
                )
                return True
        except Exception:
            pass
        return False

    def _registrar_sessao_expirada(rota_atual: str):
        """R6/R7: avisa o usuário, limpa caches/tokens e guarda (validada) a rota para retorno."""
        from core import auth_flow
        from core.constants import session_remove
        session_set(page, "aviso_login", auth_flow.MSG_SESSAO_EXPIRADA)
        segura = auth_flow.rota_pos_login_segura(rota_atual)
        if segura:
            session_set(page, "rota_pos_login", segura)
        session_set(page, "autenticado_antes", False)
        for k in ("auth_access_token", "auth_refresh_token", "auth_email", "auth_user_id", "manter_conectado"):
            try:
                session_remove(page, k)
            except Exception:
                pass
        try:
            storage.expurgar_tokens_locais(page)
        except Exception:
            pass
        try:
            ctx = getattr(page, "_dembase_session_ctx", None)
            if ctx is not None:
                ctx.limpar_caches()
        except Exception:
            pass
        try:
            if hasattr(page, "run_task"):
                page.run_task(storage.limpar_sessao_autenticada, page)
        except Exception:
            pass

    def on_route_change(e: ft.RouteChangeEvent | None = None, forcar_rebuild: bool = False):
        # Garante isolamento multi-sessão antes de qualquer consulta de sessão/dados
        security.ativar_sessao_pagina(page)
        # R8: invalida carregamentos assíncronos das telas anteriores e limpa overlays órfãos.
        from core import nav_guard
        nav_guard.nova_navegacao(page)
        nav_guard.limpar_overlays_orfaos(page)
        # Sinaliza ao click_guard o fim da navegação (sucesso ou erro) para a
        # "rodinha" só sumir depois do rebuild das views.
        try:
            _on_route_change_impl(e, forcar_rebuild)
        finally:
            from core import click_guard
            click_guard.nav_concluida(page)

    def _on_route_change_impl(e: ft.RouteChangeEvent | None = None, forcar_rebuild: bool = False):

        logado = _logado()

        if not logado and session_get(page, "autenticado_antes", False):
            # A página estava autenticada e o servidor perdeu a sessão: tenta recuperar
            # silenciosamente; se não der, avisa (não "chuta" sem explicação).
            if _tentar_recuperar_sessao():
                logado = _logado()
            if not logado:
                _registrar_sessao_expirada(page.route or ROTA_DASHBOARD)

        rota_default = ROTA_DASHBOARD if logado else ROTA_AUTH

        rota = page.route or rota_default

        path_atual, _ = separar_rota(rota)



        if path_atual == "/":

            rota = rota_default

            path_atual = rota

            page.route = rota



        # Bloqueia rotas administrativas/proibidas (/admin, /register, /signup, ..) mesmo se logado
        if security.eh_rota_proibida(path_atual):
            destino_seguro = ROTA_DASHBOARD if logado else ROTA_AUTH
            page.route = destino_seguro
            rota = destino_seguro
            path_atual = destino_seguro

        # ── GUARDA DE SEGURANÇA ──────────────────────────────────────────────

        # Bloqueia qualquer rota se o usuário não realizou login

        if not logado:

            if path_atual == ROTA_VOZ:
                session_set(page, "rota_pos_login", ROTA_VOZ)

            if page.route != ROTA_AUTH:

                page.route = ROTA_AUTH

            page.views.clear()

            page.views.append(_build_auth(page, RouteMatch(path=ROTA_AUTH, rota_completa=ROTA_AUTH, template=ROTA_AUTH)))

            page.update()

            return

        # Redireciona usuário já logado que tenta acessar /auth ou /login

        if logado and path_atual in (ROTA_AUTH, "/login"):

            page.route = ROTA_DASHBOARD

            page.views.clear()

            page.views.append(_build_dashboard(page, RouteMatch(path=ROTA_DASHBOARD, rota_completa=ROTA_DASHBOARD, template=ROTA_DASHBOARD)))

            page.update()

            return



        # Persiste a última rota ativa apenas se logado

        if logado and path_atual not in _ROTAS_SEM_SHELL:

            storage.salvar_ultima_rota_sync(page, rota)



        pilha = montar_pilha(rota, logado=logado)

        views_atuais = list(page.views)



        if forcar_rebuild:

            page.views.clear()

            for r_str in pilha:

                page.views.append(_construir_view(r_str))

            page.update()

            return



        # Reaproveita views ancestrais já instanciadas na pilha para voltar instantâneo

        novas_views: list[ft.View] = []

        divergiu = False

        reaproveitou_topo = False

        topo_reaproveitado: ft.View | None = None



        for idx, r_alvo in enumerate(pilha):

            eh_topo = (idx == len(pilha) - 1)

            if not divergiu and idx < len(views_atuais):

                v_existente = views_atuais[idx]

                rota_v = getattr(v_existente, "route", "") or ""

                path_v, _ = separar_rota(rota_v)

                path_alvo, _ = separar_rota(r_alvo)



                # Se for view ancestral com mesmo path, reaproveita

                if not eh_topo and path_v == path_alvo:

                    novas_views.append(v_existente)

                    continue



                # Topo idêntico (caso de pop/voltar ou navegar para rota já no topo):

                if eh_topo and rota_v == r_alvo and len(views_atuais) >= len(pilha):

                    if hasattr(v_existente, "_dembase_refresh"):

                        novas_views.append(v_existente)

                        reaproveitou_topo = True

                        topo_reaproveitado = v_existente

                        continue

                    if len(views_atuais) > len(pilha):

                        divergiu = True

                        novas_views.append(_construir_view(r_alvo))

                        continue

                    else:

                        novas_views.append(v_existente)

                        continue



            divergiu = True

            novas_views.append(_construir_view(r_alvo))



        page.views.clear()

        for v in novas_views:

            page.views.append(v)



        page.update()



        if reaproveitou_topo and topo_reaproveitado:

            refresh_fn = getattr(topo_reaproveitado, "_dembase_refresh", None)

            if callable(refresh_fn):

                try:

                    refresh_fn()

                except Exception:

                    pass



    def on_view_pop(e: ft.ViewPopEvent):
        security.ativar_sessao_pagina(page)
        if len(page.views) > 1:

            page.views.pop()

            destino = getattr(page.views[-1], "route", None) or (ROTA_DASHBOARD if _logado() else ROTA_AUTH)

            page.navigate(destino)

        else:

            page.update()



    page.on_route_change = on_route_change

    page.on_view_pop     = on_view_pop

    page._reconstruir_rota = lambda forcar_rebuild=False: on_route_change(None, forcar_rebuild=forcar_rebuild)

