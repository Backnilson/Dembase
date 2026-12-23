"""
=============================================================================
DemBase v3 — core/report_context.py  (Flet 1.0.1)
Dataclass imutável ReportContext: serializa/desserializa filtros e período
entre URL (query string), sessão global e chamadas RPC do Supabase.
=============================================================================
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
import uuid
import flet as ft

from core.periodo import obter_estado_periodo_atual, atualizar_datas_periodo_global


_MAPA_REGRA_SLUG = {
    "essencial": "Essencial",
    "estilo-de-vida": "Estilo de Vida",
    "estilo_vida": "Estilo de Vida",
    "estilo de vida": "Estilo de Vida",
    "investimento": "Investimento",
    "investimentos": "Investimento",
}

_MAPA_REGRA_PARA_SLUG = {
    "Essencial": "essencial",
    "Estilo de Vida": "estilo-de-vida",
    "Investimento": "investimento",
}

_VIEW_MODES_VALIDOS = ("extrato_geral", "saldo_por_banco", "cartoes_parcelas")
_PRESETS_VALIDOS = ("receitas", "despesas", "pendentes", "maiores_gastos")


def normalizar_view_mode(valor: str | None) -> str | None:
    """Normaliza modo de visualização da tela Relatórios & Auditoria."""
    if not valor:
        return None
    v = str(valor).strip().lower()
    return v if v in _VIEW_MODES_VALIDOS else None


def normalizar_preset(valor: str | None) -> str | None:
    """Normaliza atalho/preset de 1 clique da tela Relatórios & Auditoria."""
    if not valor:
        return None
    v = str(valor).strip().lower()
    return v if v in _PRESETS_VALIDOS else None


def normalizar_regra(valor: str | None) -> str | None:
    """Converte slug ou texto livre em valor canônico do enum regra_financeira."""
    if not valor:
        return None
    v = str(valor).strip()
    if v in ("Essencial", "Estilo de Vida", "Investimento"):
        return v
    return _MAPA_REGRA_SLUG.get(v.lower())


def regra_para_slug(regra: str | None) -> str:
    """Converte regra canônica em slug para URL."""
    canon = normalizar_regra(regra) or "essencial"
    return _MAPA_REGRA_PARA_SLUG.get(canon, "essencial")


def normalizar_tipo_filtro(valor: str | None) -> str | None:
    """Normaliza tipo de lançamento ('Receita', 'Despesa', 'Transferência', None=Todos)."""
    if not valor:
        return None
    v = str(valor).strip().lower()
    if v in ("todos", "all", ""):
        return None
    if "rec" in v:
        return "Receita"
    if "desp" in v:
        return "Despesa"
    if "trans" in v:
        return "Transferência"
    return None


def _validar_uuid(val: str | None) -> str | None:
    if not val:
        return None
    s = str(val).strip()
    try:
        return str(uuid.UUID(s))
    except (ValueError, TypeError, AttributeError):
        return None


def _parse_date_safe(val: str | date | None) -> date | None:
    if not val:
        return None
    if isinstance(val, date):
        return val
    try:
        return date.fromisoformat(str(val).strip()[:10])
    except Exception:
        return None


@dataclass(frozen=True)
class ReportContext:
    data_inicio: date
    data_fim: date
    tipo: str | None = None          # 'Receita' | 'Despesa' | 'Transferência' | None (=Receita+Despesa)
    conta_id: str | None = None
    cartao_id: str | None = None
    fatura_id: str | None = None
    categoria_id: str | None = None
    subcategoria_id: str | None = None
    pote_id: str | None = None
    caixinha_id: str | None = None
    modalidade_box: str | None = None   # 'provisao_mensal' | 'divida' | 'fatura'
    tratamento_box: str | None = None   # 'apenas_box' | 'ocultar_neutros'
    membro_id: str | None = None
    regra: str | None = None         # 'Essencial' | 'Estilo de Vida' | 'Investimento'
    status: str | None = None        # 'Pago' | 'Pendente' | 'Agendado'
    forma: str | None = None         # 'Pix' | 'Crédito' | 'Débito' | 'Dinheiro'
    busca: str | None = None
    origem: str | None = None        # 'dashboard' | 'relatorios' | 'contas' | 'cartoes' | 'analises'
    view_mode: str | None = None     # 'extrato_geral' | 'saldo_por_banco' | 'cartoes_parcelas'
    preset: str | None = None        # 'receitas' | 'despesas' | 'pendentes' | 'maiores_gastos'
    pagina: int = 1
    page_size: int = 25

    @property
    def regra_5030(self) -> str | None:
        """Alias compatível para regra."""
        return self.regra

    @classmethod
    def from_query(
        cls,
        params: dict | ft.Page | None = None,
        page: ft.Page | None = None,
        extra_params: dict | None = None,
    ) -> "ReportContext":
        """
        Constrói ReportContext com flexibilidade total de argumentos:
        - from_query(page)
        - from_query(params, page)
        - from_query(query_dict, page, match_params)
        Datas ou UUIDs inválidos são descartados com segurança.
        """
        # Se o primeiro argumento for ft.Page, inverte
        if isinstance(params, ft.Page):
            page, params = params, None

        raw_params: dict = {}
        if isinstance(params, dict):
            raw_params.update(params)
        elif hasattr(params, "query") and hasattr(params, "params_path"):
            # Objeto RouteMatch
            raw_params.update(getattr(params, "query", {}) or {})
            raw_params.update(getattr(params, "params_path", {}) or {})
        elif hasattr(params, "get"):
            try:
                raw_params.update(dict(params))
            except Exception:
                pass

        if extra_params and isinstance(extra_params, dict):
            raw_params.update(extra_params)

        estado_sessao = obter_estado_periodo_atual(page)

        d_ini = _parse_date_safe(raw_params.get("ini") or raw_params.get("data_inicio"))
        d_fim = _parse_date_safe(raw_params.get("fim") or raw_params.get("data_fim"))

        if d_ini and d_fim:
            if d_fim < d_ini:
                d_ini, d_fim = d_fim, d_ini
            # Sincroniza a sessão global se vier explícito na URL
            if page is not None:
                atualizar_datas_periodo_global(page, d_ini, d_fim)
        else:
            d_ini = estado_sessao["data_inicio"]
            d_fim = estado_sessao["data_fim"]
            if d_fim < d_ini:
                d_ini, d_fim = d_fim, d_ini

        status_raw = (raw_params.get("status") or "").strip().capitalize()
        status_val = status_raw if status_raw in ("Pago", "Pendente", "Agendado") else None

        mod_box_raw = (raw_params.get("modalidade_box") or raw_params.get("mod_box") or "").strip().lower()
        mod_box_val = mod_box_raw if mod_box_raw in ("provisao_mensal", "divida", "fatura") else None

        trat_box_raw = (raw_params.get("tratamento_box") or raw_params.get("trat_box") or "").strip().lower()
        trat_box_val = trat_box_raw if trat_box_raw in ("apenas_box", "ocultar_neutros") else None

        forma_raw = (raw_params.get("forma") or "").strip()
        forma_val = forma_raw if forma_raw else None

        busca_raw = (raw_params.get("q") or raw_params.get("busca") or "").strip()
        busca_val = busca_raw if busca_raw else None

        origem_raw = (raw_params.get("origem") or "").strip().lower()
        origem_val = origem_raw if origem_raw else None

        try:
            pag_val = max(1, int(raw_params.get("p") or raw_params.get("pagina") or 1))
        except (ValueError, TypeError):
            pag_val = 1

        try:
            ps_val = max(5, int(raw_params.get("ps") or raw_params.get("page_size") or 25))
        except (ValueError, TypeError):
            ps_val = 25

        regra_val = normalizar_regra(raw_params.get("regra") or raw_params.get("regra_5030"))
        view_mode_val = normalizar_view_mode(raw_params.get("view") or raw_params.get("view_mode"))
        preset_val = normalizar_preset(raw_params.get("preset") or raw_params.get("preset_ativo"))

        return cls(
            data_inicio=d_ini,
            data_fim=d_fim,
            tipo=normalizar_tipo_filtro(raw_params.get("tipo")),
            conta_id=_validar_uuid(raw_params.get("conta") or raw_params.get("conta_id")),
            cartao_id=_validar_uuid(raw_params.get("cartao") or raw_params.get("cartao_id")),
            fatura_id=_validar_uuid(raw_params.get("fat") or raw_params.get("fatura_id")),
            categoria_id=_validar_uuid(raw_params.get("cat") or raw_params.get("categoria_id")),
            subcategoria_id=_validar_uuid(raw_params.get("sub") or raw_params.get("subcategoria_id")),
            pote_id=_validar_uuid(raw_params.get("pote") or raw_params.get("pote_id")),
            caixinha_id=_validar_uuid(raw_params.get("box") or raw_params.get("caixinha_id")),
            modalidade_box=mod_box_val,
            tratamento_box=trat_box_val,
            membro_id=_validar_uuid(raw_params.get("membro") or raw_params.get("membro_id")),
            regra=regra_val,
            status=status_val,
            forma=forma_val,
            busca=busca_val,
            origem=origem_val,
            view_mode=view_mode_val,
            preset=preset_val,
            pagina=pag_val,
            page_size=ps_val,
        )

    def to_query(self, incluir_periodo: bool = True) -> dict[str, str]:
        """Retorna dicionário apenas com chaves preenchidas para query string."""
        q: dict[str, str] = {}
        if incluir_periodo:
            q["ini"] = self.data_inicio.isoformat()
            q["fim"] = self.data_fim.isoformat()
        if self.tipo:
            q["tipo"] = "Transferencia" if "trans" in self.tipo.lower() else self.tipo
        if self.conta_id:
            q["conta"] = self.conta_id
        if self.cartao_id:
            q["cartao"] = self.cartao_id
        if self.fatura_id:
            q["fat"] = self.fatura_id
        if self.categoria_id:
            q["cat"] = self.categoria_id
        if self.subcategoria_id:
            q["sub"] = self.subcategoria_id
        if self.pote_id:
            q["pote"] = self.pote_id
        if self.caixinha_id:
            q["box"] = self.caixinha_id
        if self.modalidade_box:
            q["mod_box"] = self.modalidade_box
        if self.tratamento_box:
            q["trat_box"] = self.tratamento_box
        if self.membro_id:
            q["membro"] = self.membro_id
        if self.regra:
            q["regra"] = regra_para_slug(self.regra)
        if self.status:
            q["status"] = self.status
        if self.forma:
            q["forma"] = self.forma
        if self.busca:
            q["q"] = self.busca
        if self.origem:
            q["origem"] = self.origem
        if self.view_mode:
            q["view"] = self.view_mode
        if self.preset:
            q["preset"] = self.preset
        if self.pagina > 1:
            q["p"] = str(self.pagina)
        return q

    def com(self, **alteracoes) -> "ReportContext":
        """Retorna cópia atualizada (imutável) sanitizando datas, tipos e aliases."""
        if "regra_5030" in alteracoes:
            alteracoes["regra"] = alteracoes.pop("regra_5030")
        if "view" in alteracoes:
            alteracoes["view_mode"] = alteracoes.pop("view")
        if "preset_ativo" in alteracoes:
            alteracoes["preset"] = alteracoes.pop("preset_ativo")

        if "data_inicio" in alteracoes and isinstance(alteracoes["data_inicio"], str):
            d_i = _parse_date_safe(alteracoes["data_inicio"])
            if d_i is not None:
                alteracoes["data_inicio"] = d_i
            else:
                alteracoes.pop("data_inicio", None)
        if "data_fim" in alteracoes and isinstance(alteracoes["data_fim"], str):
            d_f = _parse_date_safe(alteracoes["data_fim"])
            if d_f is not None:
                alteracoes["data_fim"] = d_f
            else:
                alteracoes.pop("data_fim", None)
        for campo_uuid in (
            "conta_id",
            "cartao_id",
            "fatura_id",
            "categoria_id",
            "subcategoria_id",
            "pote_id",
            "caixinha_id",
            "membro_id",
        ):
            if campo_uuid in alteracoes:
                alteracoes[campo_uuid] = _validar_uuid(alteracoes[campo_uuid])
        if "tipo" in alteracoes:
            alteracoes["tipo"] = normalizar_tipo_filtro(alteracoes["tipo"])
        if "regra" in alteracoes:
            alteracoes["regra"] = normalizar_regra(alteracoes["regra"])
        if "view_mode" in alteracoes:
            alteracoes["view_mode"] = normalizar_view_mode(alteracoes["view_mode"])
        if "preset" in alteracoes:
            alteracoes["preset"] = normalizar_preset(alteracoes["preset"])
        novo = replace(self, **alteracoes)
        if novo.data_fim < novo.data_inicio:
            novo = replace(novo, data_inicio=novo.data_fim, data_fim=novo.data_inicio)
        return novo

    def to_rpc_filtros(self) -> dict:
        """Gera dicionário JSONB limpo para enviar às RPCs do Supabase."""
        f: dict = {}
        if self.tipo:
            f["tipo"] = self.tipo
        if self.conta_id:
            f["conta_id"] = self.conta_id
        if self.cartao_id:
            f["cartao_id"] = self.cartao_id
        if self.fatura_id:
            f["fatura_id"] = self.fatura_id
        if self.categoria_id:
            f["categoria_id"] = self.categoria_id
        if self.subcategoria_id:
            f["subcategoria_id"] = self.subcategoria_id
        if self.pote_id:
            f["pote_id"] = self.pote_id
        if self.caixinha_id:
            f["caixinha_id"] = self.caixinha_id
        if self.modalidade_box:
            f["modalidade_box"] = self.modalidade_box
        if self.tratamento_box:
            f["tratamento_box"] = self.tratamento_box
        if self.membro_id:
            f["membro_id"] = self.membro_id
        if self.regra:
            f["regra"] = self.regra
        if self.status:
            f["status"] = self.status
        if self.forma:
            f["forma"] = self.forma
        if self.busca:
            f["busca"] = self.busca
        return f

    def qtd_filtros_avancados(self) -> int:
        """Conta quantos filtros adicionais além de período e tipo estão ativos."""
        return sum(
            1
            for v in (
                self.conta_id,
                self.cartao_id,
                self.fatura_id,
                self.categoria_id,
                self.subcategoria_id,
                self.pote_id,
                self.caixinha_id,
                self.modalidade_box,
                self.tratamento_box,
                self.membro_id,
                self.regra,
                self.status,
                self.forma,
                self.busca,
            )
            if v
        )
