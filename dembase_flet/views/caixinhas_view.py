"""
=============================================================================
DemBase v3 — views/caixinhas_view.py  (Flet 1.0.1)
Módulo DemBoxes (Provisões do Mês & Quitação de Dívidas / Acumulação).
- Dois Modos Operacionais Inteligentes na Mesma Tela:
  1) 📦 Provisão do Mês (Consumo Mensal — Ex: Moto, Aluguel, Mercado):
     Controla teto mensal, % restante e ritmo diário seguro (R$ / dia).
  2) 🎯 Quitar Dívida / Juntar (Acumulação Contínua — Ex: Dívida com a Chefe, Acordo):
     Saldo cumulativo que atravessa os meses sem zerar na virada do mês.
     Destaca Quanto Já Guardei vs. Valor Total da Dívida, Quanto Falta Guardar
     (barra de conquista de 0% a 100%), e botões + Guardar Dinheiro e ✓ Pagar / Abater Dívida.
- Raio-X ao Clicar no Card:
  Abre visão detalhada com todo o histórico cronológico de depósitos (+ Guardado)
  e saídas (✓ Abatimentos / Gastos), evolução e saldo na ponta do lápis.
- Modal de Criação 1-Clique (Zero Dropdowns):
  Seletor de propósito no topo, sugestões inteligentes, pílulas para os 6 Potes,
  Perfil Familiar, Conta Bancária, Ícone e Cor em 1 toque.
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from calendar import monthrange
import flet as ft
from core import nav_guard
from core import auth_flow
from core.loading import PLACEHOLDER_CARREGANDO, finalizar_placeholders

from core import theme as T
from core.theme import pad, borda, mostrar_feedback, abrir_dialogo, fechar_dialogo
from core.theme_tokens import cor_pote_adaptativa, estilo_badge_adaptativo
from core.constants import formatar_moeda, parse_moeda_br, criar_handler_moeda
from core.periodo import obter_estado_periodo_atual
from core.responsive import is_mobile
from views.shell_view import criar_shell, ROTA_CAIXINHAS, is_mobile_contas_cartoes
from core.storage import obter_modo_privacidade
from views.widgets.clickable_card import kpi_clicavel
from views.widgets.custom_date_picker import (
    abrir_seletor_data_modal,
    formatar_data_amigavel,
    formatar_data_br,
)
from core import security as _sec
from views.widgets.date_picker_field import DatePickerField
from views.widgets.lancamento_sheet import abrir_lancamento
import services.supabase_client as db
from views.widgets.dembox_fatura_ui import montar_secao_fatura

CORES_CAIXINHAS = [
    {"hex": "#10B981", "label": "Verde Esmeralda"},
    {"hex": "#3B82F6", "label": "Azul Royal"},
    {"hex": "#8B5CF6", "label": "Roxo Violeta"},
    {"hex": "#F59E0B", "label": "Âmbar / Alerta"},
    {"hex": "#EC4899", "label": "Rosa Vibrante"},
    {"hex": "#06B6D4", "label": "Ciano Moderno"},
    {"hex": "#6366F1", "label": "Índigo"},
    {"hex": "#14B8A6", "label": "Teal"},
]

ICONES_OPCOES = [
    {"nome": "two_wheeler",       "icone": ft.Icons.TWO_WHEELER_ROUNDED,       "label": "Moto"},
    {"nome": "home",              "icone": ft.Icons.HOME_ROUNDED,              "label": "Casa / Aluguel"},
    {"nome": "person",            "icone": ft.Icons.PERSON_ROUNDED,            "label": "Pessoa / Chefe"},
    {"nome": "handshake",         "icone": ft.Icons.HANDSHAKE_ROUNDED,         "label": "Acordo / Dívida"},
    {"nome": "warning",           "icone": ft.Icons.WARNING_AMBER_ROUNDED,     "label": "Alerta / Urgente"},
    {"nome": "directions_car",    "icone": ft.Icons.DIRECTIONS_CAR_ROUNDED,    "label": "Carro"},
    {"nome": "credit_card",       "icone": ft.Icons.CREDIT_CARD_ROUNDED,       "label": "Cartão"},
    {"nome": "shopping_cart",     "icone": ft.Icons.SHOPPING_CART_ROUNDED,     "label": "Mercado"},
    {"nome": "local_gas_station", "icone": ft.Icons.LOCAL_GAS_STATION_ROUNDED, "label": "Combustível"},
    {"nome": "local_pharmacy",    "icone": ft.Icons.LOCAL_PHARMACY_ROUNDED,    "label": "Saúde"},
    {"nome": "celebration",       "icone": ft.Icons.CELEBRATION_ROUNDED,       "label": "Lazer"},
    {"nome": "savings",           "icone": ft.Icons.SAVINGS_ROUNDED,           "label": "Cofre / Reserva"},
    {"nome": "flag",              "icone": ft.Icons.FLAG_ROUNDED,              "label": "Alvo / Meta"},
    {"nome": "inventory_2",       "icone": ft.Icons.INVENTORY_2_ROUNDED,       "label": "DemBox"},
]

MAPA_ICONES = {item["nome"]: item["icone"] for item in ICONES_OPCOES}

SUGESTOES_PROVISAO = [
    {"nome": "Moto",              "icone": "two_wheeler",       "cor": "#10B981", "pote_pos": 2},
    {"nome": "Aluguel",           "icone": "home",              "cor": "#3B82F6", "pote_pos": 1},
    {"nome": "Mercado",           "icone": "shopping_cart",     "cor": "#F59E0B", "pote_pos": 1},
    {"nome": "Combustível",       "icone": "local_gas_station", "cor": "#06B6D4", "pote_pos": 2},
    {"nome": "Lazer do Mês",      "icone": "celebration",       "cor": "#EC4899", "pote_pos": 4},
    {"nome": "Farmácia & Saúde",  "icone": "local_pharmacy",    "cor": "#14B8A6", "pote_pos": 1},
]

SUGESTOES_DIVIDA = [
    {"nome": "Dívida com a Chefe",   "icone": "person",         "cor": "#F59E0B", "pote_pos": 3},
    {"nome": "Acordo / Empréstimo",  "icone": "handshake",      "cor": "#8B5CF6", "pote_pos": 3},
    {"nome": "Quitar Cartão",        "icone": "credit_card",    "cor": "#EC4899", "pote_pos": 6},
    {"nome": "Empréstimo Familiar",  "icone": "person",         "cor": "#06B6D4", "pote_pos": 3},
    {"nome": "Quitar Financiamento", "icone": "directions_car", "cor": "#3B82F6", "pote_pos": 1},
    {"nome": "Objetivo / Conquista", "icone": "flag",           "cor": "#10B981", "pote_pos": 3},
]


def _eh_modo_divida(caixinha: dict) -> bool:
    return str(caixinha.get("modalidade") or "provisao_mensal").strip().lower() in ("divida", "quitacao")


def montar_aba_caixinhas(
    page: ft.Page,
    match=None,
    *,
    carregar_inicial: bool = True,
    on_mutated=None,
) -> ft.Control:
    mobile = is_mobile(page)
    caixinhas_lista: list[dict] = []
    filtro_aba_atual = ["todos"]  # "todos" | "provisao_mensal" | "divida"

    # ── Controles de KPIs do Topo (4 Cards Separados: Guardado, Faturas, Provisões, Dívidas) ──
    tam_kpi = 15 if mobile else 18
    tam_sub = 10 if mobile else 11
    txt_kpi_guardado = ft.Text(PLACEHOLDER_CARREGANDO, color=T.PRIMARY, size=tam_kpi, weight=ft.FontWeight.BOLD, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    txt_sub_guardado = ft.Text("Prov: R$ 0 · Dív: R$ 0 · Fat: R$ 0", color=T.TEXT_MUTED, size=tam_sub, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)

    txt_kpi_fatura = ft.Text(PLACEHOLDER_CARREGANDO, color="#8B5CF6", size=tam_kpi, weight=ft.FontWeight.BOLD, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    txt_sub_fatura = ft.Text("Sem faturas ativas", color=T.TEXT_MUTED, size=tam_sub, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)

    txt_kpi_provisao = ft.Text(PLACEHOLDER_CARREGANDO, color="#10B981", size=tam_kpi, weight=ft.FontWeight.BOLD, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    txt_sub_provisao = ft.Text("Gasto: R$ 0,00 · R$ 0,00/dia", color=T.TEXT_MUTED, size=tam_sub, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)

    txt_kpi_divida = ft.Text(PLACEHOLDER_CARREGANDO, color="#F59E0B", size=tam_kpi, weight=ft.FontWeight.BOLD, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    txt_sub_divida = ft.Text("de R$ 0,00 · 0%", color=T.TEXT_MUTED, size=tam_sub, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)

    grid_caixinhas = ft.ResponsiveRow(spacing=14, run_spacing=14, controls=[])
    # DemBox Fatura: seção própria (core/dembox_fatura.py = fonte única de cálculo)
    secao_fatura, _recarregar_fatura, _totais_fatura, _buscar_fatura = montar_secao_fatura(
        page, ao_mudar=lambda: _atualizar_kpis_e_abas(), mobile=mobile,
    )
    row_filtros_modo = ft.Row(spacing=8, run_spacing=6, wrap=True)
    spinner = ft.ProgressRing(color=T.PRIMARY, width=20, height=20, stroke_width=2, visible=False)

    banner_aviso_migracao = ft.Container(
        visible=False,
        bgcolor=T.SURFACE_ALT,
        border=borda(1, T.WARNING),
        border_radius=12,
        padding=pad(h=14, v=10),
        content=ft.Row([
            ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, color=T.WARNING, size=24),
            ft.Column([
                ft.Text("Tabela 'caixinhas_teto' não encontrada no banco de dados!", size=13, weight=ft.FontWeight.BOLD, color=T.WARNING),
                ft.Text(
                    "Para ativar o módulo DemBoxes, execute o arquivo migrations/016_create_caixinhas_teto.sql no Supabase.",
                    size=11.5,
                    color=T.TEXT_PRIMARY,
                ),
            ], spacing=2, expand=True),
        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
    )

    def _safe_update():
        for ctrl in (
            txt_kpi_guardado, txt_sub_guardado,
            txt_kpi_fatura, txt_sub_fatura,
            txt_kpi_provisao, txt_sub_provisao,
            txt_kpi_divida, txt_sub_divida,
            row_filtros_modo, secao_fatura, grid_caixinhas, banner_aviso_migracao,
        ):
            try:
                ctrl.update()
            except Exception:
                pass
        try:
            page.update()
        except Exception:
            pass

    def _atualizar_kpis_e_abas():
        provisoes = [c for c in caixinhas_lista if not _eh_modo_divida(c)]
        dividas = [c for c in caixinhas_lista if _eh_modo_divida(c)]
        tf = _totais_fatura()

        # ── Card 2: DemBox Faturas (Cartões) ──────────────────────────────────
        fat_guardado = float(tf.get("guardado", 0) or 0)
        fat_meta = float(tf.get("meta", 0) or 0)
        fat_falta = float(tf.get("falta", max(0.0, fat_meta - fat_guardado)) or 0)
        fat_qtd = int(tf.get("qtd", 0) or 0)
        txt_kpi_fatura.value = formatar_moeda(fat_guardado)
        if fat_meta > 0:
            txt_sub_fatura.value = f"de {formatar_moeda(fat_meta)} · Falta {formatar_moeda(fat_falta)}"
        elif fat_qtd > 0:
            txt_sub_fatura.value = f"{fat_qtd} box(es) · Sem fatura em aberto"
        else:
            txt_sub_fatura.value = "Crie atalhos de cartão abaixo"

        # ── Card 3: Provisões do Mês (Consumo / Anti-Cartão) ──────────────────
        prov_saldo = sum(float(c.get("saldo_disponivel", c.get("saldo_atual", 0)) or 0) for c in provisoes)
        prov_gasto = sum(float(c.get("valor_consumido", c.get("total_gasto", 0)) or 0) for c in provisoes)
        prov_previsto = sum(float(c.get("valor_previsto", c.get("total_previsto", 0)) or 0) for c in provisoes)
        prov_falta = max(0.0, prov_previsto - max(0.0, prov_saldo))
        hoje = date.today()
        ritmo_tot = 0.0
        for c in provisoes:
            s = float(c.get("saldo_disponivel", c.get("saldo_atual", 0)) or 0)
            dt_str = c.get("data_alvo")
            if dt_str and s > 0:
                try:
                    d_alvo = datetime.strptime(str(dt_str)[:10], "%Y-%m-%d").date()
                    dias = max(1, (d_alvo - hoje).days + 1)
                    ritmo_tot += (s / dias)
                except Exception:
                    pass
        txt_kpi_provisao.value = formatar_moeda(prov_saldo)
        if prov_previsto > 0:
            txt_sub_provisao.value = (
                f"Previsto: {formatar_moeda(prov_previsto)} · Pago: {formatar_moeda(prov_gasto)}"
                + (f" · Falta {formatar_moeda(prov_falta)}" if prov_falta > 0 else " · Coberto")
            )
        else:
            txt_sub_provisao.value = f"Consumido (Pago): {formatar_moeda(prov_gasto)} · {formatar_moeda(ritmo_tot)}/dia"

        # ── Card 4: Dívidas & Quitações ───────────────────────────────────────
        div_meta = sum(float(c.get("valor_meta", 0) or 0) for c in dividas)
        div_guardado = sum(float(c.get("total_guardado", c.get("saldo_atual", 0)) or 0) for c in dividas)
        div_em_caixa = sum(float(c.get("saldo_atual", 0) or 0) for c in dividas)
        div_pct = (div_guardado / div_meta * 100.0) if div_meta > 0 else 0.0
        txt_kpi_divida.value = formatar_moeda(div_guardado)
        if div_meta > 0:
            txt_sub_divida.value = f"de {formatar_moeda(div_meta)} · {div_pct:.0f}%"
        else:
            txt_sub_divida.value = "Nenhuma dívida ativa"

        # ── Card 1: Total Guardado nos Boxes (Saldo real blindado agora) ──────
        total_blindado = prov_saldo + div_em_caixa + fat_guardado
        txt_kpi_guardado.value = formatar_moeda(total_blindado)
        txt_sub_guardado.value = f"Prov {formatar_moeda(prov_saldo)} · Dív {formatar_moeda(div_em_caixa)} · Fat {formatar_moeda(fat_guardado)}"

        # ── Abas de filtro unificadas no topo ─────────────────────────────────
        aba = filtro_aba_atual[0]
        secao_fatura.visible = aba in ("todos", "fatura")
        grid_caixinhas.visible = aba != "fatura"

        total_geral = len(caixinhas_lista) + fat_qtd
        row_filtros_modo.controls.clear()
        opcoes_abas = [
            ("todos",           f"Todos ({total_geral})",                   ft.Icons.APPS_ROUNDED,          T.PRIMARY),
            ("fatura",          f"Faturas ({fat_qtd})",                     ft.Icons.CREDIT_CARD_ROUNDED,   "#8B5CF6"),
            ("provisao_mensal", f"Provisão Mensal ({len(provisoes)})",     ft.Icons.INVENTORY_2_ROUNDED,   "#10B981"),
            ("divida",          f"Metas & Dívidas ({len(dividas)})",    ft.Icons.TRACK_CHANGES_ROUNDED, "#F59E0B"),
        ]
        for chave_aba, rotulo_aba, icone_aba, cor_aba in opcoes_abas:
            ativo = (aba == chave_aba)
            row_filtros_modo.controls.append(
                ft.Container(
                    padding=pad(h=12, v=7),
                    bgcolor=cor_aba if ativo else T.SURFACE,
                    border_radius=20,
                    border=borda(1.5 if ativo else 1, cor_aba if ativo else T.BORDER),
                    ink=True,
                    on_click=lambda _, k=chave_aba: _selecionar_aba(k),
                    content=ft.Row(
                        spacing=6,
                        tight=True,
                        controls=[
                            ft.Icon(icone_aba, size=15, color=T.ON_PRIMARY if ativo else cor_aba),
                            ft.Text(
                                rotulo_aba,
                                size=12,
                                weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_600,
                                color=T.ON_PRIMARY if ativo else T.TEXT_PRIMARY,
                            ),
                        ],
                    ),
                )
            )

    def _selecionar_aba(nova_aba: str):
        filtro_aba_atual[0] = nova_aba
        _atualizar_kpis_e_abas()
        renderizar_cards()

    # ── Carregar Dados ────────────────────────────────────────────────────────
    def _aplicar_resumo_caixinhas(resumo: dict):
        nonlocal caixinhas_lista
        caixinhas_lista = resumo.get("caixinhas") or []
        banner_aviso_migracao.visible = False
        _atualizar_kpis_e_abas()
        renderizar_cards()

    def carregar_dados(inicial: bool = False, forcar: bool = False):
        if (not carregar_inicial) and callable(on_mutated):
            on_mutated()
            return
        estado_p = obter_estado_periodo_atual(page)
        dt_ini_iso = estado_p["data_inicio"].isoformat() if estado_p.get("data_inicio") else None
        dt_fim_iso = estado_p["data_fim"].isoformat() if estado_p.get("data_fim") else None

        loop_check = getattr(page, "loop", None)
        eh_loop_ativo = isinstance(loop_check, asyncio.AbstractEventLoop) and loop_check.is_running() and hasattr(page, "run_task")

        if eh_loop_ativo:
            spinner.visible = True
            if not inicial:
                _safe_update()

            _tok_nav = nav_guard.capturar(page)

            async def _carregar_caixinhas_async():
                try:
                    resumo = await asyncio.to_thread(db.obter_resumo_caixinhas, forcar, dt_ini_iso, dt_fim_iso)
                    dados_fat = await asyncio.to_thread(_buscar_fatura)
                    if not nav_guard.vigente(page, _tok_nav):
                        return  # R8: usuário já trocou de tela; descarta resposta atrasada
                    _recarregar_fatura(dados_fat)
                    _aplicar_resumo_caixinhas(resumo or {})
                except Exception as ex:
                    if not nav_guard.vigente(page, _tok_nav):
                        return
                    err_str = str(ex)
                    if "caixinhas_teto" in err_str or "PGRST205" in err_str or "schema cache" in err_str:
                        banner_aviso_migracao.visible = True
                    if not inicial:
                        mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao listar DemBoxes. Tente novamente."), "erro")
                finally:
                    if nav_guard.vigente(page, _tok_nav):
                        spinner.visible = False
                        finalizar_placeholders(txt_kpi_guardado, txt_kpi_fatura, txt_kpi_provisao, txt_kpi_divida)
                        _safe_update()

            page.run_task(_carregar_caixinhas_async)
            return

        if not inicial:
            spinner.visible = True
            _safe_update()
        try:
            resumo = db.obter_resumo_caixinhas(forcar_atualizacao=forcar, data_inicio=dt_ini_iso, data_fim=dt_fim_iso)
            _recarregar_fatura(_buscar_fatura())
            _aplicar_resumo_caixinhas(resumo or {})
        except Exception as ex:
            err_str = str(ex)
            if "caixinhas_teto" in err_str or "PGRST205" in err_str or "schema cache" in err_str:
                banner_aviso_migracao.visible = True
            if not inicial:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao listar DemBoxes. Tente novamente."), "erro")
        finally:
            spinner.visible = False
            _safe_update()

    # ── Helper de Pílulas 1-Clique para Modais Rápidos ─────────────────────────
    def _criar_seletor_pilulas_contas(contas: list[dict], conta_inicial: str) -> tuple[list[str], ft.Row]:
        sel = [conta_inicial or (str(contas[0]["id"]) if contas else "")]
        row = ft.Row(spacing=6, run_spacing=6, wrap=True)

        def _render():
            row.controls.clear()
            for cta in contas:
                cid_cta = str(cta.get("id"))
                nome_cta = cta.get("nome", "Conta")
                cor_cta = cta.get("cor") or T.PRIMARY
                ativo = (sel[0] == cid_cta)
                row.controls.append(
                    ft.Container(
                        padding=pad(h=10, v=6),
                        bgcolor=cor_cta if ativo else T.SURFACE_ALT,
                        border_radius=16,
                        border=borda(1.5 if ativo else 1, cor_cta if ativo else T.BORDER),
                        ink=True,
                        on_click=lambda _, k=cid_cta: _pick(k),
                        content=ft.Row(
                            spacing=5,
                            tight=True,
                            controls=[
                                ft.Icon(
                                    ft.Icons.CHECK_CIRCLE_ROUNDED if ativo else ft.Icons.ACCOUNT_BALANCE_ROUNDED,
                                    size=13,
                                    color=T.ON_PRIMARY if ativo else cor_cta,
                                ),
                                ft.Text(
                                    nome_cta,
                                    size=11.5,
                                    weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_500,
                                    color=T.ON_PRIMARY if ativo else T.TEXT_PRIMARY,
                                ),
                            ],
                        ),
                    )
                )
            try:
                row.update()
            except Exception:
                pass

        def _pick(k: str):
            sel[0] = k
            _render()

        _render()
        return sel, row

    def _criar_seletor_pilulas_potes(potes: list[dict], pote_inicial: str) -> tuple[list[str], ft.Row]:
        sel = [pote_inicial or (str(potes[0]["id"]) if potes else "")]
        row = ft.Row(spacing=6, run_spacing=6, wrap=True)

        def _render():
            row.controls.clear()
            for p in potes:
                pid = str(p.get("id"))
                p_nome = p.get("nome", "Pote")
                p_pct = p.get("percentual", 0)
                p_cor = p.get("cor") or T.PRIMARY
                ativo = (sel[0] == pid)
                row.controls.append(
                    ft.Container(
                        padding=pad(h=10, v=6),
                        bgcolor=p_cor if ativo else T.SURFACE_ALT,
                        border_radius=16,
                        border=borda(1.5 if ativo else 1, p_cor if ativo else T.BORDER),
                        ink=True,
                        on_click=lambda _, k=pid: _pick(k),
                        content=ft.Row(
                            spacing=5,
                            tight=True,
                            controls=[
                                ft.Icon(
                                    ft.Icons.CHECK_CIRCLE_ROUNDED if ativo else ft.Icons.PIE_CHART_ROUNDED,
                                    size=13,
                                    color=T.ON_PRIMARY if ativo else p_cor,
                                ),
                                ft.Text(
                                    f"{p_nome} ({p_pct:.0f}%)" if isinstance(p_pct, (int, float)) else p_nome,
                                    size=11,
                                    weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_500,
                                    color=T.ON_PRIMARY if ativo else T.TEXT_PRIMARY,
                                ),
                            ],
                        ),
                    )
                )
            try:
                row.update()
            except Exception:
                pass

        def _pick(k: str):
            sel[0] = k
            _render()

        _render()
        return sel, row

    # ── Ação de Pagar Provisão e Encher o DemBox (Etapa A) ─────────────────────
    def confirmar_pagamento_provisao(caixinha: dict, ao_concluir=None):
        prim_p = caixinha.get("proxima_provisao_pendente") or (
            (caixinha.get("provisoes_pendentes") or [None])[0]
        )
        if isinstance(prim_p, dict) and prim_p.get("id"):
            try:
                db.pagar_provisao_caixinha(lancamento_id=str(prim_p["id"]))
                mostrar_feedback(page, f"Provisão de '{caixinha.get('nome', 'DemBox')}' confirmada!", "sucesso")
                carregar_dados(inicial=False, forcar=True)
                if callable(ao_concluir):
                    ao_concluir()
            except Exception as ex_cp:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex_cp, fallback="Erro ao confirmar provisão. Tente novamente."), "erro")
            return
        abrir_modal_provisionar(caixinha, ao_concluir=ao_concluir)
        return
        cid = str(caixinha.get("id"))
        nome = caixinha.get("nome", "DemBox")
        meta = float(caixinha.get("valor_meta", 0) or 0)

        try:
            contas = db.listar_contas() or []
        except Exception:
            contas = []
        conta_id_padrao = str(caixinha.get("conta_id") or "")
        conta_sel, row_contas = _criar_seletor_pilulas_contas(contas, conta_id_padrao)

        try:
            potes = db.listar_potes() or []
        except Exception:
            potes = []
        pote_id_padrao = str(caixinha.get("pote_id") or "")
        pote_sel, row_potes = _criar_seletor_pilulas_potes(potes, pote_id_padrao)

        txt_valor_pag = ft.TextField(
            label="Valor a Guardar (R$) *",
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="R$ ",
            value=f"{meta:.2f}".replace(".", ","),
            **T.campo_estilo(),
        )
        campo_data_encher = DatePickerField(
            page=page,
            label="Data do Abastecimento *",
            data_inicial=date.today(),
            mostrar_atalhos=True,
            atalhos=("ontem", "hoje"),
            titulo_modal="Data do Abastecimento",
            compacto=True,
        )

        modal_conf = None

        def executar_pagamento(_):
            val_str = (txt_valor_pag.value or "").replace(",", ".").replace("R$", "").strip()
            try:
                val_num = float(val_str or 0)
                if val_num <= 0:
                    raise ValueError
            except ValueError:
                mostrar_feedback(page, "Informe um valor válido maior que zero.", "alerta")
                return

            conta_escolhida = (conta_sel[0] or "").strip()
            if not conta_escolhida:
                mostrar_feedback(page, "Selecione a Conta Bancária de origem.", "alerta")
                return

            pote_escolhido = (pote_sel[0] or "").strip()
            if not pote_escolhido:
                mostrar_feedback(page, "Selecione a qual dos 6 Potes este abastecimento pertence.", "alerta")
                return

            fechar_dialogo(page, modal_conf)
            spinner.visible = True
            _safe_update()
            try:
                db.pagar_provisao_caixinha(
                    caixinha_id=cid,
                    conta_id=conta_escolhida,
                    pote_id=pote_escolhido,
                    valor=val_num,
                    data_pagamento=campo_data_encher.iso_value,
                )
                mostrar_feedback(
                    page,
                    f"DemBox '{nome}' abastecido com {formatar_moeda(val_num)}! Valor descontado do banco e contabilizado no Pote.",
                    "sucesso",
                )
                carregar_dados(inicial=False, forcar=True)
                if callable(ao_concluir):
                    ao_concluir()
            except Exception as ex:
                spinner.visible = False
                _safe_update()
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao efetivar abastecimento. Tente novamente."), "erro")

        modal_conf = ft.AlertDialog(
            modal=True,
            title=ft.Row([
                ft.Icon(ft.Icons.SAVINGS_ROUNDED, color=T.PRIMARY, size=22),
                ft.Text(f"Encher DemBox · {nome}", size=16, weight=ft.FontWeight.BOLD),
            ], spacing=8),
            content=ft.Container(
                width=460,
                content=ft.Column(
                    spacing=12,
                    tight=True,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[
                        txt_valor_pag,
                        campo_data_encher,
                        ft.Column([
                            ft.Text("Conta Bancária de Origem (1 Clique) *", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                            row_contas,
                        ], spacing=5),
                        ft.Column([
                            ft.Text("Pote Financeiro (6 Potes) *", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                            row_potes,
                        ], spacing=5),
                        ft.Container(
                            padding=pad(h=10, v=8),
                            bgcolor=T.SURFACE_ALT,
                            border_radius=8,
                            border=borda(1, T.PRIMARY),
                            content=ft.Row([
                                ft.Icon(ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED, color=T.PRIMARY, size=16),
                                ft.Text(
                                    "O valor sai imediatamente da Conta Bancária escolhida, abastece o saldo disponível deste DemBox e é contabilizado como Gasto Real no Pote selecionado.",
                                    size=11,
                                    color=T.TEXT_PRIMARY,
                                    expand=True,
                                ),
                            ], spacing=8),
                        ),
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, modal_conf)),
                ft.FilledButton(
                    "Confirmar e Guardar",
                    on_click=executar_pagamento,
                    style=ft.ButtonStyle(
                        bgcolor=T.PRIMARY,
                        shape=ft.RoundedRectangleBorder(radius=8),
                        padding=pad(h=16, v=10),
                    ),
                ),
            ],
        )
        abrir_dialogo(page, modal_conf)

    def abrir_modal_cronograma(caixinha: dict, ao_concluir=None):
        from views.widgets.dembox_cronograma_modal import abrir_modal_cronograma_divida

        def _apos_cronograma():
            carregar_dados(inicial=False, forcar=True)
            if callable(ao_concluir):
                ao_concluir()

        abrir_modal_cronograma_divida(
            page=page,
            db=db,
            cx=caixinha,
            on_sucesso=_apos_cronograma,
        )

    def _data_referencia_periodo() -> date:
        """Retorna a data canônica dentro do período selecionado no filtro da UI.
        - Se hoje está dentro do período filtrado: retorna date.today().
        - Se o período filtrado é passado (ex.: Novembro): retorna data_fim (ex.: 30/11).
        - Se o período filtrado é futuro: retorna data_inicio (ex.: 01/01).
        Nunca vaza para outro mês quando o usuário opera fora do mês atual.
        """
        est = obter_estado_periodo_atual(page)
        dt_ini = est.get("data_inicio")
        dt_fim = est.get("data_fim")
        hoje_d = date.today()
        if isinstance(dt_ini, date) and isinstance(dt_fim, date):
            if dt_ini <= hoje_d <= dt_fim:
                return hoje_d
            if dt_fim < hoje_d:
                return dt_fim
            return dt_ini
        return hoje_d

    # ── Modal de Guardar Dinheiro / Aporte Adicional (Etapa A - 1 Clique) ──────
    def abrir_modal_provisionar(caixinha: dict, ao_concluir=None):
        from views.widgets.dembox_abastecer_modal import abrir_modal_abastecer_dembox

        def _apos_abastecer():
            carregar_dados(inicial=False, forcar=True)
            if callable(ao_concluir):
                ao_concluir()

        abrir_modal_abastecer_dembox(
            page=page,
            db=db,
            cx=caixinha,
            on_sucesso=_apos_abastecer,
            data_inicial=_data_referencia_periodo(),
        )
        return
        cid = str(caixinha.get("id"))
        nome = caixinha.get("nome", "DemBox")
        eh_divida = _eh_modo_divida(caixinha)
        meta = float(caixinha.get("valor_meta", 0) or 0)
        saldo_atual = float(caixinha.get("saldo_atual", 0) or 0)
        total_guardado = float(caixinha.get("total_guardado", saldo_atual) or 0)

        base_acum = total_guardado if eh_divida else saldo_atual
        falta_meta = max(0.0, meta - base_acum)
        valor_sugerido = falta_meta if (not eh_divida and falta_meta > 0) else (falta_meta if (eh_divida and falta_meta <= 500 and falta_meta > 0) else 0.0)

        txt_valor = ft.TextField(
            label="Quanto você quer guardar agora? (R$) *" if eh_divida else "Valor a Guardar (R$) *",
            hint_text="Ex: 200,00",
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="R$ ",
            value=f"{valor_sugerido:.2f}".replace(".", ",") if valor_sugerido > 0 else "",
            autofocus=True,
            **T.campo_estilo(),
        )

        # Atalhos rápidos de valor para facilitar em 1 toque
        row_valores_rapidos = ft.Row(spacing=6, wrap=True)
        sugestoes_val = [50.0, 100.0, 200.0, 300.0, 500.0]
        if falta_meta > 0 and falta_meta not in sugestoes_val:
            sugestoes_val.append(falta_meta)
        for v_sug in sugestoes_val[:6]:
            eh_quitar_tudo = (abs(v_sug - falta_meta) < 0.01 and falta_meta > 0)
            lbl_v = f"Falta Total ({formatar_moeda(v_sug)})" if eh_quitar_tudo else f"+ R$ {v_sug:.0f}"
            row_valores_rapidos.controls.append(
                ft.Container(
                    padding=pad(h=9, v=4),
                    bgcolor=T.SURFACE_ALT,
                    border_radius=12,
                    border=borda(1, T.PRIMARY if eh_quitar_tudo else T.BORDER),
                    ink=True,
                    on_click=lambda _, v=v_sug: _preencher_val_rapido(v),
                    content=ft.Text(
                        lbl_v,
                        size=10.5,
                        weight=ft.FontWeight.BOLD if eh_quitar_tudo else ft.FontWeight.W_600,
                        color=T.PRIMARY if eh_quitar_tudo else T.TEXT_PRIMARY,
                    ),
                )
            )

        def _preencher_val_rapido(v: float):
            txt_valor.value = f"{v:.2f}".replace(".", ",")
            try:
                txt_valor.update()
            except Exception:
                pass

        hoje_data = date.today()
        data_provisao_sel = [hoje_data]
        status_prov_sel = ["Pago"]

        txt_info_prov = ft.Text(
            "O valor sai imediatamente da Conta Bancária escolhida e abastece o saldo disponível deste DemBox.",
            size=11,
            color=T.TEXT_PRIMARY,
            expand=True,
        )
        ic_info_prov = ft.Icon(ft.Icons.VERIFIED_ROUNDED, color=T.PRIMARY, size=16)
        box_info_prov = ft.Container(
            padding=pad(h=10, v=8),
            bgcolor=T.SURFACE_ALT,
            border_radius=8,
            border=borda(1, T.PRIMARY),
            content=ft.Row([ic_info_prov, txt_info_prov], spacing=8),
        )
        btn_confirmar_prov = ft.FilledButton(
            "Confirmar e Guardar",
            on_click=None,
            style=ft.ButtonStyle(
                bgcolor=T.PRIMARY,
                shape=ft.RoundedRectangleBorder(radius=8),
                padding=pad(h=16, v=10),
            ),
        )
        row_status_prov = ft.Row(spacing=8, wrap=True)

        def _atualizar_ui_status_prov():
            eh_pend = (status_prov_sel[0] == "Pendente")
            dt_fmt = data_provisao_sel[0].strftime("%d/%m/%Y")
            row_status_prov.controls.clear()
            opcs_st = [
                ("Pago", "✓ Já guardei (Pago)", T.PRIMARY),
                ("Pendente", "⏳ Agendar p/ depois (Pendente)", T.WARNING),
            ]
            for st_k, st_lbl, st_cor in opcs_st:
                ativo = (status_prov_sel[0] == st_k)
                row_status_prov.controls.append(
                    ft.Container(
                        padding=pad(h=11, v=7),
                        bgcolor=st_cor if ativo else T.SURFACE_ALT,
                        border_radius=10,
                        border=borda(1.2 if ativo else 1, st_cor if ativo else T.BORDER),
                        ink=True,
                        on_click=lambda _, k=st_k: _set_status_prov(k),
                        content=ft.Text(
                            st_lbl,
                            size=11.5,
                            weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_600,
                            color=T.ON_NEON if ativo else T.TEXT_PRIMARY,
                        ),
                    )
                )
            if eh_pend:
                txt_info_prov.value = (
                    f"Cria uma provisão pendente para {dt_fmt}. "
                    "Não altera seu saldo bancário nem o DemBox até você marcar como Pago."
                )
                ic_info_prov.name = ft.Icons.SCHEDULE_ROUNDED
                ic_info_prov.color = T.WARNING
                box_info_prov.border = borda(1, T.WARNING)
                btn_confirmar_prov.content = ft.Text("Agendar Provisão", weight=ft.FontWeight.BOLD, color=T.ON_NEON)
                btn_confirmar_prov.style = ft.ButtonStyle(
                    bgcolor=T.WARNING,
                    shape=ft.RoundedRectangleBorder(radius=8),
                    padding=pad(h=16, v=10),
                )
            else:
                txt_info_prov.value = (
                    "O valor sai imediatamente da Conta Bancária escolhida "
                    "e abastece o saldo disponível deste DemBox."
                )
                ic_info_prov.name = ft.Icons.VERIFIED_ROUNDED
                ic_info_prov.color = T.PRIMARY
                box_info_prov.border = borda(1, T.PRIMARY)
                btn_confirmar_prov.content = ft.Text("Confirmar e Guardar", weight=ft.FontWeight.BOLD, color=T.ON_NEON)
                btn_confirmar_prov.style = ft.ButtonStyle(
                    bgcolor=T.PRIMARY,
                    shape=ft.RoundedRectangleBorder(radius=8),
                    padding=pad(h=16, v=10),
                )
            try:
                page.update()
            except Exception:
                pass

        def _set_status_prov(novo_st: str):
            status_prov_sel[0] = novo_st
            _atualizar_ui_status_prov()

        def _ao_mudar_data_prov(nova_dt: date):
            data_provisao_sel[0] = nova_dt
            if nova_dt > date.today():
                status_prov_sel[0] = "Pendente"
            _atualizar_ui_status_prov()

        _atualizar_ui_status_prov()

        card_seletor_provisao = DatePickerField(
            page=page,
            label="Data em que guardou *" if eh_divida else "Data do Abastecimento *",
            data_inicial=hoje_data,
            on_change=_ao_mudar_data_prov,
            mostrar_atalhos=True,
            atalhos=("ontem", "hoje"),
            titulo_modal="Selecionar Data",
            compacto=True,
        )

        try:
            contas = db.listar_contas() or []
        except Exception:
            contas = []
        conta_id_padrao = str(caixinha.get("conta_id") or "")
        conta_sel, row_contas = _criar_seletor_pilulas_contas(contas, conta_id_padrao)

        try:
            potes = db.listar_potes() or []
        except Exception:
            potes = []
        pote_id_padrao = str(caixinha.get("pote_id") or "")
        pote_sel, row_potes = _criar_seletor_pilulas_potes(potes, pote_id_padrao)

        txt_desc = ft.TextField(
            label="Observação / Descrição (Opcional)",
            hint_text=f"Ex: Guardado p/ {nome}...",
            value=f"Guardado p/ Dívida · {nome}" if eh_divida else f"Provisão DemBox · {nome}",
            **T.campo_estilo(),
        )

        modal = None

        def confirmar_provisao(_):
            val_str = (txt_valor.value or "").replace(",", ".").replace("R$", "").strip()
            try:
                val = float(val_str or 0)
                if val <= 0:
                    raise ValueError
            except ValueError:
                mostrar_feedback(page, "Informe um valor válido maior que zero.", "alerta")
                return

            conta_escolhida = (conta_sel[0] or "").strip()
            if not conta_escolhida:
                mostrar_feedback(page, "Selecione a Conta Bancária de onde sairá o dinheiro.", "alerta")
                return

            pote_escolhido = (pote_sel[0] or "").strip()
            if not pote_escolhido:
                mostrar_feedback(page, "Selecione a qual dos 6 Potes este valor pertence.", "alerta")
                return

            nome_conta = "Conta"
            for cta in contas:
                if str(cta.get("id")) == conta_escolhida:
                    nome_conta = cta.get("nome", "Conta")
                    break

            fechar_dialogo(page, modal)
            spinner.visible = True
            _safe_update()
            try:
                st_escolhido = status_prov_sel[0]
                db.injetar_saldo_caixinha(
                    caixinha_id=cid,
                    valor=val,
                    descricao=txt_desc.value.strip() or (f"Guardado p/ Dívida · {nome}" if eh_divida else f"Provisão DemBox · {nome}"),
                    conta_id=conta_escolhida,
                    pote_id=pote_escolhido,
                    data_aporte=data_provisao_sel[0].isoformat(),
                    gerar_despesa=True,
                    status_despesa=st_escolhido,
                )
                if st_escolhido == "Pendente":
                    msg_ok = (
                        f"Provisão de {formatar_moeda(val)} agendada para {data_provisao_sel[0].strftime('%d/%m/%Y')} em '{nome}'!"
                    )
                else:
                    msg_ok = (
                        f"{formatar_moeda(val)} guardados para '{nome}'! Descontado da conta '{nome_conta}' e abatido do Pote."
                        if eh_divida
                        else f"{formatar_moeda(val)} abastecidos em '{nome}' (conta '{nome_conta}')!"
                    )
                mostrar_feedback(page, msg_ok, "sucesso")
                carregar_dados(inicial=False, forcar=True)
                if callable(ao_concluir):
                    ao_concluir()
            except Exception as ex:
                spinner.visible = False
                _safe_update()
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao guardar valor. Tente novamente."), "erro")

        btn_confirmar_prov.on_click = confirmar_provisao

        modal = ft.AlertDialog(
            modal=True,
            title=ft.Row([
                ft.Icon(ft.Icons.SAVINGS_ROUNDED if eh_divida else ft.Icons.ADD_CARD_ROUNDED, color=T.PRIMARY, size=22),
                ft.Text(f"{'Guardar Dinheiro' if eh_divida else 'Abastecer DemBox'} · {nome}", size=16, weight=ft.FontWeight.BOLD),
            ], spacing=8),
            content=ft.Container(
                width=460,
                content=ft.Column(
                    spacing=11,
                    tight=True,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[
                        ft.Container(
                            padding=pad(h=10, v=7),
                            bgcolor=T.SURFACE_ALT,
                            border_radius=8,
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(
                                        f"Já guardado: {formatar_moeda(base_acum)} de {formatar_moeda(meta)}",
                                        size=11.5,
                                        weight=ft.FontWeight.W_600,
                                        color=T.PRIMARY,
                                    ),
                                    ft.Text(
                                        f"Falta: {formatar_moeda(falta_meta)}",
                                        size=11.5,
                                        weight=ft.FontWeight.BOLD,
                                        color=T.WARNING if falta_meta > 0 else T.PRIMARY,
                                    ),
                                ],
                            ),
                        ),
                        txt_valor,
                        row_valores_rapidos,
                        card_seletor_provisao,
                        ft.Column([
                            ft.Text("Status do Abastecimento *", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                            row_status_prov,
                        ], spacing=5),
                        ft.Column([
                            ft.Text("De qual Conta Bancária vai sair? (1 Clique) *", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                            row_contas,
                        ], spacing=5),
                        ft.Column([
                            ft.Text("Contabilizar em qual dos 6 Potes neste mês? *", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                            row_potes,
                        ], spacing=5),
                        txt_desc,
                        box_info_prov,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, modal)),
                btn_confirmar_prov,
            ],
        )
        abrir_dialogo(page, modal)

    # ── Modal de Ajustar / Zerar Saldo (Reconciliação com ou sem impacto bancário) ──
    def abrir_modal_ajustar_saldo(caixinha: dict, ao_concluir=None):
        cid = str(caixinha.get("id"))
        nome = caixinha.get("nome", "DemBox")
        saldo_atual = round(float(caixinha.get("saldo_disponivel", caixinha.get("saldo_atual", 0)) or 0), 2)
        conta_padrao = str(caixinha.get("conta_id") or "")
        dt_ref_ajuste = _data_referencia_periodo()
        competencia_lbl = dt_ref_ajuste.strftime("%m/%Y")
        data_br_lbl = dt_ref_ajuste.strftime("%d/%m/%Y")

        try:
            contas = db.listar_contas() or []
        except Exception:
            contas = []

        txt_novo_saldo = ft.TextField(
            label="Novo Saldo Real (R$) *",
            value=f"{saldo_atual:.2f}".replace(".", ","),
            prefix=ft.Text("R$ "),
            keyboard_type=ft.KeyboardType.NUMBER,
            autofocus=True,
            **T.campo_estilo(),
        )
        txt_motivo = ft.TextField(
            label="Motivo / Observação (opcional)",
            hint_text="Ex: Valor já gasto fora do box, alinhando saldo real",
            **T.campo_estilo(),
        )

        # 'reconciliar' (não altera banco) | 'banco' (transfere diferença p/ conta)
        modo_ajuste = ["reconciliar"]
        sel_conta, row_contas = _criar_seletor_pilulas_contas(contas, conta_padrao)

        lbl_preview_dif = ft.Text("", size=11.5, weight=ft.FontWeight.BOLD, color=T.TEXT_MUTED)
        bloco_conta = ft.Column(
            spacing=6,
            visible=False,
            controls=[
                ft.Text("Conta Bancária (origem/destino da diferença) *", size=11.5, weight=ft.FontWeight.BOLD, color=T.TEXT_MUTED),
                row_contas,
            ],
        )

        def _parse_val() -> float | None:
            try:
                raw = (txt_novo_saldo.value or "").strip().replace(".", "").replace(",", ".")
                if not raw:
                    return 0.0
                v = float(raw)
                return round(v, 2) if v >= 0 else None
            except Exception:
                return None

        def _atualizar_preview(_=None):
            v = _parse_val()
            if v is None:
                lbl_preview_dif.value = "Informe um valor válido (maior ou igual a zero)."
                lbl_preview_dif.color = T.DESPESA
            else:
                dif = round(v - saldo_atual, 2)
                if abs(dif) < 0.005:
                    lbl_preview_dif.value = "Sem diferença em relação ao saldo atual."
                    lbl_preview_dif.color = T.TEXT_MUTED
                elif dif < 0:
                    suf = "sem alterar contas bancárias" if modo_ajuste[0] == "reconciliar" else "creditando na conta escolhida"
                    lbl_preview_dif.value = f"Redução de {formatar_moeda(abs(dif))} ({suf})."
                    lbl_preview_dif.color = T.WARNING
                else:
                    suf = "sem alterar contas bancárias" if modo_ajuste[0] == "reconciliar" else "debitando da conta escolhida"
                    lbl_preview_dif.value = f"Acréscimo de {formatar_moeda(dif)} ({suf})."
                    lbl_preview_dif.color = T.PRIMARY
            try:
                lbl_preview_dif.update()
            except Exception:
                pass

        txt_novo_saldo.on_change = _atualizar_preview

        def _zerar_atalho(_):
            txt_novo_saldo.value = "0,00"
            try:
                txt_novo_saldo.update()
            except Exception:
                pass
            _atualizar_preview()

        card_op_reconciliar = ft.Container(padding=pad(h=10, v=9), border_radius=10, ink=True)
        card_op_banco = ft.Container(padding=pad(h=10, v=9), border_radius=10, ink=True)

        def _render_modos():
            eh_rec = (modo_ajuste[0] == "reconciliar")
            card_op_reconciliar.bgcolor = T.cor_com_opacidade(T.PRIMARY, 0.10) if eh_rec else T.SURFACE_ALT
            card_op_reconciliar.border = borda(1.5 if eh_rec else 1, T.PRIMARY if eh_rec else T.BORDER)
            card_op_reconciliar.content = ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        ft.Icons.RADIO_BUTTON_CHECKED_ROUNDED if eh_rec else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
                        size=18,
                        color=T.PRIMARY if eh_rec else T.TEXT_MUTED,
                    ),
                    ft.Column(
                        spacing=1,
                        expand=True,
                        controls=[
                            ft.Text("Apenas reconciliar DemBox (não alterar saldo bancário)", size=12, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                            ft.Text("Ideal quando o dinheiro já foi gasto/movimentado fora do box.", size=10.5, color=T.TEXT_MUTED),
                        ],
                    ),
                ],
            )

            eh_bco = not eh_rec
            card_op_banco.bgcolor = T.cor_com_opacidade(T.WARNING, 0.10) if eh_bco else T.SURFACE_ALT
            card_op_banco.border = borda(1.5 if eh_bco else 1, T.WARNING if eh_bco else T.BORDER)
            card_op_banco.content = ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        ft.Icons.RADIO_BUTTON_CHECKED_ROUNDED if eh_bco else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
                        size=18,
                        color=T.WARNING if eh_bco else T.TEXT_MUTED,
                    ),
                    ft.Column(
                        spacing=1,
                        expand=True,
                        controls=[
                            ft.Text("Transferir diferença para conta bancária", size=12, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                            ft.Text("Use quando o dinheiro realmente voltou ou saiu do banco.", size=10.5, color=T.TEXT_MUTED),
                        ],
                    ),
                ],
            )
            bloco_conta.visible = eh_bco

        def _selecionar_modo(novo_m: str):
            modo_ajuste[0] = novo_m
            _render_modos()
            _atualizar_preview()
            for ctrl in (card_op_reconciliar, card_op_banco, bloco_conta):
                try:
                    ctrl.update()
                except Exception:
                    pass

        card_op_reconciliar.on_click = lambda _: _selecionar_modo("reconciliar")
        card_op_banco.on_click = lambda _: _selecionar_modo("banco")
        _render_modos()
        _atualizar_preview()

        def _salvar_ajuste(_):
            val_novo = _parse_val()
            if val_novo is None:
                mostrar_feedback(page, "Informe um saldo válido (>= 0).", "erro")
                return
            alterar_bco = (modo_ajuste[0] == "banco")
            if alterar_bco and not sel_conta[0]:
                mostrar_feedback(page, "Selecione uma Conta Bancária.", "alerta")
                return
            try:
                res = db.ajustar_saldo_caixinha(
                    caixinha_id=cid,
                    novo_saldo=val_novo,
                    alterar_banco=alterar_bco,
                    conta_id=sel_conta[0] if alterar_bco else None,
                    descricao=(txt_motivo.value or "").strip() or (
                        f"Fechamento mensal {competencia_lbl} · {nome}" if abs(val_novo) < 0.005 else ""
                    ),
                    data_ajuste=dt_ref_ajuste.isoformat(),
                    saldo_referencia=saldo_atual,
                )
                fechar_dialogo(page, modal_aj)
                if abs(float(res.get("diferenca", 0) or 0)) < 0.005:
                    mostrar_feedback(page, f"Saldo de '{nome}' já está em {formatar_moeda(val_novo)}.", "info")
                elif alterar_bco:
                    mostrar_feedback(page, f"Saldo de '{nome}' ajustado para {formatar_moeda(val_novo)} com movimentação bancária!", "sucesso")
                else:
                    mostrar_feedback(page, f"DemBox '{nome}' reconciliado para {formatar_moeda(val_novo)} (contas bancárias intactas)!", "sucesso")
                carregar_dados(forcar=True)
                if callable(ao_concluir):
                    ao_concluir()
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao ajustar saldo. Tente novamente."), "erro")

        def _desfazer_ajustes_mes(_):
            est_p = obter_estado_periodo_atual(page)
            di_iso = (est_p.get("data_inicio") or dt_ref_ajuste.replace(day=1)).isoformat()
            df_iso = (est_p.get("data_fim") or dt_ref_ajuste).isoformat()
            try:
                res_d = db.desfazer_ajustes_mes_caixinha(
                    caixinha_id=cid,
                    data_inicio=di_iso,
                    data_fim=df_iso,
                )
                fechar_dialogo(page, modal_aj)
                qtd_rem = int(res_d.get("removidos", 0) or 0)
                if qtd_rem > 0:
                    mostrar_feedback(
                        page,
                        f"{qtd_rem} ajuste(s) manual(is) de {competencia_lbl} desfeito(s)! Gastos reais preservados.",
                        "sucesso",
                    )
                else:
                    mostrar_feedback(page, f"Nenhum ajuste manual encontrado em {competencia_lbl}.", "info")
                carregar_dados(forcar=True)
                if callable(ao_concluir):
                    ao_concluir()
            except Exception as ex_d:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex_d, fallback="Erro ao desfazer ajustes. Tente novamente."), "erro")

        eh_saldo_negativo_real = saldo_atual < -0.005

        modal_aj = ft.AlertDialog(
            modal=True,
            title=ft.Row([
                ft.Icon(ft.Icons.TUNE_ROUNDED, color=T.PRIMARY, size=22),
                ft.Text(f"Ajustar / Zerar Saldo · {nome}", size=16, weight=ft.FontWeight.BOLD, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS, expand=True),
            ], spacing=8),
            content=ft.Container(
                width=450 if not mobile else 330,
                content=ft.Column(
                    tight=True,
                    spacing=12,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[
                        ft.Container(
                            bgcolor=T.SURFACE_ALT,
                            border_radius=10,
                            padding=pad(h=12, v=10),
                            border=borda(1, T.DESPESA if eh_saldo_negativo_real else T.BORDER),
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Column([
                                        ft.Text(f"Saldo em {competencia_lbl} (ajuste em {data_br_lbl}):", size=11, color=T.TEXT_MUTED),
                                        ft.Text(
                                            formatar_moeda(saldo_atual),
                                            size=16,
                                            weight=ft.FontWeight.BOLD,
                                            color=T.DESPESA if eh_saldo_negativo_real else T.TEXT_PRIMARY,
                                        ),
                                    ], spacing=1),
                                    *(
                                        [
                                            ft.OutlinedButton(
                                                content=ft.Row([
                                                    ft.Icon(ft.Icons.RESTART_ALT_ROUNDED, size=15, color=T.DESPESA),
                                                    ft.Text("Zerar (R$ 0,00)", size=11.5, weight=ft.FontWeight.BOLD, color=T.DESPESA),
                                                ], spacing=4, tight=True),
                                                on_click=_zerar_atalho,
                                                style=ft.ButtonStyle(
                                                    side=ft.BorderSide(1, T.DESPESA),
                                                    shape=ft.RoundedRectangleBorder(radius=8),
                                                    padding=pad(h=10, v=6),
                                                ),
                                            )
                                        ]
                                        if not eh_saldo_negativo_real
                                        else []
                                    ),
                                ],
                            ),
                        ),
                        *(
                            [
                                ft.Container(
                                    bgcolor=T.cor_com_opacidade(T.DESPESA, 0.10),
                                    border=borda(1, T.DESPESA),
                                    border_radius=10,
                                    padding=pad(h=10, v=8),
                                    content=ft.Row(
                                        spacing=8,
                                        vertical_alignment=ft.CrossAxisAlignment.START,
                                        controls=[
                                            ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=18, color=T.DESPESA),
                                            ft.Text(
                                                "Saldo negativo causado por gastos reais no mês. Zerar não neutraliza despesas reais — use 'Desfazer ajustes do mês' ou aguarde/registre a provisão mensal.",
                                                size=11,
                                                color=T.TEXT_PRIMARY,
                                                expand=True,
                                            ),
                                        ],
                                    ),
                                )
                            ]
                            if eh_saldo_negativo_real
                            else []
                        ),
                        ft.OutlinedButton(
                            content=ft.Row([
                                ft.Icon(ft.Icons.UNDO_ROUNDED, size=15, color=T.INFO),
                                ft.Text(f"Desfazer ajustes manuais de {competencia_lbl}", size=11.5, weight=ft.FontWeight.W_600, color=T.INFO),
                            ], spacing=5, tight=True),
                            on_click=_desfazer_ajustes_mes,
                            style=ft.ButtonStyle(
                                side=ft.BorderSide(1, T.INFO),
                                shape=ft.RoundedRectangleBorder(radius=8),
                                padding=pad(h=10, v=7),
                            ),
                        ),
                        txt_novo_saldo,
                        lbl_preview_dif,
                        ft.Text("Como deseja aplicar este ajuste?", size=11.5, weight=ft.FontWeight.BOLD, color=T.TEXT_MUTED),
                        card_op_reconciliar,
                        card_op_banco,
                        bloco_conta,
                        txt_motivo,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, modal_aj)),
                ft.FilledButton(
                    content=ft.Text("Confirmar Ajuste", color=T.ON_NEON, weight=ft.FontWeight.BOLD),
                    on_click=_salvar_ajuste,
                    style=ft.ButtonStyle(bgcolor=T.PRIMARY, shape=ft.RoundedRectangleBorder(radius=10)),
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, modal_aj)

    # ── Modal de Retirar / Resgatar Dinheiro (Dívidas & Quitações) ────────────
    def abrir_modal_retirar(caixinha: dict, ao_concluir=None):
        cid = str(caixinha.get("id"))
        nome = caixinha.get("nome", "DemBox")
        saldo_atual = round(float(caixinha.get("saldo_atual", 0) or 0), 2)

        if saldo_atual <= 0:
            mostrar_feedback(page, f"Não há saldo em caixa para retirar de '{nome}'.", "alerta")
            return

        txt_valor = ft.TextField(
            label="Valor a Retirar / Resgatar (R$) *",
            hint_text="Ex: 100,00",
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="R$ ",
            value="",
            autofocus=True,
            **T.campo_estilo(),
        )

        def _preencher_retirada(v: float):
            txt_valor.value = f"{v:.2f}".replace(".", ",")
            try:
                txt_valor.update()
            except Exception:
                pass

        row_atalhos_ret = ft.Row(spacing=6, run_spacing=6, wrap=True)
        opcoes_ret = [v for v in (50.0, 100.0, 200.0) if v < saldo_atual - 0.01]
        opcoes_ret.append(saldo_atual)
        for v_op in opcoes_ret:
            eh_tudo = abs(v_op - saldo_atual) < 0.01
            lbl_op = f"Tirar tudo ({formatar_moeda(v_op)})" if eh_tudo else f"R$ {v_op:.0f}"
            row_atalhos_ret.controls.append(
                ft.Container(
                    padding=pad(h=9, v=4),
                    bgcolor=T.SURFACE_ALT,
                    border_radius=12,
                    border=borda(1, T.WARNING if eh_tudo else T.BORDER),
                    ink=True,
                    on_click=lambda _, v=v_op: _preencher_retirada(v),
                    content=ft.Text(
                        lbl_op,
                        size=10.5,
                        weight=ft.FontWeight.BOLD if eh_tudo else ft.FontWeight.W_600,
                        color=T.WARNING if eh_tudo else T.TEXT_PRIMARY,
                    ),
                )
            )

        try:
            contas = db.listar_contas() or []
        except Exception:
            contas = []
        conta_id_padrao = str(caixinha.get("conta_id") or "")
        conta_sel, row_contas = _criar_seletor_pilulas_contas(contas, conta_id_padrao)

        txt_desc = ft.TextField(
            label="Motivo / Observação (Opcional)",
            value=f"Resgate / Retirada · {nome}",
            **T.campo_estilo(),
        )

        campo_data_retirada = DatePickerField(
            page=page,
            label="Data da Retirada *",
            data_inicial=_data_referencia_periodo(),
            mostrar_atalhos=True,
            atalhos=("ontem", "hoje"),
            titulo_modal="Data da Retirada",
            cor_destaque=T.WARNING,
            compacto=True,
        )

        modal = None

        def confirmar_retirada(_):
            val_str = (txt_valor.value or "").replace(",", ".").replace("R$", "").strip()
            try:
                val = round(float(val_str or 0), 2)
                if val <= 0:
                    raise ValueError
            except ValueError:
                mostrar_feedback(page, "Informe um valor válido maior que zero.", "alerta")
                return

            if val > saldo_atual + 0.005:
                mostrar_feedback(page, f"Valor maior que o saldo guardado disponível ({formatar_moeda(saldo_atual)}).", "alerta")
                return

            conta_escolhida = (conta_sel[0] or "").strip()
            if not conta_escolhida:
                mostrar_feedback(page, "Selecione para qual Conta Bancária o dinheiro vai voltar.", "alerta")
                return

            nome_conta = "Conta"
            for cta in contas:
                if str(cta.get("id")) == conta_escolhida:
                    nome_conta = cta.get("nome", "Conta")
                    break

            fechar_dialogo(page, modal)
            spinner.visible = True
            _safe_update()
            try:
                db.retirar_saldo_caixinha(
                    caixinha_id=cid,
                    valor=val,
                    conta_id=conta_escolhida,
                    descricao=txt_desc.value.strip() or f"Resgate / Retirada · {nome}",
                    data_resgate=campo_data_retirada.iso_value,
                )
                mostrar_feedback(
                    page,
                    f"{formatar_moeda(val)} resgatados de '{nome}' de volta para '{nome_conta}'!",
                    "sucesso",
                )
                carregar_dados(inicial=False, forcar=True)
                if callable(ao_concluir):
                    ao_concluir()
            except Exception as ex:
                spinner.visible = False
                _safe_update()
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao retirar valor. Tente novamente."), "erro")

        modal = ft.AlertDialog(
            modal=True,
            title=ft.Row([
                ft.Icon(ft.Icons.OUTPUT_ROUNDED, color=T.WARNING, size=22),
                ft.Text(f"Retirar Dinheiro · {nome}", size=16, weight=ft.FontWeight.BOLD),
            ], spacing=8),
            content=ft.Container(
                width=450,
                content=ft.Column(
                    spacing=11,
                    tight=True,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[
                        ft.Container(
                            padding=pad(h=10, v=7),
                            bgcolor=T.SURFACE_ALT,
                            border_radius=8,
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text("Disponível em caixa p/ resgatar:", size=11.5, color=T.TEXT_MUTED),
                                    ft.Text(formatar_moeda(saldo_atual), size=13, weight=ft.FontWeight.BOLD, color=T.PRIMARY),
                                ],
                            ),
                        ),
                        txt_valor,
                        row_atalhos_ret,
                        campo_data_retirada,
                        ft.Column([
                            ft.Text("Para qual Conta Bancária o dinheiro vai voltar? *", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                            row_contas,
                        ], spacing=5),
                        txt_desc,
                        ft.Container(
                            padding=pad(h=10, v=8),
                            bgcolor=T.SURFACE_ALT,
                            border_radius=8,
                            border=borda(1, T.WARNING),
                            content=ft.Row([
                                ft.Icon(ft.Icons.ACCOUNT_BALANCE_ROUNDED, color=T.WARNING, size=16),
                                ft.Text(
                                    "Diminui o saldo guardado desta dívida, devolve o valor para a Conta Bancária escolhida e registra no Raio-X sem distorcer seus 6 Potes.",
                                    size=11,
                                    color=T.TEXT_PRIMARY,
                                    expand=True,
                                ),
                            ], spacing=8),
                        ),
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, modal)),
                ft.FilledButton(
                    "Confirmar Retirada",
                    on_click=confirmar_retirada,
                    style=ft.ButtonStyle(
                        bgcolor=T.WARNING,
                        shape=ft.RoundedRectangleBorder(radius=8),
                        padding=pad(h=16, v=10),
                    ),
                ),
            ],
        )
        abrir_dialogo(page, modal)

    # ── Modal de Pagar/Abater Dívida ou Deduzir Gasto (Etapa B) ────────────────
    def abrir_modal_deduzir(caixinha: dict, ao_concluir=None):
        cid = str(caixinha.get("id"))
        nome = caixinha.get("nome", "DemBox")
        eh_divida = _eh_modo_divida(caixinha)
        saldo_atual = float(caixinha.get("saldo_atual", 0) or 0)
        falta_div = float(caixinha.get("falta_guardar", 0) or 0)

        origem_abate = ["caixinha" if (not eh_divida or saldo_atual > 0) else "conta"]
        try:
            contas_ab = db.listar_contas() or [] if eh_divida else []
        except Exception:
            contas_ab = []
        conta_padrao_ab = str(caixinha.get("conta_id") or (contas_ab[0]["id"] if contas_ab else ""))
        conta_sel_ab, row_contas_ab = _criar_seletor_pilulas_contas(contas_ab, conta_padrao_ab) if eh_divida else ([""], ft.Row())
        box_conta_ab = ft.Column(
            visible=(eh_divida and origem_abate[0] == "conta"),
            spacing=5,
            tight=True,
            controls=[
                ft.Text("Conta Bancária de Origem *", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                row_contas_ab,
            ],
        )
        txt_info_ab = ft.Text(
            "Utiliza o dinheiro que você já havia guardado neste DemBox para pagar o credor (sem debitar sua conta bancária uma segunda vez)."
            if eh_divida
            else "Reduz o saldo disponível deste DemBox sem novo débito bancário (pois o valor já foi provisionado na entrada).",
            size=11,
            color=T.TEXT_MUTED,
            expand=True,
        )
        row_origem_ab = ft.Row(spacing=8, visible=eh_divida)

        def _render_origem_ab():
            if not eh_divida:
                return
            usa_cx = origem_abate[0] == "caixinha"
            bg_cx, fg_cx = estilo_badge_adaptativo(T.INFO)
            bg_ct, fg_ct = estilo_badge_adaptativo(T.PRIMARY)
            row_origem_ab.controls = [
                ft.Container(
                    expand=True,
                    padding=pad(h=10, v=8),
                    bgcolor=bg_cx if usa_cx else T.SURFACE_ALT,
                    border=borda(1.5 if usa_cx else 1, T.INFO if usa_cx else T.BORDER),
                    border_radius=9,
                    ink=True,
                    alignment=T.centro(),
                    on_click=lambda _: _set_origem_ab("caixinha"),
                    content=ft.Text(
                        "Saldo guardado",
                        size=11.5,
                        weight=ft.FontWeight.W_700 if usa_cx else ft.FontWeight.W_500,
                        color=fg_cx if usa_cx else T.TEXT_MUTED,
                    ),
                ),
                ft.Container(
                    expand=True,
                    padding=pad(h=10, v=8),
                    bgcolor=bg_ct if not usa_cx else T.SURFACE_ALT,
                    border=borda(1.5 if not usa_cx else 1, T.PRIMARY if not usa_cx else T.BORDER),
                    border_radius=9,
                    ink=True,
                    alignment=T.centro(),
                    on_click=lambda _: _set_origem_ab("conta"),
                    content=ft.Text(
                        "Direto da conta",
                        size=11.5,
                        weight=ft.FontWeight.W_700 if not usa_cx else ft.FontWeight.W_500,
                        color=fg_ct if not usa_cx else T.TEXT_MUTED,
                    ),
                ),
            ]
            box_conta_ab.visible = not usa_cx
            txt_info_ab.value = (
                "Utiliza o dinheiro que você já havia guardado neste DemBox para pagar o credor (sem debitar sua conta bancária nem o pote uma segunda vez)."
                if usa_cx
                else "Debita a conta bancária selecionada uma única vez, contabiliza uma única vez no pote e reduz o saldo devedor + provisões futuras."
            )

        def _set_origem_ab(nova_orig: str):
            origem_abate[0] = nova_orig
            _render_origem_ab()
            try:
                page.update()
            except Exception:
                pass

        _render_origem_ab()

        val_init_ab = saldo_atual if (eh_divida and saldo_atual > 0) else (falta_div if (eh_divida and 0 < falta_div <= 500) else 0.0)
        txt_valor = ft.TextField(
            label="Valor Entregue ao Credor / Abatido (R$) *" if eh_divida else "Valor Gasto (R$) *",
            hint_text="Ex: 150,00",
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="R$ ",
            value=f"{val_init_ab:.2f}".replace(".", ",") if val_init_ab > 0 else "",
            autofocus=True,
            **T.campo_estilo(),
        )
        txt_desc = ft.TextField(
            label="Observação do Pagamento / Abatimento *" if eh_divida else "Descrição do Gasto *",
            hint_text=f"Ex: Pagamento p/ {nome}..." if eh_divida else "Ex: Gasolina, Seguro, Manutenção...",
            value=f"Pagamento / Abatimento · {nome}" if eh_divida else "",
            **T.campo_estilo(),
        )

        data_gasto_sel = [date.today()]
        card_data_gasto = DatePickerField(
            page=page,
            label="Data do Pagamento *" if eh_divida else "Data do Gasto *",
            data_inicial=data_gasto_sel[0],
            on_change=lambda nova_dt: data_gasto_sel.__setitem__(0, nova_dt),
            mostrar_atalhos=True,
            atalhos=("ontem", "hoje"),
            titulo_modal="Selecionar Data",
            compacto=True,
        )

        modal = None

        def confirmar_deducao(_):
            val_str = (txt_valor.value or "").replace(",", ".").replace("R$", "").strip()
            try:
                val = float(val_str or 0)
                if val <= 0:
                    raise ValueError
            except ValueError:
                mostrar_feedback(page, "Informe um valor válido maior que zero.", "alerta")
                return

            desc_informada = (txt_desc.value or "").strip()
            if not desc_informada:
                mostrar_feedback(page, "Informe uma descrição para o lançamento (ex: Gasolina, Seguro).", "alerta")
                return

            try:
                if eh_divida and origem_abate[0] == "conta":
                    cta_ab = conta_sel_ab[0] if conta_sel_ab else ""
                    if not cta_ab:
                        mostrar_feedback(page, "Selecione a conta bancária de origem.", "alerta")
                        return
                    db.abater_divida_direto_conta(
                        caixinha_id=cid,
                        valor=val,
                        conta_id=cta_ab,
                        descricao=desc_informada,
                        data_pagamento=data_gasto_sel[0].isoformat(),
                        pote_id=caixinha.get("pote_id"),
                    )
                else:
                    db.deduzir_saldo_caixinha(
                        caixinha_id=cid,
                        valor=val,
                        descricao=desc_informada,
                        data_gasto=data_gasto_sel[0].isoformat(),
                    )
                fechar_dialogo(page, modal)
                msg = (
                    f"{formatar_moeda(val)} registrados como pagos/abatidos na dívida '{nome}'!"
                    if eh_divida
                    else f"'{desc_informada}' ({formatar_moeda(val)}) registrado no DemBox '{nome}' e sincronizado nos Relatórios!"
                )
                mostrar_feedback(page, msg, "sucesso")
                carregar_dados(inicial=False, forcar=True)
                if callable(ao_concluir):
                    ao_concluir()
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao registrar. Tente novamente."), "erro")

        modal = ft.AlertDialog(
            modal=False,
            title=ft.Row([
                ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED if eh_divida else ft.Icons.MONEY_OFF_CSRED_ROUNDED, color=T.INFO if eh_divida else T.DESPESA, size=22),
                ft.Text(f"{'Pagar / Abater Dívida' if eh_divida else 'Deduzir Gasto'} · {nome}", size=16, weight=ft.FontWeight.BOLD),
            ], spacing=8),
            content=ft.Container(
                width=430,
                content=ft.Column(
                    spacing=12,
                    tight=True,
                    controls=[
                        ft.Container(
                            padding=pad(h=10, v=7),
                            bgcolor=T.SURFACE_ALT,
                            border_radius=8,
                            content=ft.Text(
                                f"Saldo guardado disponível para usar: {formatar_moeda(saldo_atual)}",
                                color=T.PRIMARY if saldo_atual > 0 else T.TEXT_MUTED,
                                weight=ft.FontWeight.W_600,
                                size=12,
                            ),
                        ),
                        row_origem_ab,
                        box_conta_ab,
                        txt_valor,
                        txt_desc,
                        card_data_gasto,
                        ft.Container(
                            padding=pad(h=10, v=8),
                            bgcolor=T.SURFACE_ALT,
                            border_radius=8,
                            content=ft.Row([
                                ft.Icon(ft.Icons.LOCK_CLOCK_ROUNDED, color=T.TEXT_MUTED, size=15),
                                txt_info_ab,
                            ], spacing=6),
                        ),
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, modal)),
                ft.FilledButton(
                    "Confirmar Abatimento" if eh_divida else "Registrar Gasto",
                    on_click=confirmar_deducao,
                    style=ft.ButtonStyle(
                        bgcolor=T.INFO if eh_divida else T.DESPESA,
                        shape=ft.RoundedRectangleBorder(radius=8),
                        padding=pad(h=16, v=10),
                    ),
                ),
            ],
        )
        abrir_dialogo(page, modal)

    # ── Raio-X Detalhado ao Clicar no Card (Histórico na Ponta do Lápis) ──────
    # ------------------------------------------------------------------
    # Mini-Sistema de Gestão de Saldo: Cobrir Negativo, Transferir e Virada de Mês
    # ------------------------------------------------------------------
    def _mes_relativo_iso(deslocamento_meses: int) -> str:
        est = obter_estado_periodo_atual(page)
        base_dt = est.get("data_inicio") or date.today().replace(day=1)
        ano = base_dt.year
        mes = base_dt.month + deslocamento_meses
        while mes > 12:
            mes -= 12
            ano += 1
        while mes < 1:
            mes += 12
            ano -= 1
        return date(ano, mes, 1).isoformat()

    def executar_transferir_mes_dembox(caixinha: dict, direcao: str = "proximo", ao_concluir=None):
        cid = str(caixinha.get("id"))
        nome = caixinha.get("nome", "DemBox")
        saldo_atual = float(caixinha.get("saldo_disponivel", caixinha.get("saldo_atual", 0)) or 0)
        saldo_ant = float(caixinha.get("saldo_anterior", 0) or 0)
        valor_op = round(saldo_ant if direcao == "anterior" else saldo_atual, 2)
        if valor_op <= 0:
            mostrar_feedback(page, "Não há saldo positivo disponível para transferir.", "alerta")
            return
        mes_orig = _mes_relativo_iso(-1 if direcao == "anterior" else 0)
        mes_dest = _mes_relativo_iso(0 if direcao == "anterior" else 1)
        try:
            if hasattr(db, "transferir_saldo_mes_dembox"):
                db.transferir_saldo_mes_dembox(
                    caixinha_id=cid,
                    valor=valor_op,
                    mes_origem=mes_orig,
                    mes_destino=mes_dest,
                )
            else:
                db.ajustar_saldo_caixinha(
                    caixinha_id=cid,
                    novo_saldo=max(0.0, saldo_atual + (valor_op if direcao == "anterior" else -valor_op)),
                    descricao=f"Transferência de mês ({mes_orig[:7]} → {mes_dest[:7]})",
                )
            rot = "puxado do mês anterior" if direcao == "anterior" else "enviado para o próximo mês"
            mostrar_feedback(page, f"{formatar_moeda(valor_op)} {rot} em '{nome}'!", "sucesso")
            carregar_dados(forcar=True)
            if callable(ao_concluir):
                ao_concluir()
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao transferir saldo entre meses. Tente novamente."), "erro")

    def abrir_modal_transferir_dembox(caixinha: dict, ao_concluir=None):
        cid = str(caixinha.get("id"))
        nome = caixinha.get("nome", "DemBox")
        saldo_disp = round(float(caixinha.get("saldo_disponivel", caixinha.get("saldo_atual", 0)) or 0), 2)
        if saldo_disp <= 0:
            mostrar_feedback(page, "Sem saldo positivo disponível para transferir.", "alerta")
            return
        outros = [c for c in caixinhas_lista if str(c.get("id")) != cid]
        if not outros:
            mostrar_feedback(page, "Crie outro DemBox para transferir saldo.", "alerta")
            return

        dd_destino = ft.Dropdown(
            label="DemBox de Destino *",
            value=str(outros[0]["id"]),
            options=[
                ft.dropdown.Option(
                    key=str(o["id"]),
                    text=f"{o.get('nome', 'DemBox')} · Saldo: {formatar_moeda(float(o.get('saldo_disponivel', o.get('saldo_atual', 0)) or 0))}",
                )
                for o in outros
            ],
            border_color=T.BORDER,
            focused_border_color=T.PRIMARY,
            border_radius=10,
            bgcolor=T.SURFACE_ALT,
            text_size=13,
        )
        txt_val = ft.TextField(
            label="Valor a transferir (R$) *",
            value=f"{saldo_disp:.2f}".replace(".", ","),
            prefix=ft.Text("R$ ", color=T.PRIMARY, weight=ft.FontWeight.BOLD),
            keyboard_type=ft.KeyboardType.NUMBER,
            border_color=T.BORDER,
            focused_border_color=T.PRIMARY,
            border_radius=10,
            bgcolor=T.SURFACE_ALT,
            text_size=14,
            on_change=criar_handler_moeda(),
        )
        txt_desc = ft.TextField(
            label="Descrição (opcional)",
            value=f"Transferência de {nome}",
            border_color=T.BORDER,
            focused_border_color=T.PRIMARY,
            border_radius=10,
            bgcolor=T.SURFACE_ALT,
            text_size=13,
        )

        def _confirmar(_):
            val = parse_moeda_br(txt_val.value)
            dest_id = dd_destino.value
            if val <= 0:
                mostrar_feedback(page, "Informe um valor maior que zero.", "alerta")
                return
            if val > saldo_disp + 0.005:
                mostrar_feedback(page, f"Valor maior que o disponível ({formatar_moeda(saldo_disp)}).", "alerta")
                return
            if not dest_id:
                mostrar_feedback(page, "Selecione o DemBox de destino.", "alerta")
                return
            try:
                dt_tr = _data_referencia_periodo().isoformat()
                db.transferir_entre_demboxes(
                    origem_id=cid,
                    destino_id=dest_id,
                    valor=val,
                    data=dt_tr,
                    descricao=txt_desc.value.strip() or f"Transferência de {nome}",
                )
                fechar_dialogo(page, dlg_tr)
                mostrar_feedback(page, f"{formatar_moeda(val)} transferidos com sucesso!", "sucesso")
                carregar_dados(forcar=True)
                if callable(ao_concluir):
                    ao_concluir()
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao transferir. Tente novamente."), "erro")

        dlg_tr = ft.AlertDialog(
            modal=True,
            bgcolor=T.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=16),
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.SWAP_HORIZ_ROUNDED, color=T.PRIMARY, size=22),
                    ft.Text(f"Transferir de {nome}", size=16, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY, expand=True),
                ],
            ),
            content=ft.Container(
                width=420,
                content=ft.Column(
                    tight=True,
                    spacing=12,
                    controls=[
                        ft.Text(f"Disponível: {formatar_moeda(saldo_disp)} (100% neutro para Contas e 6 Potes)", size=11.5, color=T.TEXT_MUTED),
                        dd_destino,
                        txt_val,
                        txt_desc,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg_tr)),
                ft.FilledButton(
                    "Transferir",
                    on_click=_confirmar,
                    style=ft.ButtonStyle(bgcolor=T.PRIMARY, color=T.ON_NEON, shape=ft.RoundedRectangleBorder(radius=8)),
                ),
            ],
        )
        abrir_dialogo(page, dlg_tr)

    def abrir_modal_cobrir_saldo(caixinha: dict, ao_concluir=None):
        cid = str(caixinha.get("id"))
        nome = caixinha.get("nome", "DemBox")
        saldo_atual = round(float(caixinha.get("saldo_disponivel", caixinha.get("saldo_atual", 0)) or 0), 2)
        valor_meta = round(float(caixinha.get("valor_meta", 0) or 0), 2)
        deficit = round(abs(min(0.0, saldo_atual)), 2) or 10.0

        origem_sel = ["conta"]
        contas_disp = db.listar_contas() or []
        outros_boxes = [
            c for c in caixinhas_lista
            if str(c.get("id")) != cid and float(c.get("saldo_disponivel", c.get("saldo_atual", 0)) or 0) > 0
        ]

        txt_preview_cobrir = ft.Text("", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY)
        box_preview_cobrir = ft.Container(
            padding=pad(h=10, v=8),
            bgcolor=T.SURFACE_ALT,
            border_radius=10,
            border=borda(1, T.PRIMARY),
            content=txt_preview_cobrir,
        )

        txt_val = ft.TextField(
            label="Valor do abastecimento / cobertura (R$) *",
            value=f"{deficit:.2f}".replace(".", ","),
            prefix=ft.Text("R$ ", color=T.DESPESA, weight=ft.FontWeight.BOLD),
            keyboard_type=ft.KeyboardType.NUMBER,
            border_color=T.BORDER,
            focused_border_color=T.PRIMARY,
            border_radius=10,
            bgcolor=T.SURFACE_ALT,
            text_size=14,
        )

        def _atualizar_preview_cobrir(_=None):
            val_dig = parse_moeda_br(txt_val.value)
            novo_saldo_prev = round(saldo_atual + val_dig, 2)
            txt_preview_cobrir.value = (
                f"Saldo atual: {formatar_moeda(saldo_atual)}  +  "
                f"Abastecimento: {formatar_moeda(val_dig)}  =  "
                f"Novo saldo na DemBox: {formatar_moeda(novo_saldo_prev)}"
            )
            cor_prev = T.RECEITA if novo_saldo_prev >= 0 else T.DESPESA
            txt_preview_cobrir.color = cor_prev
            box_preview_cobrir.border = borda(1, cor_prev)
            try:
                box_preview_cobrir.update()
            except Exception:
                pass

        txt_val.on_change = criar_handler_moeda(_atualizar_preview_cobrir)
        _atualizar_preview_cobrir()

        def _aplicar_atalho_cobrir(v_alvo: float):
            txt_val.value = f"{v_alvo:.2f}".replace(".", ",")
            try:
                txt_val.update()
            except Exception:
                pass
            _atualizar_preview_cobrir()

        chips_atalho_cobrir: list[ft.Control] = []
        if valor_meta > 0.005:
            chips_atalho_cobrir.append(
                ft.Container(
                    padding=pad(h=10, v=6),
                    bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.12),
                    border_radius=12,
                    border=borda(1, T.PRIMARY),
                    ink=True,
                    on_click=lambda _, v=valor_meta: _aplicar_atalho_cobrir(v),
                    content=ft.Text(
                        f"Abastecer meta do mês ({formatar_moeda(valor_meta)})",
                        size=11,
                        weight=ft.FontWeight.BOLD,
                        color=T.PRIMARY,
                    ),
                )
            )
        if saldo_atual < -0.005:
            chips_atalho_cobrir.append(
                ft.Container(
                    padding=pad(h=10, v=6),
                    bgcolor=T.cor_com_opacidade(T.DESPESA, 0.10),
                    border_radius=12,
                    border=borda(1, T.DESPESA),
                    ink=True,
                    on_click=lambda _, v=deficit: _aplicar_atalho_cobrir(v),
                    content=ft.Text(
                        f"Cobrir apenas o negativo ({formatar_moeda(deficit)})",
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=T.DESPESA,
                    ),
                )
            )
        row_atalhos_cobrir = ft.Row(spacing=6, run_spacing=6, wrap=True, controls=chips_atalho_cobrir)
        dd_conta = ft.Dropdown(
            label="Conta Bancária de Origem *",
            value=str(caixinha.get("conta_id") or (contas_disp[0]["id"] if contas_disp else "")),
            options=[ft.dropdown.Option(key=str(c["id"]), text=c.get("nome", "Conta")) for c in contas_disp],
            border_color=T.BORDER,
            focused_border_color=T.PRIMARY,
            border_radius=10,
            bgcolor=T.SURFACE_ALT,
            text_size=13,
            visible=True,
        )
        dd_box = ft.Dropdown(
            label="Outro DemBox de Origem *",
            value=str(outros_boxes[0]["id"]) if outros_boxes else "",
            options=[
                ft.dropdown.Option(
                    key=str(o["id"]),
                    text=f"{o.get('nome', 'DemBox')} · {formatar_moeda(float(o.get('saldo_disponivel', o.get('saldo_atual', 0)) or 0))}",
                )
                for o in outros_boxes
            ],
            border_color=T.BORDER,
            focused_border_color=T.PRIMARY,
            border_radius=10,
            bgcolor=T.SURFACE_ALT,
            text_size=13,
            visible=False,
        )
        lbl_mes_info = ft.Text(
            "Puxa a sobra disponível do mês anterior deste DemBox para cobrir o saldo negativo.",
            size=11.5,
            color=T.TEXT_MUTED,
            visible=False,
        )
        row_origens = ft.Row(spacing=6, wrap=True)

        def _render_origens():
            row_origens.controls.clear()
            opcs = [
                ("conta", "Conta Bancária", ft.Icons.ACCOUNT_BALANCE_ROUNDED),
                ("dembox", "Outro DemBox", ft.Icons.INVENTORY_2_ROUNDED),
                ("mes_anterior", "Sobra Outro Mês", ft.Icons.HISTORY_ROUNDED),
            ]
            for k, lbl, ic in opcs:
                ativo = (origem_sel[0] == k)
                row_origens.controls.append(
                    ft.Container(
                        padding=pad(h=10, v=6),
                        bgcolor=T.PRIMARY if ativo else T.SURFACE_ALT,
                        border_radius=8,
                        border=borda(1, T.PRIMARY if ativo else T.BORDER),
                        ink=True,
                        on_click=lambda _, key=k: _pick_origem(key),
                        content=ft.Row(
                            spacing=4,
                            tight=True,
                            controls=[
                                ft.Icon(ic, size=14, color=T.ON_NEON if ativo else T.TEXT_MUTED),
                                ft.Text(lbl, size=11.5, weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_500, color=T.ON_NEON if ativo else T.TEXT_PRIMARY),
                            ],
                        ),
                    )
                )
            dd_conta.visible = (origem_sel[0] == "conta")
            dd_box.visible = (origem_sel[0] == "dembox")
            lbl_mes_info.visible = (origem_sel[0] == "mes_anterior")
            try:
                page.update()
            except Exception:
                pass

        def _pick_origem(key: str):
            origem_sel[0] = key
            _render_origens()

        _render_origens()

        def _confirmar_cobrir(_):
            val = parse_moeda_br(txt_val.value)
            if val <= 0:
                mostrar_feedback(page, "Informe um valor maior que zero.", "alerta")
                return
            orig = origem_sel[0]
            try:
                dt_cob = _data_referencia_periodo().isoformat()
                if hasattr(db, "cobrir_saldo_dembox"):
                    db.cobrir_saldo_dembox(
                        caixinha_id=cid,
                        valor=val,
                        origem_tipo="mes" if orig == "mes_anterior" else orig,
                        conta_id=dd_conta.value if orig == "conta" else None,
                        caixinha_origem_id=dd_box.value if orig == "dembox" else None,
                        mes_origem=_mes_relativo_iso(-1) if orig == "mes_anterior" else None,
                        data=dt_cob,
                    )
                elif orig == "dembox":
                    if not dd_box.value:
                        mostrar_feedback(page, "Selecione o DemBox de origem.", "alerta")
                        return
                    db.transferir_entre_demboxes(dd_box.value, cid, val, data=dt_cob, descricao=f"Cobertura de saldo · {nome}")
                else:
                    db.injetar_saldo_caixinha(
                        caixinha_id=cid,
                        valor=val,
                        conta_id=dd_conta.value if orig == "conta" else None,
                        pote_id=caixinha.get("pote_id"),
                        data_aporte=dt_cob,
                        descricao=f"Cobertura de saldo · {nome}",
                    )
                fechar_dialogo(page, dlg_cob)
                mostrar_feedback(page, f"Saldo de '{nome}' coberto com {formatar_moeda(val)}!", "sucesso")
                carregar_dados(forcar=True)
                if callable(ao_concluir):
                    ao_concluir()
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao cobrir saldo. Tente novamente."), "erro")

        dlg_cob = ft.AlertDialog(
            modal=True,
            bgcolor=T.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=16),
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.HEALING_ROUNDED, color=T.DESPESA, size=22),
                    ft.Text(f"Cobrir Saldo · {nome}", size=16, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY, expand=True),
                ],
            ),
            content=ft.Container(
                width=440,
                content=ft.Column(
                    tight=True,
                    spacing=12,
                    controls=[
                        ft.Text(f"Saldo atual: {formatar_moeda(saldo_atual)}. Escolha de onde virá o recurso:", size=12, color=T.TEXT_MUTED),
                        row_origens,
                        *( [row_atalhos_cobrir] if chips_atalho_cobrir else [] ),
                        txt_val,
                        box_preview_cobrir,
                        dd_conta,
                        dd_box,
                        lbl_mes_info,
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg_cob)),
                ft.FilledButton(
                    "Cobrir Saldo",
                    on_click=_confirmar_cobrir,
                    style=ft.ButtonStyle(bgcolor=T.DESPESA, color=T.ON_PRIMARY, shape=ft.RoundedRectangleBorder(radius=8)),
                ),
            ],
        )
        abrir_dialogo(page, dlg_cob)

    page._caixinhas_abrir_modal_cobrir_saldo = abrir_modal_cobrir_saldo
    page._caixinhas_abrir_modal_provisionar = abrir_modal_provisionar

    def abrir_raio_x_dembox(caixinha: dict):
        cid = str(caixinha.get("id"))
        modal_rx = None
        corpo_rx = ft.Column(spacing=12, tight=True, scroll=ft.ScrollMode.AUTO)
        eh_div_inicial = _eh_modo_divida(caixinha)
        # Provisão Mensal começa filtrada pelo Mês/Período do topo; Dívidas começam no Histórico Completo
        escopo_rx = ["todos" if eh_div_inicial else "mes"]

        def _apos_alterar_rx():
            _popular_raio_x()
            try:
                corpo_rx.update()
            except Exception:
                pass
            carregar_dados(inicial=False, forcar=True)

        def _confirmar_excluir_item_rx(item_h: dict):
            desc_del = item_h.get("descricao") or "este registro"
            val_del = formatar_moeda(float(item_h.get("valor", 0) or 0))
            lanc_ref = item_h.get("lancamento") or {}
            lid_del = item_h.get("lancamento_id")
            eh_prov_rec = bool(
                eh_div_inicial
                and lid_del
                and (lanc_ref.get("recorrente_id") or lanc_ref.get("serie_id"))
                and str(lanc_ref.get("subtipo") or "").strip().lower() == "provisionamento"
            )
            eh_pago_estorno = bool(
                eh_div_inicial
                and str(item_h.get("status") or lanc_ref.get("status") or "").strip().lower() == "pago"
                and str(lanc_ref.get("subtipo") or "").strip().lower() == "provisionamento"
            )
            dlg_del = None

            def _exec_del(escopo: str = "individual"):
                fechar_dialogo(page, dlg_del)
                try:
                    if eh_prov_rec and hasattr(db, "cancelar_provisao_divida"):
                        db.cancelar_provisao_divida(str(lid_del), escopo=escopo)
                    else:
                        db.excluir_movimentacao_caixinha(
                            caixinha_id=cid,
                            mov_id=item_h.get("mov_id"),
                            lancamento_id=lid_del,
                        )
                    msg_ok = (
                        f"Estorno atômico de '{desc_del}' ({val_del}) concluído! Banco e dívida recalculados."
                        if eh_pago_estorno
                        else f"'{desc_del}' ({val_del}) excluído e saldo recalculado!"
                    )
                    mostrar_feedback(page, msg_ok, "sucesso")
                    _apos_alterar_rx()
                except Exception as ex:
                    mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao excluir registro. Tente novamente."), "erro")

            if eh_prov_rec:
                aviso_est = (
                    " Esta provisão já está Paga: o estorno devolverá o valor à conta bancária de origem e atualizará a dívida."
                    if eh_pago_estorno
                    else ""
                )
                dlg_del = ft.AlertDialog(
                    modal=False,
                    title=ft.Text("Cancelar Provisão Recorrente", size=15, weight=ft.FontWeight.BOLD),
                    content=ft.Text(
                        f"Escolha o escopo para cancelar '{desc_del}' ({val_del}):{aviso_est}",
                        size=13,
                        color=T.TEXT_PRIMARY,
                    ),
                    actions=[
                        ft.TextButton("Voltar", on_click=lambda _: fechar_dialogo(page, dlg_del)),
                        ft.OutlinedButton(
                            "Aplicar somente neste mês",
                            on_click=lambda _: _exec_del("individual"),
                            style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=8)),
                        ),
                        ft.FilledButton(
                            "Aplicar neste e em todos os meses futuros",
                            on_click=lambda _: _exec_del("proximos"),
                            style=ft.ButtonStyle(bgcolor=T.DESPESA, shape=ft.RoundedRectangleBorder(radius=8)),
                        ),
                    ],
                )
            else:
                dlg_del = ft.AlertDialog(
                    modal=False,
                    title=ft.Text("Estornar / Excluir Lançamento" if eh_pago_estorno else "Excluir Lançamento do DemBox", size=15, weight=ft.FontWeight.BOLD),
                    content=ft.Text(
                        f"Deseja estornar '{desc_del}' ({val_del})? O valor retornará à conta bancária de origem e o saldo da dívida + provisões futuras serão recalculados."
                        if eh_pago_estorno
                        else f"Deseja excluir '{desc_del}' ({val_del})? O saldo do DemBox e dos relatórios será recalculado automaticamente."
                    ),
                    actions=[
                        ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg_del)),
                        ft.FilledButton(
                            "Confirmar Estorno" if eh_pago_estorno else "Excluir",
                            on_click=lambda _: _exec_del("individual"),
                            style=ft.ButtonStyle(bgcolor=T.DESPESA, shape=ft.RoundedRectangleBorder(radius=8)),
                        ),
                    ],
                )
            abrir_dialogo(page, dlg_del)

        def _editar_item_rx(item_h: dict):
            lanc_obj = item_h.get("lancamento")
            lid = item_h.get("lancamento_id")
            if not lanc_obj and lid:
                try:
                    lanc_obj = db.obter_lancamento_por_id(lid) if hasattr(db, "obter_lancamento_por_id") else None
                except Exception:
                    lanc_obj = None
            if lanc_obj:
                abrir_lancamento(
                    page,
                    lancamento=lanc_obj,
                    on_saved=_apos_alterar_rx,
                )
            else:
                mostrar_feedback(page, "Este registro legado não possui lançamento vinculado. Exclua e registre novamente se necessário.", "alerta")

        def _trocar_escopo_rx(novo_escopo: str):
            escopo_rx[0] = novo_escopo
            _popular_raio_x()
            try:
                corpo_rx.update()
            except Exception:
                pass

        def _popular_raio_x():
            corpo_rx.controls.clear()
            estado_p = obter_estado_periodo_atual(page)
            dt_ini_rx = estado_p["data_inicio"].isoformat() if (escopo_rx[0] == "mes" and estado_p.get("data_inicio")) else None
            dt_fim_rx = estado_p["data_fim"].isoformat() if (escopo_rx[0] == "mes" and estado_p.get("data_fim")) else None

            pacote_rx = db.obter_extrato_caixinha(cid, data_inicio=dt_ini_rx, data_fim=dt_fim_rx) or {}
            cx = pacote_rx.get("caixinha") or caixinha
            historico = pacote_rx.get("historico") or []

            eh_divida = _eh_modo_divida(cx)
            meta = float(pacote_rx.get("valor_meta", cx.get("valor_meta", 0)) or 0)
            guardado = float(pacote_rx.get("total_guardado", cx.get("total_guardado", 0)) or 0)
            abatido = float(pacote_rx.get("valor_consumido", pacote_rx.get("total_abatido", cx.get("valor_consumido", cx.get("total_abatido", 0)))) or 0)
            previsto = float(pacote_rx.get("valor_previsto", cx.get("valor_previsto", cx.get("total_previsto", 0))) or 0)
            saldo = float(pacote_rx.get("saldo_disponivel", pacote_rx.get("saldo_atual", cx.get("saldo_disponivel", cx.get("saldo_atual", 0)))) or 0)
            cobertura = float(pacote_rx.get("cobertura") if pacote_rx.get("cobertura") is not None else (saldo - previsto))
            saldo_anterior = float(pacote_rx.get("saldo_anterior", cx.get("saldo_anterior", 0)) or 0)
            falta = float(pacote_rx.get("falta_guardar", max(0.0, meta - (guardado if eh_divida else saldo))) or 0)
            pct = float(pacote_rx.get("pct_conquista", 0) or 0)
            cor_cx = T.DESPESA if saldo < -0.005 else (cx.get("cor") or T.PRIMARY)

            def _mini_kpi(lbl: str, val_str: str, cor_v: str, sub: str = "") -> ft.Container:
                return ft.Container(
                    col={"xs": 6, "sm": 3},
                    padding=pad(h=10, v=8),
                    bgcolor=T.SURFACE_ALT,
                    border_radius=10,
                    border=borda(1, T.BORDER),
                    content=ft.Column(
                        spacing=2,
                        tight=True,
                        controls=[
                            ft.Text(lbl, size=10, color=T.TEXT_MUTED, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                            ft.Text(val_str, size=14, weight=ft.FontWeight.BOLD, color=cor_v, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                            *([ft.Text(sub, size=9.5, color=T.TEXT_MUTED)] if sub else []),
                        ],
                    ),
                )

            if eh_divida:
                kpis_rx = ft.ResponsiveRow(
                    spacing=8,
                    run_spacing=8,
                    controls=[
                        _mini_kpi("Valor da Dívida", formatar_moeda(meta), T.TEXT_PRIMARY, "Meta total"),
                        _mini_kpi("Já Guardado", formatar_moeda(guardado), T.PRIMARY, f"{pct * 100:.0f}% alcançado"),
                        _mini_kpi("Já Entregue/Pago", formatar_moeda(abatido), T.INFO, f"Em caixa: {formatar_moeda(saldo)}"),
                        _mini_kpi("Falta Guardar", formatar_moeda(falta), T.WARNING if falta > 0 else T.PRIMARY, "Quitado!" if falta <= 0 else "Para 100%"),
                    ],
                )
                txt_status_barra = (
                    "✅ Dívida 100% alcançada!" if falta <= 0
                    else f"🎯 Progresso da Quitação: {pct * 100:.1f}% conquistado · Faltam {formatar_moeda(falta)}"
                )
            else:
                if saldo < -0.005:
                    cob_lbl = f"Saldo negativo: {formatar_moeda(saldo)}"
                    cob_cor = T.DESPESA
                    cob_sub = "Necessário cobrir"
                elif previsto > 0 and cobertura < -0.005:
                    cob_lbl = f"Falta {formatar_moeda(abs(cobertura))}"
                    cob_cor = T.WARNING
                    cob_sub = "Para cobrir previstos"
                else:
                    cob_lbl = f"Sobra {formatar_moeda(max(0.0, cobertura))}"
                    cob_cor = T.RECEITA
                    cob_sub = "Coberto · livre"

                kpis_rx = ft.ResponsiveRow(
                    spacing=8,
                    run_spacing=8,
                    controls=[
                        _mini_kpi("Disponível", formatar_moeda(saldo), T.DESPESA if saldo < -0.005 else T.PRIMARY, f"Meta: {formatar_moeda(meta)}"),
                        _mini_kpi("Previsto / Agendado", formatar_moeda(previsto), T.INFO if previsto > 0 else T.TEXT_MUTED, "Pendentes"),
                        _mini_kpi("Consumido (Pago)", formatar_moeda(abatido), T.WARNING, "Saídas pagas"),
                        _mini_kpi("Cobertura", cob_lbl, cob_cor, cob_sub),
                    ],
                )
                if saldo < -0.005:
                    txt_status_barra = f"⚠️ Saldo negativo: {formatar_moeda(saldo)} · Use 'Cobrir Saldo' abaixo"
                elif previsto > 0 and cobertura >= -0.005:
                    txt_status_barra = f"✅ Coberto · Sobra {formatar_moeda(max(0.0, cobertura))} livre após {formatar_moeda(previsto)} previstos"
                elif previsto > 0:
                    txt_status_barra = f"⏳ Falta guardar {formatar_moeda(abs(cobertura))} para cobrir {formatar_moeda(previsto)} previstos"
                else:
                    txt_status_barra = f"📦 Disponível no período: {formatar_moeda(saldo)} de {formatar_moeda(meta)} ({pct * 100:.0f}%)"

            bloco_barra = ft.Container(
                padding=pad(h=12, v=10),
                bgcolor=T.SURFACE_ALT,
                border_radius=10,
                border=borda(1, cor_cx),
                content=ft.Column(
                    spacing=6,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Text(txt_status_barra, size=11.5, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY, expand=True),
                                ft.Text(f"{pct * 100:.0f}%", size=12, weight=ft.FontWeight.BOLD, color=cor_cx),
                            ],
                        ),
                        ft.ProgressBar(
                            value=pct,
                            color=cor_cx,
                            bgcolor=T.SURFACE,
                            height=8,
                            border_radius=4,
                        ),
                    ],
                ),
            )

            # Botões de ação rápida dentro do Raio-X
            def _acao_guardar_rx(_):
                fechar_dialogo(page, modal_rx)
                abrir_modal_provisionar(cx)

            def _acao_abater_rx(_):
                fechar_dialogo(page, modal_rx)
                abrir_modal_deduzir(cx)

            def _acao_retirar_rx(_):
                fechar_dialogo(page, modal_rx)
                abrir_modal_retirar(cx)

            def _acao_ajustar_rx(_):
                fechar_dialogo(page, modal_rx)
                abrir_modal_ajustar_saldo(cx)

            def _acao_editar_rx(_):
                fechar_dialogo(page, modal_rx)
                abrir_modal_caixinha(cx)

            def _acao_cobrir_rx(_):
                fechar_dialogo(page, modal_rx)
                abrir_modal_cobrir_saldo(cx)

            def _acao_transferir_rx(_):
                fechar_dialogo(page, modal_rx)
                abrir_modal_transferir_dembox(cx)

            def _acao_jogar_prox_mes_rx(_):
                fechar_dialogo(page, modal_rx)
                executar_transferir_mes_dembox(cx, direcao="proximo")

            def _acao_puxar_mes_ant_rx(_):
                fechar_dialogo(page, modal_rx)
                executar_transferir_mes_dembox(cx, direcao="anterior")

            barra_acoes_rx = ft.Row(
                spacing=8,
                wrap=True,
                controls=[
                    *(
                        [
                            ft.FilledButton(
                                content=ft.Row([
                                    ft.Icon(ft.Icons.HEALING_ROUNDED, size=16, color=T.ON_PRIMARY),
                                    ft.Text("Cobrir Saldo", size=12, weight=ft.FontWeight.BOLD, color=T.ON_PRIMARY),
                                ], spacing=5, tight=True),
                                on_click=_acao_cobrir_rx,
                                style=ft.ButtonStyle(bgcolor=T.DESPESA, shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=12, v=8)),
                            ),
                        ]
                        if saldo < -0.005
                        else []
                    ),
                    ft.FilledButton(
                        content=ft.Row([
                            ft.Icon(ft.Icons.ADD_ROUNDED, size=16, color=T.ON_NEON),
                            ft.Text("Guardar", size=12, weight=ft.FontWeight.BOLD, color=T.ON_NEON),
                        ], spacing=5, tight=True),
                        on_click=_acao_guardar_rx,
                        style=ft.ButtonStyle(bgcolor=T.PRIMARY, shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=12, v=8)),
                    ),
                    *(
                        [
                            ft.OutlinedButton(
                                content=ft.Row([
                                    ft.Icon(ft.Icons.SWAP_HORIZ_ROUNDED, size=15, color=T.INFO),
                                    ft.Text("Transferir DemBox", size=11.5, weight=ft.FontWeight.W_600, color=T.INFO),
                                ], spacing=4, tight=True),
                                on_click=_acao_transferir_rx,
                                style=ft.ButtonStyle(side=ft.BorderSide(1, T.INFO), shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=10, v=7)),
                            ),
                            ft.OutlinedButton(
                                content=ft.Row([
                                    ft.Icon(ft.Icons.FAST_FORWARD_ROUNDED, size=15, color=T.PRIMARY),
                                    ft.Text("Jogar p/ Próximo Mês", size=11.5, weight=ft.FontWeight.W_600, color=T.PRIMARY),
                                ], spacing=4, tight=True),
                                on_click=_acao_jogar_prox_mes_rx,
                                style=ft.ButtonStyle(side=ft.BorderSide(1, T.PRIMARY), shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=10, v=7)),
                            ),
                        ]
                        if saldo > 0.005
                        else []
                    ),
                    *(
                        [
                            ft.OutlinedButton(
                                content=ft.Row([
                                    ft.Icon(ft.Icons.HISTORY_ROUNDED, size=15, color=T.RECEITA),
                                    ft.Text(f"Puxar saldo anterior ({formatar_moeda(saldo_anterior)})", size=11.5, weight=ft.FontWeight.W_600, color=T.RECEITA),
                                ], spacing=4, tight=True),
                                on_click=_acao_puxar_mes_ant_rx,
                                style=ft.ButtonStyle(side=ft.BorderSide(1, T.RECEITA), shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=10, v=7)),
                            ),
                        ]
                        if saldo_anterior > 0.005
                        else []
                    ),
                    *(
                        [
                            ft.OutlinedButton(
                                content=ft.Row([
                                    ft.Icon(ft.Icons.VIEW_TIMELINE_ROUNDED, size=15, color=T.INFO),
                                    ft.Text("Plano de Parcelas", size=12, weight=ft.FontWeight.BOLD, color=T.INFO),
                                ], spacing=4, tight=True),
                                on_click=lambda _: (fechar_dialogo(page, modal_rx), abrir_modal_cronograma(cx)),
                                style=ft.ButtonStyle(side=ft.BorderSide(1, T.INFO), shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=10, v=8)),
                            ),
                            ft.OutlinedButton(
                                content=ft.Row([
                                    ft.Icon(ft.Icons.OUTPUT_ROUNDED, size=15, color=T.WARNING),
                                    ft.Text("Retirar", size=12, weight=ft.FontWeight.BOLD, color=T.WARNING),
                                ], spacing=4, tight=True),
                                on_click=_acao_retirar_rx,
                                disabled=(saldo <= 0),
                                style=ft.ButtonStyle(side=ft.BorderSide(1, T.WARNING), shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=10, v=8)),
                            ),
                        ]
                        if eh_divida
                        else []
                    ),
                    ft.FilledButton(
                        content=ft.Row([
                            ft.Icon(ft.Icons.CHECK_ROUNDED if eh_divida else ft.Icons.REMOVE_ROUNDED, size=16, color=T.ON_PRIMARY),
                            ft.Text("Pagar / Abater Dívida" if eh_divida else "Registrar Gasto", size=12, weight=ft.FontWeight.BOLD, color=T.ON_PRIMARY),
                        ], spacing=5, tight=True),
                        on_click=_acao_abater_rx,
                        style=ft.ButtonStyle(bgcolor=T.INFO if eh_divida else T.DESPESA, shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=12, v=8)),
                    ),
                    ft.OutlinedButton(
                        content=ft.Row([
                            ft.Icon(ft.Icons.TUNE_ROUNDED, size=15, color=T.PRIMARY),
                            ft.Text("Ajustar / Zerar Saldo", size=12, weight=ft.FontWeight.W_600, color=T.PRIMARY),
                        ], spacing=4, tight=True),
                        on_click=_acao_ajustar_rx,
                        style=ft.ButtonStyle(side=ft.BorderSide(1, T.PRIMARY), shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=10, v=8)),
                    ),
                    ft.OutlinedButton(
                        content=ft.Row([
                            ft.Icon(ft.Icons.EDIT_ROUNDED, size=15, color=T.TEXT_PRIMARY),
                            ft.Text("Editar Box", size=12, color=T.TEXT_PRIMARY),
                        ], spacing=4, tight=True),
                        on_click=_acao_editar_rx,
                        style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=10, v=8)),
                    ),
                ],
            )

            # Toggle de Período do Histórico (Mês Atual | Histórico Completo)
            def _pilula_escopo(chave_e: str, rotulo_e: str) -> ft.Container:
                ativo_e = (escopo_rx[0] == chave_e)
                return ft.Container(
                    padding=pad(h=10, v=4),
                    bgcolor=T.PRIMARY if ativo_e else T.SURFACE_ALT,
                    border_radius=14,
                    border=borda(1, T.PRIMARY if ativo_e else T.BORDER),
                    ink=True,
                    on_click=lambda _, k=chave_e: _trocar_escopo_rx(k),
                    content=ft.Text(
                        rotulo_e,
                        size=11,
                        weight=ft.FontWeight.BOLD if ativo_e else ft.FontWeight.W_500,
                        color=T.ON_NEON if ativo_e else T.TEXT_PRIMARY,
                    ),
                )

            cabecalho_hist = ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                wrap=True,
                controls=[
                    ft.Row([
                        ft.Icon(ft.Icons.HISTORY_EDU_ROUNDED, size=16, color=T.PRIMARY),
                        ft.Text(f"Histórico ({len(historico)} registro{'s' if len(historico) != 1 else ''})", size=13, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                    ], spacing=6, tight=True),
                    ft.Row([
                        _pilula_escopo("mes", "Mês Atual"),
                        _pilula_escopo("todos", "Histórico Completo"),
                    ], spacing=6, tight=True),
                ],
            )

            # Lista de movimentações na ponta do lápis (clicáveis + Editar / Excluir)
            itens_hist_ui = []
            if not historico:
                itens_hist_ui.append(
                    ft.Container(
                        padding=pad(all_=20),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=10,
                        alignment=ft.Alignment(0, 0),
                        content=ft.Column(
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=6,
                            controls=[
                                ft.Icon(ft.Icons.RECEIPT_LONG_ROUNDED, size=30, color=T.TEXT_MUTED),
                                ft.Text("Nenhuma movimentação neste período", size=12.5, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                                ft.Text(
                                    "Alterne para 'Histórico Completo' ou registre uma movimentação acima.",
                                    size=11,
                                    color=T.TEXT_MUTED,
                                    text_align=ft.TextAlign.CENTER,
                                ),
                            ],
                        ),
                    )
                )
            else:
                for h in historico:
                    nat = h.get("natureza", "entrada")
                    val_h = float(h.get("valor", 0) or 0)
                    dt_raw = str(h.get("data") or "")[:10]
                    try:
                        dt_fmt = datetime.strptime(dt_raw, "%Y-%m-%d").strftime("%d/%m/%Y")
                    except Exception:
                        dt_fmt = dt_raw or "—"
                    desc_h = h.get("descricao") or "Movimentação"
                    cta_h = h.get("conta_nome")

                    if nat == "entrada":
                        ic_h = ft.Icons.ARROW_UPWARD_ROUNDED
                        cor_h = T.PRIMARY
                        sinal = "+"
                        tag_h = "Guardado" if eh_divida else "Abastecido"
                    elif nat == "resgate":
                        ic_h = ft.Icons.OUTPUT_ROUNDED
                        cor_h = T.WARNING
                        sinal = "-"
                        tag_h = "Resgatado p/ Conta"
                    elif nat == "pendente":
                        ic_h = ft.Icons.SCHEDULE_ROUNDED
                        cor_h = T.WARNING
                        sinal = "•"
                        tag_h = "Agendado Pendente"
                    else:
                        ic_h = ft.Icons.CHECK_ROUNDED if eh_divida else ft.Icons.ARROW_DOWNWARD_ROUNDED
                        cor_h = T.INFO if eh_divida else T.DESPESA
                        sinal = "-"
                        tag_h = "Abatido ao Credor" if eh_divida else "Gasto / Consumido"

                    sub_parts = [dt_fmt, tag_h]
                    if cta_h:
                        sub_parts.append(f"Conta: {cta_h}")

                    itens_hist_ui.append(
                        ft.Container(
                            padding=pad(h=10, v=8),
                            bgcolor=T.SURFACE_ALT,
                            border_radius=10,
                            border=borda(1, T.BORDER),
                            ink=True,
                            on_click=lambda _, item=h: _editar_item_rx(item),
                            tooltip="Clique para editar este lançamento",
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Row(
                                        spacing=10,
                                        expand=True,
                                        controls=[
                                            ft.Container(
                                                padding=pad(all_=6),
                                                bgcolor=T.SURFACE,
                                                border_radius=8,
                                                border=borda(1, cor_h),
                                                content=ft.Icon(ic_h, color=cor_h, size=15),
                                            ),
                                            ft.Column(
                                                spacing=2,
                                                expand=True,
                                                controls=[
                                                    ft.Text(desc_h, size=12.5, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                                                    ft.Text(" · ".join(sub_parts), size=10.5, color=T.TEXT_MUTED),
                                                ],
                                            ),
                                        ],
                                    ),
                                    ft.Row(
                                        spacing=2,
                                        tight=True,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                        controls=[
                                            ft.Text(
                                                f"{sinal} {formatar_moeda(val_h)}",
                                                size=12.5,
                                                weight=ft.FontWeight.BOLD,
                                                color=cor_h,
                                            ),
                                            ft.IconButton(
                                                icon=ft.Icons.EDIT_OUTLINED,
                                                icon_size=16,
                                                icon_color=T.TEXT_MUTED,
                                                tooltip="Editar lançamento",
                                                on_click=lambda _, item=h: _editar_item_rx(item),
                                            ),
                                            ft.IconButton(
                                                icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                                                icon_size=16,
                                                icon_color=T.DESPESA,
                                                tooltip="Excluir lançamento",
                                                on_click=lambda _, item=h: _confirmar_excluir_item_rx(item),
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                        )
                    )

            corpo_rx.controls.extend([
                kpis_rx,
                bloco_barra,
                barra_acoes_rx,
                ft.Divider(height=1, color=T.BORDER),
                cabecalho_hist,
                ft.Column(spacing=6, controls=itens_hist_ui),
            ])

        _popular_raio_x()

        ic_nome = caixinha.get("icone", "inventory_2")
        icone_ctrl = MAPA_ICONES.get(ic_nome, ft.Icons.INVENTORY_2_ROUNDED)
        cor_cx = caixinha.get("cor") or T.PRIMARY
        eh_div = _eh_modo_divida(caixinha)

        modal_rx = ft.AlertDialog(
            modal=False,
            title=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Row([
                        ft.Container(
                            padding=pad(all_=7),
                            bgcolor=T.SURFACE_ALT,
                            border=borda(1, cor_cx),
                            border_radius=10,
                            content=ft.Icon(icone_ctrl, color=cor_cx, size=20),
                        ),
                        ft.Column([
                            ft.Text(f"Raio-X · {caixinha.get('nome', 'DemBox')}", size=16, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                            ft.Text(
                                "🎯 Quitação de Dívida / Acumulação Contínua" if eh_div else "📦 Provisão de Consumo Mensal",
                                size=11,
                                color=cor_cx,
                                weight=ft.FontWeight.W_600,
                            ),
                        ], spacing=1),
                    ], spacing=10, expand=True),
                    ft.IconButton(
                        icon=ft.Icons.CLOSE_ROUNDED,
                        icon_color=T.TEXT_MUTED,
                        icon_size=20,
                        tooltip="Fechar Raio-X (ESC)",
                        on_click=lambda _: fechar_dialogo(page, modal_rx),
                    ),
                ],
            ),
            content=ft.Container(
                width=560,
                content=corpo_rx,
            ),
            actions=[
                ft.TextButton("Fechar Raio-X", on_click=lambda _: fechar_dialogo(page, modal_rx)),
            ],
        )
        abrir_dialogo(page, modal_rx)

    # ── Confirmar Exclusão ────────────────────────────────────────────────────
    def confirmar_exclusao(caixinha: dict):
        cid = str(caixinha.get("id"))
        nome = caixinha.get("nome", "DemBox")

        modal_confirma = None

        def executar_exclusao(_):
            fechar_dialogo(page, modal_confirma)
            try:
                db.deletar_caixinha(cid)
                mostrar_feedback(page, f"DemBox '{nome}' excluído.", "sucesso")
                carregar_dados(inicial=False, forcar=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao excluir. Tente novamente."), "erro")

        modal_confirma = ft.AlertDialog(
            modal=True,
            title=ft.Text("Confirmar Exclusão"),
            content=ft.Text(f"Deseja realmente remover o DemBox '{nome}'? O histórico contábil será preservado."),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, modal_confirma)),
                ft.FilledButton(
                    "Excluir",
                    on_click=executar_exclusao,
                    style=ft.ButtonStyle(bgcolor=T.DESPESA, shape=ft.RoundedRectangleBorder(radius=8)),
                ),
            ],
        )
        abrir_dialogo(page, modal_confirma)

    # ── Modal de Criação / Edição 1-Clique (Zero Dropdowns Desnecessários) ────
    def abrir_modal_caixinha(caixinha_edicao: dict | None = None, modo_inicial: str | None = None):
        eh_edicao = caixinha_edicao is not None
        modo_padrao = (
            ("divida" if _eh_modo_divida(caixinha_edicao) else "provisao_mensal")
            if eh_edicao
            else (modo_inicial or ("divida" if filtro_aba_atual[0] == "divida" else "provisao_mensal"))
        )
        modo_sel = [modo_padrao]

        hoje_data = date.today()
        estado_p = obter_estado_periodo_atual(page)
        mes_ativo = int(estado_p.get("mes") or hoje_data.month)
        ano_ativo = int(estado_p.get("ano") or hoje_data.year)
        _, u_dia = monthrange(ano_ativo, mes_ativo)
        dt_padrao_alvo = date(ano_ativo, mes_ativo, u_dia)

        dia_5_mes = date(ano_ativo, mes_ativo, min(5, u_dia))
        prox_m = 1 if mes_ativo == 12 else mes_ativo + 1
        prox_a = ano_ativo + (1 if mes_ativo == 12 else 0)
        dia_5_prox = date(prox_a, prox_m, 5)
        dt_padrao_provisao = dia_5_prox if dia_5_mes < hoje_data else dia_5_mes

        # Carrega dados base para as pílulas de 1 clique
        try:
            potes = db.listar_potes() or []
        except Exception:
            potes = []
        try:
            contas = db.listar_contas() or []
        except Exception:
            contas = []
        try:
            membros = db.listar_membros_familia() or []
        except Exception:
            membros = []

        # Estados selecionados em 1 clique
        pote_sel = [str(caixinha_edicao.get("pote_id") or "") if eh_edicao else (str(potes[0]["id"]) if potes else "")]
        conta_sel = [str(caixinha_edicao.get("conta_id") or "") if eh_edicao else (str(contas[0]["id"]) if contas else "")]
        membro_sel = [str(caixinha_edicao.get("membro_id") or "") if eh_edicao else (str(membros[0]["id"]) if membros else "")]
        cor_sel = [caixinha_edicao.get("cor", CORES_CAIXINHAS[0]["hex"]) if eh_edicao else ("#F59E0B" if modo_sel[0] == "divida" else "#10B981")]
        icone_sel = [caixinha_edicao.get("icone", "inventory_2") if eh_edicao else ("handshake" if modo_sel[0] == "divida" else "two_wheeler")]

        # Campos de texto no topo com foco imediato
        txt_nome = ft.TextField(
            label="Nome da Meta / Dívida *" if modo_sel[0] == "divida" else "Nome da Provisão Mensal *",
            hint_text="Ex: Dívida com a Chefe, Acordo..." if modo_sel[0] == "divida" else "Ex: Moto, Aluguel, Mercado...",
            value=caixinha_edicao.get("nome", "") if eh_edicao else "",
            **T.campo_estilo(),
        )

        txt_meta = ft.TextField(
            label="Valor Total da Dívida (R$) *" if modo_sel[0] == "divida" else "Teto / Meta do Mês (R$) *",
            hint_text="Ex: 1.200,00" if modo_sel[0] == "divida" else "Ex: 400,00",
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="R$ ",
            value=str(caixinha_edicao.get("valor_meta", "")).replace(".", ",") if eh_edicao else "",
            autofocus=not eh_edicao,
            **T.campo_estilo(),
        )

        txt_aporte_inicial = ft.TextField(
            label="Já quero guardar agora (Opcional - R$)",
            hint_text="0,00 (deixe vazio p/ guardar depois)",
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="R$ ",
            value="",
            visible=not eh_edicao,
            **T.campo_estilo(),
        )

        # Data de provisão e alvo (para modo Provisão do Mês)
        if eh_edicao and caixinha_edicao.get("data_provisao"):
            try:
                dt_prov_ini = datetime.strptime(str(caixinha_edicao.get("data_provisao"))[:10], "%Y-%m-%d").date()
            except Exception:
                dt_prov_ini = dt_padrao_provisao
        else:
            dt_prov_ini = dt_padrao_provisao
        data_provisao_sel = [dt_prov_ini]

        if eh_edicao and caixinha_edicao.get("data_alvo"):
            try:
                dt_alvo_ini = datetime.strptime(str(caixinha_edicao.get("data_alvo"))[:10], "%Y-%m-%d").date()
            except Exception:
                dt_alvo_ini = dt_padrao_alvo
        else:
            dt_alvo_ini = dt_padrao_alvo
        data_alvo_sel = [dt_alvo_ini]

        sw_recorrente = ft.Switch(
            value=bool(caixinha_edicao.get("recorrente", True)) if eh_edicao else (modo_sel[0] != "divida"),
            active_color=T.PRIMARY,
        )

        # Containers dinâmicos para re-renderização instantânea em 1 clique
        row_seletor_proposito = ft.ResponsiveRow(spacing=8, run_spacing=8)
        row_sugestoes = ft.Row(spacing=6, run_spacing=6, wrap=True)
        row_pilulas_potes = ft.Row(spacing=6, run_spacing=6, wrap=True)
        row_pilulas_membros = ft.Row(spacing=6, run_spacing=6, wrap=True)
        row_pilulas_contas = ft.Row(spacing=6, run_spacing=6, wrap=True)
        row_pilulas_icones = ft.Row(spacing=6, run_spacing=6, wrap=True)
        row_pilulas_cores = ft.Row(spacing=8, run_spacing=8, wrap=True)
        secao_condicional_modo = ft.Column(spacing=8)

        def _selecionar_pote_por_posicao(pos_alvo: int):
            for p in potes:
                try:
                    if int(p.get("posicao") or 0) == int(pos_alvo):
                        pote_sel[0] = str(p.get("id"))
                        return
                except Exception:
                    pass

        def _aplicar_sugestao(sug: dict):
            txt_nome.value = sug["nome"]
            icone_sel[0] = sug["icone"]
            cor_sel[0] = sug["cor"]
            if sug.get("pote_pos"):
                _selecionar_pote_por_posicao(sug["pote_pos"])
            _render_sugestoes()
            _render_potes()
            _render_icones()
            _render_cores()
            try:
                txt_nome.update()
            except Exception:
                pass

        def _alternar_proposito(novo_modo: str):
            modo_sel[0] = novo_modo
            eh_div = (novo_modo == "divida")
            txt_nome.label = "Nome da Meta / Dívida *" if eh_div else "Nome da Provisão Mensal *"
            txt_nome.hint_text = "Ex: Dívida com a Chefe, Acordo..." if eh_div else "Ex: Moto, Aluguel, Mercado..."
            txt_meta.label = "Valor Total da Meta / Dívida (R$) *" if eh_div else "Teto / Meta do Mês (R$) *"
            txt_meta.hint_text = "Ex: 1.200,00" if eh_div else "Ex: 400,00"
            if not eh_edicao:
                if eh_div:
                    icone_sel[0] = "person"
                    cor_sel[0] = "#F59E0B"
                    _selecionar_pote_por_posicao(3)
                else:
                    icone_sel[0] = "two_wheeler"
                    cor_sel[0] = "#10B981"
                    _selecionar_pote_por_posicao(2)
            _render_proposito()
            _render_sugestoes()
            _render_potes()
            _render_icones()
            _render_cores()
            _render_secao_condicional()
            for ctrl in (txt_nome, txt_meta):
                try:
                    ctrl.update()
                except Exception:
                    pass

        def _render_proposito():
            row_seletor_proposito.controls.clear()
            opcoes_prop = [
                (
                    "provisao_mensal",
                    "📦 Provisão Mensal",
                    "Ex: Moto, Aluguel, Mercado (Ciclo Mensal)",
                    "#10B981",
                ),
                (
                    "divida",
                    "🎯 Metas & Dívidas",
                    "Ex: Chefe, Acordo (Acumulativo até 100%)",
                    "#F59E0B",
                ),
            ]
            for k_mod, tit_mod, sub_mod, cor_mod in opcoes_prop:
                ativo = (modo_sel[0] == k_mod)
                row_seletor_proposito.controls.append(
                    ft.Container(
                        col={"xs": 12, "sm": 6},
                        padding=pad(h=12, v=10),
                        bgcolor=T.SURFACE_ALT if ativo else T.SURFACE,
                        border_radius=12,
                        border=borda(2 if ativo else 1, cor_mod if ativo else T.BORDER),
                        ink=True,
                        on_click=lambda _, m=k_mod: _alternar_proposito(m),
                        content=ft.Row(
                            spacing=8,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(
                                    ft.Icons.RADIO_BUTTON_CHECKED_ROUNDED if ativo else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
                                    color=cor_mod if ativo else T.TEXT_MUTED,
                                    size=18,
                                ),
                                ft.Column(
                                    spacing=1,
                                    expand=True,
                                    controls=[
                                        ft.Text(tit_mod, size=13, weight=ft.FontWeight.BOLD, color=cor_mod if ativo else T.TEXT_PRIMARY),
                                        ft.Text(sub_mod, size=10.5, color=T.TEXT_MUTED, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                                    ],
                                ),
                            ],
                        ),
                    )
                )
            try:
                row_seletor_proposito.update()
            except Exception:
                pass

        def _render_sugestoes():
            row_sugestoes.controls.clear()
            lista_sug = SUGESTOES_DIVIDA if modo_sel[0] == "divida" else SUGESTOES_PROVISAO
            for s in lista_sug:
                ic_s = MAPA_ICONES.get(s["icone"], ft.Icons.INVENTORY_2_ROUNDED)
                ativo_s = (txt_nome.value.strip().lower() == s["nome"].lower())
                row_sugestoes.controls.append(
                    ft.Container(
                        padding=pad(h=9, v=5),
                        bgcolor=s["cor"] if ativo_s else T.SURFACE_ALT,
                        border_radius=14,
                        border=borda(1, s["cor"] if ativo_s else T.BORDER),
                        ink=True,
                        on_click=lambda _, sg=s: _aplicar_sugestao(sg),
                        content=ft.Row(
                            spacing=5,
                            tight=True,
                            controls=[
                                ft.Icon(ic_s, size=13, color=T.ON_PRIMARY if ativo_s else s["cor"]),
                                ft.Text(
                                    s["nome"],
                                    size=11,
                                    weight=ft.FontWeight.BOLD if ativo_s else ft.FontWeight.W_500,
                                    color=T.ON_PRIMARY if ativo_s else T.TEXT_PRIMARY,
                                ),
                            ],
                        ),
                    )
                )
            try:
                row_sugestoes.update()
            except Exception:
                pass

        def _render_potes():
            row_pilulas_potes.controls.clear()
            for p in potes:
                pid = str(p.get("id"))
                p_nome = p.get("nome", "Pote")
                p_pct = p.get("percentual", 0)
                p_cor = p.get("cor") or T.PRIMARY
                ativo = (pote_sel[0] == pid)
                row_pilulas_potes.controls.append(
                    ft.Container(
                        padding=pad(h=10, v=6),
                        bgcolor=p_cor if ativo else T.SURFACE_ALT,
                        border_radius=16,
                        border=borda(1.5 if ativo else 1, p_cor if ativo else T.BORDER),
                        ink=True,
                        on_click=lambda _, k=pid: _pick_pote(k),
                        content=ft.Row(
                            spacing=5,
                            tight=True,
                            controls=[
                                ft.Icon(
                                    ft.Icons.CHECK_CIRCLE_ROUNDED if ativo else ft.Icons.PIE_CHART_ROUNDED,
                                    size=13,
                                    color=T.ON_PRIMARY if ativo else p_cor,
                                ),
                                ft.Text(
                                    f"{p_nome} ({p_pct:.0f}%)" if isinstance(p_pct, (int, float)) else p_nome,
                                    size=11,
                                    weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_500,
                                    color=T.ON_PRIMARY if ativo else T.TEXT_PRIMARY,
                                ),
                            ],
                        ),
                    )
                )
            try:
                row_pilulas_potes.update()
            except Exception:
                pass

        def _pick_pote(k: str):
            pote_sel[0] = k
            _render_potes()

        def _render_membros():
            row_pilulas_membros.controls.clear()
            for m in membros:
                mid = str(m.get("id"))
                m_nome = m.get("nome", "Perfil")
                m_cor = m.get("cor") or T.PRIMARY
                ativo = (membro_sel[0] == mid)
                row_pilulas_membros.controls.append(
                    ft.Container(
                        padding=pad(h=10, v=6),
                        bgcolor=m_cor if ativo else T.SURFACE_ALT,
                        border_radius=16,
                        border=borda(1.5 if ativo else 1, m_cor if ativo else T.BORDER),
                        ink=True,
                        on_click=lambda _, k=mid: _pick_membro(k),
                        content=ft.Row(
                            spacing=5,
                            tight=True,
                            controls=[
                                ft.Icon(
                                    ft.Icons.PERSON_ROUNDED,
                                    size=13,
                                    color=T.ON_PRIMARY if ativo else m_cor,
                                ),
                                ft.Text(
                                    m_nome,
                                    size=11.5,
                                    weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_500,
                                    color=T.ON_PRIMARY if ativo else T.TEXT_PRIMARY,
                                ),
                            ],
                        ),
                    )
                )
            try:
                row_pilulas_membros.update()
            except Exception:
                pass

        def _pick_membro(k: str):
            membro_sel[0] = k
            _render_membros()

        def _render_contas():
            row_pilulas_contas.controls.clear()
            for cta in contas:
                cid_c = str(cta.get("id"))
                c_nome = cta.get("nome", "Conta")
                c_cor = cta.get("cor") or T.PRIMARY
                ativo = (conta_sel[0] == cid_c)
                row_pilulas_contas.controls.append(
                    ft.Container(
                        padding=pad(h=10, v=6),
                        bgcolor=c_cor if ativo else T.SURFACE_ALT,
                        border_radius=16,
                        border=borda(1.5 if ativo else 1, c_cor if ativo else T.BORDER),
                        ink=True,
                        on_click=lambda _, k=cid_c: _pick_conta(k),
                        content=ft.Row(
                            spacing=5,
                            tight=True,
                            controls=[
                                ft.Icon(
                                    ft.Icons.CHECK_CIRCLE_ROUNDED if ativo else ft.Icons.ACCOUNT_BALANCE_ROUNDED,
                                    size=13,
                                    color=T.ON_PRIMARY if ativo else c_cor,
                                ),
                                ft.Text(
                                    c_nome,
                                    size=11.5,
                                    weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_500,
                                    color=T.ON_PRIMARY if ativo else T.TEXT_PRIMARY,
                                ),
                            ],
                        ),
                    )
                )
            try:
                row_pilulas_contas.update()
            except Exception:
                pass

        def _pick_conta(k: str):
            conta_sel[0] = k
            _render_contas()

        def _render_icones():
            row_pilulas_icones.controls.clear()
            for ic in ICONES_OPCOES:
                k_ic = ic["nome"]
                ativo = (icone_sel[0] == k_ic)
                row_pilulas_icones.controls.append(
                    ft.Container(
                        padding=pad(h=9, v=6),
                        bgcolor=cor_sel[0] if ativo else T.SURFACE_ALT,
                        border_radius=12,
                        border=borda(1.5 if ativo else 1, cor_sel[0] if ativo else T.BORDER),
                        ink=True,
                        on_click=lambda _, k=k_ic: _pick_icone(k),
                        content=ft.Row(
                            spacing=4,
                            tight=True,
                            controls=[
                                ft.Icon(ic["icone"], size=14, color=T.ON_PRIMARY if ativo else cor_sel[0]),
                                ft.Text(
                                    ic["label"],
                                    size=10.5,
                                    weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_500,
                                    color=T.ON_PRIMARY if ativo else T.TEXT_PRIMARY,
                                ),
                            ],
                        ),
                    )
                )
            try:
                row_pilulas_icones.update()
            except Exception:
                pass

        def _pick_icone(k: str):
            icone_sel[0] = k
            _render_icones()

        def _render_cores():
            row_pilulas_cores.controls.clear()
            for c in CORES_CAIXINHAS:
                h = c["hex"]
                ativo = (cor_sel[0] == h)
                row_pilulas_cores.controls.append(
                    ft.Container(
                        width=28,
                        height=28,
                        bgcolor=h,
                        border_radius=14,
                        border=borda(2.5, ft.Colors.WHITE) if ativo else borda(1, T.BORDER),
                        tooltip=c["label"],
                        ink=True,
                        on_click=lambda _, hx=h: _pick_cor(hx),
                        alignment=ft.Alignment(0, 0),
                        content=ft.Icon(ft.Icons.CHECK_ROUNDED, size=14, color=ft.Colors.WHITE) if ativo else None,
                    )
                )
            try:
                row_pilulas_cores.update()
            except Exception:
                pass

        def _pick_cor(hx: str):
            cor_sel[0] = hx
            _render_cores()
            _render_icones()

        def _render_secao_condicional():
            secao_condicional_modo.controls.clear()
            if modo_sel[0] == "divida":
                secao_condicional_modo.controls.append(
                    ft.Container(
                        padding=pad(h=12, v=10),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=10,
                        border=borda(1, "#F59E0B"),
                        content=ft.Row([
                            ft.Icon(ft.Icons.TRACK_CHANGES_ROUNDED, color="#F59E0B", size=20),
                            ft.Column([
                                ft.Text("Modo Quitação de Dívida / Acumulação Contínua", size=12, weight=ft.FontWeight.BOLD, color="#F59E0B"),
                                ft.Text(
                                    "O saldo guardado NÃO zera na virada do mês. Sempre que guardar um valor (+ Guardar Dinheiro), "
                                    "ele sai da conta bancária, abate do Pote no mês e acumula até atingir 100% da dívida!",
                                    size=11,
                                    color=T.TEXT_PRIMARY,
                                ),
                            ], spacing=2, expand=True),
                        ], spacing=10),
                    )
                )
            else:
                # Chips rápidos de data de provisão para modo mensal
                row_datas_prov = ft.Row(spacing=6, wrap=True)
                opcoes_dt = [
                    (f"Dia 5 ({mes_ativo:02d})", dia_5_mes),
                    ("Hoje", hoje_data),
                    (f"Próximo dia 5 ({prox_m:02d})", dia_5_prox),
                    ("Escolher Data...", None),
                ]
                for lbl_d, dt_v in opcoes_dt:
                    eh_custom = (dt_v is None)
                    ativo_d = (not eh_custom and data_provisao_sel[0] == dt_v)
                    row_datas_prov.controls.append(
                        ft.Container(
                            padding=pad(h=9, v=5),
                            bgcolor=T.PRIMARY if ativo_d else T.SURFACE_ALT,
                            border_radius=14,
                            border=borda(1, T.PRIMARY if ativo_d else T.BORDER),
                            ink=True,
                            on_click=(
                                (lambda _: abrir_seletor_data_modal(
                                    page=page,
                                    data_inicial=data_provisao_sel[0],
                                    on_select=lambda nd: (data_provisao_sel.__setitem__(0, nd), _render_secao_condicional()),
                                    titulo="Data da Provisão",
                                ))
                                if eh_custom
                                else (lambda _, d=dt_v: (data_provisao_sel.__setitem__(0, d), _render_secao_condicional()))
                            ),
                            content=ft.Text(
                                lbl_d if not eh_custom else f"📅 {formatar_data_br(data_provisao_sel[0])}",
                                size=11,
                                weight=ft.FontWeight.BOLD if ativo_d else ft.FontWeight.W_500,
                                color=T.ON_PRIMARY if ativo_d else T.TEXT_PRIMARY,
                            ),
                        )
                    )

                secao_condicional_modo.controls.extend([
                    ft.Column([
                        ft.Text("Dia do Abastecimento / Provisão (1 Clique)", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                        row_datas_prov,
                    ], spacing=5),
                    ft.Container(
                        padding=pad(h=12, v=8),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=10,
                        border=borda(1, T.BORDER),
                        content=ft.Row([
                            ft.Icon(ft.Icons.AUTORENEW_ROUNDED, color=T.PRIMARY, size=18),
                            ft.Column([
                                ft.Text("Repetir Todo Mês (Recorrência Mensal)", size=12, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                                ft.Text("Renova o envelope automaticamente a cada ciclo mensal.", size=10.5, color=T.TEXT_MUTED),
                            ], spacing=1, expand=True),
                            sw_recorrente,
                        ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    ),
                ])
            try:
                secao_condicional_modo.update()
            except Exception:
                pass

        # Inicializa todas as seções visuais
        _render_proposito()
        _render_sugestoes()
        _render_potes()
        _render_membros()
        _render_contas()
        _render_icones()
        _render_cores()
        _render_secao_condicional()

        modal = None

        def salvar_caixinha(_):
            nome = (txt_nome.value or "").strip()
            if not nome:
                mostrar_feedback(page, "Informe o nome do DemBox.", "alerta")
                return

            try:
                meta_num = float((txt_meta.value or "").replace(".", "").replace(",", ".").replace("R$", "").strip() if "," in (txt_meta.value or "") and "." in (txt_meta.value or "") else (txt_meta.value or "").replace(",", ".").replace("R$", "").strip() or 0)
                if meta_num <= 0:
                    raise ValueError
            except ValueError:
                mostrar_feedback(page, "Informe um valor de meta/dívida válido maior que zero.", "alerta")
                return

            aporte_ini_num = 0.0
            val_ap_raw = (txt_aporte_inicial.value or "").replace(",", ".").replace("R$", "").strip()
            if val_ap_raw:
                try:
                    aporte_ini_num = max(0.0, float(val_ap_raw))
                except ValueError:
                    aporte_ini_num = 0.0

            pote_id = (pote_sel[0] or "").strip()
            if not pote_id:
                mostrar_feedback(page, "Selecione o Pote Financeiro em 1 clique.", "alerta")
                return

            c_origem = (conta_sel[0] or "").strip()
            if not c_origem:
                mostrar_feedback(page, "Selecione a Conta Bancária padrão em 1 clique.", "alerta")
                return

            eh_div = (modo_sel[0] == "divida")
            dados = {
                "nome": nome,
                "modalidade": "divida" if eh_div else "provisao_mensal",
                "valor_meta": meta_num,
                "data_provisao": data_provisao_sel[0].isoformat(),
                "data_alvo": None if eh_div else data_alvo_sel[0].isoformat(),
                "conta_id": c_origem,
                "membro_id": (membro_sel[0] or "").strip() or None,
                "tipo_provisao": "despesa",
                "recorrente": False if eh_div else bool(sw_recorrente.value),
                "dia_recorrencia": data_provisao_sel[0].day,
                "cor": cor_sel[0],
                "icone": icone_sel[0] or ("person" if eh_div else "inventory_2"),
                "pote_id": pote_id,
                "ativo": True,
                "aporte_inicial": aporte_ini_num,
            }

            try:
                if eh_edicao:
                    db.atualizar_caixinha(caixinha_edicao["id"], dados)
                    msg = f"DemBox '{nome}' atualizado com sucesso!"
                else:
                    db.criar_caixinha(dados)
                    if eh_div:
                        if aporte_ini_num > 0:
                            msg = f"Dívida '{nome}' criada já com {formatar_moeda(aporte_ini_num)} guardados!"
                        else:
                            msg = f"Dívida '{nome}' ({formatar_moeda(meta_num)}) criada! Use '+ Guardar Dinheiro' sempre que separar um valor."
                    else:
                        if aporte_ini_num > 0:
                            msg = f"Provisão '{nome}' criada e abastecida com {formatar_moeda(aporte_ini_num)}!"
                        else:
                            msg = f"Provisão '{nome}' ({formatar_moeda(meta_num)}) criada!"

                fechar_dialogo(page, modal)
                mostrar_feedback(page, msg, "sucesso")
                carregar_dados(inicial=False, forcar=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar DemBox. Tente novamente."), "erro")

        corpo_modal = ft.Column(
            spacing=12,
            tight=True,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                # 1. Seletor de Propósito no Topo (1 Clique)
                ft.Column([
                    ft.Text("1. Qual é o propósito deste DemBox? (1 Clique)", size=11.5, weight=ft.FontWeight.BOLD, color=T.TEXT_MUTED),
                    row_seletor_proposito,
                ], spacing=5),

                # 2. Sugestões Inteligentes + Nome e Valor no Topo
                ft.Column([
                    ft.Text("Sugestões Rápidas (1 Toque):", size=11, color=T.TEXT_MUTED),
                    row_sugestoes,
                ], spacing=4),

                ft.ResponsiveRow(
                    spacing=10,
                    run_spacing=10,
                    controls=[
                        ft.Container(content=txt_nome, col={"xs": 12, "sm": 12 if eh_edicao else 5}),
                        ft.Container(content=txt_meta, col={"xs": 12, "sm": 6 if eh_edicao else 4}),
                        *(
                            [ft.Container(content=txt_aporte_inicial, col={"xs": 12, "sm": 3})]
                            if not eh_edicao
                            else []
                        ),
                    ],
                ),

                # 3. Pílulas dos 6 Potes Financeiros (1 Clique)
                ft.Column([
                    ft.Text("2. Pote Financeiro Vinculado (6 Potes) *", size=11.5, weight=ft.FontWeight.BOLD, color=T.TEXT_MUTED),
                    row_pilulas_potes,
                ], spacing=5),

                # 4. Pílulas de Perfil Familiar e Conta Padrão (1 Clique)
                ft.ResponsiveRow(
                    spacing=10,
                    run_spacing=8,
                    controls=[
                        *(
                            [
                                ft.Container(
                                    col={"xs": 12, "sm": 5},
                                    content=ft.Column([
                                        ft.Text("3. Perfil Familiar", size=11.5, weight=ft.FontWeight.BOLD, color=T.TEXT_MUTED),
                                        row_pilulas_membros,
                                    ], spacing=5),
                                )
                            ]
                            if membros
                            else []
                        ),
                        ft.Container(
                            col={"xs": 12, "sm": 7 if membros else 12},
                            content=ft.Column([
                                ft.Text("4. Conta Bancária Padrão *", size=11.5, weight=ft.FontWeight.BOLD, color=T.TEXT_MUTED),
                                row_pilulas_contas,
                            ], spacing=5),
                        ),
                    ],
                ),

                # 5. Seletor Visual Rápido de Ícone e Cor (1 Toque)
                ft.Column([
                    ft.Text("5. Ícone e Cor de Identificação (1 Toque)", size=11.5, weight=ft.FontWeight.BOLD, color=T.TEXT_MUTED),
                    row_pilulas_icones,
                    row_pilulas_cores,
                ], spacing=6),

                # 6. Seção Condicional (Provisão Mensal vs Quitação de Dívida)
                secao_condicional_modo,
            ],
        )

        modal = ft.AlertDialog(
            modal=True,
            title=ft.Row([
                ft.Icon(ft.Icons.INVENTORY_2_ROUNDED, color=T.PRIMARY, size=22),
                ft.Text("Editar DemBox" if eh_edicao else "Novo DemBox (1 Clique)", size=17, weight=ft.FontWeight.BOLD),
            ], spacing=8),
            content=ft.Container(
                width=580,
                content=corpo_modal,
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, modal)),
                ft.FilledButton(
                    "Salvar DemBox",
                    on_click=salvar_caixinha,
                    style=ft.ButtonStyle(bgcolor=T.PRIMARY, shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=18, v=10)),
                ),
            ],
        )
        abrir_dialogo(page, modal)

    # ── Renderizar Lista de DemBoxes ──────────────────────────────────────────
    def renderizar_cards():
        grid_caixinhas.controls.clear()

        aba = filtro_aba_atual[0]
        if aba == "fatura":
            _safe_update()
            return
        if aba == "divida":
            itens_visiveis = [c for c in caixinhas_lista if _eh_modo_divida(c)]
        elif aba == "provisao_mensal":
            itens_visiveis = [c for c in caixinhas_lista if not _eh_modo_divida(c)]
        else:
            itens_visiveis = list(caixinhas_lista)

        if not itens_visiveis:
            msg_vazio = (
                "Nenhuma Dívida ou Meta em Acumulação cadastrada"
                if aba == "divida"
                else ("Nenhuma Provisão do Mês cadastrada" if aba == "provisao_mensal" else "Nenhum DemBox Criado")
            )
            sub_vazio = (
                "Crie um DemBox no modo 'Quitar Dívida / Juntar' (ex: Dívida com a Chefe) para guardar dinheiro aos poucos sem zerar na virada do mês!"
                if aba == "divida"
                else "Crie DemBoxes para controlar despesas mensais (Moto, Aluguel) ou juntar dinheiro para quitar dívidas!"
            )
            grid_caixinhas.controls.append(
                ft.Container(
                    col={"xs": 12},
                    padding=pad(all_=36),
                    bgcolor=T.SURFACE,
                    border_radius=16,
                    border=borda(),
                    alignment=ft.Alignment(0, 0),
                    content=ft.Column(
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=12,
                        controls=[
                            ft.Icon(ft.Icons.INVENTORY_2_ROUNDED, size=52, color=T.TEXT_MUTED),
                            ft.Text(msg_vazio, size=18, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                            ft.Text(sub_vazio, color=T.TEXT_MUTED, size=13, text_align=ft.TextAlign.CENTER),
                            ft.Container(height=6),
                            ft.Row(
                                alignment=ft.MainAxisAlignment.CENTER,
                                spacing=10,
                                wrap=True,
                                controls=[
                                    ft.FilledButton(
                                        content=ft.Row([
                                            ft.Icon(ft.Icons.ADD_ROUNDED, size=18, color=T.ON_NEON),
                                            ft.Text("Nova Provisão do Mês", weight=ft.FontWeight.BOLD, color=T.ON_NEON),
                                        ], spacing=6, tight=True),
                                        on_click=lambda _: abrir_modal_caixinha(modo_inicial="provisao_mensal"),
                                        style=ft.ButtonStyle(bgcolor=T.PRIMARY, shape=ft.RoundedRectangleBorder(radius=10), padding=pad(h=16, v=11)),
                                    ),
                                    ft.FilledButton(
                                        content=ft.Row([
                                            ft.Icon(ft.Icons.TRACK_CHANGES_ROUNDED, size=18, color=T.ON_PRIMARY),
                                            ft.Text("Nova Dívida / Quitação", weight=ft.FontWeight.BOLD, color=T.ON_PRIMARY),
                                        ], spacing=6, tight=True),
                                        on_click=lambda _: abrir_modal_caixinha(modo_inicial="divida"),
                                        style=ft.ButtonStyle(bgcolor="#F59E0B", shape=ft.RoundedRectangleBorder(radius=10), padding=pad(h=16, v=11)),
                                    ),
                                ],
                            ),
                        ],
                    ),
                )
            )
            _safe_update()
            return

        hoje_data = date.today()

        for c in itens_visiveis:
            cid = str(c.get("id"))
            nome = c.get("nome", "DemBox")
            eh_divida = _eh_modo_divida(c)
            cor = c.get("cor") or ("#F59E0B" if eh_divida else "#10B981")
            meta = float(c.get("valor_meta", 0) or 0)
            saldo = float(c.get("saldo_atual", 0) or 0)
            gasto = float(c.get("total_gasto", 0) or 0)
            total_guardado = float(c.get("total_guardado", saldo + gasto) or 0)
            total_abatido = float(c.get("total_abatido", gasto) or 0)
            falta_guardar = max(0.0, meta - (total_guardado if eh_divida else saldo))

            # Informações dos vínculos
            pote_info = c.get("potes")
            pote_nome = pote_info.get("nome") if isinstance(pote_info, dict) else None
            pote_cor = pote_info.get("cor") if isinstance(pote_info, dict) else T.PRIMARY

            conta_info = c.get("contas")
            conta_nome = conta_info.get("nome") if isinstance(conta_info, dict) else None

            ic_nome = c.get("icone", "inventory_2")
            icone_ctrl = MAPA_ICONES.get(ic_nome, ft.Icons.INVENTORY_2_ROUNDED)

            # Chips de Metadados (Modo, Pote, Conta, Raio-X)
            row_badges_vinculo = ft.Row(spacing=5, run_spacing=5, wrap=True)

            # Badge de Modalidade (Dívida Acumulativa vs Provisão Mensal)
            if eh_divida:
                row_badges_vinculo.controls.append(
                    ft.Container(
                        content=ft.Row([
                            ft.Icon(ft.Icons.TRACK_CHANGES_ROUNDED, size=11, color="#F59E0B"),
                            ft.Text("Dívida / Acumulativo", size=10, weight=ft.FontWeight.BOLD, color="#F59E0B"),
                        ], spacing=3, tight=True),
                        padding=pad(h=6, v=2),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=6,
                        border=borda(1, "#F59E0B"),
                    )
                )
            elif c.get("recorrente"):
                row_badges_vinculo.controls.append(
                    ft.Container(
                        content=ft.Row([
                            ft.Icon(ft.Icons.AUTORENEW_ROUNDED, size=11, color=T.PRIMARY),
                            ft.Text("Mensal", size=10, weight=ft.FontWeight.W_600, color=T.PRIMARY),
                        ], spacing=3, tight=True),
                        padding=pad(h=6, v=2),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=6,
                        border=borda(1, T.PRIMARY),
                    )
                )

            if pote_nome:
                pote_cor_ad = cor_pote_adaptativa(nome=pote_nome, cor_salva=pote_cor)
                pote_bg_ad, pote_txt_ad = estilo_badge_adaptativo(pote_cor_ad)
                row_badges_vinculo.controls.append(
                    ft.Container(
                        content=ft.Row([
                            ft.Icon(ft.Icons.PIE_CHART_OUTLINE_ROUNDED, size=11, color=pote_txt_ad),
                            ft.Text(pote_nome, size=10, weight=ft.FontWeight.W_600, color=pote_txt_ad),
                        ], spacing=3, tight=True),
                        padding=pad(h=6, v=2),
                        bgcolor=pote_bg_ad,
                        border_radius=6,
                        border=borda(1, T.cor_com_opacidade(pote_txt_ad, 0.31)),
                    )
                )

            if conta_nome:
                row_badges_vinculo.controls.append(
                    ft.Container(
                        content=ft.Row([
                            ft.Icon(ft.Icons.ACCOUNT_BALANCE_ROUNDED, size=11, color=T.TEXT_MUTED),
                            ft.Text(conta_nome, size=10, weight=ft.FontWeight.W_500, color=T.TEXT_MUTED),
                        ], spacing=3, tight=True),
                        padding=pad(h=6, v=2),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=6,
                        border=borda(1, T.BORDER),
                    )
                )

            # Badge clicável de Raio-X (+ Plano de Parcelas para Dívidas)
            row_badges_vinculo.controls.append(
                ft.Container(
                    content=ft.Row([
                        ft.Icon(ft.Icons.ANALYTICS_ROUNDED, size=11, color=T.INFO),
                        ft.Text("Raio-X", size=10, weight=ft.FontWeight.W_600, color=T.INFO),
                    ], spacing=3, tight=True),
                    padding=pad(h=6, v=2),
                    bgcolor=T.SURFACE_ALT,
                    border_radius=6,
                    border=borda(1, T.INFO),
                    tooltip="Ver extrato completo e evolução na ponta do lápis",
                )
            )
            if eh_divida:
                bg_pl_b, fg_pl_b = estilo_badge_adaptativo(T.PRIMARY)
                row_badges_vinculo.controls.append(
                    ft.Container(
                        content=ft.Row([
                            ft.Icon(ft.Icons.VIEW_TIMELINE_ROUNDED, size=11, color=fg_pl_b),
                            ft.Text("Plano de Parcelas", size=10, weight=ft.FontWeight.BOLD, color=fg_pl_b),
                        ], spacing=3, tight=True),
                        padding=pad(h=7, v=2),
                        bgcolor=bg_pl_b,
                        border_radius=6,
                        border=borda(1, T.PRIMARY),
                        ink=True,
                        on_click=lambda _, it=c: abrir_modal_cronograma(it),
                        tooltip="Abrir cronograma interativo para ajustar ou pular parcelas",
                    )
                )

            # ── MODO A: QUITAÇÃO DE DÍVIDAS / ACUMULAÇÃO CONTÍNUA ─────────────
            badge_pendente_header_extra = []
            if eh_divida:
                pct_conquista = min(1.0, max(0.0, total_guardado / meta)) if meta > 0 else 0.0
                cor_barra = T.PRIMARY if pct_conquista >= 1.0 else cor

                provisoes_pend_div = c.get("provisoes_pendentes") or []
                prov_agendada_div = float(c.get("provisao_agendada", 0) or 0)
                if not prov_agendada_div and provisoes_pend_div:
                    prov_agendada_div = sum(float(p.get("valor", 0) or 0) for p in provisoes_pend_div)
                prim_p_div = provisoes_pend_div[0] if provisoes_pend_div else None
                dt_p_div_raw = str((prim_p_div or {}).get("data_vencimento") or (prim_p_div or {}).get("data") or "")[:10]
                dt_p_div_curta = ""
                if len(dt_p_div_raw) == 10:
                    try:
                        dt_p_div_curta = datetime.strptime(dt_p_div_raw, "%Y-%m-%d").strftime("%d/%m")
                    except Exception:
                        dt_p_div_curta = ""

                if falta_guardar <= 0 and saldo <= 0 and total_abatido >= meta:
                    status_texto = "✅ 100% Quitado"
                    cor_badge_txt = T.PRIMARY
                    cor_badge_borda = T.PRIMARY
                elif falta_guardar <= 0:
                    status_texto = "🎉 100% Guardado"
                    cor_badge_txt = T.PRIMARY
                    cor_badge_borda = T.PRIMARY
                else:
                    status_texto = f"{pct_conquista * 100:.0f}% conquistado"
                    cor_badge_txt = cor if total_guardado > 0 else T.TEXT_MUTED
                    cor_badge_borda = cor if total_guardado > 0 else T.BORDER

                if prim_p_div and prov_agendada_div > 0.005:
                    bg_pend_d, fg_pend_d = estilo_badge_adaptativo(T.WARNING)
                    lbl_pend_top = f"Pendente ({dt_p_div_curta})" if dt_p_div_curta else "Pendente"
                    badge_pendente_header_extra.append(
                        ft.Container(
                            content=ft.Text(lbl_pend_top, size=10, weight=ft.FontWeight.BOLD, color=fg_pend_d),
                            bgcolor=bg_pend_d,
                            border=borda(1, T.WARNING),
                            padding=pad(h=7, v=3),
                            border_radius=8,
                        )
                    )

                def _confirmar_prov_divida_modal(prov_item: dict, cx_ref: dict):
                    pid_d = str(prov_item.get("id") or "")
                    val_d = float(prov_item.get("valor", 0) or 0)
                    dt_d_str = str(prov_item.get("data_vencimento") or prov_item.get("data") or "")[:10]
                    try:
                        dt_d_br = datetime.strptime(dt_d_str, "%Y-%m-%d").strftime("%d/%m/%Y")
                    except Exception:
                        dt_d_br = dt_d_str
                    txt_val_conf = ft.TextField(
                        label="Valor efetivamente guardado (R$) *",
                        value=f"{val_d:.2f}".replace(".", ","),
                        prefix=ft.Text("R$ ", weight=ft.FontWeight.BOLD, color=T.PRIMARY),
                        keyboard_type=ft.KeyboardType.NUMBER,
                        border_radius=10,
                        border_color=T.BORDER,
                        focused_border_color=T.PRIMARY,
                        helper="Se informar um valor diferente do previsto, as próximas parcelas pendentes serão rebalanceadas automaticamente.",
                    )
                    chk_ab_conf = ft.Checkbox(
                        label="Já abater da dívida ao confirmar",
                        value=bool(prov_item.get("abater_ao_confirmar", False)),
                        active_color=T.PRIMARY,
                        label_style=ft.TextStyle(size=12.5, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY),
                    )
                    dlg_conf_d = None

                    def _exec_conf_d(_):
                        val_ef = parse_moeda_br(txt_val_conf.value)
                        if val_ef <= 0:
                            mostrar_feedback(page, "Informe um valor maior que zero para confirmar.", "alerta")
                            return
                        fechar_dialogo(page, dlg_conf_d)
                        try:
                            db.pagar_provisao_caixinha(
                                caixinha_id=str(cx_ref.get("id") or ""),
                                lancamento_id=pid_d,
                                valor=val_ef,
                                abater_ao_confirmar=bool(chk_ab_conf.value),
                            )
                            dif_msg = " Próximas parcelas rebalanceadas!" if abs(val_ef - val_d) >= 0.01 else ""
                            msg_c = (
                                f"Provisão de {formatar_moeda(val_ef)} confirmada e abatida da dívida '{cx_ref.get('nome', 'Dívida')}'!{dif_msg}"
                                if chk_ab_conf.value
                                else f"Provisão de {formatar_moeda(val_ef)} confirmada em '{cx_ref.get('nome', 'Dívida')}'!{dif_msg}"
                            )
                            mostrar_feedback(page, msg_c, "sucesso")
                            carregar_dados(inicial=False, forcar=True)
                        except Exception as ex_cd:
                            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex_cd, fallback="Erro ao confirmar provisão. Tente novamente."), "erro")

                    dlg_conf_d = ft.AlertDialog(
                        modal=False,
                        bgcolor=T.SURFACE,
                        title=ft.Row([
                            ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED, color=T.PRIMARY, size=20),
                            ft.Text(f"Confirmar Provisão · {cx_ref.get('nome', 'Dívida')}", size=15, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                        ], spacing=8),
                        content=ft.Container(
                            width=410,
                            content=ft.Column(
                                spacing=10,
                                tight=True,
                                controls=[
                                    ft.Text(
                                        f"Prevista para {dt_d_br} · Valor planejado: {formatar_moeda(val_d)}",
                                        size=12.5,
                                        weight=ft.FontWeight.W_600,
                                        color=T.TEXT_MUTED,
                                    ),
                                    txt_val_conf,
                                    ft.Container(
                                        padding=pad(h=10, v=6),
                                        bgcolor=T.SURFACE_ALT,
                                        border=borda(1, T.BORDER),
                                        border_radius=9,
                                        content=ft.Column(
                                            spacing=2,
                                            tight=True,
                                            controls=[
                                                chk_ab_conf,
                                                ft.Text(
                                                    "Debita sua conta bancária uma única vez. Desmarcado: acumula em 'Quanto Já Guardei'. Marcado: reduz o saldo devedor imediatamente.",
                                                    size=11,
                                                    color=T.TEXT_MUTED,
                                                ),
                                            ],
                                        ),
                                    ),
                                ],
                            ),
                        ),
                        actions=[
                            ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg_conf_d)),
                            ft.FilledButton(
                                "Confirmar Provisão",
                                on_click=_exec_conf_d,
                                style=ft.ButtonStyle(bgcolor=T.PRIMARY, color=T.ON_PRIMARY, shape=ft.RoundedRectangleBorder(radius=8)),
                            ),
                        ],
                    )
                    abrir_dialogo(page, dlg_conf_d)

                badge_prov_div_ctrl = []
                if prov_agendada_div > 0.005 and prim_p_div:
                    bg_ag_d, fg_ag_d = estilo_badge_adaptativo(T.WARNING)
                    dt_ag_suf = f" em {dt_p_div_curta}" if dt_p_div_curta else ""
                    badge_prov_div_ctrl.append(
                        ft.Container(
                            padding=pad(h=8, v=5),
                            bgcolor=bg_ag_d,
                            border_radius=8,
                            border=borda(1, T.WARNING),
                            content=ft.Text(
                                f"⏳ Agendado: {formatar_moeda(prov_agendada_div)}{dt_ag_suf}",
                                size=10.5,
                                color=fg_ag_d,
                                weight=ft.FontWeight.W_700,
                            ),
                        )
                    )

                sub_detalhe_guardado = (
                    f"Em caixa p/ pagar: {formatar_moeda(saldo)} · Já entregue ao credor: {formatar_moeda(total_abatido)}"
                    if total_abatido > 0
                    else f"Acumulado p/ quitar · Meta total: {formatar_moeda(meta)}"
                )

                bloco_metricas_card = ft.Column(
                    spacing=4,
                    tight=True,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.END,
                            controls=[
                                ft.Column(
                                    spacing=1,
                                    controls=[
                                        ft.Text("Quanto Já Guardei", size=10.5, color=T.TEXT_MUTED),
                                        ft.Text(
                                            formatar_moeda(total_guardado),
                                            size=23,
                                            weight=ft.FontWeight.BOLD,
                                            color=T.PRIMARY if total_guardado > 0 else T.TEXT_MUTED,
                                        ),
                                    ],
                                ),
                                ft.Column(
                                    spacing=1,
                                    horizontal_alignment=ft.CrossAxisAlignment.END,
                                    controls=[
                                        ft.Text("Valor Total da Dívida", size=10.5, color=T.TEXT_MUTED),
                                        ft.Text(
                                            formatar_moeda(meta),
                                            size=15,
                                            weight=ft.FontWeight.BOLD,
                                            color=T.TEXT_PRIMARY,
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        ft.Text(sub_detalhe_guardado, size=11, color=T.TEXT_MUTED),
                        *badge_prov_div_ctrl,
                    ],
                )

                if prim_p_div and prov_agendada_div > 0.005:
                    icone_faixa = ft.Icons.SCHEDULE_ROUNDED
                    cor_faixa = T.WARNING
                    texto_faixa = (
                        f"Provisão agendada · Aguardando confirmação · Falta {formatar_moeda(falta_guardar)}"
                        if falta_guardar > 0
                        else "Provisão agendada · Aguardando confirmação"
                    )
                elif falta_guardar > 0:
                    icone_faixa = ft.Icons.FLAG_ROUNDED
                    cor_faixa = "#F59E0B"
                    texto_faixa = f"Falta guardar {formatar_moeda(falta_guardar)} para atingir 100% e quitar"
                elif saldo > 0:
                    icone_faixa = ft.Icons.CELEBRATION_ROUNDED
                    cor_faixa = T.PRIMARY
                    texto_faixa = f"100% Guardado! Transfira {formatar_moeda(saldo)} para quitar a dívida"
                else:
                    icone_faixa = ft.Icons.VERIFIED_ROUNDED
                    cor_faixa = T.PRIMARY
                    texto_faixa = "Dívida 100% quitada! Meta cumprida com sucesso"

                faixa_status_card = ft.Container(
                    padding=pad(h=10, v=7),
                    bgcolor=T.SURFACE_ALT,
                    border=borda(1, cor_faixa),
                    border_radius=8,
                    content=ft.Row(
                        spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(icone_faixa, size=15, color=cor_faixa),
                            ft.Text(
                                texto_faixa,
                                size=11,
                                color=T.TEXT_PRIMARY,
                                weight=ft.FontWeight.W_600,
                                expand=True,
                            ),
                        ],
                    ),
                )

                linha_sec_div = ft.Row(
                    spacing=6,
                    controls=[
                        ft.Container(
                            expand=True,
                            border_radius=8,
                            border=borda(1, T.PRIMARY),
                            content=ft.FilledButton(
                                content=ft.Row([
                                    ft.Icon(ft.Icons.ADD_ROUNDED, size=14, color=T.PRIMARY if (prim_p_div and prov_agendada_div > 0.005) else T.ON_NEON),
                                    ft.Text(
                                        "Guardar / Agendar",
                                        size=10.5,
                                        weight=ft.FontWeight.BOLD,
                                        color=T.PRIMARY if (prim_p_div and prov_agendada_div > 0.005) else T.ON_NEON,
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                ], spacing=3, alignment=ft.MainAxisAlignment.CENTER),
                                on_click=lambda _, it=c: abrir_modal_provisionar(it),
                                style=ft.ButtonStyle(
                                    bgcolor=T.SURFACE_ALT if (prim_p_div and prov_agendada_div > 0.005) else T.PRIMARY,
                                    shape=ft.RoundedRectangleBorder(radius=8),
                                    padding=pad(h=6, v=8),
                                ),
                            ),
                        ),
                        ft.Container(
                            border_radius=8,
                            border=borda(1, T.WARNING if saldo > 0 else T.BORDER),
                            content=ft.FilledButton(
                                content=ft.Row([
                                    ft.Icon(ft.Icons.OUTPUT_ROUNDED, size=14, color=T.WARNING if saldo > 0 else T.TEXT_MUTED),
                                    ft.Text("Retirar", size=10.5, weight=ft.FontWeight.W_600, color=T.WARNING if saldo > 0 else T.TEXT_MUTED),
                                ], spacing=3, alignment=ft.MainAxisAlignment.CENTER),
                                on_click=lambda _, it=c: abrir_modal_retirar(it),
                                disabled=(saldo <= 0),
                                style=ft.ButtonStyle(
                                    bgcolor=T.SURFACE_ALT,
                                    shape=ft.RoundedRectangleBorder(radius=8),
                                    padding=pad(h=8, v=8),
                                ),
                            ),
                        ),
                        ft.Container(
                            border_radius=8,
                            border=borda(1, T.INFO),
                            content=ft.FilledButton(
                                content=ft.Row([
                                    ft.Icon(ft.Icons.CHECK_ROUNDED, size=14, color=T.INFO),
                                    ft.Text("Abater", size=10.5, weight=ft.FontWeight.W_600, color=T.INFO),
                                ], spacing=3, alignment=ft.MainAxisAlignment.CENTER),
                                on_click=lambda _, it=c: abrir_modal_deduzir(it),
                                style=ft.ButtonStyle(
                                    bgcolor=T.SURFACE_ALT,
                                    shape=ft.RoundedRectangleBorder(radius=8),
                                    padding=pad(h=8, v=8),
                                ),
                            ),
                        ),
                    ],
                )

                if prim_p_div and prov_agendada_div > 0.005 and prim_p_div.get("id"):
                    botoes_acao_card = ft.Column(
                        spacing=6,
                        tight=True,
                        horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                        controls=[
                            ft.FilledButton(
                                content=ft.Row([
                                    ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED, size=15, color=T.ON_NEON),
                                    ft.Text("Confirmar Provisão", size=12, weight=ft.FontWeight.BOLD, color=T.ON_NEON),
                                ], spacing=5, alignment=ft.MainAxisAlignment.CENTER),
                                on_click=lambda _, pr=prim_p_div, it=c: _confirmar_prov_divida_modal(pr, it),
                                style=ft.ButtonStyle(
                                    bgcolor=T.PRIMARY,
                                    shape=ft.RoundedRectangleBorder(radius=8),
                                    padding=pad(v=9),
                                ),
                            ),
                            linha_sec_div,
                        ],
                    )
                else:
                    botoes_acao_card = linha_sec_div
                pct_barra = pct_conquista

            # ── MODO B: PROVISÃO DE CONSUMO DO MÊS (MOTO, ALUGUEL, ETC.) ──────
            else:
                pct = min(1.0, max(0.0, saldo / meta)) if meta > 0 else 0.0
                prim_p_card = c.get("proxima_provisao_pendente") or ((c.get("provisoes_pendentes") or [None])[0])
                dt_prov_raw = (
                    (prim_p_card.get("data_vencimento") or prim_p_card.get("data"))
                    if isinstance(prim_p_card, dict)
                    else None
                )
                dt_alvo_raw = c.get("data_alvo")
                texto_ritmo = "Ciclo mensal ativo"

                if dt_alvo_raw:
                    try:
                        d_alvo = datetime.strptime(str(dt_alvo_raw)[:10], "%Y-%m-%d").date()
                        diff = (d_alvo - hoje_data).days
                        if diff >= 0:
                            dias_rest = diff + 1
                            if saldo > 0:
                                ritmo_dia = (saldo / dias_rest)
                                texto_ritmo = f"{dias_rest} dia{'s' if dias_rest > 1 else ''} restantes · {formatar_moeda(ritmo_dia)} / dia seguro"
                            elif dt_prov_raw:
                                texto_ritmo = "Provisão agendada · Aguardando confirmação"
                            else:
                                texto_ritmo = f"Ciclo ativo · {dias_rest} dia{'s' if dias_rest > 1 else ''} restantes"
                        else:
                            texto_ritmo = "Provisão agendada no período" if dt_prov_raw else "Ciclo mensal ativo"
                    except Exception:
                        pass

                saldo = float(c.get("saldo_disponivel", c.get("saldo_atual", 0)) or 0)
                gasto = float(c.get("valor_consumido", c.get("total_gasto", 0)) or 0)
                previsto = float(c.get("valor_previsto", c.get("total_previsto", 0)) or 0)
                cobertura = float(c.get("cobertura") if c.get("cobertura") is not None else (saldo - previsto))
                saldo_ant_c = float(c.get("saldo_anterior", 0) or 0)
                provisoes_pend_c = c.get("provisoes_pendentes") or []
                prov_agendada_c = float(c.get("provisao_agendada", 0) or 0)
                if not prov_agendada_c and provisoes_pend_c:
                    prov_agendada_c = sum(float(p.get("valor", 0) or 0) for p in provisoes_pend_c)

                def _pagar_prov_1clique(prov_item: dict, cx_ref: dict):
                    pid = prov_item.get("id")
                    try:
                        if pid:
                            try:
                                db.pagar_provisao_caixinha(lancamento_id=str(pid))
                            except TypeError:
                                db.atualizar_lancamento(str(pid), {"status": "Pago"})
                        else:
                            confirmar_pagamento_provisao(cx_ref)
                            return
                        mostrar_feedback(page, f"Provisão de '{cx_ref.get('nome', 'DemBox')}' paga com sucesso!", "sucesso")
                        carregar_dados(inicial=False, forcar=True)
                    except Exception as ex_p:
                        mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex_p, fallback="Erro ao pagar provisão. Tente novamente."), "erro")

                badge_prov_agendada_ctrl = []
                if prov_agendada_c > 0.005 and provisoes_pend_c:
                    prim_p = provisoes_pend_c[0]
                    dt_p_raw = str(prim_p.get("data_vencimento") or prim_p.get("data") or "")[:10]
                    dt_p_fmt = ""
                    if len(dt_p_raw) == 10:
                        try:
                            dt_p_fmt = f" em {datetime.strptime(dt_p_raw, '%Y-%m-%d').strftime('%d/%m')}"
                        except Exception:
                            dt_p_fmt = ""
                    badge_prov_agendada_ctrl.append(
                        ft.Container(
                            padding=pad(h=8, v=5),
                            bgcolor=ft.Colors.with_opacity(0.12, T.WARNING),
                            border_radius=8,
                            border=borda(1, ft.Colors.with_opacity(0.35, T.WARNING)),
                            content=ft.Text(
                                f"⏳ Agendado: {formatar_moeda(prov_agendada_c)}{dt_p_fmt}",
                                size=10.5,
                                color=T.WARNING,
                                weight=ft.FontWeight.W_600,
                            ),
                        )
                    )

                if saldo < -0.005:
                    cor_barra = T.DESPESA
                    status_texto = "Saldo negativo"
                    cor_badge_txt = T.DESPESA
                    cor_badge_borda = T.DESPESA
                    texto_sub_saldo = (
                        f"Consumido: {formatar_moeda(gasto)} · Previsto: {formatar_moeda(previsto)} · Negativo: {formatar_moeda(saldo)}"
                        if previsto > 0
                        else f"Consumido: {formatar_moeda(gasto)} · Saldo negativo: {formatar_moeda(saldo)}"
                    )
                elif saldo <= 0:
                    cor_barra = T.BORDER
                    if dt_prov_raw:
                        try:
                            d_prov = datetime.strptime(str(dt_prov_raw)[:10], "%Y-%m-%d").date()
                            status_texto = f"Pendente ({d_prov.strftime('%d/%m')})"
                        except Exception:
                            status_texto = "Aguardando"
                    else:
                        status_texto = "Aguardando"
                    cor_badge_txt = T.WARNING
                    cor_badge_borda = T.WARNING
                    texto_sub_saldo = (
                        f"Meta: {formatar_moeda(meta)} · Consumido: {formatar_moeda(gasto)} · Pendente no box: {formatar_moeda(previsto)}"
                        if previsto > 0
                        else f"Meta: {formatar_moeda(meta)} · Consumido: {formatar_moeda(gasto)} · Aguardando provisão"
                    )
                elif previsto > 0:
                    if cobertura >= -0.005:
                        cor_barra = T.PRIMARY
                        status_texto = f"Coberto · Sobra {formatar_moeda(max(0.0, cobertura))}"
                        cor_badge_txt = T.RECEITA
                        cor_badge_borda = T.RECEITA
                    else:
                        cor_barra = T.WARNING
                        status_texto = f"Falta guardar {formatar_moeda(abs(cobertura))}"
                        cor_badge_txt = T.WARNING
                        cor_badge_borda = T.WARNING
                    texto_sub_saldo = f"Previsto: {formatar_moeda(previsto)} · Consumido (Pago): {formatar_moeda(gasto)}"
                elif pct >= 0.50:
                    cor_barra = T.PRIMARY
                    status_texto = f"{pct * 100:.0f}% restante"
                    cor_badge_txt = T.PRIMARY
                    cor_badge_borda = T.PRIMARY
                    texto_sub_saldo = f"De {formatar_moeda(meta)} provisionado · Consumido: {formatar_moeda(gasto)}"
                elif pct >= 0.20:
                    cor_barra = T.WARNING
                    status_texto = f"{pct * 100:.0f}% restante"
                    cor_badge_txt = T.WARNING
                    cor_badge_borda = T.WARNING
                    texto_sub_saldo = f"De {formatar_moeda(meta)} provisionado · Consumido: {formatar_moeda(gasto)}"
                else:
                    cor_barra = T.DESPESA
                    status_texto = "Nível Crítico"
                    cor_badge_txt = T.DESPESA
                    cor_badge_borda = T.DESPESA
                    texto_sub_saldo = f"De {formatar_moeda(meta)} provisionado · Consumido: {formatar_moeda(gasto)}"

                bloco_metricas_card = ft.Column(
                    spacing=4,
                    tight=True,
                    controls=[
                        ft.Text(
                            formatar_moeda(saldo),
                            size=24,
                            weight=ft.FontWeight.BOLD,
                            color=T.DESPESA if saldo < -0.005 else (T.TEXT_PRIMARY if saldo > 0 else T.TEXT_MUTED),
                        ),
                        ft.Text(texto_sub_saldo, size=11.5, color=T.DESPESA if saldo < -0.005 else T.TEXT_MUTED),
                        *badge_prov_agendada_ctrl,
                        *(
                            [
                                ft.TextButton(
                                    f"↩️ Puxar saldo anterior ({formatar_moeda(saldo_ant_c)})",
                                    on_click=lambda _, it=c: executar_transferir_mes_dembox(it, direcao="anterior"),
                                    style=ft.ButtonStyle(color=T.RECEITA, padding=pad(h=4, v=2)),
                                )
                            ]
                            if saldo_ant_c > 0.005
                            else []
                        ),
                    ],
                )

                faixa_status_card = ft.Container(
                    padding=pad(h=10, v=7),
                    bgcolor=T.SURFACE_ALT,
                    border=borda(1, T.INFO if saldo > 0 else T.BORDER),
                    border_radius=8,
                    content=ft.Row(
                        spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.SPEED_ROUNDED, size=15, color=T.INFO if saldo > 0 else T.WARNING),
                            ft.Text(
                                texto_ritmo,
                                size=11,
                                color=T.TEXT_PRIMARY if saldo > 0 else T.TEXT_MUTED,
                                weight=ft.FontWeight.W_600 if saldo > 0 else ft.FontWeight.W_500,
                                expand=True,
                            ),
                        ],
                    ),
                )

                if saldo < -0.005:
                    botoes_acao_card = ft.Row(
                        spacing=8,
                        controls=[
                            ft.Container(
                                expand=True,
                                content=ft.FilledButton(
                                    content=ft.Row([
                                        ft.Icon(ft.Icons.HEALING_ROUNDED, size=15, color=T.ON_PRIMARY),
                                        ft.Text("Cobrir Saldo", size=12, weight=ft.FontWeight.BOLD, color=T.ON_PRIMARY),
                                    ], spacing=5, alignment=ft.MainAxisAlignment.CENTER),
                                    on_click=lambda _, it=c: abrir_modal_cobrir_saldo(it),
                                    style=ft.ButtonStyle(
                                        bgcolor=T.DESPESA,
                                        shape=ft.RoundedRectangleBorder(radius=8),
                                        padding=pad(v=10),
                                    ),
                                ),
                            ),
                            ft.Container(
                                expand=True,
                                content=ft.OutlinedButton(
                                    content=ft.Row([
                                        ft.Icon(ft.Icons.ADD_CIRCLE_OUTLINE_ROUNDED, size=15, color=T.PRIMARY),
                                        ft.Text("Abastecer", size=12, weight=ft.FontWeight.BOLD, color=T.PRIMARY),
                                    ], spacing=5, alignment=ft.MainAxisAlignment.CENTER),
                                    on_click=lambda _, it=c: abrir_modal_provisionar(it),
                                    style=ft.ButtonStyle(
                                        side=ft.BorderSide(1.2, T.PRIMARY),
                                        shape=ft.RoundedRectangleBorder(radius=8),
                                        padding=pad(v=10),
                                    ),
                                ),
                            ),
                        ],
                    )
                elif provisoes_pend_c and isinstance(provisoes_pend_c[0], dict) and provisoes_pend_c[0].get("id"):
                    botoes_acao_card = ft.Row(
                        spacing=8,
                        controls=[
                            ft.Container(
                                expand=True,
                                content=ft.FilledButton(
                                    content=ft.Row([
                                        ft.Icon(ft.Icons.CHECK_ROUNDED, size=15, color=T.ON_NEON),
                                        ft.Text("Confirmar Provisão", size=11.5, weight=ft.FontWeight.BOLD, color=T.ON_NEON),
                                    ], spacing=4, alignment=ft.MainAxisAlignment.CENTER),
                                    on_click=lambda _, pr=provisoes_pend_c[0], it=c: _pagar_prov_1clique(pr, it),
                                    style=ft.ButtonStyle(
                                        bgcolor=T.PRIMARY,
                                        shape=ft.RoundedRectangleBorder(radius=8),
                                        padding=pad(v=9),
                                    ),
                                ),
                            ),
                            ft.Container(
                                expand=True,
                                border_radius=8,
                                border=borda(1, T.PRIMARY),
                                content=ft.FilledButton(
                                    content=ft.Row([
                                        ft.Icon(ft.Icons.ADD_ROUNDED, size=15, color=T.PRIMARY),
                                        ft.Text("Abastecer / Agendar", size=11.5, weight=ft.FontWeight.W_600, color=T.PRIMARY),
                                    ], spacing=4, alignment=ft.MainAxisAlignment.CENTER),
                                    on_click=lambda _, it=c: abrir_modal_provisionar(it),
                                    style=ft.ButtonStyle(
                                        bgcolor=T.SURFACE_ALT,
                                        shape=ft.RoundedRectangleBorder(radius=8),
                                        padding=pad(v=8),
                                    ),
                                ),
                            ),
                        ],
                    )
                elif saldo <= 0:
                    botoes_acao_card = ft.FilledButton(
                        content=ft.Row([
                            ft.Icon(ft.Icons.ADD_ROUNDED, size=16, color=T.ON_NEON),
                            ft.Text("+ Abastecer / Agendar", size=12.5, weight=ft.FontWeight.BOLD, color=T.ON_NEON),
                        ], spacing=6, alignment=ft.MainAxisAlignment.CENTER),
                        on_click=lambda _, it=c: abrir_modal_provisionar(it),
                        style=ft.ButtonStyle(
                            bgcolor=T.PRIMARY,
                            shape=ft.RoundedRectangleBorder(radius=8),
                            padding=pad(v=10),
                        ),
                    )
                else:
                    botoes_acao_card = ft.Row(
                        spacing=8,
                        controls=[
                            ft.Container(
                                expand=True,
                                border_radius=8,
                                border=borda(1, T.PRIMARY),
                                content=ft.FilledButton(
                                    content=ft.Row([
                                        ft.Icon(ft.Icons.ADD_ROUNDED, size=15, color=T.PRIMARY),
                                        ft.Text("Abastecer / Agendar", size=11.5, weight=ft.FontWeight.W_600, color=T.PRIMARY),
                                    ], spacing=4, alignment=ft.MainAxisAlignment.CENTER),
                                    on_click=lambda _, it=c: abrir_modal_provisionar(it),
                                    style=ft.ButtonStyle(
                                        bgcolor=T.SURFACE_ALT,
                                        shape=ft.RoundedRectangleBorder(radius=8),
                                        padding=pad(v=8),
                                    ),
                                ),
                            ),
                            ft.Container(
                                expand=True,
                                border_radius=8,
                                border=borda(1, T.DESPESA),
                                content=ft.FilledButton(
                                    content=ft.Row([
                                        ft.Icon(ft.Icons.REMOVE_ROUNDED, size=15, color=T.DESPESA),
                                        ft.Text("Gastar", size=12, weight=ft.FontWeight.W_600, color=T.DESPESA),
                                    ], spacing=4, alignment=ft.MainAxisAlignment.CENTER),
                                    on_click=lambda _, it=c: abrir_modal_deduzir(it),
                                    style=ft.ButtonStyle(
                                        bgcolor=T.SURFACE_ALT,
                                        shape=ft.RoundedRectangleBorder(radius=8),
                                        padding=pad(v=8),
                                    ),
                                ),
                            ),
                        ],
                    )
                pct_barra = pct

            # Card Individual do DemBox (Clicável para abrir Raio-X)
            card_caixinha = ft.Container(
                col={"xs": 12, "sm": 6, "md": 4},
                padding=pad(all_=16),
                bgcolor=T.SURFACE,
                border_radius=16,
                border=borda(1.3, cor if (pct_barra > 0 or eh_divida) else T.BORDER),
                ink=True,
                on_click=lambda _, it=c: abrir_raio_x_dembox(it),
                content=ft.Column(
                    spacing=10,
                    controls=[
                        # 1. Header do Card
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Row(
                                    spacing=10,
                                    expand=True,
                                    controls=[
                                        ft.Container(
                                            content=ft.Icon(icone_ctrl, color=cor, size=20),
                                            bgcolor=T.SURFACE_ALT,
                                            border=borda(1, cor),
                                            border_radius=10,
                                            padding=pad(all_=8),
                                        ),
                                        ft.Text(
                                            nome,
                                            size=15.5,
                                            weight=ft.FontWeight.BOLD,
                                            color=T.TEXT_PRIMARY,
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                            expand=True,
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    spacing=4,
                                    tight=True,
                                    controls=[
                                        *badge_pendente_header_extra,
                                        ft.Container(
                                            content=ft.Text(status_texto, size=10.5, weight=ft.FontWeight.BOLD, color=cor_badge_txt),
                                            bgcolor=T.SURFACE_ALT,
                                            border=borda(1, cor_badge_borda),
                                            padding=pad(h=8, v=3),
                                            border_radius=8,
                                        ),
                                        ft.PopupMenuButton(
                                            icon=ft.Icons.MORE_VERT_ROUNDED,
                                            icon_size=18,
                                            items=[
                                                ft.PopupMenuItem(
                                                    content=ft.Row([
                                                        ft.Icon(ft.Icons.ANALYTICS_ROUNDED, size=15, color=T.INFO),
                                                        ft.Text("Abrir Raio-X / Histórico", size=13, color=T.INFO),
                                                    ], spacing=8),
                                                    on_click=lambda _, it=c: abrir_raio_x_dembox(it),
                                                ),
                                                ft.PopupMenuItem(
                                                    content=ft.Row([
                                                        ft.Icon(ft.Icons.SAVINGS_ROUNDED, size=15, color=T.PRIMARY),
                                                        ft.Text(
                                                            "Guardar" if eh_divida else ("Pagar Provisão" if saldo <= 0 else "Guardar"),
                                                            size=13,
                                                            color=T.PRIMARY,
                                                        ),
                                                    ], spacing=8),
                                                    on_click=lambda _, it=c, ed=eh_divida: (
                                                        abrir_modal_provisionar(it)
                                                        if ed or float(it.get("saldo_atual", 0) or 0) > 0
                                                        else confirmar_pagamento_provisao(it)
                                                    ),
                                                ),
                                                *(
                                                    [
                                                        ft.PopupMenuItem(
                                                            content=ft.Row([
                                                                ft.Icon(ft.Icons.OUTPUT_ROUNDED, size=15, color=T.WARNING),
                                                                ft.Text("Retirar / Resgatar p/ Conta", size=13, color=T.WARNING),
                                                            ], spacing=8),
                                                            disabled=(saldo <= 0),
                                                            on_click=lambda _, it=c: abrir_modal_retirar(it),
                                                        )
                                                    ]
                                                    if eh_divida
                                                    else []
                                                ),
                                                ft.PopupMenuItem(
                                                    content=ft.Row([
                                                        ft.Icon(ft.Icons.CHECK_ROUNDED if eh_divida else ft.Icons.REMOVE_ROUNDED, size=15, color=T.INFO if eh_divida else T.DESPESA),
                                                        ft.Text("Pagar / Abater Dívida" if eh_divida else "Gastar / Deduzir", size=13, color=T.INFO if eh_divida else T.DESPESA),
                                                    ], spacing=8),
                                                    on_click=lambda _, it=c: abrir_modal_deduzir(it),
                                                ),
                                                ft.PopupMenuItem(
                                                    content=ft.Row([
                                                        ft.Icon(ft.Icons.TUNE_ROUNDED, size=15, color=T.PRIMARY),
                                                        ft.Text("Ajustar / Zerar Saldo", size=13, color=T.PRIMARY),
                                                    ], spacing=8),
                                                    on_click=lambda _, it=c: abrir_modal_ajustar_saldo(it),
                                                ),
                                                ft.PopupMenuItem(
                                                    content=ft.Row([
                                                        ft.Icon(ft.Icons.EDIT_ROUNDED, size=15),
                                                        ft.Text("Editar DemBox", size=13),
                                                    ], spacing=8),
                                                    on_click=lambda _, it=c: abrir_modal_caixinha(it),
                                                ),
                                                ft.PopupMenuItem(
                                                    content=ft.Row([
                                                        ft.Icon(ft.Icons.DELETE_OUTLINE_ROUNDED, size=15, color=T.DESPESA),
                                                        ft.Text("Excluir", size=13, color=T.DESPESA),
                                                    ], spacing=8),
                                                    on_click=lambda _, it=c: confirmar_exclusao(it),
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                            ],
                        ),

                        # 1.b Linha de Badges de Vínculo + Raio-X
                        row_badges_vinculo,

                        # 2. Métricas (Provisão Mensal ou Dívida Acumulativa)
                        bloco_metricas_card,

                        # 3. Barra de Progresso Dinâmica
                        ft.ProgressBar(
                            value=pct_barra,
                            color=cor_barra,
                            bgcolor=T.SURFACE_ALT,
                            height=7,
                            border_radius=4,
                        ),

                        # 4. Faixa de Status (Ritmo Diário Seguro ou Quanto Falta p/ Quitar)
                        faixa_status_card,

                        # 5. Botões de Ação
                        botoes_acao_card,
                    ],
                ),
            )
            grid_caixinhas.controls.append(card_caixinha)

        _safe_update()

    # ── KPIs Resumo no Topo (Raio-X Instantâneo Separado) ─────────────────────
    strip_kpis = ft.ResponsiveRow(
        spacing=8 if mobile else 12,
        run_spacing=8 if mobile else 12,
        controls=[
            kpi_clicavel(
                titulo="Total Guardado nos Boxes",
                valor_control=txt_kpi_guardado,
                subtitulo=txt_sub_guardado,
                icone=ft.Icons.SAVINGS_ROUNDED,
                cor=T.PRIMARY,
                col={"xs": 6, "sm": 6, "md": 3},
                mobile=mobile,
                compacto=mobile,
                on_click=lambda _: _selecionar_aba("todos"),
            ),
            kpi_clicavel(
                titulo="Fatura de Cartão",
                valor_control=txt_kpi_fatura,
                subtitulo=txt_sub_fatura,
                icone=ft.Icons.CREDIT_CARD_ROUNDED,
                cor="#8B5CF6",
                col={"xs": 6, "sm": 6, "md": 3},
                mobile=mobile,
                compacto=mobile,
                on_click=lambda _: _selecionar_aba("fatura"),
            ),
            kpi_clicavel(
                titulo="Provisão Mensal",
                valor_control=txt_kpi_provisao,
                subtitulo=txt_sub_provisao,
                icone=ft.Icons.INVENTORY_2_ROUNDED,
                cor="#10B981",
                col={"xs": 6, "sm": 6, "md": 3},
                mobile=mobile,
                compacto=mobile,
                on_click=lambda _: _selecionar_aba("provisao_mensal"),
            ),
            kpi_clicavel(
                titulo="Metas & Dívidas",
                valor_control=txt_kpi_divida,
                subtitulo=txt_sub_divida,
                icone=ft.Icons.TRACK_CHANGES_ROUNDED,
                cor="#F59E0B",
                col={"xs": 6, "sm": 6, "md": 3},
                mobile=mobile,
                compacto=mobile,
                on_click=lambda _: _selecionar_aba("divida"),
            ),
        ],
    )

    # ── Header da Página ──────────────────────────────────────────────────────
    btn_nova_divida = ft.OutlinedButton(
        content=ft.Row([
            ft.Icon(ft.Icons.TRACK_CHANGES_ROUNDED, size=16, color="#F59E0B"),
            ft.Text("+ Quitar Dívida", size=12.5, weight=ft.FontWeight.BOLD, color="#F59E0B"),
        ], spacing=5, tight=True),
        on_click=lambda _: abrir_modal_caixinha(modo_inicial="divida"),
        style=ft.ButtonStyle(
            side=ft.BorderSide(1.2, "#F59E0B"),
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=pad(h=12, v=10),
        ),
    )

    btn_nova = ft.FilledButton(
        content=ft.Row([
            ft.Icon(ft.Icons.ADD_ROUNDED, size=18, color=T.ON_NEON),
            ft.Text("Novo DemBox", size=13, weight=ft.FontWeight.BOLD, color=T.ON_NEON),
        ], spacing=6, tight=True),
        on_click=lambda _: abrir_modal_caixinha(),
        style=ft.ButtonStyle(
            bgcolor=T.PRIMARY,
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=pad(h=14 if mobile else 16, v=10),
        ),
    )

    header_view = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        wrap=True,
        controls=[
            ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Row([
                        ft.Icon(ft.Icons.INVENTORY_2_ROUNDED, color=T.PRIMARY, size=24),
                        ft.Text("Meus DemBoxes", size=20 if mobile else 24, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                    ], spacing=8),
                    ft.Text(
                        "Provisões mensais de consumo e acumulação contínua para quitação de dívidas" if not mobile else "Provisões do mês e quitação de dívidas",
                        color=T.TEXT_MUTED,
                        size=12 if mobile else 13,
                    ),
                ],
            ),
            ft.Row([spinner, btn_nova_divida, btn_nova], spacing=8, tight=True),
        ],
    )

    # ── Layout da View (Abas Unificadas no Topo -> Seções Compactas) ──────────
    conteudo = ft.Column(
        spacing=14,
        controls=[
            header_view,
            banner_aviso_migracao,
            strip_kpis,
            row_filtros_modo,
            ft.Divider(height=1, color=T.BORDER),
            secao_fatura,
            grid_caixinhas,
            ft.Container(height=30),
        ],
    )

    def _definir_caixinhas_cache(lista: list[dict] | None) -> None:
        nonlocal caixinhas_lista
        caixinhas_lista = list(lista or [])

    if carregar_inicial:
        carregar_dados(inicial=True)
    conteudo._recarregar_caixinhas = lambda: carregar_dados(inicial=False, forcar=True)
    conteudo._acoes_caixinhas = {
        "abastecer": abrir_modal_provisionar,
        "guardar": abrir_modal_provisionar,
        "gastar": abrir_modal_deduzir,
        "abater": abrir_modal_deduzir,
        "retirar": abrir_modal_retirar,
        "mover": abrir_modal_transferir_dembox,
        "raio_x": abrir_raio_x_dembox,
        "parcelas": abrir_modal_cronograma,
        "editar": abrir_modal_caixinha,
        "novo_box": lambda: abrir_modal_caixinha(),
        "quitar_divida": lambda: abrir_modal_caixinha(modo_inicial="divida"),
        "nova_mensal": lambda: abrir_modal_caixinha(modo_inicial="provisao_mensal"),
        "nova_meta_divida": lambda: abrir_modal_caixinha(modo_inicial="divida"),
        "excluir": confirmar_exclusao,
        "cobrir": abrir_modal_cobrir_saldo,
        "ajustar": abrir_modal_ajustar_saldo,
        "set_caixinhas_cache": _definir_caixinhas_cache,
    }

    return conteudo


def _invalidar_caches_demboxes(page: ft.Page) -> None:
    for tipo_cache in (
        "caixinhas",
        "resumo_caixinhas",
        "caixinhas_opcoes",
        "faturas",
        "cartoes",
        "contas",
        "lancamentos",
        "dashboard",
        "calendario",
    ):
        try:
            db.invalidar_cache(tipo_cache)
        except Exception:
            pass
    try:
        from services.dashboard_service import invalidate_dashboard_cache
        invalidate_dashboard_cache(page)
    except Exception:
        pass


def _criar_view_caixinhas_moderna(
    page: ft.Page,
    match=None,
    *,
    mobile_mode: bool = True,
) -> ft.View:
    """
    Constrói a tela DemBoxes (Mobile `<1024px` ou Desktop `>=1024px`, Dark & Light),
    delegando a UI ao `views.widgets.demboxes_mobile` ou `views.widgets.demboxes_desktop`
    e a lógica pura ao `core.demboxes_mobile_logic`, preservando 100% de todas as ações
    e modais reais do Supabase com invalidação de cache de sessão.
    """
    from core import dembox_fatura as DF
    from views.widgets.demboxes_desktop import construir_demboxes_desktop
    from views.widgets.demboxes_mobile import construir_demboxes_mobile

    boxes_fatura_cache: list[dict] = []
    em_andamento_fatura: set[str] = set()

    def _apos_mutacao_mobile() -> None:
        _invalidar_caches_demboxes(page)
        carregar_dados_mobile(inicial=False, forcar=True)

    # Reutiliza integralmente os modais legados de Provisão Mensal / Meta / Dívida
    # sem disparar carregamento ou renderização do layout Desktop.
    ponte_acoes = montar_aba_caixinhas(
        page,
        match,
        carregar_inicial=False,
        on_mutated=_apos_mutacao_mobile,
    )
    acoes_legado: dict = getattr(ponte_acoes, "_acoes_caixinhas", {})

    # ── Helpers reais de ações de DemBox Fatura (paridade 100% com dembox_fatura_ui) ──
    def _executar_fatura(chave: str, botao: ft.Control | None, acao, modal=None) -> None:
        if chave in em_andamento_fatura:
            return
        em_andamento_fatura.add(chave)
        if botao is not None:
            botao.disabled = True
            try:
                botao.update()
            except Exception:
                pass
        try:
            msg = acao()
            if modal is not None:
                fechar_dialogo(page, modal)
            mostrar_feedback(page, msg, "sucesso")
            _apos_mutacao_mobile()
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao executar a operação."), "erro")
            if botao is not None:
                botao.disabled = False
                try:
                    botao.update()
                except Exception:
                    pass
        finally:
            em_andamento_fatura.discard(chave)

    def _situacao_box_fatura(box: dict) -> DF.SituacaoBox:
        sit = box.get("situacao")
        if isinstance(sit, DF.SituacaoBox):
            return sit
        return DF.calcular_situacao(box.get("faturas") or [], box.get("movimentos") or [])

    def _campo_valor_fat(label: str, valor_inicial: float = 0.0) -> ft.TextField:
        return ft.TextField(
            label=label,
            prefix="R$ ",
            keyboard_type=ft.KeyboardType.NUMBER,
            autofocus=True,
            value=f"{valor_inicial:.2f}".replace(".", ",") if valor_inicial > 0 else "",
            **T.campo_estilo(),
        )

    def _ler_valor_fat(campo: ft.TextField) -> float | None:
        try:
            v = DF.parse_valor_br(campo.value)
            if v <= 0:
                raise ValueError
            return round(v, 2)
        except ValueError:
            mostrar_feedback(page, "Informe um valor válido maior que zero.", "alerta")
            return None

    def _dialogo_fat(titulo_txt: str, icone, cor: str, corpo: list, rotulo_ok: str, ao_confirmar) -> None:
        modal_ref: list = [None]
        btn = ft.FilledButton(
            rotulo_ok,
            style=ft.ButtonStyle(
                bgcolor=cor,
                shape=ft.RoundedRectangleBorder(radius=8),
                padding=pad(h=16, v=10),
            ),
        )
        btn.on_click = lambda _: ao_confirmar(btn, modal_ref[0])
        modal = ft.AlertDialog(
            modal=True,
            title=ft.Row(
                [
                    ft.Icon(icone, color=cor, size=20),
                    ft.Text(
                        titulo_txt,
                        size=15.5,
                        weight=ft.FontWeight.BOLD,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                ],
                spacing=8,
            ),
            content=ft.Container(
                width=340,
                content=ft.Column(spacing=12, tight=True, scroll=ft.ScrollMode.AUTO, controls=corpo),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, modal_ref[0])),
                btn,
            ],
        )
        modal_ref[0] = modal
        abrir_dialogo(page, modal)

    def _info_fat(txt: str, cor: str = T.TEXT_MUTED) -> ft.Container:
        return ft.Container(
            padding=pad(h=10, v=8),
            bgcolor=T.SURFACE_ALT,
            border_radius=8,
            content=ft.Text(txt, size=11.5, color=cor, weight=ft.FontWeight.W_600),
        )

    def _listar_contas_fat() -> list[dict]:
        try:
            return db.listar_contas() or []
        except Exception:
            return []

    def _conta_padrao_fat(box: dict, contas: list[dict]) -> str | None:
        ids_validos = {str(c["id"]) for c in contas if c.get("id")}
        for m in reversed(box.get("movimentos") or []):
            cid = str(m.get("conta_id") or "").strip()
            if cid and cid in ids_validos:
                return cid
        cid_cartao = str((box.get("cartoes") or {}).get("conta_debito_id") or "").strip()
        if cid_cartao and cid_cartao in ids_validos:
            return cid_cartao
        return str(contas[0]["id"]) if contas else None

    def _rotulo_conta_fat(c: dict) -> str:
        nome = str(c.get("nome") or "Conta")
        saldo = c.get("saldo_atual")
        if saldo is not None:
            try:
                return f"{nome} ({formatar_moeda(float(saldo))})"
            except (TypeError, ValueError):
                pass
        return nome

    def _abrir_aportar_fatura(box: dict) -> None:
        sit = _situacao_box_fatura(box)
        contas = _listar_contas_fat()
        if not contas:
            mostrar_feedback(page, "Cadastre uma conta bancária para guardar no DemBox Fatura.", "alerta")
            return
        padrao = _conta_padrao_fat(box, contas)
        conta_sel = [padrao]
        dd_conta = ft.Dropdown(
            label="Debitar da conta *",
            value=padrao,
            options=[ft.dropdown.Option(key=str(c["id"]), text=_rotulo_conta_fat(c)) for c in contas],
        )
        dd_conta.on_change = lambda _: conta_sel.__setitem__(0, dd_conta.value)
        campo = _campo_valor_fat("Quanto guardar agora? (R$) *", sit.falta)

        def confirmar(btn, modal):
            v = _ler_valor_fat(campo)
            if v is None:
                return
            if not conta_sel[0]:
                mostrar_feedback(page, "Selecione a conta bancária de origem.", "alerta")
                return
            _executar_fatura(
                f"aporte:{box['id']}",
                btn,
                lambda: (
                    db.aportar_box_fatura(box["id"], v, conta_id=conta_sel[0]),
                    f"{formatar_moeda(v)} guardados em '{box.get('nome', 'Fatura')}' (debitado da conta).",
                )[1],
                modal,
            )

        _dialogo_fat(
            f"Guardar · {box.get('nome', 'Fatura')}",
            ft.Icons.SAVINGS_ROUNDED,
            T.PRIMARY,
            [
                _info_fat(
                    f"Guardado: {formatar_moeda(sit.guardado)} · Fatura: {formatar_moeda(sit.fatura)} · "
                    f"Falta: {formatar_moeda(sit.falta)}"
                ),
                dd_conta,
                campo,
                _info_fat(
                    "Debita o Saldo Atual da conta selecionada e reserva na DemBox sem criar nova despesa nos 6 Potes."
                ),
            ],
            "Confirmar Aporte",
            confirmar,
        )

    def _abrir_retirar_fatura(box: dict) -> None:
        sit = _situacao_box_fatura(box)
        contas = _listar_contas_fat()
        if not contas:
            mostrar_feedback(page, "Cadastre uma conta bancária para receber a retirada.", "alerta")
            return
        padrao = _conta_padrao_fat(box, contas)
        conta_sel = [padrao]
        dd_conta = ft.Dropdown(
            label="Devolver para a conta *",
            value=padrao,
            options=[ft.dropdown.Option(key=str(c["id"]), text=_rotulo_conta_fat(c)) for c in contas],
        )
        dd_conta.on_change = lambda _: conta_sel.__setitem__(0, dd_conta.value)
        campo = _campo_valor_fat("Quanto devolver para a conta? (R$) *", max(0.0, sit.guardado))

        def confirmar(btn, modal):
            v = _ler_valor_fat(campo)
            if v is None:
                return
            ok, erro = DF.validar_retirada(sit.guardado, v)
            if not ok:
                mostrar_feedback(page, erro, "alerta")
                return
            if not conta_sel[0]:
                mostrar_feedback(page, "Selecione a conta bancária de destino.", "alerta")
                return
            _executar_fatura(
                f"retirada:{box['id']}",
                btn,
                lambda: (
                    db.retirar_box_fatura(box["id"], v, conta_id=conta_sel[0]),
                    f"{formatar_moeda(v)} devolvidos para o saldo da conta.",
                )[1],
                modal,
            )

        _dialogo_fat(
            f"Retirar · {box.get('nome', 'Fatura')}",
            ft.Icons.OUTPUT_ROUNDED,
            T.WARNING,
            [
                _info_fat(f"Saldo guardado disponível: {formatar_moeda(sit.guardado)}"),
                dd_conta,
                campo,
                _info_fat("Deduz da DemBox Fatura e devolve ao Saldo Atual da conta selecionada."),
            ],
            "Confirmar Retirada",
            confirmar,
        )

    def _abrir_mover_fatura(box: dict) -> None:
        sit = _situacao_box_fatura(box)
        outros = [b for b in boxes_fatura_cache if str(b.get("id")) != str(box.get("id"))]
        if not outros:
            mostrar_feedback(page, "Crie outro box de fatura para transferir o saldo.", "alerta")
            return
        destino = [str(outros[0]["id"])]
        campo = _campo_valor_fat("Valor a mover (R$) *", max(0.0, sit.guardado))
        dd = ft.Dropdown(
            label="Mover para o box",
            value=destino[0],
            options=[
                ft.dropdown.Option(
                    key=str(b["id"]),
                    text=(b.get("cartoes") or {}).get("nome") or b.get("nome", "Box"),
                )
                for b in outros
            ],
        )
        dd.on_change = lambda _: destino.__setitem__(0, dd.value)

        def confirmar(btn, modal):
            v = _ler_valor_fat(campo)
            if v is None:
                return
            ok, erro = DF.validar_retirada(sit.guardado, v)
            if not ok:
                mostrar_feedback(page, erro, "alerta")
                return
            _executar_fatura(
                f"mover:{box['id']}",
                btn,
                lambda: (
                    db.mover_entre_boxes_fatura(box["id"], destino[0], v),
                    f"{formatar_moeda(v)} movidos entre boxes.",
                )[1],
                modal,
            )

        _dialogo_fat(
            f"Mover p/ outro Box · {box.get('nome', 'Fatura')}",
            ft.Icons.SWAP_HORIZ_ROUNDED,
            T.INFO,
            [_info_fat(f"Saldo disponível: {formatar_moeda(sit.guardado)}"), dd, campo],
            "Mover",
            confirmar,
        )

    def _abrir_pagar_fatura(box: dict) -> None:
        sit = _situacao_box_fatura(box)
        if sit.neutro or not sit.fatura_id:
            mostrar_feedback(page, "Sem fatura a pagar neste cartão.", "info")
            return
        contas = _listar_contas_fat()
        if not contas:
            mostrar_feedback(page, "Cadastre uma conta bancária para pagar a fatura.", "alerta")
            return
        padrao = str((box.get("cartoes") or {}).get("conta_debito_id") or contas[0]["id"])
        if padrao not in {str(c["id"]) for c in contas}:
            padrao = str(contas[0]["id"])
        conta_sel = [padrao]
        campo = _campo_valor_fat("Valor a pagar (R$) *", sit.fatura)
        campo_data_pag = DatePickerField(
            page=page,
            label="Data do Pagamento",
            data_inicial=date.today(),
            mostrar_atalhos=True,
            atalhos=("ontem", "hoje"),
            titulo_modal="Data do Pagamento da Fatura",
            cor_destaque="#8B5CF6",
            compacto=True,
        )
        dd = ft.Dropdown(
            label="Pagar com a conta",
            value=padrao,
            options=[ft.dropdown.Option(key=str(c["id"]), text=c.get("nome", "Conta")) for c in contas],
        )
        dd.on_change = lambda _: conta_sel.__setitem__(0, dd.value)

        def confirmar(btn, modal):
            v = _ler_valor_fat(campo)
            if v is None:
                return
            sim = DF.calcular_pagamento(sit, v)
            if not sim["ok"]:
                mostrar_feedback(page, sim["erro"], "alerta")
                return

            def acao():
                r = db.pagar_fatura_box(box["id"], sit.fatura_id, conta_sel[0], v, campo_data_pag.iso_value)
                dt = campo_data_pag.br_value
                if r.get("quitada"):
                    return f"Fatura paga: {formatar_moeda(v)} em {dt}."
                return f"Pagamento parcial de {formatar_moeda(v)} em {dt}. Restam {formatar_moeda(r.get('restante', 0))}."

            _executar_fatura(f"pagar:{box['id']}", btn, acao, modal)

        venc_txt = sit.vencimento.strftime("%d/%m/%Y") if sit.vencimento else "—"
        _dialogo_fat(
            f"Pagar Fatura · {box.get('nome', 'Fatura')}",
            ft.Icons.PAYMENTS_ROUNDED,
            "#8B5CF6",
            [
                _info_fat(
                    f"Fatura: {formatar_moeda(sit.fatura)} · vence {venc_txt} · "
                    f"Guardado: {formatar_moeda(sit.guardado)}"
                ),
                dd,
                campo,
                campo_data_pag,
            ],
            "Confirmar Pagamento",
            confirmar,
        )

    def _abrir_editar_fatura(box: dict) -> None:
        nome_atual = str(box.get("nome") or (box.get("cartoes") or {}).get("nome") or "Fatura")
        txt_nome_f = ft.TextField(label="Nome do DemBox Fatura *", value=nome_atual, **T.campo_estilo())

        def confirmar(btn, modal):
            novo_nome = (txt_nome_f.value or "").strip()
            if not novo_nome:
                mostrar_feedback(page, "Informe um nome válido.", "alerta")
                return
            _executar_fatura(
                f"editar_fat:{box['id']}",
                btn,
                lambda: (
                    db.atualizar_caixinha(str(box["id"]), {"nome": novo_nome}),
                    f"DemBox '{novo_nome}' atualizado.",
                )[1],
                modal,
            )

        _dialogo_fat(
            f"Editar · {nome_atual}",
            ft.Icons.EDIT_ROUNDED,
            T.PRIMARY,
            [txt_nome_f],
            "Salvar",
            confirmar,
        )

    def _abrir_historico_fatura(box: dict) -> None:
        movs = list(box.get("movimentos") or [])
        nome_f = (box.get("cartoes") or {}).get("nome") or box.get("nome", "Fatura")
        linhas: list[ft.Control] = []
        if not movs:
            linhas.append(_info_fat("Nenhuma movimentação registrada neste box de fatura ainda."))
        else:
            for m in reversed(movs[-30:]):
                tipo_m = str(m.get("tipo") or "movimento").strip().lower()
                val_m = float(m.get("valor") or 0.0)
                dt_m = str(m.get("data") or m.get("criado_em") or "")[:10]
                desc_m = str(m.get("descricao") or tipo_m.capitalize())
                eh_ent = tipo_m in ("aporte", "entrada", "transferencia_entrada")
                cor_m = T.PRIMARY if eh_ent else T.WARNING
                sinal_m = "+" if eh_ent else "-"
                linhas.append(
                    ft.Container(
                        padding=pad(h=10, v=8),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=8,
                        border=borda(1, T.BORDER),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            spacing=8,
                            controls=[
                                ft.Column(
                                    spacing=1,
                                    tight=True,
                                    expand=True,
                                    controls=[
                                        ft.Text(desc_m, size=12, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                                        ft.Text(dt_m or "—", size=10.5, color=T.TEXT_MUTED),
                                    ],
                                ),
                                ft.Text(f"{sinal_m} {formatar_moeda(val_m)}", size=12, weight=ft.FontWeight.BOLD, color=cor_m),
                            ],
                        ),
                    )
                )

        dlg_ref: list = [None]
        dlg = ft.AlertDialog(
            modal=False,
            title=ft.Row(
                [
                    ft.Icon(ft.Icons.HISTORY_ROUNDED, color=T.INFO, size=20),
                    ft.Text(f"Histórico · {nome_f}", size=15.5, weight=ft.FontWeight.BOLD, expand=True),
                ],
                spacing=8,
            ),
            content=ft.Container(
                width=340,
                content=ft.Column(spacing=6, tight=True, scroll=ft.ScrollMode.AUTO, controls=linhas),
            ),
            actions=[ft.TextButton("Fechar", on_click=lambda _: fechar_dialogo(page, dlg_ref[0]))],
        )
        dlg_ref[0] = dlg
        abrir_dialogo(page, dlg)

    def _on_criar_fatura_cartao(cartao: dict) -> None:
        if not isinstance(cartao, dict) or not cartao.get("id"):
            return
        _executar_fatura(
            f"criar:{cartao['id']}",
            None,
            lambda: (
                db.criar_box_fatura(str(cartao["id"])),
                f"DemBox Fatura criado para {cartao.get('nome', 'o cartão')}.",
            )[1],
        )

    def _on_fatura_action(acao: str, box: dict) -> None:
        if acao == "guardar":
            _abrir_aportar_fatura(box)
        elif acao == "retirar":
            _abrir_retirar_fatura(box)
        elif acao == "mover":
            _abrir_mover_fatura(box)
        elif acao == "pagar_fatura":
            _abrir_pagar_fatura(box)
        elif acao == "editar":
            _abrir_editar_fatura(box)
        elif acao == "historico":
            _abrir_historico_fatura(box)
        elif acao == "excluir":
            fn_exc = acoes_legado.get("excluir")
            if callable(fn_exc):
                fn_exc(box)

    def _on_mensal_action(acao: str, box: dict) -> None:
        fn = acoes_legado.get(acao)
        if callable(fn):
            fn(box)

    def _on_meta_action(acao: str, box: dict) -> None:
        fn = acoes_legado.get(acao)
        if callable(fn):
            fn(box)

    def _on_novo_box() -> None:
        fn = acoes_legado.get("novo_box")
        if callable(fn):
            fn()

    def _on_quitar_divida() -> None:
        fn = acoes_legado.get("quitar_divida") or acoes_legado.get("novo_box")
        if callable(fn):
            fn()

    def _on_nova_mensal() -> None:
        fn = acoes_legado.get("nova_mensal") or acoes_legado.get("novo_box")
        if callable(fn):
            fn()

    def _on_nova_meta_divida() -> None:
        fn = acoes_legado.get("nova_meta_divida") or acoes_legado.get("quitar_divida")
        if callable(fn):
            fn()

    if mobile_mode:
        ctrl = construir_demboxes_mobile(
            page=page,
            privacidade=bool(obter_modo_privacidade(page)),
            is_dark=(T.obter_tema_sessao(page) == "dark"),
            on_novo_box=_on_novo_box,
            on_criar_fatura_cartao=_on_criar_fatura_cartao,
            on_fatura_action=_on_fatura_action,
            on_mensal_action=_on_mensal_action,
            on_meta_action=_on_meta_action,
        )
    else:
        ctrl = construir_demboxes_desktop(
            page=page,
            privacidade=bool(obter_modo_privacidade(page)),
            is_dark=(T.obter_tema_sessao(page) == "dark"),
            on_novo_box=_on_novo_box,
            on_quitar_divida=_on_quitar_divida,
            on_nova_mensal=_on_nova_mensal,
            on_nova_meta_divida=_on_nova_meta_divida,
            on_criar_fatura_cartao=_on_criar_fatura_cartao,
            on_fatura_action=_on_fatura_action,
            on_mensal_action=_on_mensal_action,
            on_meta_action=_on_meta_action,
        )

    def _buscar_dados_mobile_sync(forcar: bool = False) -> dict:
        import contextvars
        from concurrent.futures import ThreadPoolExecutor

        est_p = obter_estado_periodo_atual(page)
        dt_ini_iso = est_p["data_inicio"].isoformat() if est_p.get("data_inicio") else None
        dt_fim_iso = est_p["data_fim"].isoformat() if est_p.get("data_fim") else None
        mes_r = est_p.get("mes")
        ano_r = est_p.get("ano")

        def _f_resumo():
            return db.obter_resumo_caixinhas(
                forcar_atualizacao=forcar,
                data_inicio=dt_ini_iso,
                data_fim=dt_fim_iso,
            ) or {}

        def _f_boxes():
            try:
                return db.listar_boxes_fatura(mes_ref=mes_r, ano_ref=ano_r, forcar_atualizacao=forcar) or []
            except TypeError:
                return db.listar_boxes_fatura(mes_ref=mes_r, ano_ref=ano_r) or []

        def _f_potes():
            return db.listar_potes() or []

        def _f_contas():
            return db.listar_contas() or []

        def _f_cartoes():
            return db.listar_cartoes() or []

        tarefas_cx = {
            "resumo": _f_resumo,
            "boxes": _f_boxes,
            "potes": _f_potes,
            "contas": _f_contas,
            "cartoes": _f_cartoes,
        }
        res_par: dict = {}
        with ThreadPoolExecutor(max_workers=5, thread_name_prefix="dembase-demboxes") as pool:
            futs = {
                k: pool.submit(contextvars.copy_context().run, fn)
                for k, fn in tarefas_cx.items()
            }
            for k, fut in futs.items():
                try:
                    res_par[k] = fut.result()
                except Exception:
                    res_par[k] = {} if k == "resumo" else []

        resumo = res_par.get("resumo") if isinstance(res_par.get("resumo"), dict) else {}
        boxes_fat = list(res_par.get("boxes") or [])
        try:
            sem_box = db.listar_cartoes_sem_box_fatura(boxes_existentes=boxes_fat) or []
        except TypeError:
            try:
                sem_box = db.listar_cartoes_sem_box_fatura() or []
            except Exception:
                sem_box = []
        except Exception:
            sem_box = []

        return {
            "caixinhas": resumo.get("caixinhas") or [],
            "boxes_fatura": boxes_fat,
            "cartoes_sem_box": sem_box,
            "potes": list(res_par.get("potes") or []),
            "contas": list(res_par.get("contas") or []),
        }

    def _aplicar_pacote_mobile(pacote: dict, *, atualizar_ui: bool = True) -> None:
        caixs = list(pacote.get("caixinhas") or [])
        boxes_fat = list(pacote.get("boxes_fatura") or [])
        boxes_fatura_cache[:] = boxes_fat
        set_cache = acoes_legado.get("set_caixinhas_cache")
        if callable(set_cache):
            set_cache(caixs)
        ctrl.set_data(
            caixinhas=caixs,
            boxes_fatura=boxes_fat,
            cartoes_sem_box=list(pacote.get("cartoes_sem_box") or []),
            potes=list(pacote.get("potes") or []),
            contas=list(pacote.get("contas") or []),
            privacidade=bool(obter_modo_privacidade(page)),
            is_dark=(T.obter_tema_sessao(page) == "dark"),
            carregando=False,
            atualizar_ui=atualizar_ui,
        )

    def carregar_dados_mobile(inicial: bool = False, forcar: bool = False) -> None:
        loop_check = getattr(page, "loop", None)
        eh_loop_ativo = (
            isinstance(loop_check, asyncio.AbstractEventLoop)
            and loop_check.is_running()
            and hasattr(page, "run_task")
        )

        if eh_loop_ativo:
            if not ctrl.caixinhas and not ctrl.boxes_fatura:
                ctrl.set_loading(True, atualizar_ui=not inicial)
            _tok_nav = nav_guard.capturar(page)

            async def _carregar_async() -> None:
                try:
                    pac = await asyncio.to_thread(_buscar_dados_mobile_sync, forcar)
                    if not nav_guard.vigente(page, _tok_nav):
                        return
                    _aplicar_pacote_mobile(pac, atualizar_ui=True)
                except Exception as ex:
                    if not nav_guard.vigente(page, _tok_nav):
                        return
                    ctrl.set_loading(False, atualizar_ui=True)
                    if not inicial:
                        mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao listar DemBoxes. Tente novamente."), "erro")

            page.run_task(_carregar_async)
            return

        try:
            pac = _buscar_dados_mobile_sync(forcar)
            _aplicar_pacote_mobile(pac, atualizar_ui=not inicial)
        except Exception as ex:
            ctrl.set_loading(False, atualizar_ui=not inicial)
            if not inicial:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao listar DemBoxes. Tente novamente."), "erro")

    def _on_privacy_mobile(novo_oculto: bool | None = None) -> None:
        oculto_val = bool(obter_modo_privacidade(page)) if novo_oculto is None else bool(novo_oculto)
        ctrl.set_privacidade(oculto_val)

    def _on_refresh_mobile() -> None:
        _invalidar_caches_demboxes(page)
        carregar_dados_mobile(inicial=False, forcar=True)

    carregar_dados_mobile(inicial=True, forcar=False)

    view = criar_shell(
        page,
        rota_ativa=ROTA_CAIXINHAS,
        conteudo=ctrl.root,
        rota_view="/caixinhas",
        titulo="DemBoxes",
        mostrar_voltar=False,
        on_periodo_change=lambda *_: carregar_dados_mobile(inicial=False, forcar=False),
        on_mes_ano_change=lambda *_: carregar_dados_mobile(inicial=False, forcar=False),
        on_perfil_change=lambda *_: _on_refresh_mobile(),
        on_privacy_change=_on_privacy_mobile,
        on_lancamento_saved=_on_refresh_mobile,
        on_refresh=_on_refresh_mobile,
        on_novo_box_click=_on_novo_box,
    )

    # Alternância limpa Mobile (<1024px) <-> Desktop (>=1024px) em resize
    _tok_view = nav_guard.capturar(page)
    _prev_on_resize = getattr(page, "on_resize", None)

    def _on_resize_caixinhas(e=None) -> None:
        if callable(_prev_on_resize):
            try:
                _prev_on_resize(e)
            except Exception:
                pass
        if nav_guard.vigente(page, _tok_view) and (is_mobile_contas_cartoes(page) != mobile_mode):
            fn_reb = getattr(page, "_reconstruir_rota", None)
            if callable(fn_reb):
                try:
                    fn_reb(forcar_rebuild=True)
                except Exception:
                    pass

    try:
        page.on_resize = _on_resize_caixinhas
    except Exception:
        pass

    view._dembase_refresh = lambda: carregar_dados_mobile(inicial=False, forcar=True)
    if mobile_mode:
        view._demboxes_mobile_controller = ctrl
        view._demboxes_mobile_actions = {
            "novo_box": _on_novo_box,
            "criar_fatura_cartao": _on_criar_fatura_cartao,
            "fatura": _on_fatura_action,
            "mensal": _on_mensal_action,
            "meta": _on_meta_action,
        }
    else:
        view._demboxes_desktop_controller = ctrl
        view._demboxes_desktop_actions = {
            "novo_box": _on_novo_box,
            "quitar_divida": _on_quitar_divida,
            "nova_mensal": _on_nova_mensal,
            "nova_meta_divida": _on_nova_meta_divida,
            "criar_fatura_cartao": _on_criar_fatura_cartao,
            "fatura": _on_fatura_action,
            "mensal": _on_mensal_action,
            "meta": _on_meta_action,
        }
    return view


def _criar_view_caixinhas_mobile(page: ft.Page, match=None) -> ft.View:
    return _criar_view_caixinhas_moderna(page, match, mobile_mode=True)


def _criar_view_caixinhas_desktop(page: ft.Page, match=None) -> ft.View:
    return _criar_view_caixinhas_moderna(page, match, mobile_mode=False)


def criar_view_caixinhas(page: ft.Page, match=None) -> ft.View:
    if is_mobile_contas_cartoes(page):
        return _criar_view_caixinhas_mobile(page, match)
    return _criar_view_caixinhas_desktop(page, match)
