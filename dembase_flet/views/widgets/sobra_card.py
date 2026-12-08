"""
=============================================================================
DemBase v3 — views/widgets/sobra_card.py  (Flet 1.0.1)
Módulo "Abrir, Entender em 3 Segundos e Sair" de Destinação do Caixa Livre:
  1. 🎉 Livre para Prazeres Hoje (já blindado pelo Pior Dia se ativo + âncora mês passado)
  2. 🚀 Meta para Guardar no Mês (X% da sobra, já guardado, falta guardar)
  3. 🛡️ Aviso de Blindagem compacto (apenas 1 linha discreta quando houver trava ativa)
  4. 📍 GPS de Aportes (melhores dias para guardar sem negativar o fluxo + botão 1 clique)
  5. ⚡ Radar de Renda Extra (sugestão rápida dispensável para receitas avulsas)
  6. Slider '% Guardar' + atalhos rápidos com atualização instantânea via .update()
=============================================================================
"""
from __future__ import annotations

from typing import Callable, Any
import flet as ft

from core import theme as T
from core import storage
from core.theme import pad, borda, mostrar_feedback
from core.constants import formatar_moeda, formatar_data_br, MESES_NOMES
from core.potes import (
    calcular_teto_seguro_gastavel,
    calcular_arquitetura_unificada_potes,
    calcular_cronograma_aportes,
    detectar_rendas_extras,
    POTES_PADRAO,
)
import services.supabase_client as db


COR_INVESTIMENTO = "#10B981"  # Esmeralda — Liberdade
COR_LIVRE_CULPA  = "#8B5CF6"  # Violeta — Prazeres / Livre sem culpa
COR_BLINDAGEM    = "#06B6D4"  # Ciano — proteção de fluxo de caixa / teto seguro
COR_GARGALO      = "#F59E0B"  # Âmbar — alerta de gargalo / renda extra
COR_EXCEDIDO     = "#DC2626"  # Vermelho — teto de Prazeres excedido


def calcular_rateio_sobra(
    receitas: float,
    despesas: float,
    pct_investimento: float = 50.0,
    protecao_fluxo: dict | None = None,
    travar_pelo_teto_seguro: bool = True,
    potes: list[dict] | None = None,
    piso_custos_fixos: float = 1150.0,
    potes_liberados: set[int] | None = None,
    gastos_mes_anterior: dict | None = None,
    media_3m_dia_a_dia: float = 0.0,
    dia_a_dia_teto_manual: float | None = None,
    modos_potes: dict | None = None,
    eh_mes_fechado: bool = False,
    plano_ondas: dict | None = None,
) -> dict:
    """
    Calcula a Sobra do Mês, a divisão dinâmica entre Liberdade e Prazeres,
    e a Blindagem pelo Pior Dia (Teto Seguro).
    Quando `potes` é informado, usa o Novo Motor Dinâmico dos 6 Potes.
    """
    rec = round(float(receitas or 0.0), 2)
    desp = round(float(despesas or 0.0), 2)
    pct_inv = round(max(0.0, min(100.0, float(pct_investimento if pct_investimento is not None else 50.0))), 1)
    pct_livre = round(100.0 - pct_inv, 1)

    if potes and isinstance(potes, list) and len(potes) >= 1:
        resultado_unif = calcular_arquitetura_unificada_potes(
            receitas=rec,
            potes=potes,
            piso_custos_fixos=piso_custos_fixos,
            slider_pct_investimento=pct_inv,
            protecao_fluxo=protecao_fluxo,
            travar_pelo_teto_seguro=travar_pelo_teto_seguro,
            potes_liberados=potes_liberados,
            gastos_mes_anterior=gastos_mes_anterior,
            media_3m_dia_a_dia=media_3m_dia_a_dia,
            dia_a_dia_teto_manual=dia_a_dia_teto_manual,
            modos_potes=modos_potes,
            eh_mes_fechado=eh_mes_fechado,
            plano_ondas=plano_ondas,
        )
        cl = resultado_unif["caixa_livre"]
        b = resultado_unif["blindagem"]
        sobra_livre = cl["sobra_livre_disponivel"]
        sobra_proj = cl["sobra_livre_projetada"]
        sobra_mes = cl.get("sobra_mes", cl["teto_orcamento"])

        em_deficit_real = (rec - desp) < -0.005 and sobra_livre <= 0.005
        tem_sobra_real = (sobra_livre > 0.005) or (not eh_mes_fechado and sobra_mes > 0.005 and not em_deficit_real)

        return {
            "receitas": rec,
            "despesas": desp,
            "sobra": sobra_livre,
            "sobra_mes": sobra_mes,
            "sobra_projetada": sobra_proj,
            "teto_caixa_livre": cl["teto_orcamento"],
            "pct_caixa_livre": cl["pct_orcamento"],
            "tem_sobra": tem_sobra_real,
            "zerada": abs(sobra_mes) < 0.005 and abs(sobra_livre) < 0.005 and not em_deficit_real,
            "em_deficit": em_deficit_real,
            "deficit": round(abs(rec - desp), 2) if (rec - desp) < -0.005 else 0.0,
            "pct_investimento": pct_inv,
            "pct_livre": pct_livre,
            "valor_investimento": cl["liberdade_disponivel_hoje"],
            "valor_livre_culpa": cl["prazeres_disponivel_hoje"],
            "valor_investimento_projetado": cl["liberdade_restante_projetado"],
            "valor_livre_projetado": cl["prazeres_restante_projetado"],
            "teto_investimento": cl["liberdade_teto"],
            "teto_livre_culpa": cl["prazeres_teto"],
            "gasto_investimento": cl["liberdade_gasto"],
            "gasto_livre_culpa": cl["prazeres_gasto"],
            "prazeres_excedido": cl.get("prazeres_excedido", 0.0),
            "prazeres_gasto_mes_anterior": cl.get("prazeres_gasto_mes_anterior", 0.0),
            "dia_a_dia_base_anterior": cl.get("dia_a_dia_base_anterior", 0.0),
            "nome_investimento": cl.get("liberdade_nome", "Liberdade"),
            "nome_livre_culpa": cl.get("prazeres_nome", "Prazeres"),
            "retido_outros_potes": resultado_unif["retido_outros_potes"],
            "menor_saldo_futuro": b["menor_saldo_futuro"],
            "teto_seguro_gasto": b["teto_seguro_gasto"],
            "sobra_falsa_travada": b["sobra_falsa_travada"],
            "valor_aguardando_blindagem": b.get("valor_aguardando_blindagem", b["sobra_falsa_travada"]),
            "tem_armadilha_fluxo": b["tem_armadilha_fluxo"],
            "fica_negativo_no_meio": b["fica_negativo_no_meio"],
            "data_gargalo": b["data_gargalo"],
            "proxima_entrada_data": b["proxima_entrada_data"],
            "proxima_entrada_valor": b["proxima_entrada_valor"],
            "travar_pelo_teto_seguro": bool(travar_pelo_teto_seguro),
            "potes_atualizados": resultado_unif["potes"],
            "soma_percentuais": resultado_unif["soma_percentuais"],
            "eh_mes_fechado": resultado_unif.get("eh_mes_fechado", False),
            "arquitetura_unificada": True,
        }

    # Fallback de compatibilidade (cálculo simples sobre rec - desp sem potes)
    sobra = round(rec - desp, 2)
    if sobra > 0:
        val_inv_proj = round(sobra * (pct_inv / 100.0), 2)
        val_livre_proj = round(sobra - val_inv_proj, 2)
        deficit = 0.0
    else:
        val_inv_proj = 0.0
        val_livre_proj = 0.0
        deficit = round(abs(sobra), 2) if sobra < 0 else 0.0

    pf = protecao_fluxo if isinstance(protecao_fluxo, dict) else {}
    tem_dados_pf = bool(pf and ("teto_seguro_gasto" in pf or "menor_saldo_futuro" in pf))
    menor_saldo_futuro = round(float(pf.get("menor_saldo_futuro", sobra) or 0.0), 2) if tem_dados_pf else sobra
    data_gargalo = pf.get("data_gargalo") if tem_dados_pf else None
    prox_entrada_dt = pf.get("proxima_entrada_data") if tem_dados_pf else None
    prox_entrada_val = round(float(pf.get("proxima_entrada_valor", 0.0) or 0.0), 2) if tem_dados_pf else 0.0

    res_teto = calcular_teto_seguro_gastavel(
        sobra_projetada=max(0.0, sobra),
        menor_saldo_futuro=menor_saldo_futuro,
        pct_investimento=pct_inv,
        travar_pelo_pior_dia=travar_pelo_teto_seguro,
    )
    teto_seguro = res_teto["teto_seguro_gasto"]
    sobra_falsa = res_teto["sobra_falsa_travada"]
    tem_armadilha = res_teto["tem_armadilha_fluxo"]
    fica_negativo_meio = res_teto["fica_negativo_no_meio"]

    val_inv_efetivo = val_inv_proj
    val_livre_efetivo = teto_seguro
    aguardando_blind = round(max(0.0, val_livre_proj - val_livre_efetivo), 2)

    return {
        "receitas": rec,
        "despesas": desp,
        "sobra": sobra,
        "sobra_mes": max(0.0, sobra),
        "sobra_projetada": sobra,
        "teto_caixa_livre": max(0.0, sobra),
        "pct_caixa_livre": round((sobra / rec * 100.0), 2) if rec > 0 else 0.0,
        "tem_sobra": sobra > 0,
        "zerada": abs(sobra) < 0.005,
        "em_deficit": sobra < -0.005,
        "deficit": deficit,
        "pct_investimento": pct_inv,
        "pct_livre": pct_livre,
        "valor_investimento": val_inv_efetivo,
        "valor_livre_culpa": val_livre_efetivo,
        "valor_investimento_projetado": val_inv_proj,
        "valor_livre_projetado": val_livre_proj,
        "valor_investimento_seguro": val_inv_efetivo,
        "valor_livre_seguro": val_livre_efetivo,
        "valor_livre_teto_absoluto": val_livre_efetivo,
        "teto_investimento": val_inv_proj,
        "teto_livre_culpa": val_livre_proj,
        "gasto_investimento": 0.0,
        "gasto_livre_culpa": 0.0,
        "prazeres_excedido": 0.0,
        "prazeres_gasto_mes_anterior": 0.0,
        "dia_a_dia_base_anterior": 0.0,
        "nome_investimento": "Liberdade",
        "nome_livre_culpa": "Prazeres",
        "retido_outros_potes": 0.0,
        "menor_saldo_futuro": menor_saldo_futuro,
        "teto_seguro_gasto": teto_seguro,
        "sobra_falsa_travada": sobra_falsa,
        "valor_aguardando_blindagem": aguardando_blind,
        "tem_armadilha_fluxo": tem_armadilha,
        "fica_negativo_no_meio": fica_negativo_meio,
        "data_gargalo": data_gargalo,
        "proxima_entrada_data": prox_entrada_dt,
        "proxima_entrada_valor": prox_entrada_val,
        "travar_pelo_teto_seguro": bool(travar_pelo_teto_seguro),
        "eh_mes_fechado": False,
        "arquitetura_unificada": False,
    }


