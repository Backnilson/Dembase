"""
=============================================================================
DemBase v3 — core/analises_engine.py
Motor puro (ZERO Flet e ZERO I/O) para a tela unificada Análises (Fase 2).

Responsabilidades:
  - Constantes e formatadores 100% PT-BR (zero strings de locale inglês)
  - Estado canônico `AnalisesState` e factory `criar_estado_analises`
  - Engine de comparação Mês vs Mês (deltas %, deltas pp, KPIs comparativos)
  - Clamping de dia (`clamp_dia_mes`), checkpoint diário e curva acumulada
  - Rodapé comparativo do calendário (dias c/ saída e pico diário)
  - Raio-X de Categorias & Subcategorias com delta MoM (regras DemBase)
  - Raio-X do Crédito (`À vista vs Parcelado` + filtro de cartões ativos > R$ 0)
  - Ritmo & Saúde dos 6 Potes (mês atual, passado e futuro + cota diária)
  - Construtor de Drill-Down para Fase 1 (`Relatórios & Auditoria`)
=============================================================================
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Iterable, Optional
from urllib.parse import urlencode

from core.relatorios_engine import (
    RelatoriosFilterState,
    _parse_date,
    _to_float,
    eh_emprestimo,
    eh_movimento_interno_dembox,
    eh_transferencia,
    estado_de_report_context,
    normalizar_texto_busca,
    resumo_cartoes_parcelas,
)

# =============================================================================
# CONSTANTES PT-BR (ZERO LOCALE INGLÊS)
# =============================================================================
MESES_ABREV_PT: tuple[str, ...] = (
    "",
    "Jan",
    "Fev",
    "Mar",
    "Abr",
    "Mai",
    "Jun",
    "Jul",
    "Ago",
    "Set",
    "Out",
    "Nov",
    "Dez",
)

MESES_NOMES_PT: tuple[str, ...] = (
    "",
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
)

DIAS_SEMANA_PT: tuple[str, ...] = (
    "DOM",
    "SEG",
    "TER",
    "QUA",
    "QUI",
    "SEX",
    "SÁB",
)

DIAS_SEMANA_NOMES_PT: tuple[str, ...] = (
    "Domingo",
    "Segunda-feira",
    "Terça-feira",
    "Quarta-feira",
    "Quinta-feira",
    "Sexta-feira",
    "Sábado",
)

DIAS_SEMANA_CURTOS_PT: tuple[str, ...] = ("D", "S", "T", "Q", "Q", "S", "S")

MODOS_CALCULO_VALIDOS: tuple[str, ...] = ("movimento_puro", "com_saldo")
CALENDARIO_MODOS_VALIDOS: tuple[str, ...] = (
    "entradas_saidas",
    "mapa_calor",
    "entradas_dia",
    "curva_comparativa",
)
CAMADAS_VALIDAS: tuple[str, ...] = ("entradas", "saidas", "investimentos", "cofrinhos")
CATEGORIAS_TIPOS_VALIDOS: tuple[str, ...] = ("despesas", "receitas")
CATEGORIAS_VISOES_VALIDOS: tuple[str, ...] = ("categorias", "subcategorias")

_CORES_PADRAO_POTES: dict[int, str] = {
    1: "#3B82F6",  # Contas Fixas
    2: "#10B981",  # Dia a Dia
    3: "#A855F7",  # Metas
    4: "#EC4899",  # Prazeres
    5: "#EAB308",  # Evolução
    6: "#06B6D4",  # Liberdade Financeira
}


# =============================================================================
# HELPERS DE DATA, MÊS E FORMATAÇÃO PT-BR
# =============================================================================
def _normalizar_ano_mes(ano: int, mes: int) -> tuple[int, int]:
    a = int(ano)
    m = max(1, min(12, int(mes)))
    return a, m


def clamp_dia_mes(dia: int, ano: int, mes: int) -> int:
    """Garante que `dia` esteja dentro de `1..ultimo_dia_do_mes(ano, mes)` sem levantar ValueError."""
    a, m = _normalizar_ano_mes(ano, mes)
    max_dia = calendar.monthrange(a, m)[1]
    try:
        d_int = int(dia)
    except (TypeError, ValueError):
        d_int = 1
    return min(max(1, d_int), max_dia)


def deslocar_mes(ano: int, mes: int, delta_meses: int) -> tuple[int, int]:
    """Desloca `(ano, mes)` por `delta_meses` (negativo para passado, positivo para futuro)."""
    a, m = _normalizar_ano_mes(ano, mes)
    total = (a * 12 + (m - 1)) + int(delta_meses)
    return total // 12, (total % 12) + 1


def mes_anterior(ano: int, mes: int) -> tuple[int, int]:
    """Retorna o mês imediatamente anterior `(ano_ant, mes_ant)`."""
    return deslocar_mes(ano, mes, -1)


def formatar_mes_ano_pt(ano: int, mes: int) -> str:
    """Formata como 'Dezembro 2026'."""
    a, m = _normalizar_ano_mes(ano, mes)
    return f"{MESES_NOMES_PT[m]} {a}"


def formatar_mes_de_ano_pt(ano: int, mes: int) -> str:
    """Formata como 'Dezembro de 2026'."""
    a, m = _normalizar_ano_mes(ano, mes)
    return f"{MESES_NOMES_PT[m]} de {a}"


def formatar_mes_curto_ano_pt(ano: int, mes: int) -> str:
    """Formata como 'Nov/26'."""
    a, m = _normalizar_ano_mes(ano, mes)
    return f"{MESES_ABREV_PT[m]}/{str(a)[-2:]}"


def formatar_data_extenso_pt(d: date | datetime | str) -> str:
    """Formata uma data como '16 de Dezembro, 2026' (PT-BR, sem locale do SO)."""
    dt = _parse_date(d)
    if dt is None:
        return ""
    return f"{dt.day:02d} de {MESES_NOMES_PT[dt.month]}, {dt.year}"


def nome_dia_semana_pt(d: date | datetime | str) -> str:
    """Retorna o nome do dia da semana em PT-BR ('Domingo'..'Sábado')."""
    dt = _parse_date(d)
    if dt is None:
        return ""
    # Python weekday(): Seg=0..Dom=6 -> Dom=0..Sab=6
    idx = (dt.weekday() + 1) % 7
    return DIAS_SEMANA_NOMES_PT[idx]


def _formatar_numero_pt(valor: float, casas: int = 1) -> str:
    fmt = f"{abs(float(valor)):,.{casas}f}"
    return fmt.replace(",", "_").replace(".", ",").replace("_", ".")


def formatar_moeda_br(valor: float, com_sinal: bool = False) -> str:
    """Formata número em moeda brasileira: 'R$ 1.234,56' (ou '+R$ ...' / '-R$ ...')."""
    v = round(float(valor or 0.0), 2)
    corpo = f"R$ {_formatar_numero_pt(abs(v), 2)}"
    if v < -0.005:
        return f"-{corpo}"
    if com_sinal and v > 0.005:
        return f"+{corpo}"
    return corpo


def listar_opcoes_mes_comparacao(
    mes_principal: tuple[int, int],
    quantidade: int = 12,
) -> list[dict]:
    """
    Lista opções de mês de comparação (Mês vs Mês) para o dropdown `Comparar com:`:
      - `quantidade` meses anteriores a `mes_principal` (mais recente primeiro, começando
        pelo mês imediatamente anterior)
      - Última opção: `{"valor": None, "chave": "nenhum", "label": "Sem comparação", "label_curto": "Sem comp."}`
    """
    ano_p, mes_p = _normalizar_ano_mes(mes_principal[0], mes_principal[1])
    qtd = max(1, int(quantidade))
    opcoes: list[dict] = []
    for passo in range(1, qtd + 1):
        a_c, m_c = deslocar_mes(ano_p, mes_p, -passo)
        opcoes.append(
            {
                "valor": (a_c, m_c),
                "chave": f"{a_c:04d}-{m_c:02d}",
                "label": formatar_mes_ano_pt(a_c, m_c),
                "label_curto": formatar_mes_curto_ano_pt(a_c, m_c),
            }
        )
    opcoes.append(
        {
            "valor": None,
            "chave": "nenhum",
            "label": "Sem comparação",
            "label_curto": "Sem comp.",
        }
    )
    return opcoes


# =============================================================================
# ESTADO CANÔNICO DA TELA ANÁLISES (SDD §3)
# =============================================================================
@dataclass
class AnalisesState:
    """Estado canônico da tela unificada `Análises` (Fase 2)."""

    mes_principal: tuple[int, int]
    mes_comparacao: Optional[tuple[int, int]]
    modo_calculo: str = "movimento_puro"
    blindagem_expandida: bool = False
    calendario_modo: str = "entradas_saidas"
    camadas_ativas: set[str] = field(
        default_factory=lambda: {"entradas", "saidas", "investimentos", "cofrinhos"}
    )
    dia_selecionado: int = 1
    categorias_tipo: str = "despesas"
    categorias_visao: str = "categorias"
    categoria_expandida_id: Optional[str] = None

    def __post_init__(self) -> None:
        ano_p, mes_p = _normalizar_ano_mes(self.mes_principal[0], self.mes_principal[1])
        self.mes_principal = (ano_p, mes_p)

        if self.mes_comparacao is not None:
            self.mes_comparacao = _normalizar_ano_mes(
                self.mes_comparacao[0], self.mes_comparacao[1]
            )

        modo_raw = str(self.modo_calculo or "movimento_puro").strip().lower()
        if modo_raw == "isolado":
            modo_raw = "movimento_puro"
        self.modo_calculo = (
            modo_raw if modo_raw in MODOS_CALCULO_VALIDOS else "movimento_puro"
        )

        self.blindagem_expandida = bool(self.blindagem_expandida)

        cal_raw = str(self.calendario_modo or "entradas_saidas").strip().lower()
        self.calendario_modo = (
            cal_raw if cal_raw in CALENDARIO_MODOS_VALIDOS else "entradas_saidas"
        )

        self.camadas_ativas = {
            str(c).strip().lower()
            for c in (self.camadas_ativas or set())
            if str(c).strip().lower() in CAMADAS_VALIDAS
        }

        self.dia_selecionado = clamp_dia_mes(self.dia_selecionado, ano_p, mes_p)

        cat_tipo = str(self.categorias_tipo or "despesas").strip().lower()
        self.categorias_tipo = (
            cat_tipo if cat_tipo in CATEGORIAS_TIPOS_VALIDOS else "despesas"
        )

        cat_visao = str(self.categorias_visao or "categorias").strip().lower()
        self.categorias_visao = (
            cat_visao if cat_visao in CATEGORIAS_VISOES_VALIDOS else "categorias"
        )

        if self.categoria_expandida_id is not None:
            cid = str(self.categoria_expandida_id).strip()
            self.categoria_expandida_id = cid or None


def criar_estado_analises(
    ano: int,
    mes: int,
    hoje: Optional[date] = None,
    dias_com_movimento: Optional[Iterable[Any]] = None,
    modo_calculo: str = "movimento_puro",
) -> AnalisesState:
    """
    Cria o estado inicial padrão da tela `Análises` para `(ano, mes)`:
      - `mes_comparacao`: sempre o mês imediatamente anterior
      - `blindagem_expandida`: sempre `False` (recolhida por padrão)
      - `dia_selecionado`: `hoje.day` se mês corrente; caso contrário, último dia com
        movimento dentro do mês ou `1`
    """
    ano_p, mes_p = _normalizar_ano_mes(ano, mes)
    ref_hoje = hoje or date.today()
    mes_comp = mes_anterior(ano_p, mes_p)

    if (ano_p, mes_p) == (ref_hoje.year, ref_hoje.month):
        dia_sel = clamp_dia_mes(ref_hoje.day, ano_p, mes_p)
    else:
        dias_validos: list[int] = []
        for item in dias_com_movimento or []:
            if isinstance(item, int) and not isinstance(item, bool):
                dias_validos.append(clamp_dia_mes(item, ano_p, mes_p))
            elif isinstance(item, (date, datetime)):
                dt = item.date() if isinstance(item, datetime) else item
                if (dt.year, dt.month) == (ano_p, mes_p):
                    dias_validos.append(dt.day)
            elif isinstance(item, str):
                dt = _parse_date(item)
                if dt is not None and (dt.year, dt.month) == (ano_p, mes_p):
                    dias_validos.append(dt.day)
                else:
                    try:
                        dias_validos.append(clamp_dia_mes(int(item), ano_p, mes_p))
                    except (TypeError, ValueError):
                        pass
            elif isinstance(item, dict):
                dt = _parse_date(item.get("data"))
                if dt is not None and (dt.year, dt.month) == (ano_p, mes_p):
                    tem_mov = (
                        _to_float(item.get("total_receitas")) > 0
                        or _to_float(item.get("total_despesas")) > 0
                        or _to_float(item.get("despesas_conta")) > 0
                        or _to_float(item.get("despesas_cartao")) > 0
                        or int(item.get("qtd_lancamentos") or 0) > 0
                    )
                    if tem_mov:
                        dias_validos.append(dt.day)
        dia_sel = max(dias_validos) if dias_validos else 1

    return AnalisesState(
        mes_principal=(ano_p, mes_p),
        mes_comparacao=mes_comp,
        modo_calculo=modo_calculo,
        blindagem_expandida=False,
        dia_selecionado=dia_sel,
    )


# =============================================================================
# ENGINE DE COMPARAÇÃO MÊS VS MÊS (DELTAS E KPIS)
# =============================================================================
def calcular_delta_percentual(
    atual: float,
    anterior: float,
    maior_eh_melhor: bool = True,
) -> dict:
    """
    Calcula delta percentual Mês vs Mês sem risco de ZeroDivisionError:
      - `anterior == 0` e `atual == 0` -> `pct=0.0`, `direcao="flat"`, `label="= 0%"`, `sentimento="neutro"`
      - `anterior == 0` e `atual != 0` -> `pct=None`, `label="Novo"`
      - `anterior != 0` -> `((atual - anterior) / abs(anterior)) * 100`
    Semântica de cor:
      - `maior_eh_melhor=True` (Receitas, Resultado Líquido, Investimentos): subir=positivo, cair=negativo
      - `maior_eh_melhor=False` (Despesas, Categorias de despesa): subir=negativo, cair=positivo
    """
    atual_f = round(_to_float(atual), 2)
    anterior_f = round(_to_float(anterior), 2)
    diferenca = round(atual_f - anterior_f, 2)

    if abs(anterior_f) < 0.005 and abs(atual_f) < 0.005:
        return {
            "pct": 0.0,
            "direcao": "flat",
            "label": "= 0%",
            "sentimento": "neutro",
            "icone": "=",
            "diferenca": 0.0,
            "eh_novo": False,
        }

    if abs(anterior_f) < 0.005:
        if atual_f > 0:
            direcao = "up"
            sentimento = "positivo" if maior_eh_melhor else "negativo"
            icone = "▲"
        else:
            direcao = "down"
            sentimento = "negativo" if maior_eh_melhor else "positivo"
            icone = "▼"
        return {
            "pct": None,
            "direcao": direcao,
            "label": "Novo",
            "sentimento": sentimento,
            "icone": icone,
            "diferenca": diferenca,
            "eh_novo": True,
        }

    pct_raw = ((atual_f - anterior_f) / abs(anterior_f)) * 100.0
    pct = round(pct_raw, 1)

    if abs(pct) < 0.05:
        return {
            "pct": 0.0,
            "direcao": "flat",
            "label": "= 0%",
            "sentimento": "neutro",
            "icone": "=",
            "diferenca": diferenca,
            "eh_novo": False,
        }

    if pct > 0:
        return {
            "pct": pct,
            "direcao": "up",
            "label": f"+{_formatar_numero_pt(abs(pct), 1)}%",
            "sentimento": "positivo" if maior_eh_melhor else "negativo",
            "icone": "▲",
            "diferenca": diferenca,
            "eh_novo": False,
        }

    return {
        "pct": pct,
        "direcao": "down",
        "label": f"-{_formatar_numero_pt(abs(pct), 1)}%",
        "sentimento": "negativo" if maior_eh_melhor else "positivo",
        "icone": "▼",
        "diferenca": diferenca,
        "eh_novo": False,
    }


def calcular_delta_pp(
    atual_pct: float,
    anterior_pct: float,
    maior_eh_melhor: bool = False,
) -> dict:
    """
    Calcula diferença em pontos percentuais (ex.: Comprometimento da renda):
      - `"+2,1pp"`, `"-1,5pp"`, `"= 0pp"`
      - Por padrão (`maior_eh_melhor=False`): subir = `"negativo"`, cair = `"positivo"`.
    """
    atual_f = round(_to_float(atual_pct), 1)
    ant_f = round(_to_float(anterior_pct), 1)
    diff = round(atual_f - ant_f, 1)

    if abs(diff) < 0.05:
        return {
            "pp": 0.0,
            "direcao": "flat",
            "label": "= 0pp",
            "sentimento": "neutro",
            "icone": "=",
        }

    if diff > 0:
        return {
            "pp": diff,
            "direcao": "up",
            "label": f"+{_formatar_numero_pt(abs(diff), 1)}pp",
            "sentimento": "positivo" if maior_eh_melhor else "negativo",
            "icone": "▲",
        }

    return {
        "pp": diff,
        "direcao": "down",
        "label": f"-{_formatar_numero_pt(abs(diff), 1)}pp",
        "sentimento": "negativo" if maior_eh_melhor else "positivo",
        "icone": "▼",
    }


def _extrair_ano_mes_pacote(pacote: Optional[dict]) -> Optional[tuple[int, int]]:
    if not isinstance(pacote, dict):
        return None
    mes_raw = pacote.get("mes")
    ano_raw = pacote.get("ano")
    if mes_raw is not None and ano_raw is not None:
        try:
            return _normalizar_ano_mes(int(ano_raw), int(mes_raw))
        except (TypeError, ValueError):
            pass
    for campo in ("inicio_mes", "filtro_inicio", "data_inicio"):
        dt = _parse_date(pacote.get(campo))
        if dt is not None:
            return dt.year, dt.month
    return None


def _filtrar_dias_no_mes_pacote(
    pacote: Optional[dict],
    ano_mes: Optional[tuple[int, int]] = None,
) -> list[dict]:
    if not isinstance(pacote, dict):
        return []
    dias = [d for d in (pacote.get("dias") or []) if isinstance(d, dict)]
    if not dias:
        return []
    alvo = ano_mes or _extrair_ano_mes_pacote(pacote)
    if alvo is None:
        return dias
    a_ref, m_ref = alvo
    filtrados: list[dict] = []
    for d in dias:
        dt = _parse_date(d.get("data"))
        if dt is not None and (dt.year, dt.month) == (a_ref, m_ref):
            filtrados.append(d)
    return filtrados if filtrados else dias


def _extrair_resumo_pacote(pacote: Optional[dict], modo_calculo: str) -> dict:
    if not isinstance(pacote, dict):
        return {
            "receitas": 0.0,
            "despesas": 0.0,
            "resultado": 0.0,
            "saldo_base": 0.0,
            "dias_com_entrada": 0,
            "dias_com_saida": 0,
        }

    kpis = pacote.get("kpis") if isinstance(pacote.get("kpis"), dict) else {}
    dias_mes = _filtrar_dias_no_mes_pacote(pacote)

    if "receitas_mes" in kpis:
        receitas = round(_to_float(kpis.get("receitas_mes")), 2)
    else:
        receitas = round(sum(_to_float(d.get("total_receitas")) for d in dias_mes), 2)

    if "despesas_mes" in kpis:
        despesas = round(_to_float(kpis.get("despesas_mes")), 2)
    else:
        despesas = round(
            sum(
                _to_float(
                    d.get("total_despesas")
                    if d.get("total_despesas") is not None
                    else (_to_float(d.get("despesas_conta")) + _to_float(d.get("despesas_cartao")))
                )
                for d in dias_mes
            ),
            2,
        )

    if "dias_com_entrada" in kpis:
        dias_entrada = int(kpis.get("dias_com_entrada") or 0)
    else:
        dias_entrada = sum(1 for d in dias_mes if _to_float(d.get("total_receitas")) > 0.005)

    if "dias_com_saida" in kpis:
        dias_saida = int(kpis.get("dias_com_saida") or 0)
    else:
        dias_saida = sum(
            1
            for d in dias_mes
            if _to_float(
                d.get("total_despesas")
                if d.get("total_despesas") is not None
                else (_to_float(d.get("despesas_conta")) + _to_float(d.get("despesas_cartao")))
            )
            > 0.005
        )

    if modo_calculo == "com_saldo":
        saldo_base_raw = (
            pacote.get("saldo_base_inicial")
            if pacote.get("saldo_base_inicial") not in (None, 0, 0.0)
            else (
                kpis.get("saldo_base_inicial")
                if kpis.get("saldo_base_inicial") not in (None, 0, 0.0)
                else (
                    pacote.get("saldo_abertura_mes")
                    if pacote.get("saldo_abertura_mes") not in (None, 0, 0.0)
                    else pacote.get("saldo_contas_consolidado")
                )
            )
        )
        saldo_base = round(_to_float(saldo_base_raw), 2)
    else:
        saldo_base = 0.0

    resultado = round(saldo_base + receitas - despesas, 2)

    return {
        "receitas": receitas,
        "despesas": despesas,
        "resultado": resultado,
        "saldo_base": saldo_base,
        "dias_com_entrada": dias_entrada,
        "dias_com_saida": dias_saida,
    }


def _classificar_comprometimento(pct: float) -> tuple[str, str]:
    """Retorna `(status_label, status_nivel)` conforme SDD §3 (<=70 Saudável, 71-90 Atenção, >90 Crítico)."""
    if pct <= 70.0:
        return "Saudável", "saudavel"
    if pct <= 90.0:
        return "Atenção", "atencao"
    return "Crítico", "critico"


def calcular_kpis_comparativos(
    pacote_atual: dict,
    pacote_comp: Optional[dict],
    modo_calculo: str = "movimento_puro",
) -> dict:
    """
    Calcula os 4 KPIs de topo comparativos (Receitas, Despesas, Resultado Líquido e
    Comprometimento) com suporte a `pacote_comp=None` (Sem comparação).
    """
    modo_norm = str(modo_calculo or "movimento_puro").strip().lower()
    if modo_norm == "isolado":
        modo_norm = "movimento_puro"
    if modo_norm not in MODOS_CALCULO_VALIDOS:
        modo_norm = "movimento_puro"

    atual = _extrair_resumo_pacote(pacote_atual, modo_norm)
    pct_comp_atual = (
        round((atual["despesas"] / atual["receitas"]) * 100.0, 1)
        if atual["receitas"] > 0.005
        else (100.0 if atual["despesas"] > 0.005 else 0.0)
    )
    status_label, status_nivel = _classificar_comprometimento(pct_comp_atual)

    if pacote_comp is not None:
        comp = _extrair_resumo_pacote(pacote_comp, modo_norm)
        pct_comp_ant = (
            round((comp["despesas"] / comp["receitas"]) * 100.0, 1)
            if comp["receitas"] > 0.005
            else (100.0 if comp["despesas"] > 0.005 else 0.0)
        )
        delta_rec = calcular_delta_percentual(atual["receitas"], comp["receitas"], maior_eh_melhor=True)
        delta_desp = calcular_delta_percentual(atual["despesas"], comp["despesas"], maior_eh_melhor=False)
        delta_res = calcular_delta_percentual(atual["resultado"], comp["resultado"], maior_eh_melhor=True)
        delta_pp = calcular_delta_pp(pct_comp_atual, pct_comp_ant, maior_eh_melhor=False)

        ano_mes_c = _extrair_ano_mes_pacote(pacote_comp)
        mes_comp_abrev = MESES_ABREV_PT[ano_mes_c[1]] if ano_mes_c else None
        mes_comp_curto = formatar_mes_curto_ano_pt(ano_mes_c[0], ano_mes_c[1]) if ano_mes_c else None
        rec_comp_val: Optional[float] = comp["receitas"]
        desp_comp_val: Optional[float] = comp["despesas"]
        res_comp_val: Optional[float] = comp["resultado"]
        pct_comp_ant_val: Optional[float] = pct_comp_ant
    else:
        delta_rec = None
        delta_desp = None
        delta_res = None
        delta_pp = None
        mes_comp_abrev = None
        mes_comp_curto = None
        rec_comp_val = None
        desp_comp_val = None
        res_comp_val = None
        pct_comp_ant_val = None

    return {
        "modo_calculo": modo_norm,
        "saldo_base": atual["saldo_base"],
        "mes_comp_abrev": mes_comp_abrev,
        "mes_comp_curto": mes_comp_curto,
        "dias_com_entrada": atual["dias_com_entrada"],
        "dias_com_saida": atual["dias_com_saida"],
        "receitas": {
            "valor": atual["receitas"],
            "valor_comp": rec_comp_val,
            "dias": atual["dias_com_entrada"],
            "delta": delta_rec,
        },
        "despesas": {
            "valor": atual["despesas"],
            "valor_comp": desp_comp_val,
            "dias": atual["dias_com_saida"],
            "delta": delta_desp,
        },
        "resultado_liquido": {
            "valor": atual["resultado"],
            "valor_comp": res_comp_val,
            "saldo_base": atual["saldo_base"],
            "delta": delta_res,
        },
        "comprometimento": {
            "pct": pct_comp_atual,
            "pct_comp": pct_comp_ant_val,
            "status_label": status_label,
            "status_nivel": status_nivel,
            "delta_pp": delta_pp,
        },
    }


# =============================================================================
# CHECKPOINT DIÁRIO, CURVA ACUMULADA COMPARATIVA E RODAPÉ DO CALENDÁRIO
# =============================================================================
def _extrair_serie_acumulada_mes(
    pacote: Optional[dict],
    ano: int,
    mes: int,
) -> dict[int, float]:
    """
    Extrai o saldo acumulado dia a dia (`1..ultimo_dia`) de um pacote de calendário.
    Prioriza `pacote["acumulados_por_dia"]` (que já respeita regras oficiais DemBase
    de Movimento Puro vs Com Saldo); se ausente/incompleto, reconstrói running sum a
    partir de `pacote["dias"]`.
    """
    a, m = _normalizar_ano_mes(ano, mes)
    ultimo_dia = calendar.monthrange(a, m)[1]
    if not isinstance(pacote, dict):
        return {d: 0.0 for d in range(1, ultimo_dia + 1)}

    acum_map = pacote.get("acumulados_por_dia")
    if isinstance(acum_map, dict) and acum_map:
        serie: dict[int, float] = {}
        ultimo_val = round(_to_float(pacote.get("saldo_base_inicial")), 2)
        encontrou_algum = False
        for d in range(1, ultimo_dia + 1):
            iso = f"{a:04d}-{m:02d}-{d:02d}"
            entry = acum_map.get(iso)
            if isinstance(entry, dict) and "saldo_acum" in entry:
                ultimo_val = round(_to_float(entry.get("saldo_acum")), 2)
                encontrou_algum = True
            elif isinstance(entry, (int, float)):
                ultimo_val = round(float(entry), 2)
                encontrou_algum = True
            serie[d] = ultimo_val
        if encontrou_algum:
            return serie

    # Fallback: reconstrução linear a partir de `dias`
    por_dia: dict[int, tuple[float, float]] = {}
    for d_item in pacote.get("dias") or []:
        if not isinstance(d_item, dict):
            continue
        dt = _parse_date(d_item.get("data"))
        if dt is None or (dt.year, dt.month) != (a, m):
            continue
        rec_d = _to_float(d_item.get("total_receitas"))
        if d_item.get("total_despesas") is not None:
            desp_d = _to_float(d_item.get("total_despesas"))
        else:
            desp_d = _to_float(d_item.get("despesas_conta")) + _to_float(d_item.get("despesas_cartao"))
        prev_r, prev_d = por_dia.get(dt.day, (0.0, 0.0))
        por_dia[dt.day] = (prev_r + rec_d, prev_d + desp_d)

    modo_s = str(pacote.get("modo_saldo") or "isolado").strip().lower()
    saldo_corrente = (
        round(_to_float(pacote.get("saldo_base_inicial")), 2)
        if modo_s == "com_saldo"
        else 0.0
    )
    serie_fb: dict[int, float] = {}
    for d in range(1, ultimo_dia + 1):
        rec_d, desp_d = por_dia.get(d, (0.0, 0.0))
        saldo_corrente = round(saldo_corrente + rec_d - desp_d, 2)
        serie_fb[d] = saldo_corrente
    return serie_fb


def calcular_checkpoint_dia(
    pacote_atual: dict,
    pacote_comp: Optional[dict],
    dia_selecionado: int,
    mes_principal: tuple[int, int],
    mes_comparacao: Optional[tuple[int, int]],
) -> dict:
    """
    Calcula o checkpoint acumulado do dia selecionado no mês principal e no mesmo dia
    (com clamping seguro: ex. 31/12 -> 30/11, 31/03 -> 28/02 ou 29/02) do mês de comparação.
    """
    ano_p, mes_p = _normalizar_ano_mes(mes_principal[0], mes_principal[1])
    dia_atual = clamp_dia_mes(dia_selecionado, ano_p, mes_p)
    data_atual_iso = f"{ano_p:04d}-{mes_p:02d}-{dia_atual:02d}"

    serie_atual = _extrair_serie_acumulada_mes(pacote_atual, ano_p, mes_p)
    valor_atual = round(serie_atual.get(dia_atual, 0.0), 2)
    label_atual = f"Até dia {dia_atual:02d}/{mes_p:02d}"

    if pacote_comp is not None and mes_comparacao is not None:
        ano_c, mes_c = _normalizar_ano_mes(mes_comparacao[0], mes_comparacao[1])
        dia_comp: Optional[int] = clamp_dia_mes(dia_atual, ano_c, mes_c)
        data_comp_iso: Optional[str] = f"{ano_c:04d}-{mes_c:02d}-{dia_comp:02d}"
        serie_comp = _extrair_serie_acumulada_mes(pacote_comp, ano_c, mes_c)
        valor_comp: Optional[float] = round(serie_comp.get(dia_comp, 0.0), 2)
        diferenca: Optional[float] = round(valor_atual - valor_comp, 2)
        if abs(diferenca) < 0.005:
            direcao = "flat"
            sentimento = "neutro"
            label_diferenca: Optional[str] = "= R$ 0,00"
        elif diferenca > 0:
            direcao = "up"
            sentimento = "positivo"
            label_diferenca = f"+{formatar_moeda_br(abs(diferenca))}"
        else:
            direcao = "down"
            sentimento = "negativo"
            label_diferenca = f"-{formatar_moeda_br(abs(diferenca))}"
        label_comp: Optional[str] = f"Em {dia_comp:02d}/{mes_c:02d}"
        delta_pct: Optional[dict] = calcular_delta_percentual(
            valor_atual, valor_comp, maior_eh_melhor=True
        )
    else:
        dia_comp = None
        data_comp_iso = None
        valor_comp = None
        diferenca = None
        direcao = "flat"
        sentimento = "neutro"
        label_comp = None
        label_diferenca = None
        delta_pct = None

    return {
        "dia_atual": dia_atual,
        "data_atual": data_atual_iso,
        "valor_atual": valor_atual,
        "label_atual": label_atual,
        "dia_comp": dia_comp,
        "data_comp": data_comp_iso,
        "valor_comp": valor_comp,
        "label_comp": label_comp,
        "diferenca": diferenca,
        "label_diferenca": label_diferenca,
        "direcao": direcao,
        "sentimento": sentimento,
        "delta": delta_pct,
    }


def construir_curva_acumulada_comparativa(
    pacote_atual: dict,
    pacote_comp: Optional[dict],
    mes_principal: tuple[int, int],
    mes_comparacao: Optional[tuple[int, int]],
) -> dict:
    """
    Constrói a série diária acumulada para renderização em `fch.LineChart`:
      - `pontos`: `[{"dia": 1..N, "valor_atual": float, "valor_comp": float|None,
                     "data_atual": str, "data_comp": str|None}]`
      - `min_val`, `max_val` para dimensionamento limpo do eixo Y.
    """
    ano_p, mes_p = _normalizar_ano_mes(mes_principal[0], mes_principal[1])
    dias_p = calendar.monthrange(ano_p, mes_p)[1]
    serie_atual = _extrair_serie_acumulada_mes(pacote_atual, ano_p, mes_p)

    tem_comp = pacote_comp is not None and mes_comparacao is not None
    if tem_comp and mes_comparacao is not None:
        ano_c, mes_c = _normalizar_ano_mes(mes_comparacao[0], mes_comparacao[1])
        dias_c: Optional[int] = calendar.monthrange(ano_c, mes_c)[1]
        serie_comp = _extrair_serie_acumulada_mes(pacote_comp, ano_c, mes_c)
        label_comp: Optional[str] = formatar_mes_curto_ano_pt(ano_c, mes_c)
    else:
        ano_c = 0
        mes_c = 0
        dias_c = None
        serie_comp = {}
        label_comp = None

    pontos: list[dict] = []
    todos_vals: list[float] = []

    for dia in range(1, dias_p + 1):
        v_atual = round(serie_atual.get(dia, 0.0), 2)
        d_atual = f"{ano_p:04d}-{mes_p:02d}-{dia:02d}"
        todos_vals.append(v_atual)

        if tem_comp and dias_c is not None and dia <= dias_c:
            v_comp: Optional[float] = round(serie_comp.get(dia, 0.0), 2)
            d_comp: Optional[str] = f"{ano_c:04d}-{mes_c:02d}-{dia:02d}"
            todos_vals.append(v_comp)
        else:
            v_comp = None
            d_comp = None

        pontos.append(
            {
                "dia": dia,
                "valor_atual": v_atual,
                "valor_comp": v_comp,
                "data_atual": d_atual,
                "data_comp": d_comp,
            }
        )

    min_val = round(min(todos_vals), 2) if todos_vals else 0.0
    max_val = round(max(todos_vals), 2) if todos_vals else 0.0

    return {
        "pontos": pontos,
        "dias_mes_atual": dias_p,
        "dias_mes_comp": dias_c,
        "min_val": min_val,
        "max_val": max_val,
        "label_atual": formatar_mes_curto_ano_pt(ano_p, mes_p),
        "label_comp": label_comp,
    }


def _extrair_stats_saidas_pacote(
    pacote: Optional[dict],
    ano_mes: Optional[tuple[int, int]] = None,
) -> tuple[int, Optional[dict]]:
    if not isinstance(pacote, dict):
        return 0, None

    dias_mes = _filtrar_dias_no_mes_pacote(pacote, ano_mes=ano_mes)
    dias_com_saida = 0
    pico: Optional[dict] = None

    for d_item in dias_mes:
        dt = _parse_date(d_item.get("data"))
        if d_item.get("total_despesas") is not None:
            saida_d = round(_to_float(d_item.get("total_despesas")), 2)
        else:
            saida_d = round(
                _to_float(d_item.get("despesas_conta")) + _to_float(d_item.get("despesas_cartao")),
                2,
            )
        if saida_d > 0.005:
            dias_com_saida += 1
            if pico is None or saida_d > pico["valor"]:
                data_iso = dt.isoformat() if dt else str(d_item.get("data") or "")[:10]
                label_ddmm = f"{dt.day:02d}/{dt.month:02d}" if dt else data_iso
                pico = {
                    "data": data_iso,
                    "label_ddmm": label_ddmm,
                    "valor": saida_d,
                }

    if dias_com_saida == 0 and isinstance(pacote.get("kpis"), dict):
        dias_com_saida = int(pacote["kpis"].get("dias_com_saida") or 0)

    return dias_com_saida, pico


def calcular_rodape_comparativo_calendario(
    pacote_atual: dict,
    pacote_comp: Optional[dict],
    mes_comparacao: Optional[tuple[int, int]],
) -> dict:
    """
    Calcula o rodapé comparativo de 1 linha do Calendário Financeiro:
      - `dias_com_saida`, `dias_com_saida_comp`
      - `pico_diario`, `pico_diario_comp` (`{"data", "label_ddmm", "valor"}` ou `None`)
    """
    dias_atual, pico_atual = _extrair_stats_saidas_pacote(pacote_atual)

    if pacote_comp is not None and mes_comparacao is not None:
        ano_c, mes_c = _normalizar_ano_mes(mes_comparacao[0], mes_comparacao[1])
        dias_comp, pico_comp = _extrair_stats_saidas_pacote(
            pacote_comp, ano_mes=(ano_c, mes_c)
        )
        mes_comp_abrev: Optional[str] = MESES_ABREV_PT[mes_c]
    else:
        dias_comp = None
        pico_comp = None
        mes_comp_abrev = None

    return {
        "dias_com_saida": dias_atual,
        "dias_com_saida_comp": dias_comp,
        "pico_diario": pico_atual,
        "pico_diario_comp": pico_comp,
        "mes_comp_abrev": mes_comp_abrev,
    }


# =============================================================================
# RAIO-X DE CATEGORIAS & SUBCATEGORIAS (COM DELTA MOM)
# =============================================================================
def _extrair_meta_categoria_sub(item: dict) -> tuple[Optional[str], str, str, str, str, Optional[str], str, str]:
    """
    Extrai `(cat_id, cat_chave, cat_nome, cat_cor, cat_icone, sub_id, sub_chave, sub_nome)`
    suportando tanto campos planos (`categoria_nome`) quanto joins aninhados (`categorias: {...}`).
    """
    cat_obj = item.get("categorias") if isinstance(item.get("categorias"), dict) else {}
    sub_obj = item.get("subcategorias") if isinstance(item.get("subcategorias"), dict) else {}

    cat_id_raw = str(item.get("categoria_id") or cat_obj.get("id") or "").strip()
    cat_id = cat_id_raw or None
    cat_nome = str(item.get("categoria_nome") or cat_obj.get("nome") or "Sem Categoria").strip() or "Sem Categoria"
    cat_cor = str(item.get("categoria_cor") or cat_obj.get("cor") or "#64748B").strip() or "#64748B"
    cat_icone = str(item.get("categoria_icone") or cat_obj.get("icone") or "category").strip() or "category"
    cat_chave = cat_id.lower() if cat_id else f"nome:{normalizar_texto_busca(cat_nome)}"

    sub_id_raw = str(item.get("subcategoria_id") or sub_obj.get("id") or "").strip()
    sub_id = sub_id_raw or None
    sub_nome = str(item.get("subcategoria_nome") or sub_obj.get("nome") or "Sem subcategoria").strip() or "Sem subcategoria"
    sub_chave = (
        f"{cat_chave}::{sub_id.lower()}"
        if sub_id
        else f"{cat_chave}::sub:{normalizar_texto_busca(sub_nome)}"
    )

    return cat_id, cat_chave, cat_nome, cat_cor, cat_icone, sub_id, sub_chave, sub_nome


def _filtrar_lancamentos_tipo_real(lancamentos: list[dict], tipo_norm: str) -> list[dict]:
    """
    Filtra lançamentos válidos para análise de categorias (`despesas` | `receitas`),
    aplicando integralmente as regras contábeis DemBase:
      - Exclui transferências (`eh_transferencia`)
      - Exclui consumos internos de DemBox (`eh_movimento_interno_dembox`) — mantendo Provisionamento!
      - Exclui empréstimos/reembolsos de terceiros (`eh_emprestimo`)
    """
    resultado: list[dict] = []
    for item in lancamentos or []:
        if not isinstance(item, dict):
            continue
        if eh_transferencia(item) or eh_movimento_interno_dembox(item) or eh_emprestimo(item):
            continue
        val = round(_to_float(item.get("valor")), 2)
        if val <= 0.005:
            continue
        t_item = normalizar_texto_busca(item.get("tipo"))
        if tipo_norm == "despesas":
            if t_item.startswith("desp") or t_item == "saida":
                resultado.append(item)
        else:
            if t_item.startswith("rec") or t_item == "entrada":
                resultado.append(item)
    return resultado


def agrupar_categorias_comparativo(
    lancamentos_atual: list[dict],
    lancamentos_comp: Optional[list[dict]],
    tipo: str = "despesas",
    visao: str = "categorias",
) -> dict:
    """
    Agrupa lançamentos por Categoria e Subcategoria com cálculo de delta Mês vs Mês.
    Respeita integralmente as exclusões DemBase (transferências, DemBox neutro,
    empréstimos/reembolsos) via `core.relatorios_engine`.
    """
    tipo_norm = "receitas" if normalizar_texto_busca(tipo).startswith("rec") else "despesas"
    visao_norm = "subcategorias" if normalizar_texto_busca(visao).startswith("sub") else "categorias"
    maior_eh_melhor = tipo_norm == "receitas"

    itens_atual = _filtrar_lancamentos_tipo_real(lancamentos_atual or [], tipo_norm)

    # Agrega mês de comparação (se ativo)
    tem_comp = lancamentos_comp is not None
    comp_por_cat: dict[str, float] = {}
    comp_por_sub: dict[str, float] = {}
    total_geral_comp: Optional[float] = 0.0 if tem_comp else None

    if tem_comp:
        itens_comp = _filtrar_lancamentos_tipo_real(lancamentos_comp or [], tipo_norm)
        acc_total_comp = 0.0
        for it in itens_comp:
            val = abs(round(_to_float(it.get("valor")), 2))
            _, cat_chave, _, _, _, _, sub_chave, _ = _extrair_meta_categoria_sub(it)
            acc_total_comp = round(acc_total_comp + val, 2)
            comp_por_cat[cat_chave] = round(comp_por_cat.get(cat_chave, 0.0) + val, 2)
            comp_por_sub[sub_chave] = round(comp_por_sub.get(sub_chave, 0.0) + val, 2)
        total_geral_comp = acc_total_comp

    # Agrega mês principal
    grupos_cat: dict[str, dict[str, Any]] = {}
    total_geral = 0.0
    qtd_total = 0

    for it in itens_atual:
        val = abs(round(_to_float(it.get("valor")), 2))
        cat_id, cat_chave, cat_nome, cat_cor, cat_icone, sub_id, sub_chave, sub_nome = (
            _extrair_meta_categoria_sub(it)
        )
        total_geral = round(total_geral + val, 2)
        qtd_total += 1

        grp = grupos_cat.setdefault(
            cat_chave,
            {
                "categoria_id": cat_id,
                "chave": cat_chave,
                "nome": cat_nome,
                "cor": cat_cor,
                "icone": cat_icone,
                "total": 0.0,
                "qtd_lancamentos": 0,
                "_subs": {},
            },
        )
        grp["total"] = round(grp["total"] + val, 2)
        grp["qtd_lancamentos"] += 1

        sub_bucket = grp["_subs"].setdefault(
            sub_chave,
            {
                "subcategoria_id": sub_id,
                "chave": sub_chave,
                "nome": sub_nome,
                "total": 0.0,
                "qtd_lancamentos": 0,
            },
        )
        sub_bucket["total"] = round(sub_bucket["total"] + val, 2)
        sub_bucket["qtd_lancamentos"] += 1

    categorias_lista: list[dict] = []
    subcategorias_planas: list[dict] = []

    for cat_chave, grp in grupos_cat.items():
        tot_cat = round(grp["total"], 2)
        qtd_cat = int(grp["qtd_lancamentos"])
        pct_cat = round((tot_cat / total_geral) * 100.0, 1) if total_geral > 0.005 else 0.0
        media_cat = round(tot_cat / qtd_cat, 2) if qtd_cat > 0 else 0.0

        if tem_comp:
            tot_cat_comp: Optional[float] = round(comp_por_cat.get(cat_chave, 0.0), 2)
            delta_cat: Optional[dict] = calcular_delta_percentual(
                tot_cat, tot_cat_comp, maior_eh_melhor=maior_eh_melhor
            )
        else:
            tot_cat_comp = None
            delta_cat = None

        subs_da_cat: list[dict] = []
        for sub_chave, sb in grp["_subs"].items():
            tot_sub = round(sb["total"], 2)
            qtd_sub = int(sb["qtd_lancamentos"])
            pct_na_cat = round((tot_sub / tot_cat) * 100.0, 1) if tot_cat > 0.005 else 0.0
            pct_no_geral = round((tot_sub / total_geral) * 100.0, 1) if total_geral > 0.005 else 0.0
            media_sub = round(tot_sub / qtd_sub, 2) if qtd_sub > 0 else 0.0

            if tem_comp:
                tot_sub_comp: Optional[float] = round(comp_por_sub.get(sub_chave, 0.0), 2)
                delta_sub: Optional[dict] = calcular_delta_percentual(
                    tot_sub, tot_sub_comp, maior_eh_melhor=maior_eh_melhor
                )
            else:
                tot_sub_comp = None
                delta_sub = None

            subs_da_cat.append(
                {
                    "subcategoria_id": sb["subcategoria_id"],
                    "chave": sub_chave,
                    "nome": sb["nome"],
                    "total": tot_sub,
                    "pct": pct_na_cat,
                    "pct_geral": pct_no_geral,
                    "qtd_lancamentos": qtd_sub,
                    "media": media_sub,
                    "total_comp": tot_sub_comp,
                    "delta": delta_sub,
                }
            )
            subcategorias_planas.append(
                {
                    "subcategoria_id": sb["subcategoria_id"],
                    "chave": sub_chave,
                    "nome": sb["nome"],
                    "categoria_id": grp["categoria_id"],
                    "categoria_chave": cat_chave,
                    "categoria_nome": grp["nome"],
                    "cor": grp["cor"],
                    "icone": grp["icone"],
                    "total": tot_sub,
                    "pct": pct_no_geral,
                    "pct_na_categoria": pct_na_cat,
                    "qtd_lancamentos": qtd_sub,
                    "media": media_sub,
                    "total_comp": tot_sub_comp,
                    "delta": delta_sub,
                }
            )

        subs_da_cat.sort(key=lambda s: (-float(s["total"]), str(s["nome"]).casefold()))

        categorias_lista.append(
            {
                "categoria_id": grp["categoria_id"],
                "chave": cat_chave,
                "nome": grp["nome"],
                "cor": grp["cor"],
                "icone": grp["icone"],
                "total": tot_cat,
                "pct": pct_cat,
                "qtd_lancamentos": qtd_cat,
                "media": media_cat,
                "total_comp": tot_cat_comp,
                "delta": delta_cat,
                "subcategorias": subs_da_cat,
            }
        )

    categorias_lista.sort(key=lambda c: (-float(c["total"]), str(c["nome"]).casefold()))
    subcategorias_planas.sort(key=lambda s: (-float(s["total"]), str(s["nome"]).casefold()))

    delta_geral = (
        calcular_delta_percentual(total_geral, total_geral_comp or 0.0, maior_eh_melhor=maior_eh_melhor)
        if tem_comp
        else None
    )

    return {
        "tipo": tipo_norm,
        "visao": visao_norm,
        "total_geral": total_geral,
        "total_geral_comp": total_geral_comp,
        "delta_geral": delta_geral,
        "qtd_lancamentos": qtd_total,
        "categorias": categorias_lista,
        "subcategorias": subcategorias_planas,
        "itens": subcategorias_planas if visao_norm == "subcategorias" else categorias_lista,
    }


# =============================================================================
# RAIO-X DO CRÉDITO (REUSA resumo_cartoes_parcelas)
# =============================================================================
def calcular_raio_x_credito(
    cartoes: list[dict],
    faturas: list[dict],
    lancamentos_mes: list[dict],
) -> dict:
    """
    Consolida o card `Raio-X do Crédito` reutilizando `resumo_cartoes_parcelas`:
      - Mix `À vista` vs `Parcelado` (valores e percentuais)
      - Lista enxuta `cartoes_ativos` contendo APENAS cartões com fatura `> 0`,
        ordenados por valor de fatura descendente.
    """
    resumo = resumo_cartoes_parcelas(cartoes or [], faturas or [], lancamentos_mes or [])

    cartoes_ativos: list[dict] = []
    for c in resumo.get("por_cartao") or []:
        valor_fat = round(_to_float(c.get("total_fatura")), 2)
        if valor_fat <= 0.005:
            continue
        cartoes_ativos.append(
            {
                "cartao_id": c["id"],
                "nome": c["nome"],
                "bandeira": c.get("bandeira") or "",
                "cor": c.get("cor") or "#F59E0B",
                "dia_vencimento": c.get("dia_vencimento"),
                "valor_fatura": valor_fat,
                "limite_total": round(_to_float(c.get("limite_total")), 2),
                "limite_usado": round(_to_float(c.get("limite_usado")), 2),
                "limite_disponivel": round(_to_float(c.get("limite_disponivel")), 2),
                "pct_limite": round(_to_float(c.get("percentual_limite")), 1),
                "status": str(c.get("status_fatura") or "Aberta"),
                "fatura_id": c.get("fatura_id"),
                "fatura_vencimento": c.get("fatura_vencimento"),
                "total_a_vista": round(_to_float(c.get("total_a_vista")), 2),
                "total_parcelado": round(_to_float(c.get("total_parcelado")), 2),
                "qtd_lancamentos": int(c.get("qtd_lancamentos") or 0),
                "qtd_parcelados": int(c.get("qtd_parcelados") or 0),
            }
        )

    cartoes_ativos.sort(key=lambda c: (-float(c["valor_fatura"]), str(c["nome"]).casefold()))

    return {
        "total_credito": round(_to_float(resumo.get("total_faturas")), 2),
        "total_a_vista": round(_to_float(resumo.get("total_a_vista")), 2),
        "total_parcelado": round(_to_float(resumo.get("total_parcelado")), 2),
        "pct_a_vista": round(_to_float(resumo.get("pct_a_vista")), 1),
        "pct_parcelado": round(_to_float(resumo.get("pct_parcelado")), 1),
        "cartoes_ativos": cartoes_ativos,
        "qtd_cartoes_ativos": len(cartoes_ativos),
        "parcelamentos_ativos": list(resumo.get("parcelamentos_ativos") or []),
    }


# =============================================================================
# RITMO & SAÚDE DOS 6 POTES (ATUAL / PASSADO / FUTURO)
# =============================================================================
def _chave_pote_item(item: dict) -> tuple[Optional[str], Optional[int]]:
    pote_obj = item.get("potes") if isinstance(item.get("potes"), dict) else {}
    pid = str(item.get("pote_id") or pote_obj.get("id") or "").strip() or None
    pos_raw = item.get("pote_posicao")
    if pos_raw is None:
        pos_raw = pote_obj.get("posicao")
    try:
        pos = int(pos_raw) if pos_raw is not None else None
    except (TypeError, ValueError):
        pos = None
    return pid, pos


def _agregar_lancamentos_por_pote(lancamentos: list[dict]) -> tuple[dict[str, dict], dict[int, dict]]:
    from core.ajustes import eh_ajuste_positivo_pote

    por_id: dict[str, dict] = {}
    por_pos: dict[int, dict] = {}

    despesas = _filtrar_lancamentos_tipo_real(lancamentos or [], "despesas")

    def _atualizar(bucket: dict, item: dict, val: float, cat_nome: str, eh_pend: bool) -> None:
        bucket["total"] = round(bucket["total"] + val, 2)
        bucket["qtd"] += 1
        if eh_pend:
            bucket["qtd_pendentes"] += 1
        bucket["cats"][cat_nome] = round(bucket["cats"].get(cat_nome, 0.0) + val, 2)

    for it in despesas:
        pid, pos = _chave_pote_item(it)
        if not pid and pos is None:
            continue
        val = round(_to_float(it.get("valor")), 2)
        _, _, cat_nome, _, _, _, _, _ = _extrair_meta_categoria_sub(it)
        st = normalizar_texto_busca(it.get("status"))
        eh_pend = st in ("pendente", "agendado", "aberto", "atrasado")

        if pid:
            b = por_id.setdefault(pid.lower(), {"total": 0.0, "qtd": 0, "qtd_pendentes": 0, "cats": {}})
            _atualizar(b, it, val, cat_nome, eh_pend)
        if pos is not None:
            b_p = por_pos.setdefault(pos, {"total": 0.0, "qtd": 0, "qtd_pendentes": 0, "cats": {}})
            _atualizar(b_p, it, val, cat_nome, eh_pend)

    for it in lancamentos or []:
        if not isinstance(it, dict):
            continue
        if not eh_ajuste_positivo_pote(it):
            continue
        pid, pos = _chave_pote_item(it)
        if not pid and pos is None:
            continue
        val = -abs(round(_to_float(it.get("valor")), 2))
        _, _, cat_nome, _, _, _, _, _ = _extrair_meta_categoria_sub(it)
        if pid:
            b = por_id.setdefault(pid.lower(), {"total": 0.0, "qtd": 0, "qtd_pendentes": 0, "cats": {}})
            _atualizar(b, it, val, cat_nome, False)
        if pos is not None:
            b_p = por_pos.setdefault(pos, {"total": 0.0, "qtd": 0, "qtd_pendentes": 0, "cats": {}})
            _atualizar(b_p, it, val, cat_nome, False)

    return por_id, por_pos


def calcular_ritmo_6_potes(
    potes_resumo: list[dict] | dict,
    lancamentos_atual: list[dict],
    lancamentos_comp: Optional[list[dict]],
    mes_principal: tuple[int, int],
    hoje: Optional[date] = None,
) -> dict:
    """
    Calcula o Ritmo & Saúde dos 6 Potes com consciência temporal:
      - Mês atual: exibe marcador vertical `Hoje`, `%` decorrido e cota diária acionável
      - Mês passado: `mostrar_marcador_hoje=False`, `subtitulo="Mês encerrado"`
      - Mês futuro: `mostrar_marcador_hoje=False`, `subtitulo="Mês futuro"`
    """
    ano_p, mes_p = _normalizar_ano_mes(mes_principal[0], mes_principal[1])
    ref_hoje = hoje or date.today()
    dias_no_mes = calendar.monthrange(ano_p, mes_p)[1]

    if (ano_p, mes_p) == (ref_hoje.year, ref_hoje.month):
        estado_temporal = "atual"
        dia_hoje: Optional[int] = clamp_dia_mes(ref_hoje.day, ano_p, mes_p)
        pct_mes_decorrido = round((dia_hoje / dias_no_mes) * 100.0, 1)
        dias_restantes = max(1, dias_no_mes - dia_hoje + 1)
        mostrar_marcador_hoje = True
        subtitulo = f"Comparado ao ritmo do mês (Dia {dia_hoje} · {round(pct_mes_decorrido)}% decorrido)"
    elif (ano_p, mes_p) < (ref_hoje.year, ref_hoje.month):
        estado_temporal = "passado"
        dia_hoje = None
        pct_mes_decorrido = 100.0
        dias_restantes = 0
        mostrar_marcador_hoje = False
        subtitulo = "Mês encerrado"
    else:
        estado_temporal = "futuro"
        dia_hoje = None
        pct_mes_decorrido = 0.0
        dias_restantes = dias_no_mes
        mostrar_marcador_hoje = False
        subtitulo = "Mês futuro"

    if isinstance(potes_resumo, dict):
        renda_mes = round(_to_float(potes_resumo.get("renda")), 2)
        potes_raw = [p for p in (potes_resumo.get("potes") or []) if isinstance(p, dict)]
    else:
        renda_mes = 0.0
        potes_raw = [p for p in (potes_resumo or []) if isinstance(p, dict)]

    potes_raw.sort(key=lambda p: (int(p.get("posicao") or 99), str(p.get("nome") or "").casefold()))

    atual_id, atual_pos = _agregar_lancamentos_por_pote(lancamentos_atual or [])
    tem_comp = lancamentos_comp is not None
    comp_id, comp_pos = (
        _agregar_lancamentos_por_pote(lancamentos_comp or [])
        if tem_comp
        else ({}, {})
    )

    potes_out: list[dict] = []
    for idx, p in enumerate(potes_raw, start=1):
        pid_raw = str(p.get("id") or p.get("pote_id") or "").strip()
        pote_id = pid_raw or None
        try:
            posicao = int(p.get("posicao") or idx)
        except (TypeError, ValueError):
            posicao = idx
        nome = str(p.get("nome") or f"Pote {posicao}").strip()
        cor = str(p.get("cor") or _CORES_PADRAO_POTES.get(posicao, "#6366F1")).strip()
        percentual_meta = round(
            _to_float(p.get("percentual") if p.get("percentual") is not None else p.get("percentual_meta")),
            1,
        )

        previsto_raw = None
        for chave_prev in ("previsto", "valor_previsto", "meta", "limite", "teto"):
            if p.get(chave_prev) is not None:
                previsto_raw = p.get(chave_prev)
                break
        previsto = round(_to_float(previsto_raw), 2)
        if previsto <= 0.005 and renda_mes > 0.005 and percentual_meta > 0:
            previsto = round(renda_mes * (percentual_meta / 100.0), 2)

        stats_atual = (atual_id.get(pote_id.lower()) if pote_id else None) or atual_pos.get(posicao) or {
            "total": 0.0,
            "qtd": 0,
            "qtd_pendentes": 0,
            "cats": {},
        }

        if p.get("gasto") is not None:
            gasto = round(_to_float(p.get("gasto")), 2)
        else:
            gasto = round(stats_atual["total"], 2)

        qtd_lanc = int(
            p.get("qtd_transacoes")
            if p.get("qtd_transacoes") is not None
            else (p.get("qtd_lancamentos") if p.get("qtd_lancamentos") is not None else stats_atual["qtd"])
        )
        qtd_pendentes = int(stats_atual["qtd_pendentes"])

        restante = round(previsto - gasto, 2)
        if previsto > 0.005:
            pct_usado = max(0.0, round((gasto / previsto) * 100.0, 1))
        else:
            pct_usado = 100.0 if gasto > 0.005 else 0.0

        # Classificação nos 5 status canônicos: Quitado, Ritmo alto, 100% usado, Folgado, Pendente
        if gasto <= 0.005:
            status_badge = "Pendente"
        elif pct_usado > 105.0:
            status_badge = "Ritmo alto"
        elif pct_usado >= 99.5:
            status_badge = "Quitado" if (posicao == 1 and qtd_pendentes == 0) else "100% usado"
        elif posicao == 1 and pct_usado >= 95.0 and qtd_pendentes == 0:
            status_badge = "Quitado"
        elif estado_temporal == "atual":
            status_badge = "Ritmo alto" if pct_usado > (pct_mes_decorrido + 10.0) else "Folgado"
        else:
            status_badge = "Folgado"

        cota_diaria = (
            round(max(0.0, restante) / dias_restantes, 2)
            if (estado_temporal == "atual" and dias_restantes > 0 and restante > 0.005)
            else 0.0
        )

        if posicao == 6 and restante > 0.005:
            metrica_direita = f"{formatar_moeda_br(restante)} a aplicar"
        elif estado_temporal == "atual" and restante > 0.005:
            if status_badge == "Ritmo alto":
                metrica_direita = f"{formatar_moeda_br(cota_diaria)}/dia restante"
            else:
                metrica_direita = f"{formatar_moeda_br(cota_diaria)}/dia livre"
        elif restante < -0.005:
            metrica_direita = f"+{formatar_moeda_br(abs(restante))} acima"
        else:
            metrica_direita = "1 lançamento" if qtd_lanc == 1 else f"{qtd_lanc} lançamentos"

        cats_map: dict[str, float] = stats_atual["cats"]
        if cats_map:
            maior_categoria: Optional[str] = max(
                cats_map.items(), key=lambda kv: (kv[1], kv[0].casefold())
            )[0]
        else:
            maior_categoria = None

        if tem_comp:
            stats_comp = (comp_id.get(pote_id.lower()) if pote_id else None) or comp_pos.get(posicao)
            gasto_comp = round(stats_comp["total"], 2) if stats_comp else 0.0
            delta_comp: Optional[dict] = calcular_delta_percentual(
                gasto, gasto_comp, maior_eh_melhor=(posicao == 6)
            )
        else:
            delta_comp = None

        potes_out.append(
            {
                "id": pote_id,
                "posicao": posicao,
                "nome": nome,
                "cor": cor,
                "percentual_meta": percentual_meta,
                "gasto": gasto,
                "previsto": previsto,
                "restante": restante,
                "pct_usado": pct_usado,
                "estourado": pct_usado > 100.0,
                "status_badge": status_badge,
                "cota_diaria": cota_diaria,
                "metrica_direita": metrica_direita,
                "qtd_lancamentos": qtd_lanc,
                "maior_categoria": maior_categoria,
                "delta_comp": delta_comp,
            }
        )

    return {
        "estado_temporal": estado_temporal,
        "dia_hoje": dia_hoje,
        "dias_no_mes": dias_no_mes,
        "dias_restantes": dias_restantes,
        "pct_mes_decorrido": pct_mes_decorrido,
        "mostrar_marcador_hoje": mostrar_marcador_hoje,
        "subtitulo": subtitulo,
        "potes": potes_out,
    }


# =============================================================================
# DRILL-DOWN BUILDER PARA FASE 1 (RELATÓRIOS & AUDITORIA)
# =============================================================================
def construir_drilldown_relatorios(
    origem_acao: str,
    mes_principal: tuple[int, int],
    **kwargs: Any,
) -> tuple[str, RelatoriosFilterState]:
    """
    Constrói a URL canônica de drill-down (`/relatorios?...`) e o `RelatoriosFilterState`
    correspondente (verificável por `ReportContext.from_query` -> `estado_de_report_context`).

    Origens suportadas:
      1. `"kpi_receitas"`  -> `tipo="Receita"`, `preset="receitas"`
      2. `"kpi_despesas"`  -> `tipo="Despesa"`, `preset="despesas"`
      3. `"kpi_resultado"` -> `view="extrato_geral"`
      4. `"categoria"`     -> `cat=categoria_id`, `tipo="Despesa"|"Receita"` (+ opcional `sub=subcategoria_id`)
      5. `"credito_todos"` -> `view="cartoes_parcelas"`
      6. `"cartao"`        -> `cartao=cartao_id`, `view="cartoes_parcelas"` (ou `view_mode` explícito)
      7. `"pote"`          -> `pote=pote_id`
      8. `"dia"`           -> `ini=data_iso`, `fim=data_iso`, `view="extrato_geral"`
    """
    ano_p, mes_p = _normalizar_ano_mes(mes_principal[0], mes_principal[1])
    d_ini = date(ano_p, mes_p, 1)
    d_fim = date(ano_p, mes_p, calendar.monthrange(ano_p, mes_p)[1])

    acao = normalizar_texto_busca(origem_acao)
    params: dict[str, str] = {
        "ini": d_ini.isoformat(),
        "fim": d_fim.isoformat(),
        "origem": "analises",
    }

    if acao == "kpi_receitas":
        params["tipo"] = "Receita"
        params["preset"] = "receitas"

    elif acao == "kpi_despesas":
        params["tipo"] = "Despesa"
        params["preset"] = "despesas"

    elif acao == "kpi_resultado":
        params["view"] = "extrato_geral"

    elif acao == "categoria":
        cat_id = str(kwargs.get("categoria_id") or kwargs.get("cat") or "").strip()
        if cat_id:
            params["cat"] = cat_id
        sub_id = str(kwargs.get("subcategoria_id") or kwargs.get("sub") or "").strip()
        if sub_id:
            params["sub"] = sub_id
        tipo_raw = str(kwargs.get("tipo") or "Despesa").strip()
        tipo_norm = "Receita" if normalizar_texto_busca(tipo_raw).startswith("rec") else "Despesa"
        params["tipo"] = tipo_norm

    elif acao == "credito_todos":
        params["view"] = "cartoes_parcelas"

    elif acao == "cartao":
        cartao_id = str(kwargs.get("cartao_id") or kwargs.get("cartao") or "").strip()
        if cartao_id:
            params["cartao"] = cartao_id
        view_raw = str(kwargs.get("view_mode") or kwargs.get("view") or "cartoes_parcelas").strip().lower()
        params["view"] = (
            view_raw
            if view_raw in ("extrato_geral", "saldo_por_banco", "cartoes_parcelas")
            else "cartoes_parcelas"
        )

    elif acao == "pote":
        pote_id = str(kwargs.get("pote_id") or kwargs.get("pote") or "").strip()
        if pote_id:
            params["pote"] = pote_id

    elif acao == "dia":
        data_raw = kwargs.get("data_iso") or kwargs.get("data")
        dt = _parse_date(data_raw) if data_raw is not None else None
        if dt is None and kwargs.get("dia") is not None:
            dia_c = clamp_dia_mes(int(kwargs["dia"]), ano_p, mes_p)
            dt = date(ano_p, mes_p, dia_c)
        if dt is None:
            dt = d_ini
        params["ini"] = dt.isoformat()
        params["fim"] = dt.isoformat()
        params["view"] = "extrato_geral"

    else:
        raise ValueError(f"Origem de drill-down desconhecida: {origem_acao!r}")

    url = f"/relatorios?{urlencode(params)}"
    state = estado_de_report_context(ctx=params, referencia=d_ini)
    return url, state


# =============================================================================
# HELPERS PUROS PARA MOBILE ANÁLISES (FAIXA COMPARATIVA & BLINDAGEM)
# =============================================================================
def _formatar_ddmm(data_val: Any) -> Optional[str]:
    dt = _parse_date(data_val)
    if dt is None:
        return None
    return f"{dt.day:02d}/{dt.month:02d}"


def construir_faixa_comparativa_dia_mobile(
    checkpoint_info: Optional[dict],
    rotulo_comp_abrev: Optional[str],
    *,
    privacidade: bool = False,
) -> Optional[dict]:
    """
    Monta os dados da faixa compacta de 1 linha de comparação Mês vs Mês para o
    Calendário Mobile (`Até DD/MM: R$ X · Nov: R$ Y` + badge `▲ +R$ Z`).
    Retorna `None` quando não há comparação ativa.
    """
    if not isinstance(checkpoint_info, dict):
        return None
    if not rotulo_comp_abrev or checkpoint_info.get("valor_comp") is None:
        return None

    mascara = "R$ ••••"
    dia_atual = checkpoint_info.get("dia_atual")
    data_atual_ddmm = _formatar_ddmm(checkpoint_info.get("data_atual"))
    if data_atual_ddmm is None:
        label_raw = str(checkpoint_info.get("label_atual") or "").strip()
        if label_raw.lower().startswith("até dia "):
            data_atual_ddmm = label_raw[8:].strip()
        elif label_raw.lower().startswith("até "):
            data_atual_ddmm = label_raw[4:].strip()
        elif dia_atual is not None:
            data_atual_ddmm = f"{int(dia_atual):02d}"
        else:
            data_atual_ddmm = "--/--"

    val_atual = round(_to_float(checkpoint_info.get("valor_atual")), 2)
    val_comp = round(_to_float(checkpoint_info.get("valor_comp")), 2)
    diff_raw = checkpoint_info.get("diferenca")
    diferenca = round(_to_float(diff_raw), 2) if diff_raw is not None else round(val_atual - val_comp, 2)

    if abs(diferenca) < 0.005:
        sentimento = "neutro"
        icone = "="
        badge_texto = mascara if privacidade else "= R$ 0,00"
    elif diferenca > 0:
        sentimento = "positivo"
        icone = "▲"
        badge_texto = f"▲ {mascara}" if privacidade else f"▲ +{formatar_moeda_br(abs(diferenca))}"
    else:
        sentimento = "negativo"
        icone = "▼"
        badge_texto = f"▼ {mascara}" if privacidade else f"▼ -{formatar_moeda_br(abs(diferenca))}"

    if privacidade:
        txt_atual = mascara
        txt_comp = mascara
    else:
        txt_atual = formatar_moeda_br(val_atual, com_sinal=False)
        txt_comp = formatar_moeda_br(val_comp, com_sinal=False)

    comp_abrev = str(rotulo_comp_abrev).strip()
    texto_esquerda = f"Até {data_atual_ddmm}: {txt_atual} · {comp_abrev}: {txt_comp}"

    return {
        "texto_esquerda": texto_esquerda,
        "badge_texto": badge_texto,
        "sentimento": sentimento,
        "icone": icone,
        "valor_atual": val_atual,
        "valor_comp": val_comp,
        "diferenca": diferenca,
    }


def resumir_blindagem_mobile(protecao_fluxo: Optional[dict]) -> dict:
    """
    Normaliza `pacote["protecao_fluxo"]` para o card compacto Mobile
    `Blindagem de Fluxo de Caixa` + lista expansível de janelas de sobrevivência.
    100% seguro com `None`, `{}` ou payloads parciais.
    """
    pf = protecao_fluxo if isinstance(protecao_fluxo, dict) else {}

    teto_seguro = round(_to_float(pf.get("teto_seguro_gasto")), 2)
    sobra_falsa = round(max(0.0, _to_float(pf.get("sobra_falsa_travada"))), 2)
    sobra_projetada = round(_to_float(pf.get("sobra_projetada")), 2)
    menor_saldo_futuro = round(_to_float(pf.get("menor_saldo_futuro")), 2)
    pct_investimento = round(_to_float(pf.get("pct_investimento")), 1)
    fica_negativo = bool(pf.get("fica_negativo_no_meio"))
    tem_armadilha = bool(pf.get("tem_armadilha_fluxo") or sobra_falsa > 0.005 or fica_negativo)

    data_gargalo_ddmm = _formatar_ddmm(pf.get("data_gargalo"))
    if tem_armadilha and data_gargalo_ddmm:
        badge_texto = f"Gargalo em {data_gargalo_ddmm}"
    elif fica_negativo:
        badge_texto = "Risco de saldo negativo"
    elif tem_armadilha:
        badge_texto = "Atenção ao fluxo"
    else:
        badge_texto = "Fluxo Blindado"

    janelas_out: list[dict] = []
    for j in pf.get("janelas_sobrevivencia") or []:
        if not isinstance(j, dict):
            continue
        di_fmt = _formatar_ddmm(j.get("data_inicio")) or "--/--"
        df_fmt = _formatar_ddmm(j.get("data_fim")) or "--/--"
        status_raw = str(j.get("status") or "").strip().lower()
        if not status_raw:
            status_raw = "atencao" if bool(j.get("eh_gargalo_do_mes")) else "ok"
        janelas_out.append(
            {
                "periodo_label": f"{di_fmt} → {df_fmt}",
                "teto_livre": round(_to_float(j.get("teto_livre_janela")), 2),
                "menor_saldo": round(_to_float(j.get("menor_saldo_janela")), 2),
                "despesas": round(_to_float(j.get("despesas_janela")), 2),
                "receita_inicio": round(_to_float(j.get("receita_inicio")), 2),
                "eh_gargalo": bool(j.get("eh_gargalo_do_mes")),
                "status": status_raw,
            }
        )

    return {
        "tem_armadilha": tem_armadilha,
        "fica_negativo": fica_negativo,
        "badge_texto": badge_texto,
        "teto_seguro": teto_seguro,
        "sobra_falsa": sobra_falsa,
        "sobra_projetada": sobra_projetada,
        "menor_saldo_futuro": menor_saldo_futuro,
        "pct_investimento": pct_investimento,
        "janelas": janelas_out,
    }