def _fmt_pct(pct: float) -> str:
    if abs(pct - round(pct)) < 0.05:
        return f"{int(round(pct))}%"
    return f"{pct:.1f}%".replace(".", ",")


class PainelGestaoSobra:
    """
    Controlador visual e reativo do módulo de Destinação do Caixa Livre
    (Leitura em 3 segundos + GPS de Aportes + Radar de Renda Extra).
    """

    def __init__(
        self,
        page: ft.Page,
        mobile: bool = False,
        on_atualizar_kpi_subtitulo: Callable[[dict, bool], None] | None = None,
        on_lancar_investimento: Callable[..., None] | None = None,
        on_potes_alterados: Callable[[list[dict]], None] | None = None,
    ):
        self.page = page
        self.mobile = mobile
        self.on_atualizar_kpi_subtitulo = on_atualizar_kpi_subtitulo
        self.on_lancar_investimento = on_lancar_investimento
        self.on_potes_alterados = on_potes_alterados

        # Estado financeiro do período
        self.receitas: float = 0.0
        self.despesas: float = 0.0
        self.mes_atual: int | None = None
        self.ano_atual: int | None = None
        self.herdado_mes: bool = False
        self.eh_mes_fechado: bool = False
        self.protecao_fluxo: dict = {}
        self.potes_dados: list[dict] = []
        self.gastos_mes_anterior: dict[int, float] = {}
        self.media_3m_dia_a_dia: float = 0.0
        self.receitas_periodo: list[dict] = []
        self.dias_fluxo: list[dict] = []
        self.acumulados_por_dia: dict[str, dict] = {}
        self.piso_custos_fixos: float = storage.obter_piso_custos_fixos(page, 1150.0)

        # Configurações dinâmicas do mês
        self.pct_investimento: float = storage.obter_percentual_sobra_investimento(page, 50.0)
        self.travar_teto_seguro: bool = storage.obter_trava_teto_seguro_sobra(page, True)
        self.expandido: bool = storage.obter_painel_sobra_expandido(page, False)
        self.dia_a_dia_teto_manual: float | None = None
        self.modos_potes: dict = {}
        self.pct_renda_extra: float | None = storage.obter_pct_renda_extra(page, None)
        self.dias_aporte_preferidos: list[int] = storage.obter_dias_aporte_preferidos(page, [5, 20, 30])
        self.extras_dispensados: set[str] = set()
        self.ultimo_cronograma: dict = {}
        self.ultimas_rendas_extras: list[dict] = []
        self.plano_ondas: dict | None = None

        # ── Cabeçalho limpo (1 linha) ────────────────────────────────────────
        self.txt_equacao = ft.Text(
            "",
            size=11,
            color=T.TEXT_MUTED,
            weight=ft.FontWeight.W_500,
        )
        self.txt_badge_status = ft.Text(
            "Sobra do mês: R$ 0,00",
            size=11,
            weight=ft.FontWeight.BOLD,
            color=COR_INVESTIMENTO,
        )
        self.box_badge_status = ft.Container(
            padding=pad(h=9, v=3),
            border_radius=16,
            bgcolor=T.cor_com_opacidade(COR_INVESTIMENTO, 0.09),
            content=self.txt_badge_status,
        )
        self.txt_badge_mes = ft.Text(
            "",
            size=10.5,
            weight=ft.FontWeight.W_600,
            color=T.TEXT_MUTED,
        )
        self.box_badge_mes = ft.Container(
            visible=False,
            padding=pad(h=8, v=3),
            border_radius=14,
            bgcolor=T.BG,
            border=borda(1, T.BORDER),
            content=self.txt_badge_mes,
        )

        # Switch compacto: Travar pelo Pior Dia (Teto Seguro)
        self.sw_trava_teto = ft.Switch(
            value=self.travar_teto_seguro,
            active_color=COR_BLINDAGEM,
            scale=0.78,
            tooltip="Travar pelo Pior Dia (Teto Seguro): impede gastar hoje dinheiro que fará falta antes da próxima entrada.",
            on_change=self._on_toggle_trava_teto,
        )

        # Linha explicativa clicável do Plano de Ondas (unificada ao Travar pelo Pior Dia)
        self.txt_trava_ondas = ft.Text(
            "",
            size=11.5,
            weight=ft.FontWeight.W_600,
            color=T.PRIMARY,
        )
        self.box_trava_ondas = ft.Container(
            visible=False,
            padding=pad(h=10, v=5),
            border_radius=8,
            bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.08),
            border=borda(1, T.cor_com_opacidade(T.PRIMARY, 0.25)),
            ink=True,
            tooltip="Abrir Plano de Ondas",
            on_click=lambda _: self.page.navigate("/ondas"),
            content=ft.Row(
                spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(expand=True, content=self.txt_trava_ondas),
                ],
            ),
        )

        # ── Aviso compacto de Blindagem (1 linha discreta só quando ativa) ───
        self.icone_alerta_gargalo = ft.Icon(ft.Icons.SHIELD_ROUNDED, color=COR_BLINDAGEM, size=15)
        self.txt_alerta_gargalo = ft.Text("", size=11.5, color=T.TEXT_PRIMARY, weight=ft.FontWeight.W_500)
        self.box_aviso_blindagem = ft.Container(
            visible=False,
            padding=pad(h=11, v=7),
            border_radius=9,
            bgcolor=T.cor_com_opacidade(COR_BLINDAGEM, 0.08),
            border=borda(1, T.cor_com_opacidade(COR_BLINDAGEM, 0.27)),
            content=ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    self.icone_alerta_gargalo,
                    ft.Container(expand=True, content=self.txt_alerta_gargalo),
                ],
            ),
        )

        # ── Banner de aviso sem sobra / déficit ──────────────────────────────
        self.txt_aviso_sem_sobra = ft.Text("", size=11.5, color=T.WARNING, weight=ft.FontWeight.W_500)
        self.banner_sem_sobra = ft.Container(
            visible=False,
            padding=pad(h=11, v=8),
            border_radius=9,
            bgcolor=T.cor_com_opacidade(T.WARNING, 0.08),
            border=borda(1, T.cor_com_opacidade(T.WARNING, 0.25)),
            content=ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.INFO_OUTLINE_ROUNDED, color=T.WARNING, size=15),
                    ft.Container(expand=True, content=self.txt_aviso_sem_sobra),
                ],
            ),
        )

        # ── Radar de Renda Extra (compacto e dispensável) ────────────────────
        self.col_radar_extra = ft.Column(spacing=6, controls=[])
        self.box_radar_extra = ft.Container(
            visible=False,
            padding=pad(h=12, v=9),
            border_radius=10,
            bgcolor=T.cor_com_opacidade(COR_GARGALO, 0.08),
            border=borda(1, T.cor_com_opacidade(COR_GARGALO, 0.31)),
            content=self.col_radar_extra,
        )

        # ── Card 1: 🎉 Livre para Prazeres Hoje (Pote 4) ──────────────────────
        self.txt_livre_titulo = ft.Text(
            "Prazeres",
            size=13 if mobile else 14,
            weight=ft.FontWeight.BOLD,
            color=T.TEXT_PRIMARY,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
        self.txt_livre_pct = ft.Text(
            _fmt_pct(100.0 - self.pct_investimento),
            size=11,
            weight=ft.FontWeight.BOLD,
            color=COR_LIVRE_CULPA,
        )
        self.txt_livre_valor = ft.Text(
            "R$ 0,00",
            size=22 if mobile else 26,
            weight=ft.FontWeight.BOLD,
            color=COR_LIVRE_CULPA,
        )
        self.txt_badge_livre_status = ft.Text(
            "Livre hoje",
            color=COR_LIVRE_CULPA,
            size=10.5,
            weight=ft.FontWeight.W_600,
        )
        self.badge_livre_status = ft.Container(
            padding=pad(h=8, v=3),
            border_radius=12,
            bgcolor=T.cor_com_opacidade(COR_LIVRE_CULPA, 0.09),
            border=borda(1, T.cor_com_opacidade(COR_LIVRE_CULPA, 0.25)),
            content=self.txt_badge_livre_status,
        )
        self.pb_livre = ft.ProgressBar(
            value=0.0,
            color=COR_LIVRE_CULPA,
            bgcolor=T.cor_com_opacidade(COR_LIVRE_CULPA, 0.13),
            bar_height=7,
            border_radius=6,
        )
        self.txt_livre_teto_info = ft.Text(
            "Teto do mês: R$ 0,00 · Já gasto: R$ 0,00",
            size=11,
            color=T.TEXT_MUTED,
        )
        self.txt_livre_mes_passado = ft.Text(
            "",
            size=10.5,
            color=T.TEXT_MUTED,
            visible=False,
        )
        self.txt_livre_dica = ft.Text("", size=10.5, color=T.TEXT_MUTED, visible=False)

        # ── Card 2: 🚀 Meta para Guardar no Mês (Liberdade — Pote 6) ──────────
        self.txt_inv_titulo = ft.Text(
            "Liberdade",
            size=13 if mobile else 14,
            weight=ft.FontWeight.BOLD,
            color=T.TEXT_PRIMARY,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
        self.txt_inv_pct = ft.Text(
            _fmt_pct(self.pct_investimento),
            size=11,
            weight=ft.FontWeight.BOLD,
            color=COR_INVESTIMENTO,
        )
        self.txt_inv_valor = ft.Text(
            "R$ 0,00",
            size=22 if mobile else 26,
            weight=ft.FontWeight.BOLD,
            color=COR_INVESTIMENTO,
        )
        self.pb_inv = ft.ProgressBar(
            value=0.0,
            color=COR_INVESTIMENTO,
            bgcolor=T.cor_com_opacidade(COR_INVESTIMENTO, 0.13),
            bar_height=7,
            border_radius=6,
        )
        self.txt_inv_teto_info = ft.Text(
            "Meta do mês: R$ 0,00 · Já guardado: R$ 0,00",
            size=11,
            color=T.TEXT_MUTED,
        )
        self.txt_inv_dica = ft.Text("", size=10.5, color=T.TEXT_MUTED, visible=False)
        self.btn_guardar_inv = ft.Container(
            padding=pad(h=10, v=6),
            border_radius=8,
            bgcolor=T.cor_com_opacidade(COR_INVESTIMENTO, 0.12),
            border=borda(1, T.cor_com_opacidade(COR_INVESTIMENTO, 0.33)),
            ink=True,
            on_click=self._acao_lancar_investimento,
            tooltip="Registrar aporte em Liberdade",
            content=ft.Row(
                spacing=5,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.SAVINGS_ROUNDED, color=COR_INVESTIMENTO, size=14),
                    ft.Text("Separar", color=COR_INVESTIMENTO, size=11.5, weight=ft.FontWeight.W_700),
                ],
            ),
        )

        # ── GPS de Aportes (inline dentro do card Liberdade) ─────────────────
        self.col_gps_parcelas = ft.Column(spacing=5, controls=[])
        self.txt_gps_nota = ft.Text("", size=10, color=COR_BLINDAGEM, visible=False)
        self.box_gps_aportes = ft.Container(
            visible=False,
            padding=pad(h=10, v=8),
            border_radius=9,
            bgcolor=T.SURFACE,
            border=borda(1, T.cor_com_opacidade(COR_INVESTIMENTO, 0.19)),
            content=ft.Column(
                spacing=6,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Row(
                                spacing=5,
                                tight=True,
                                controls=[
                                    ft.Icon(ft.Icons.EVENT_AVAILABLE_ROUNDED, size=14, color=COR_INVESTIMENTO),
                                    ft.Text(
                                        "Melhores dias para guardar",
                                        size=11,
                                        weight=ft.FontWeight.W_600,
                                        color=T.TEXT_PRIMARY,
                                    ),
                                ],
                            ),
                            ft.Container(
                                padding=pad(h=6, v=2),
                                border_radius=6,
                                ink=True,
                                tooltip="Configurar dias preferidos (usados quando o mês ainda não tem receitas lançadas)",
                                on_click=self._abrir_config_dias_preferidos,
                                content=ft.Row(
                                    spacing=3,
                                    tight=True,
                                    controls=[
                                        ft.Icon(ft.Icons.TUNE_ROUNDED, size=12, color=T.TEXT_MUTED),
                                        ft.Text("Dias", size=10, color=T.TEXT_MUTED),
                                    ],
                                ),
                            ),
                        ],
                    ),
                    self.col_gps_parcelas,
                    self.txt_gps_nota,
                ],
            ),
        )

        # ── Controles do Slider '% Guardar' (compacto e instantâneo) ─────────
        self.txt_titulo_slider = ft.Text(
            "% Guardar da sobra",
            size=12,
            weight=ft.FontWeight.W_600,
            color=T.TEXT_PRIMARY,
        )
        self.txt_pct_destaque = ft.Text(
            _fmt_pct(self.pct_investimento),
            size=13,
            weight=ft.FontWeight.BOLD,
            color=COR_INVESTIMENTO,
        )
        self.tf_pct = ft.TextField(
            value=str(int(round(self.pct_investimento))),
            suffix=ft.Text("%", color=T.TEXT_MUTED, size=11.5),
            width=72 if mobile else 80,
            height=34,
            text_size=12.5,
            text_align=ft.TextAlign.RIGHT,
            keyboard_type=ft.KeyboardType.NUMBER,
            content_padding=pad(h=8, v=4),
            bgcolor=T.BG,
            border_color=T.BORDER,
            focused_border_color=COR_INVESTIMENTO,
            border_radius=8,
            on_submit=self._on_input_pct_submit,
            on_blur=self._on_input_pct_submit,
        )
        self.slider_pct = ft.Slider(
            min=0,
            max=100,
            divisions=20,
            value=self.pct_investimento,
            active_color=COR_INVESTIMENTO,
            inactive_color=T.cor_com_opacidade(COR_LIVRE_CULPA, 0.27),
            thumb_color=COR_INVESTIMENTO,
            label="{value}% Guardar",
            on_change=self._on_slider_change,
        )
        self.row_chips_atalho = ft.Row(
            spacing=6,
            run_spacing=6,
            wrap=True,
            controls=self._construir_chips_atalho(),
        )

        self.container = self._construir_container()
        self._sincronizar_ui(notificar_kpi=False)

    def _construir_chips_atalho(self) -> list[ft.Control]:
        opcoes = [
            (0.0, "0%"),
            (20.0, "20%"),
            (30.0, "30%"),
            (50.0, "50%"),
            (70.0, "70%"),
            (100.0, "100%"),
        ]
        chips: list[ft.Control] = []
        for val, rotulo in opcoes:
            ativo = abs(self.pct_investimento - val) < 0.5
            chips.append(
                ft.Container(
                    padding=pad(h=9, v=4),
                    border_radius=14,
                    bgcolor=COR_INVESTIMENTO if ativo else T.BG,
                    border=borda(1, COR_INVESTIMENTO if ativo else T.BORDER),
                    ink=True,
                    on_click=lambda _, v=val: self.definir_percentual(v),
                    content=ft.Text(
                        rotulo,
                        size=11,
                        weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_500,
                        color="#FFFFFF" if ativo else T.TEXT_MUTED,
                    ),
                )
            )
        return chips

    def _construir_container(self) -> ft.Container:
        # Card 1 (Esquerda): 🎉 Livre para Prazeres Hoje
        card_livre_culpa = ft.Container(
            col={"xs": 12, "sm": 6},
            padding=pad(all_=14 if self.mobile else 16),
            bgcolor=T.BG,
            border_radius=12,
            border=borda(1.2, T.cor_com_opacidade(COR_LIVRE_CULPA, 0.25)),
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Row(
                                spacing=8,
                                expand=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(
                                        padding=pad(all_=6),
                                        border_radius=8,
                                        bgcolor=T.cor_com_opacidade(COR_LIVRE_CULPA, 0.12),
                                        content=ft.Icon(ft.Icons.CELEBRATION_ROUNDED, color=COR_LIVRE_CULPA, size=17),
                                    ),
                                    ft.Column(
                                        spacing=0,
                                        expand=True,
                                        controls=[
                                            self.txt_livre_titulo,
                                            ft.Text("Livre para gastar hoje", size=10.5, color=T.TEXT_MUTED),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Container(
                                padding=pad(h=8, v=3),
                                border_radius=12,
                                bgcolor=T.cor_com_opacidade(COR_LIVRE_CULPA, 0.09),
                                content=self.txt_livre_pct,
                            ),
                        ],
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        wrap=True,
                        controls=[
                            self.txt_livre_valor,
                            self.badge_livre_status,
                        ],
                    ),
                    self.pb_livre,
                    self.txt_livre_teto_info,
                    self.txt_livre_mes_passado,
                ],
            ),
        )

        # Card 2 (Direita): 🚀 Meta para Guardar no Mês (Liberdade + GPS de Aportes)
        card_investimento = ft.Container(
            col={"xs": 12, "sm": 6},
            padding=pad(all_=14 if self.mobile else 16),
            bgcolor=T.BG,
            border_radius=12,
            border=borda(1.2, T.cor_com_opacidade(COR_INVESTIMENTO, 0.25)),
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Row(
                                spacing=8,
                                expand=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(
                                        padding=pad(all_=6),
                                        border_radius=8,
                                        bgcolor=T.cor_com_opacidade(COR_INVESTIMENTO, 0.12),
                                        content=ft.Icon(ft.Icons.ROCKET_LAUNCH_ROUNDED, color=COR_INVESTIMENTO, size=17),
                                    ),
                                    ft.Column(
                                        spacing=0,
                                        expand=True,
                                        controls=[
                                            self.txt_inv_titulo,
                                            ft.Text("Meta para guardar no mês", size=10.5, color=T.TEXT_MUTED),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Row(
                                spacing=6,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(
                                        padding=pad(h=8, v=3),
                                        border_radius=12,
                                        bgcolor=T.cor_com_opacidade(COR_INVESTIMENTO, 0.09),
                                        content=self.txt_inv_pct,
                                    ),
                                    self.btn_guardar_inv,
                                ],
                            ),
                        ],
                    ),
                    self.txt_inv_valor,
                    self.pb_inv,
                    self.txt_inv_teto_info,
                    self.box_gps_aportes,
                ],
            ),
        )

        # Bloco Slider Compacto (% Guardar)
        bloco_slider = ft.Container(
            padding=pad(h=12, v=9),
            bgcolor=T.BG,
            border_radius=10,
            border=borda(),
            content=ft.Column(
                spacing=4,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Row(
                                spacing=6,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Icon(ft.Icons.TUNE_ROUNDED, color=COR_INVESTIMENTO, size=15),
                                    self.txt_titulo_slider,
                                ],
                            ),
                            self.tf_pct,
                        ],
                    ),
                    self.slider_pct,
                    self.row_chips_atalho,
                ],
            ),
        )

        return ft.Container(
            visible=self.expandido,
            padding=pad(all_=14 if self.mobile else 16),
            bgcolor=T.SURFACE,
            border_radius=14,
            border=borda(1.4, T.cor_com_opacidade(T.PRIMARY, 0.31)),
            animate=ft.Animation(180, ft.AnimationCurve.DECELERATE),
            content=ft.Column(
                spacing=10,
                controls=[
                    # Topo minimalista (1 linha): Título + Sobra + Switch Pior Dia + Recolher
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        wrap=True,
                        spacing=8,
                        controls=[
                            ft.Row(
                                spacing=8,
                                wrap=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Icon(ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED, color=T.PRIMARY, size=18),
                                    ft.Text(
                                        "Caixa Livre",
                                        size=14.5 if self.mobile else 15.5,
                                        weight=ft.FontWeight.BOLD,
                                        color=T.TEXT_PRIMARY,
                                    ),
                                    self.box_badge_status,
                                    self.box_badge_mes,
                                ],
                            ),
                            ft.Row(
                                spacing=4,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Icon(ft.Icons.SHIELD_ROUNDED, size=14, color=COR_BLINDAGEM),
                                    ft.Text(
                                        "Travar pelo Pior Dia",
                                        size=11,
                                        weight=ft.FontWeight.W_600,
                                        color=T.TEXT_PRIMARY,
                                    ),
                                    self.sw_trava_teto,
                                    ft.IconButton(
                                        icon=ft.Icons.KEYBOARD_ARROW_UP_ROUNDED,
                                        icon_size=18,
                                        icon_color=T.TEXT_MUTED,
                                        tooltip="Recolher Caixa Livre",
                                        on_click=lambda _: self.alternar_expansao(),
                                    ),
                                ],
                            ),
                        ],
                    ),
                    # Avisos condicionais (aparecem só quando há algo relevante!)
                    self.box_trava_ondas,
                    self.box_aviso_blindagem,
                    self.banner_sem_sobra,
                    self.box_radar_extra,
                    # Dois Cards Hero (Leitura em 3 segundos: Prazeres Hoje | Meta Guardar + GPS)
                    ft.ResponsiveRow(
                        spacing=12,
                        run_spacing=10,
                        controls=[card_livre_culpa, card_investimento],
                    ),
                    # Slider compacto '% Guardar'
                    bloco_slider,
                ],
            ),
        )

    # ── Interações ───────────────────────────────────────────────────────────
    def _on_toggle_trava_teto(self, e: ft.ControlEvent):
        self.travar_teto_seguro = bool(e.control.value)
        storage.salvar_trava_teto_seguro_sobra_sync(self.page, self.travar_teto_seguro)
        self._sincronizar_ui(notificar_kpi=True)
        try:
            self.page.update()
        except Exception:
            pass

    def _on_slider_change(self, e: ft.ControlEvent):
        try:
            novo_pct = round(float(e.control.value or 0.0), 0)
        except Exception:
            novo_pct = 50.0
        self.definir_percentual(novo_pct, atualizar_slider=False)

    def _on_input_pct_submit(self, e: ft.ControlEvent):
        texto = str(self.tf_pct.value or "").strip().replace(",", ".").replace("%", "").strip()
        try:
            novo_pct = float(texto)
        except Exception:
            novo_pct = self.pct_investimento
        self.definir_percentual(novo_pct, atualizar_slider=True)

    def definir_percentual(self, novo_pct: float, atualizar_slider: bool = True):
        pct_limpo = round(max(0.0, min(100.0, float(novo_pct))), 1)
        self.pct_investimento = pct_limpo
        self.herdado_mes = False
        storage.salvar_percentual_sobra_investimento_sync(
            self.page, pct_limpo, mes=self.mes_atual, ano=self.ano_atual
        )
        if self.mes_atual is not None and self.ano_atual is not None:
            try:
                db.salvar_config_caixa_livre_mes(self.mes_atual, self.ano_atual, pct_limpo)
            except Exception:
                pass

        if atualizar_slider:
            self.slider_pct.value = pct_limpo
        self.tf_pct.value = str(int(round(pct_limpo)))
        self.row_chips_atalho.controls = self._construir_chips_atalho()

        dados = self._sincronizar_ui(notificar_kpi=True)
        if self.on_potes_alterados and "potes_atualizados" in dados:
            self.on_potes_alterados(dados["potes_atualizados"])

        try:
            self.page.update()
        except Exception:
            pass

    def _abrir_config_dias_preferidos(self, _e=None):
        tf_dias = ft.TextField(
            value=", ".join(str(d) for d in self.dias_aporte_preferidos),
            label="Dias preferidos do mês (ex: 5, 20, 30)",
            hint_text="5, 20, 30",
            **T.campo_estilo(),
        )

        def _salvar(_):
            bruto = str(tf_dias.value or "").replace(";", ",").replace(" ", ",")
            dias = [int(p.strip()) for p in bruto.split(",") if p.strip().isdigit() and 1 <= int(p.strip()) <= 31]
            if not dias:
                dias = [5, 20, 30]
            self.dias_aporte_preferidos = storage.salvar_dias_aporte_preferidos_sync(self.page, dias)
            if self.mes_atual and self.ano_atual:
                try:
                    db.salvar_config_dinamica_potes_mes(
                        self.mes_atual, self.ano_atual, dias_aporte_preferidos=self.dias_aporte_preferidos
                    )
                except Exception:
                    pass
            try:
                self.page.pop_dialog()
            except Exception:
                pass
            self._sincronizar_ui(notificar_kpi=False)
            mostrar_feedback(self.page, f"Dias preferidos salvos: {', '.join(map(str, self.dias_aporte_preferidos))}", "sucesso")
            try:
                self.page.update()
            except Exception:
                pass

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=T.SURFACE,
            title=ft.Text("Dias preferidos para guardar", size=15, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
            content=ft.Column(
                tight=True,
                spacing=8,
                width=320,
                controls=[
                    ft.Text(
                        "Usados automaticamente quando o mês ainda não possui receitas lançadas.",
                        size=11.5,
                        color=T.TEXT_MUTED,
                    ),
                    tf_dias,
                ],
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: self.page.pop_dialog()),
                ft.FilledButton(
                    "Salvar",
                    on_click=_salvar,
                    style=ft.ButtonStyle(bgcolor=COR_INVESTIMENTO, color=ft.Colors.WHITE),
                ),
            ],
        )
        try:
            self.page.show_dialog(dlg)
        except Exception:
            pass

    def dispensar_renda_extra(self, receita_id: str):
        """Dispensa uma sugestão de renda extra no mês atual e atualiza a UI imediatamente."""
        rid = str(receita_id or "").strip()
        if not rid:
            return
        self.extras_dispensados = storage.dispensar_renda_extra_sync(
            self.page, rid, mes=self.mes_atual, ano=self.ano_atual
        )
        if self.mes_atual and self.ano_atual:
            try:
                db.salvar_config_dinamica_potes_mes(
                    self.mes_atual, self.ano_atual, extras_dispensados=sorted(self.extras_dispensados)
                )
            except Exception:
                pass
        self._atualizar_radar_renda_extra()
        try:
            self.page.update()
        except Exception:
            pass

    def definir_pct_renda_extra(self, pct: float | None):
        """Alterna o percentual padrão sugerido para rendas extras (ex: 20%, 30%, 50% ou slider atual)."""
        self.pct_renda_extra = None if pct is None else round(max(0.0, min(100.0, float(pct))), 1)
        storage.salvar_pct_renda_extra_sync(self.page, self.pct_renda_extra)
        if self.mes_atual and self.ano_atual and self.pct_renda_extra is not None:
            try:
                db.salvar_config_dinamica_potes_mes(
                    self.mes_atual, self.ano_atual, pct_renda_extra=self.pct_renda_extra
                )
            except Exception:
                pass
        self._atualizar_radar_renda_extra()
        try:
            self.page.update()
        except Exception:
            pass

    def _ciclar_pct_renda_extra(self, _e=None):
        opcoes = [20.0, 30.0, 50.0, None]
        atual = self.pct_renda_extra
        try:
            idx = opcoes.index(atual)
            prox = opcoes[(idx + 1) % len(opcoes)]
        except ValueError:
            prox = 20.0
        self.definir_pct_renda_extra(prox)

    def _acao_lancar_investimento(self, _e=None, valor_override: float | None = None, extra_id: str | None = None):
        if valor_override is not None:
            val_inv = max(0.0, round(float(valor_override), 2))
        else:
            dados = self.obter_dados_atuais()
            val_inv = float(dados.get("valor_investimento", 0.0) or 0.0)
        if self.on_lancar_investimento:
            if extra_id:
                try:
                    self.on_lancar_investimento(val_inv, extra_id=extra_id)
                except TypeError:
                    self.on_lancar_investimento(val_inv)
            else:
                self.on_lancar_investimento(val_inv)

    def atualizar_periodo(
        self,
        receitas: float,
        despesas: float,
        mes: int | None = None,
        ano: int | None = None,
        protecao_fluxo: dict | None = None,
        resumo_potes: dict | None = None,
        piso_custos_fixos: float | None = None,
        dias_fluxo: list[dict] | None = None,
        acumulados_por_dia: dict[str, dict] | None = None,
        plano_ondas: dict | None = None,
        evitar_db: bool = False,
    ):
        """
        Atualiza todos os dados financeiros do período (receitas, despesas, potes, histórico do mês
        anterior, fluxo diário e receitas do mês) com zero requisições redundantes.
        """
        self.receitas = float(receitas or 0.0)
        self.despesas = float(despesas or 0.0)
        if isinstance(plano_ondas, dict):
            self.plano_ondas = plano_ondas
        if isinstance(protecao_fluxo, dict):
            self.protecao_fluxo = protecao_fluxo
        if isinstance(dias_fluxo, list):
            self.dias_fluxo = dias_fluxo
        if isinstance(acumulados_por_dia, dict):
            self.acumulados_por_dia = acumulados_por_dia
        if piso_custos_fixos is not None:
            self.piso_custos_fixos = float(piso_custos_fixos)

        cfg_dinamica_rpc: dict = {}
        if isinstance(resumo_potes, dict):
            self.potes_dados = resumo_potes.get("potes") or []
            self.eh_mes_fechado = bool(resumo_potes.get("eh_mes_fechado", False))
            self.media_3m_dia_a_dia = float(resumo_potes.get("media_3m_dia_a_dia") or 0.0)
            if isinstance(resumo_potes.get("receitas_periodo"), list):
                self.receitas_periodo = resumo_potes.get("receitas_periodo") or []
            raw_ant = resumo_potes.get("gastos_mes_anterior")
            if isinstance(raw_ant, dict):
                self.gastos_mes_anterior = {
                    int(k): float(v or 0.0) for k, v in raw_ant.items() if str(k).isdigit()
                }
            else:
                self.gastos_mes_anterior = {
                    int(p["posicao"]): float(p.get("gasto_mes_anterior") or 0.0)
                    for p in self.potes_dados
                    if isinstance(p, dict) and p.get("posicao")
                }
            if isinstance(resumo_potes.get("config_dinamica"), dict):
                cfg_dinamica_rpc = resumo_potes["config_dinamica"]

        if mes is not None and ano is not None:
            mudou_mes = (int(mes) != self.mes_atual or int(ano) != self.ano_atual)
            self.mes_atual = int(mes)
            self.ano_atual = int(ano)
            pct_storage = storage.obter_percentual_sobra_investimento(
                self.page, 50.0, mes=self.mes_atual, ano=self.ano_atual
            )
            cfg_db = cfg_dinamica_rpc
            if (not evitar_db) and not cfg_db and mudou_mes:
                try:
                    cfg_db = db.obter_config_caixa_livre_mes(self.mes_atual, self.ano_atual) or {}
                except Exception:
                    cfg_db = {}

            if mudou_mes:
                pct_carregado = pct_storage
                if isinstance(cfg_db, dict) and "pct_investimento" in cfg_db:
                    self.herdado_mes = bool(cfg_db.get("personalizado_no_mes", False) is False)
                    if not self.herdado_mes or pct_carregado == 50.0:
                        pct_carregado = float(cfg_db.get("pct_investimento", pct_carregado))
                        storage.salvar_percentual_sobra_investimento_sync(
                            self.page, pct_carregado, mes=self.mes_atual, ano=self.ano_atual
                        )
                self.pct_investimento = round(max(0.0, min(100.0, float(pct_carregado))), 1)
                self.slider_pct.value = self.pct_investimento
                self.tf_pct.value = str(int(round(self.pct_investimento)))
                self.row_chips_atalho.controls = self._construir_chips_atalho()
            else:
                pct_sync = round(max(0.0, min(100.0, float(pct_storage))), 1)
                if abs(pct_sync - self.pct_investimento) > 0.05:
                    self.pct_investimento = pct_sync
                    self.slider_pct.value = self.pct_investimento
                    self.tf_pct.value = str(int(round(self.pct_investimento)))
                    self.row_chips_atalho.controls = self._construir_chips_atalho()

            # Sincroniza overrides dinâmicos (storage + banco)
            dia_local = storage.obter_dia_a_dia_teto_manual(self.page, self.mes_atual, self.ano_atual)
            if dia_local is None and isinstance(cfg_db, dict) and cfg_db.get("dia_a_dia_teto_manual") is not None:
                dia_local = float(cfg_db["dia_a_dia_teto_manual"])
                storage.salvar_dia_a_dia_teto_manual_sync(self.page, dia_local, self.mes_atual, self.ano_atual)
            self.dia_a_dia_teto_manual = dia_local

            modos_local = storage.obter_modos_potes_mes(self.page, self.mes_atual, self.ano_atual)
            if not modos_local and isinstance(cfg_db, dict) and isinstance(cfg_db.get("modos_potes"), dict) and cfg_db["modos_potes"]:
                modos_local = dict(cfg_db["modos_potes"])
                storage.salvar_modos_potes_mes_sync(self.page, modos_local, self.mes_atual, self.ano_atual)
            self.modos_potes = modos_local

            if isinstance(cfg_db, dict):
                if cfg_db.get("pct_renda_extra") is not None and self.pct_renda_extra is None:
                    self.pct_renda_extra = float(cfg_db["pct_renda_extra"])
                if isinstance(cfg_db.get("dias_aporte_preferidos"), list) and cfg_db["dias_aporte_preferidos"]:
                    self.dias_aporte_preferidos = [int(x) for x in cfg_db["dias_aporte_preferidos"]]

            disp_local = storage.obter_extras_dispensados(self.page, self.mes_atual, self.ano_atual)
            disp_db = set(str(x) for x in (cfg_db.get("extras_dispensados") or []) if str(x).strip()) if isinstance(cfg_db, dict) else set()
            self.extras_dispensados = disp_local | disp_db

        dados = self._sincronizar_ui(notificar_kpi=True)
        if self.on_potes_alterados and "potes_atualizados" in dados:
            self.on_potes_alterados(dados["potes_atualizados"])

    def atualizar_teto_dia_a_dia(self, valor_manual: float | None):
        """Aplica ajuste rápido no teto de Dia a Dia (ou None para voltar à base do mês anterior)."""
        self.dia_a_dia_teto_manual = None if valor_manual is None else round(max(0.0, float(valor_manual)), 2)
        storage.salvar_dia_a_dia_teto_manual_sync(
            self.page, self.dia_a_dia_teto_manual, mes=self.mes_atual, ano=self.ano_atual
        )
        if self.mes_atual and self.ano_atual:
            try:
                db.salvar_config_dinamica_potes_mes(
                    self.mes_atual,
                    self.ano_atual,
                    dia_a_dia_teto_manual=self.dia_a_dia_teto_manual,
                    limpar_dia_a_dia_manual=(self.dia_a_dia_teto_manual is None),
                )
            except Exception:
                pass
        dados = self._sincronizar_ui(notificar_kpi=True)
        if self.on_potes_alterados and "potes_atualizados" in dados:
            self.on_potes_alterados(dados["potes_atualizados"])
        try:
            self.page.update()
        except Exception:
            pass
        return dados

    def alternar_expansao(self, forcar: bool | None = None):
        if forcar is None:
            self.expandido = not self.expandido
        else:
            self.expandido = bool(forcar)
        self.container.visible = self.expandido
        storage.salvar_painel_sobra_expandido_sync(self.page, self.expandido)
        dados = self.obter_dados_atuais()
        if self.on_atualizar_kpi_subtitulo:
            self.on_atualizar_kpi_subtitulo(dados, self.expandido)
        try:
            self.page.update()
        except Exception:
            pass

    def obter_dados_atuais(self) -> dict:
        return calcular_rateio_sobra(
            receitas=self.receitas,
            despesas=self.despesas,
            pct_investimento=self.pct_investimento,
            protecao_fluxo=self.protecao_fluxo,
            travar_pelo_teto_seguro=self.travar_teto_seguro,
            potes=self.potes_dados,
            piso_custos_fixos=self.piso_custos_fixos,
            potes_liberados=storage.obter_potes_liberados(self.page, self.mes_atual, self.ano_atual),
            gastos_mes_anterior=self.gastos_mes_anterior,
            media_3m_dia_a_dia=self.media_3m_dia_a_dia,
            dia_a_dia_teto_manual=self.dia_a_dia_teto_manual,
            modos_potes=self.modos_potes,
            eh_mes_fechado=self.eh_mes_fechado,
            plano_ondas=self.plano_ondas,
        )

    def alternar_liberacao_pote(self, posicao: int, liberar: bool):
        storage.salvar_pote_liberado_sync(
            self.page, posicao, liberar, mes=self.mes_atual, ano=self.ano_atual
        )
        dados = self._sincronizar_ui(notificar_kpi=True)
        if self.on_potes_alterados and "potes_atualizados" in dados:
            self.on_potes_alterados(dados["potes_atualizados"])
        try:
            self.page.update()
        except Exception:
            pass
        return dados

    def _atualizar_gps_aportes(self, falta_guardar: float):
        cron = calcular_cronograma_aportes(
            falta_guardar=falta_guardar,
            receitas_periodo=self.receitas_periodo,
            dias_fluxo=self.dias_fluxo,
            acumulados_por_dia=self.acumulados_por_dia,
            mes=self.mes_atual,
            ano=self.ano_atual,
            dias_preferidos=self.dias_aporte_preferidos,
        )
        self.ultimo_cronograma = cron
        parcelas = cron.get("parcelas") or []
        if not parcelas or cron.get("meta_batida"):
            self.box_gps_aportes.visible = False
            self.col_gps_parcelas.controls = []
            self.txt_gps_nota.visible = False
            return

        linhas_gps: list[ft.Control] = []
        for p in parcelas:
            val_p = float(p["valor"])
            dt_curta = p["data_curta"]
            desc_orig = p.get("descricao_origem") or "Entrada"
            linhas_gps.append(
                ft.Container(
                    padding=pad(h=8, v=5),
                    border_radius=7,
                    bgcolor=T.BG,
                    border=borda(1, T.cor_com_opacidade(COR_INVESTIMENTO, 0.16)),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Row(
                                spacing=6,
                                expand=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(
                                        padding=pad(h=6, v=2),
                                        border_radius=6,
                                        bgcolor=T.cor_com_opacidade(COR_INVESTIMENTO, 0.10),
                                        content=ft.Text(dt_curta, size=10.5, weight=ft.FontWeight.BOLD, color=COR_INVESTIMENTO),
                                    ),
                                    ft.Text(
                                        formatar_moeda(val_p),
                                        size=12,
                                        weight=ft.FontWeight.BOLD,
                                        color=T.TEXT_PRIMARY,
                                    ),
                                    ft.Text(
                                        desc_orig,
                                        size=10,
                                        color=T.TEXT_MUTED,
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                        expand=True,
                                    ),
                                ],
                            ),
                            ft.Container(
                                padding=pad(h=8, v=3),
                                border_radius=6,
                                bgcolor=T.cor_com_opacidade(COR_INVESTIMENTO, 0.13),
                                ink=True,
                                tooltip=f"Separar {formatar_moeda(val_p)} em Liberdade",
                                on_click=lambda _, v=val_p: self._acao_lancar_investimento(valor_override=v),
                                content=ft.Text("Separar", size=10.5, weight=ft.FontWeight.W_700, color=COR_INVESTIMENTO),
                            ),
                        ],
                    ),
                )
            )
        self.col_gps_parcelas.controls = linhas_gps
        if cron.get("valor_sem_folga_fluxo", 0) > 0.005:
            self.txt_gps_nota.value = (
                f"🛡️ {formatar_moeda(cron['valor_sem_folga_fluxo'])} aguarda folga de fluxo para não negativar."
            )
            self.txt_gps_nota.color = COR_GARGALO
            self.txt_gps_nota.visible = True
        elif cron.get("deslocado_por_fluxo"):
            self.txt_gps_nota.value = "🛡️ Datas ajustadas automaticamente para não negativar seu caixa."
            self.txt_gps_nota.color = COR_BLINDAGEM
            self.txt_gps_nota.visible = True
        elif cron.get("origem") == "dias_preferidos":
            self.txt_gps_nota.value = "Usando seus dias preferidos (mês sem receitas lançadas)."
            self.txt_gps_nota.color = T.TEXT_MUTED
            self.txt_gps_nota.visible = True
        else:
            self.txt_gps_nota.visible = False
        self.box_gps_aportes.visible = True

    def _atualizar_radar_renda_extra(self):
        pct_eff = self.pct_renda_extra if self.pct_renda_extra is not None else (
            self.pct_investimento if self.pct_investimento > 0 else 20.0
        )
        extras = detectar_rendas_extras(
            self.receitas_periodo,
            pct_sugestao=pct_eff,
            ids_dispensados=self.extras_dispensados,
        )
        self.ultimas_rendas_extras = extras
        if not extras or self.eh_mes_fechado:
            self.box_radar_extra.visible = False
            self.col_radar_extra.controls = []
            return

        # Mostra até 2 sugestões mais recentes para manter leitura ultra-limpa
        itens_ui: list[ft.Control] = []
        for ex in extras[:2]:
            val_ex = float(ex["valor"])
            val_sug = float(ex["valor_sugerido"])
            dt_c = ex["data_curta"]
            desc = ex["descricao"]
            rid = ex["id"]
            pct_label = _fmt_pct(float(ex["pct_sugestao"]))
            itens_ui.append(
                ft.Column(
                    spacing=6,
                    controls=[
                        ft.Row(
                            spacing=6,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(ft.Icons.BOLT_ROUNDED, size=16, color=COR_GARGALO),
                                ft.Text(
                                    f"Entrou {formatar_moeda(val_ex)} extra em {dt_c} ({desc}) — "
                                    f"sugestão: guarde {formatar_moeda(val_sug)} ({pct_label}) em Liberdade.",
                                    size=11.5,
                                    color=T.TEXT_PRIMARY,
                                    weight=ft.FontWeight.W_500,
                                    expand=True,
                                ),
                            ],
                        ),
                        ft.Row(
                            spacing=6,
                            run_spacing=6,
                            wrap=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Container(
                                    padding=pad(h=7, v=4),
                                    border_radius=7,
                                    bgcolor=T.BG,
                                    border=borda(1, T.BORDER),
                                    ink=True,
                                    tooltip="Alterar % sugerida para renda extra (20% / 30% / 50% / Slider)",
                                    on_click=self._ciclar_pct_renda_extra,
                                    content=ft.Text(pct_label, size=10.5, color=T.TEXT_MUTED, weight=ft.FontWeight.BOLD),
                                ),
                                ft.Container(
                                    padding=pad(h=10, v=5),
                                    border_radius=8,
                                    bgcolor=COR_INVESTIMENTO,
                                    ink=True,
                                    on_click=lambda _, v=val_sug, r_id=rid: self._acao_lancar_investimento(
                                        valor_override=v, extra_id=r_id
                                    ),
                                    content=ft.Text(
                                        f"Guardar {formatar_moeda(val_sug)}",
                                        size=11,
                                        weight=ft.FontWeight.BOLD,
                                        color="#FFFFFF",
                                    ),
                                ),
                                ft.Container(
                                    padding=pad(h=8, v=5),
                                    border_radius=8,
                                    bgcolor=T.BG,
                                    border=borda(1, T.BORDER),
                                    ink=True,
                                    on_click=lambda _, r_id=rid: self.dispensar_renda_extra(r_id),
                                    content=ft.Text("Dispensar", size=11, color=T.TEXT_MUTED, weight=ft.FontWeight.W_500),
                                ),
                            ],
                        ),
                    ],
                )
            )
        self.col_radar_extra.controls = itens_ui
        self.box_radar_extra.visible = True

    def _sincronizar_ui(self, notificar_kpi: bool = True) -> dict:
        dados = self.obter_dados_atuais()
        rec = dados["receitas"]
        desp = dados["despesas"]
        sobra_mes = dados.get("sobra_mes", dados.get("teto_caixa_livre", 0.0))
        pct_inv = dados["pct_investimento"]
        pct_livre = dados["pct_livre"]

        val_inv = dados["valor_investimento"]
        val_livre = dados["valor_livre_culpa"]
        teto_inv = dados.get("teto_investimento", val_inv)
        teto_livre = dados.get("teto_livre_culpa", val_livre)
        gasto_inv = dados.get("gasto_investimento", 0.0)
        gasto_livre = dados.get("gasto_livre_culpa", 0.0)
        prazeres_excedido = float(dados.get("prazeres_excedido", 0.0) or 0.0)
        prazeres_ant = float(dados.get("prazeres_gasto_mes_anterior", 0.0) or 0.0)
        retido_outros = dados.get("retido_outros_potes", 0.0)
        teto_caixa = dados.get("teto_caixa_livre", sobra_mes)

        nm_inv = dados.get("nome_investimento") or "Liberdade"
        nm_livre = dados.get("nome_livre_culpa") or "Prazeres"
        self.txt_inv_titulo.value = nm_inv
        self.txt_livre_titulo.value = nm_livre

        aguardando_blind = float(dados.get("valor_aguardando_blindagem", 0.0) or 0.0)
        menor_saldo = dados["menor_saldo_futuro"]
        fica_negativo = dados["fica_negativo_no_meio"]
        dt_gargalo = dados.get("data_gargalo")
        prox_dt = dados.get("proxima_entrada_data")
        prox_val = dados.get("proxima_entrada_valor", 0.0)

        # Mês tag
        if self.mes_atual and self.ano_atual:
            nm = MESES_NOMES[self.mes_atual - 1][:3] if 1 <= self.mes_atual <= 12 else str(self.mes_atual)
            self.txt_badge_mes.value = f"{nm}/{self.ano_atual}"
            self.box_badge_mes.visible = True
        else:
            self.box_badge_mes.visible = False

        # Equação mantida em memória (compatibilidade)
        self.txt_equacao.value = (
            f"Sobra do mês: {formatar_moeda(teto_caixa)} · "
            f"{nm_livre}: {formatar_moeda(val_livre)} · {nm_inv}: {formatar_moeda(val_inv)}"
        )

        # Badge de Sobra do Mês no cabeçalho
        if sobra_mes > 0.005:
            self.txt_badge_status.value = f"Sobra do mês: {formatar_moeda(sobra_mes)}"
            self.txt_badge_status.color = COR_INVESTIMENTO
            self.box_badge_status.bgcolor = T.cor_com_opacidade(COR_INVESTIMENTO, 0.09)
            self.banner_sem_sobra.visible = False
        elif dados["em_deficit"]:
            self.txt_badge_status.value = f"Déficit: {formatar_moeda(rec - desp)}"
            self.txt_badge_status.color = T.DESPESA
            self.box_badge_status.bgcolor = T.cor_com_opacidade(T.DESPESA, 0.09)
            self.txt_aviso_sem_sobra.value = (
                f"Compromissos superam as receitas em {formatar_moeda(dados['deficit'])}. "
                "Caixa Livre zerado até novas entradas."
            )
            self.banner_sem_sobra.visible = True
        else:
            self.txt_badge_status.value = "Sobra: R$ 0,00"
            self.txt_badge_status.color = T.TEXT_MUTED
            self.box_badge_status.bgcolor = T.cor_com_opacidade(T.TEXT_MUTED, 0.09)
            self.txt_aviso_sem_sobra.value = "Sem sobra disponível no período."
            self.banner_sem_sobra.visible = True

        # 🛡️ Aviso de Blindagem (Compacto: apenas 1 linha discreta quando houver trava)
        dt_g_br = formatar_data_br(dt_gargalo) if dt_gargalo else "—"
        if self.travar_teto_seguro and (aguardando_blind > 0.005 or fica_negativo):
            if fica_negativo:
                self.icone_alerta_gargalo.name = ft.Icons.WARNING_AMBER_ROUNDED
                self.icone_alerta_gargalo.color = T.DESPESA
                self.box_aviso_blindagem.bgcolor = T.cor_com_opacidade(T.DESPESA, 0.08)
                self.box_aviso_blindagem.border = borda(1, T.cor_com_opacidade(T.DESPESA, 0.27))
                self.txt_alerta_gargalo.value = (
                    f"Blindagem ativa: saldo previsto de {formatar_moeda(menor_saldo)} em {dt_g_br}. "
                    f"Prazeres hoje travado em R$ 0,00."
                )
            else:
                self.icone_alerta_gargalo.name = ft.Icons.SHIELD_ROUNDED
                self.icone_alerta_gargalo.color = COR_BLINDAGEM
                self.box_aviso_blindagem.bgcolor = T.cor_com_opacidade(COR_BLINDAGEM, 0.08)
                self.box_aviso_blindagem.border = borda(1, T.cor_com_opacidade(COR_BLINDAGEM, 0.27))
                prox_txt = (
                    f" entrada de {formatar_moeda(prox_val)} em {formatar_data_br(prox_dt)}"
                    if prox_dt and prox_val > 0
                    else f" passar {dt_g_br}"
                )
                self.txt_alerta_gargalo.value = (
                    f"Blindagem pelo Pior Dia ({dt_g_br}): {formatar_moeda(aguardando_blind)} "
                    f"de {nm_livre} aguarda{prox_txt}."
                )
            self.box_aviso_blindagem.visible = True
        else:
            self.box_aviso_blindagem.visible = False

        # Percentuais
        self.txt_pct_destaque.value = _fmt_pct(pct_inv)
        self.txt_inv_pct.value = _fmt_pct(pct_inv)
        self.txt_livre_pct.value = _fmt_pct(pct_livre)

        # Card Prazeres (Esquerda)
        if prazeres_excedido > 0.005:
            self.txt_livre_valor.value = "R$ 0,00"
            self.txt_livre_valor.color = COR_EXCEDIDO
            self.txt_badge_livre_status.value = f"{formatar_moeda(prazeres_excedido)} acima do limite"
            self.txt_badge_livre_status.color = COR_EXCEDIDO
            self.badge_livre_status.bgcolor = T.cor_com_opacidade(COR_EXCEDIDO, 0.09)
            self.badge_livre_status.border = borda(1, T.cor_com_opacidade(COR_EXCEDIDO, 0.33))
            self.pb_livre.color = COR_EXCEDIDO
            self.pb_livre.value = 1.0
        else:
            self.txt_livre_valor.value = formatar_moeda(val_livre)
            self.txt_livre_valor.color = COR_BLINDAGEM if (aguardando_blind > 0.005 and self.travar_teto_seguro) else COR_LIVRE_CULPA
            if aguardando_blind > 0.005 and self.travar_teto_seguro:
                self.txt_badge_livre_status.value = "🛡️ Blindado"
                self.txt_badge_livre_status.color = COR_BLINDAGEM
                self.badge_livre_status.bgcolor = T.cor_com_opacidade(COR_BLINDAGEM, 0.09)
                self.badge_livre_status.border = borda(1, T.cor_com_opacidade(COR_BLINDAGEM, 0.27))
            else:
                self.txt_badge_livre_status.value = "Livre sem culpa"
                self.txt_badge_livre_status.color = COR_LIVRE_CULPA
                self.badge_livre_status.bgcolor = T.cor_com_opacidade(COR_LIVRE_CULPA, 0.09)
                self.badge_livre_status.border = borda(1, T.cor_com_opacidade(COR_LIVRE_CULPA, 0.25))
            self.pb_livre.color = COR_LIVRE_CULPA
            self.pb_livre.value = max(0.0, min(1.0, (gasto_livre / teto_livre) if teto_livre > 0 else 0.0))

        self.txt_livre_teto_info.value = f"Teto do mês: {formatar_moeda(teto_livre)} · Já gasto: {formatar_moeda(gasto_livre)}"
        if prazeres_ant > 0.005:
            self.txt_livre_mes_passado.value = f"Mês passado: {formatar_moeda(prazeres_ant)}"
            self.txt_livre_mes_passado.visible = True
        else:
            self.txt_livre_mes_passado.visible = False

        # Card Liberdade (Direita)
        if teto_inv > 0 and val_inv <= 0.005:
            self.txt_inv_valor.value = "Meta batida! 🎉"
        else:
            self.txt_inv_valor.value = formatar_moeda(val_inv)
        self.txt_inv_teto_info.value = f"Teto do mês: {formatar_moeda(teto_inv)} · Já guardado: {formatar_moeda(gasto_inv)}"
        self.pb_inv.value = max(0.0, min(1.0, (gasto_inv / teto_inv) if teto_inv > 0 else 0.0))

        # Atualiza GPS de Aportes e Radar de Renda Extra
        self._atualizar_gps_aportes(val_inv)
        self._atualizar_radar_renda_extra()

        # Linha explicativa clicável do Plano de Ondas
        resumo_ondas = (
            self.plano_ondas.get("resumo")
            if isinstance(self.plano_ondas, dict) and isinstance(self.plano_ondas.get("resumo"), dict)
            else {}
        )
        txt_ondas = str(resumo_ondas.get("texto_trava_caixa_livre") or "").strip()
        if txt_ondas:
            tk_s = T.obter_tokens_tema(self.page)
            ret_hoje = float(resumo_ondas.get("retido_proximas_ondas_hoje", 0.0) or 0.0)
            cor_base = tk_s["WARNING"] if ret_hoje > 0.005 else tk_s["PRIMARY"]
            self.txt_trava_ondas.value = txt_ondas
            self.txt_trava_ondas.color = tk_s["ON_SECONDARY_CONTAINER"] if ret_hoje > 0.005 else tk_s["ON_PRIMARY_CONTAINER"]
            self.box_trava_ondas.bgcolor = tk_s["SECONDARY_CONTAINER"] if ret_hoje > 0.005 else tk_s["PRIMARY_CONTAINER"]
            self.box_trava_ondas.border = borda(1, T.cor_com_opacidade(cor_base, 0.30))
            self.box_trava_ondas.visible = True
        else:
            self.box_trava_ondas.visible = False

        if notificar_kpi and self.on_atualizar_kpi_subtitulo:
            self.on_atualizar_kpi_subtitulo(dados, self.expandido)

        return dados
