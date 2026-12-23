"""
=============================================================================
DemBase v3 — views/widgets/report/transaction_list.py  (Flet 1.0.1)
Lista responsiva de lançamentos agrupada por dia, com paginação ("Carregar mais"),
clique na linha para edição no modal oficial, exclusão com suporte a séries e
edição rápida de Pote Financeiro in-line.
=============================================================================
"""
from __future__ import annotations

from datetime import datetime
from functools import partial
from typing import Callable
import flet as ft

from core import theme as T
from core.theme import pad, borda, mostrar_feedback, abrir_dialogo, fechar_dialogo
from core.constants import (
    MESES_NOMES,
    formatar_moeda,
    formatar_data_br,
    formatar_data_curta_br,
    formatar_rastreio_datas,
)
from core import security as _sec
from core import storage
from core.responsive import is_mobile
from views.widgets.lancamento_sheet import abrir_lancamento, abrir_lancamento_async
from views.widgets.report.empty_state import criar_empty_state
import services.supabase_client as db

_DIAS_SEMANA_CURTOS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]

POTES_PADRAO = [
    {"id": "2df4dd2f-4353-42cc-a5c9-8983085a5301", "nome": "Contas Fixas", "cor": "#007AFF", "percentual": 35},
    {"id": "da6e1d2b-c611-481d-b48d-065cc5d584b4", "nome": "Dia a Dia", "cor": "#FF69B4", "percentual": 15},
    {"id": "986da9e8-3042-4562-b1df-c1f5cf0138b9", "nome": "Metas", "cor": "#800080", "percentual": 10},
    {"id": "c82b0736-fb01-419f-8155-923ebfec82b2", "nome": "Prazeres", "cor": "#FF7A00", "percentual": 20},
    {"id": "1f1f7449-d985-4c2a-b807-0570a5526614", "nome": "Evolução", "cor": "#FFD60A", "percentual": 5},
    {"id": "34a47be1-9879-46bd-96b1-4082703bf388", "nome": "Liberdade", "cor": "#6C5CE7", "percentual": 15},
]


def _cabecalho_dia(data_iso: str, total_dia: float, privado: bool = False) -> ft.Container:
    if not data_iso:
        lbl_data = "Sem data"
    else:
        try:
            dt = datetime.strptime(str(data_iso)[:10], "%Y-%m-%d").date()
            dia_sem = _DIAS_SEMANA_CURTOS[dt.weekday()]
            lbl_data = f"{dia_sem}, {formatar_data_br(dt)}"
        except Exception:
            try:
                lbl_data = formatar_data_br(data_iso)
            except Exception:
                lbl_data = str(data_iso)

    sinal = "+" if total_dia > 0 else ("-" if total_dia < 0 else "")
    cor_tot = T.RECEITA if total_dia > 0 else (T.DESPESA if total_dia < 0 else T.TEXT_MUTED)
    txt_total = "R$ •••" if privado else f"{sinal} {formatar_moeda(abs(total_dia))}".strip()

    return ft.Container(
        padding=pad(h=12, v=6),
        bgcolor=T.SURFACE_ALT,
        border_radius=8,
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=[
                ft.Row(
                    spacing=6,
                    controls=[
                        ft.Icon(ft.Icons.CALENDAR_TODAY_ROUNDED, size=13, color=T.PRIMARY),
                        ft.Text(lbl_data, color=T.TEXT_PRIMARY, size=12, weight=ft.FontWeight.BOLD),
                    ],
                ),
                ft.Text(
                    txt_total,
                    color=cor_tot,
                    size=12,
                    weight=ft.FontWeight.BOLD,
                ),
            ],
        ),
    )


class TransactionList(ft.Column):
    """
    Lista agrupada por data com edição ao clicar no item, toggle rápido de status,
    edição rápida de Pote Financeiro, exclusão segura e paginação incremental ("Carregar mais").
    """

    def __init__(
        self,
        page: ft.Page,
        on_refresh: Callable[[], None],
        on_carregar_mais: Callable[[], None] | None = None,
        on_novo_lancamento: Callable | None = None,
        modo_faturas: str = "itens_separados",
    ):
        self._page = page
        self.on_refresh = on_refresh
        self.on_carregar_mais = on_carregar_mais
        self.on_novo_lancamento = on_novo_lancamento
        self.modo_faturas = "agrupar_faturas" if modo_faturas == "agrupar_faturas" else "itens_separados"
        self._ultimos_lancamentos: list[dict] = []
        self._ultimo_total: int | None = None
        self._faturas_expandidas: set[str] = set()
        self.mobile = is_mobile(page)

        self.lbl_contador = ft.Text(
            "0 lançamentos",
            color=T.TEXT_MUTED,
            size=12,
            weight=ft.FontWeight.W_500,
        )
        self.col_itens = ft.Column(spacing=8, controls=[])
        self.btn_mais = ft.Container(
            visible=False,
            alignment=ft.Alignment(0, 0),
            padding=pad(v=10),
            content=ft.OutlinedButton(
                content=ft.Row(
                    spacing=6,
                    tight=True,
                    controls=[
                        ft.Icon(ft.Icons.EXPAND_MORE_ROUNDED, color=T.PRIMARY, size=18),
                        ft.Text("Carregar mais lançamentos", color=T.PRIMARY, size=13, weight=ft.FontWeight.W_600),
                    ],
                ),
                on_click=lambda _: self.on_carregar_mais() if callable(self.on_carregar_mais) else None,
            ),
        )

        super().__init__(
            spacing=10,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Row(
                            spacing=8,
                            controls=[
                                ft.Icon(ft.Icons.LIST_ALT_ROUNDED, color=T.PRIMARY, size=18),
                                ft.Text("Lançamentos do Período", color=T.TEXT_PRIMARY, size=15, weight=ft.FontWeight.BOLD),
                            ],
                        ),
                        self.lbl_contador,
                    ],
                ),
                self.col_itens,
                self.btn_mais,
            ],
        )

        if hasattr(self, "_dirty"):
            self._dirty.clear()

    def _eh_privado(self) -> bool:
        try:
            return bool(storage.obter_modo_privacidade(self._page))
        except Exception:
            return False

    def _fmt_moeda(self, valor: float) -> str:
        return "R$ •••" if self._eh_privado() else formatar_moeda(valor)

    def set_modo_faturas(self, modo: str):
        self.modo_faturas = "agrupar_faturas" if modo == "agrupar_faturas" else "itens_separados"
        self.renderizar(self._ultimos_lancamentos, self._ultimo_total, modo_faturas=self.modo_faturas)

    def _toggle_fatura(self, chave_fatura: str):
        if chave_fatura in self._faturas_expandidas:
            self._faturas_expandidas.discard(chave_fatura)
        else:
            self._faturas_expandidas.add(chave_fatura)
        self.renderizar(self._ultimos_lancamentos, self._ultimo_total, modo_faturas=self.modo_faturas)

    @staticmethod
    def _eh_item_cartao_fatura(item: dict) -> bool:
        tipo = str(item.get("tipo") or "Despesa").strip().lower()
        return ("desp" in tipo) and (bool(item.get("fatura_id")) or bool(item.get("cartao_id")))

    @staticmethod
    def _data_competencia(item: dict) -> str:
        fatura_rel = item.get("faturas") if isinstance(item.get("faturas"), dict) else {}
        tipo = str(item.get("tipo") or "Despesa").strip().lower()
        if "desp" in tipo and item.get("competencia_mes"):
            return str(item.get("competencia_mes"))[:10]
        return str(
            item.get("data_vencimento")
            or item.get("fatura_data_vencimento")
            or fatura_rel.get("data_vencimento")
            or item.get("data")
            or ""
        )[:10]

    def _criar_card_fatura_agrupada(self, grupo: dict) -> ft.Container:
        chave = grupo["chave"]
        itens: list[dict] = grupo["itens"]
        expandido = chave in self._faturas_expandidas
        cartao_nome = grupo["cartao_nome"]
        cartao_cor = grupo["cartao_cor"] or T.WARNING
        f_mes = grupo.get("fatura_mes")
        f_ano = grupo.get("fatura_ano")
        dt_venc = grupo.get("data_vencimento") or ""
        total_fat = float(grupo.get("total", 0.0) or 0.0)
        qtd = len(itens)
        lbl_qtd = "1 item" if qtd == 1 else f"{qtd} itens"

        # Status consolidado da fatura
        todos_pagos = all(str(it.get("status") or "").strip().lower() == "pago" for it in itens)
        algum_pago = any(str(it.get("status") or "").strip().lower() == "pago" for it in itens)
        if todos_pagos:
            status_lbl = "Pago"
            cor_st = T.RECEITA
            ic_st = ft.Icons.CHECK_CIRCLE_ROUNDED
        elif algum_pago:
            status_lbl = "Parcial"
            cor_st = T.INFO
            ic_st = ft.Icons.TIMELAPSE_ROUNDED
        else:
            status_lbl = "Pendente"
            cor_st = T.WARNING
            ic_st = ft.Icons.SCHEDULE_ROUNDED

        mes_ano_lbl = ""
        if f_mes and f_ano:
            try:
                m_idx = int(f_mes)
                if 1 <= m_idx <= 12:
                    mes_ano_lbl = f"{MESES_NOMES[m_idx - 1][:3]}/{int(f_ano)}"
            except Exception:
                mes_ano_lbl = ""

        titulo_fat = f"Fatura {cartao_nome}" + (f" · {mes_ano_lbl}" if mes_ano_lbl else "")
        venc_curto = formatar_data_curta_br(dt_venc) if dt_venc else ""

        badges_fat: list[ft.Control] = [
            ft.Container(
                padding=pad(h=7, v=2),
                bgcolor=T.cor_com_opacidade(cartao_cor, 0.12),
                border_radius=6,
                border=borda(1, T.cor_com_opacidade(cartao_cor, 0.30)),
                content=ft.Text(lbl_qtd, size=10.5, color=cartao_cor, weight=ft.FontWeight.BOLD),
            ),
        ]
        if venc_curto:
            badges_fat.append(
                ft.Container(
                    padding=pad(h=7, v=2),
                    bgcolor=T.SURFACE_ALT,
                    border_radius=6,
                    content=ft.Text(f"Venc. {venc_curto}", size=10.5, color=T.TEXT_MUTED, weight=ft.FontWeight.W_600),
                )
            )
        badges_fat.append(
            ft.Container(
                padding=pad(h=7, v=2),
                bgcolor=T.cor_com_opacidade(cor_st, 0.10),
                border_radius=6,
                border=borda(1, T.cor_com_opacidade(cor_st, 0.27)),
                content=ft.Row(
                    spacing=3,
                    tight=True,
                    controls=[
                        ft.Icon(ic_st, size=11, color=cor_st),
                        ft.Text(status_lbl, size=10.5, color=cor_st, weight=ft.FontWeight.BOLD),
                    ],
                ),
            )
        )

        sinal = "+" if total_fat < 0 else "-"
        cor_val = T.RECEITA if total_fat < 0 else T.DESPESA
        is_mob = getattr(self, "mobile", False) or is_mobile(self._page)

        cabecalho = ft.Container(
            padding=pad(h=14 if not is_mob else 12, v=11),
            ink=True,
            on_click=lambda _, ch=chave: self._toggle_fatura(ch),
            tooltip="Clique para recolher os itens da fatura" if expandido else "Clique para expandir os itens desta fatura",
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=10,
                controls=[
                    ft.Row(
                        spacing=10,
                        expand=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                content=ft.Icon(ft.Icons.CREDIT_CARD_ROUNDED, color=cartao_cor, size=18),
                                bgcolor=T.cor_com_opacidade(cartao_cor, 0.12),
                                border_radius=10,
                                padding=pad(all_=9),
                            ),
                            ft.Column(
                                spacing=4,
                                expand=True,
                                controls=[
                                    ft.Text(
                                        titulo_fat,
                                        color=T.TEXT_PRIMARY,
                                        size=13.5 if not is_mob else 13,
                                        weight=ft.FontWeight.BOLD,
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                    ft.Row(spacing=5, run_spacing=4, wrap=True, controls=badges_fat),
                                ],
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                "R$ •••" if self._eh_privado() else f"{sinal} {formatar_moeda(abs(total_fat))}",
                                color=cor_val,
                                size=15 if not is_mob else 14,
                                weight=ft.FontWeight.BOLD,
                            ),
                            ft.Icon(
                                ft.Icons.EXPAND_LESS_ROUNDED if expandido else ft.Icons.EXPAND_MORE_ROUNDED,
                                color=T.PRIMARY if expandido else T.TEXT_MUTED,
                                size=20,
                            ),
                        ],
                    ),
                ],
            ),
        )

        controles_card: list[ft.Control] = [cabecalho]
        if expandido:
            itens_ordenados = sorted(
                itens,
                key=lambda x: (str(x.get("data") or ""), str(x.get("descricao") or "")),
                reverse=True,
            )
            controles_card.append(ft.Divider(height=1, color=T.BORDER))
            controles_card.append(
                ft.Container(
                    padding=pad(h=10 if not is_mob else 8, v=8),
                    bgcolor=T.cor_com_opacidade(T.SURFACE_ALT, 0.50),
                    content=ft.Column(
                        spacing=6,
                        controls=[self._criar_card_lancamento(sub_it) for sub_it in itens_ordenados],
                    ),
                )
            )

        return ft.Container(
            bgcolor=T.SURFACE,
            border_radius=12,
            border=borda(1.5, cartao_cor if expandido else T.BORDER),
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            content=ft.Column(spacing=0, tight=True, controls=controles_card),
        )

    def renderizar(
        self,
        lancamentos: list[dict],
        total_registros: int | None = None,
        modo_faturas: str | None = None,
    ):
        if modo_faturas is not None:
            self.modo_faturas = "agrupar_faturas" if modo_faturas == "agrupar_faturas" else "itens_separados"
        self._ultimos_lancamentos = list(lancamentos or [])
        self._ultimo_total = total_registros
        self.mobile = is_mobile(self._page)
        total = total_registros if total_registros is not None else len(self._ultimos_lancamentos)
        self.col_itens.controls.clear()

        if not self._ultimos_lancamentos:
            self.lbl_contador.value = "Exibindo 0 de 0 registro(s)"
            self.col_itens.controls.append(
                criar_empty_state(on_novo_lancamento=self.on_novo_lancamento)
            )
            self.btn_mais.visible = False
            self._atualizar_ui()
            return

        if self.modo_faturas == "agrupar_faturas":
            # Consolida despesas de cartão por fatura e posiciona no dia de vencimento
            faturas_map: dict[str, dict] = {}
            outros_itens: list[dict] = []

            for item in self._ultimos_lancamentos:
                if self._eh_item_cartao_fatura(item):
                    dt_comp = self._data_competencia(item)
                    f_id = item.get("fatura_id")
                    c_id = item.get("cartao_id")
                    f_mes = item.get("fatura_mes")
                    f_ano = item.get("fatura_ano")
                    chave = str(f_id) if f_id else f"{c_id}_{f_ano}_{f_mes}_{dt_comp}"
                    if chave not in faturas_map:
                        cartao_nome = item.get("cartao_nome") or (
                            (item.get("cartoes") or {}).get("nome") if isinstance(item.get("cartoes"), dict) else None
                        ) or "Cartão"
                        cartao_cor = item.get("cartao_cor") or (
                            (item.get("cartoes") or {}).get("cor") if isinstance(item.get("cartoes"), dict) else None
                        ) or T.WARNING
                        faturas_map[chave] = {
                            "chave": chave,
                            "cartao_nome": cartao_nome,
                            "cartao_cor": cartao_cor,
                            "fatura_mes": f_mes,
                            "fatura_ano": f_ano,
                            "data_vencimento": dt_comp,
                            "total": 0.0,
                            "itens": [],
                        }
                    faturas_map[chave]["itens"].append(item)
                    faturas_map[chave]["total"] += float(item.get("valor", 0) or 0)
                else:
                    outros_itens.append(item)

            qtd_fats = len(faturas_map)
            qtd_outros = len(outros_itens)
            if qtd_fats > 0:
                self.lbl_contador.value = (
                    f"{qtd_fats} fatura(s) + {qtd_outros} lançamento(s) · {len(self._ultimos_lancamentos)} de {total} registro(s)"
                )
            else:
                self.lbl_contador.value = f"Exibindo {len(self._ultimos_lancamentos)} de {total} registro(s)"

            # Monta blocos por dia de competência (data_vencimento)
            dias_blocos: dict[str, list[tuple[str, dict]]] = {}
            for grp in faturas_map.values():
                dt_key = str(grp.get("data_vencimento") or "")[:10]
                dias_blocos.setdefault(dt_key, []).append(("fatura", grp))
            for it in outros_itens:
                dt_key = self._data_competencia(it)
                dias_blocos.setdefault(dt_key, []).append(("item", it))

            for dt_key in sorted(dias_blocos.keys(), reverse=True):
                blocos_dia = dias_blocos[dt_key]
                saldo_dia = 0.0
                for tipo_b, payload in blocos_dia:
                    if tipo_b == "fatura":
                        saldo_dia -= float(payload.get("total", 0) or 0)
                    else:
                        val = float(payload.get("valor", 0) or 0)
                        direcao = payload.get("direcao_conta")
                        tipo = (payload.get("tipo") or "Despesa").lower()
                        if direcao == "Entrada" or (not direcao and "rec" in tipo):
                            saldo_dia += val
                        elif direcao == "Saida" or (not direcao and "desp" in tipo):
                            saldo_dia -= val

                self.col_itens.controls.append(
                    _cabecalho_dia(dt_key, saldo_dia, privado=True)
                    if self._eh_privado()
                    else _cabecalho_dia(dt_key, saldo_dia)
                )
                # Faturas primeiro no dia (mais limpo), depois lançamentos avulsos
                for tipo_b, payload in sorted(blocos_dia, key=lambda x: 0 if x[0] == "fatura" else 1):
                    if tipo_b == "fatura":
                        self.col_itens.controls.append(self._criar_card_fatura_agrupada(payload))
                    else:
                        self.col_itens.controls.append(self._criar_card_lancamento(payload))
        else:
            self.lbl_contador.value = f"Exibindo {len(self._ultimos_lancamentos)} de {total} registro(s)"
            # Agrupa por data de competência (data_vencimento) mantendo ordem decrescente
            grupos: dict[str, list[dict]] = {}
            for item in self._ultimos_lancamentos:
                dt_key = self._data_competencia(item)
                grupos.setdefault(dt_key, []).append(item)

            for dt_key, itens_dia in grupos.items():
                saldo_dia = 0.0
                for it in itens_dia:
                    val = float(it.get("valor", 0) or 0)
                    direcao = it.get("direcao_conta")
                    tipo = (it.get("tipo") or "Despesa").lower()
                    if direcao == "Entrada" or (not direcao and "rec" in tipo):
                        saldo_dia += val
                    elif direcao == "Saida" or (not direcao and "desp" in tipo):
                        saldo_dia -= val

                self.col_itens.controls.append(
                    _cabecalho_dia(dt_key, saldo_dia, privado=True)
                    if self._eh_privado()
                    else _cabecalho_dia(dt_key, saldo_dia)
                )
                for it in itens_dia:
                    self.col_itens.controls.append(self._criar_card_lancamento(it))

        self.btn_mais.visible = len(self._ultimos_lancamentos) < total and callable(self.on_carregar_mais)
        self._atualizar_ui()

    def _atualizar_ui(self):
        try:
            self.update()
        except Exception:
            pass
        try:
            self._page.update()
        except Exception:
            pass

    def _alternar_status(self, item: dict):
        if item.get("cartao_id") or item.get("fatura_id"):
            mostrar_feedback(
                self._page,
                "Compras no cartão só mudam para Pago quando a fatura for efetivamente paga.",
                "aviso",
            )
            return
        novo_status = "Pendente" if item.get("status") == "Pago" else "Pago"
        try:
            db.atualizar_lancamento(str(item["id"]), {"status": novo_status})
            mostrar_feedback(self._page, f"Status alterado para {novo_status}.", "sucesso")
            if callable(self.on_refresh):
                self.on_refresh()
        except Exception as ex:
            mostrar_feedback(self._page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao alterar status. Tente novamente."), "erro")

    def _abrir_seletor_pote(self, item: dict):
        """
        Abre modal rápido para reclassificar o Pote Financeiro da despesa.
        Se o lançamento fizer parte de uma série/recorrência, pergunta o escopo
        (somente este ou este e os próximos).
        Executa UPDATE no Supabase e recarrega a lista sem formulário complexo.
        """
        pote_id_atual = str(item.get("pote_id") or "").strip().lower()
        desc = item.get("descricao") or item.get("categoria_nome") or "Lançamento"
        valor = float(item.get("valor", 0) or 0)
        tem_serie = bool(item.get("serie_id") or item.get("recorrente_id"))

        try:
            potes = db.listar_potes() or []
        except Exception:
            potes = []
        if not potes:
            potes = list(POTES_PADRAO)

        def _executar_salvamento(pid: str | None, pnome: str, escopo: str = "individual"):
            try:
                from core.potes import obter_regra_pote
                regra_pote = obter_regra_pote(pid, potes) if pid else None
                if escopo == "proximos" and tem_serie:
                    sid = str(item.get("serie_id") or item.get("recorrente_id"))
                    dt = str(item.get("data"))[:10] if item.get("data") else None
                    db.atualizar_serie(sid, {"pote_id": pid, "regra": regra_pote}, a_partir_de=dt)
                    if pid:
                        mostrar_feedback(self._page, f"Pote '{pnome}' aplicado a este e aos próximos lançamentos!", "sucesso")
                    else:
                        mostrar_feedback(self._page, "Pote desvinculado deste e dos próximos lançamentos!", "info")
                else:
                    db.atualizar_lancamento(str(item["id"]), {"pote_id": pid, "regra": regra_pote})
                    if pid:
                        mostrar_feedback(self._page, f"Classificado no pote '{pnome}'!", "sucesso")
                    else:
                        mostrar_feedback(self._page, "Pote desvinculado do lançamento.", "info")

                if callable(self.on_refresh):
                    self.on_refresh()
            except Exception as ex:
                mostrar_feedback(self._page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao atualizar pote. Tente novamente."), "erro")

        def _perguntar_escopo(pid: str | None, pnome: str):
            dlg_escopo = None

            def _acao(escopo: str):
                fechar_dialogo(self._page, dlg_escopo)
                _executar_salvamento(pid, pnome, escopo)

            if pid:
                texto_pergunta = (
                    f"Este lançamento faz parte de uma despesa fixa/recorrente. "
                    f"Deseja aplicar a alteração do Pote ({pnome}) apenas a este lançamento "
                    f"ou a todas as despesas da série a partir desta data?"
                )
            else:
                texto_pergunta = (
                    "Este lançamento faz parte de uma despesa fixa/recorrente. "
                    "Deseja remover o Pote apenas deste lançamento "
                    "ou de todas as despesas da série a partir desta data?"
                )

            dlg_escopo = ft.AlertDialog(
                title=ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.UPDATE_ROUNDED, color=T.PRIMARY, size=22),
                        ft.Text("Atualizar Recorrência", color=T.TEXT_PRIMARY, size=16, weight=ft.FontWeight.BOLD),
                    ],
                ),
                content=ft.Text(
                    texto_pergunta,
                    color=T.TEXT_MUTED,
                    size=13.5,
                ),
                actions=[
                    ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(self._page, dlg_escopo)),
                    ft.FilledButton(
                        "Somente este",
                        style=ft.ButtonStyle(bgcolor=T.SURFACE_ALT, color=T.TEXT_PRIMARY),
                        on_click=lambda _: _acao("individual"),
                    ),
                    ft.FilledButton(
                        "Este e os próximos",
                        style=ft.ButtonStyle(bgcolor=T.PRIMARY, color=T.ON_PRIMARY),
                        on_click=lambda _: _acao("proximos"),
                    ),
                ],
            )
            abrir_dialogo(self._page, dlg_escopo)

        def _selecionar(pt: dict):
            fechar_dialogo(self._page, dlg)
            pid = pt.get("id")
            pnome = pt.get("nome", "Pote")
            if tem_serie:
                _perguntar_escopo(pid, pnome)
            else:
                _executar_salvamento(pid, pnome, "individual")

        def _desvincular(_=None):
            fechar_dialogo(self._page, dlg)
            if tem_serie:
                _perguntar_escopo(None, "Sem Pote")
            else:
                _executar_salvamento(None, "Sem Pote", "individual")

        linhas_potes: list[ft.Control] = []
        for p in potes:
            pid = str(p.get("id") or "")
            pnome = p.get("nome") or "Pote"
            pcor = p.get("cor") or T.PRIMARY
            perc = p.get("percentual") or 0
            selecionado = bool(pid and pid.strip().lower() == pote_id_atual)

            linhas_potes.append(
                ft.Container(
                    padding=pad(h=12, v=10),
                    bgcolor=T.cor_com_opacidade(pcor, 0.10) if selecionado else T.SURFACE_ALT,
                    border=borda(1.5, pcor) if selecionado else borda(1, T.BORDER),
                    border_radius=12,
                    ink=True,
                    on_click=lambda _, pt=p: _selecionar(pt),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Row(
                                spacing=10,
                                controls=[
                                    ft.Container(width=12, height=12, border_radius=6, bgcolor=pcor),
                                    ft.Column(
                                        spacing=1,
                                        controls=[
                                            ft.Text(
                                                pnome,
                                                color=T.TEXT_PRIMARY,
                                                size=13.5,
                                                weight=ft.FontWeight.BOLD if selecionado else ft.FontWeight.W_500,
                                            ),
                                            ft.Text(f"Orçamento sugerido: {float(perc):.0f}%", color=T.TEXT_MUTED, size=11),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED, color=pcor, size=18)
                            if selecionado
                            else ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, color=T.TEXT_MUTED, size=16),
                        ],
                    ),
                )
            )

        acoes_dlg = [
            ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(self._page, dlg)),
        ]
        if pote_id_atual:
            acoes_dlg.insert(
                0,
                ft.TextButton(
                    content=ft.Row(
                        spacing=5,
                        tight=True,
                        controls=[
                            ft.Icon(ft.Icons.CLEAR_ROUNDED, size=14, color=T.DESPESA),
                            ft.Text("Remover do Pote", color=T.DESPESA, size=12),
                        ],
                    ),
                    on_click=_desvincular,
                ),
            )

        dlg = ft.AlertDialog(
            title=ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.SAVINGS_ROUNDED, color=T.PRIMARY, size=20),
                    ft.Text("Classificar Pote Financeiro", color=T.TEXT_PRIMARY, size=16, weight=ft.FontWeight.BOLD),
                ],
            ),
            content=ft.Container(
                width=380,
                content=ft.Column(
                    tight=True,
                    spacing=8,
                    controls=[
                        ft.Text(f"{desc} · {self._fmt_moeda(valor)}", color=T.TEXT_MUTED, size=12.5),
                        ft.Divider(height=1, color=T.BORDER),
                        *linhas_potes,
                    ],
                ),
            ),
            actions=acoes_dlg,
        )
        abrir_dialogo(self._page, dlg)

    def _confirmar_exclusao(self, item: dict):
        tem_serie = bool(item.get("serie_id") or item.get("recorrente_id"))

        def _excluir_unico(_=None):
            fechar_dialogo(self._page, dlg)
            try:
                db.deletar_lancamento(str(item["id"]))
                mostrar_feedback(self._page, "Lançamento excluído!", "sucesso")
                if callable(self.on_refresh):
                    self.on_refresh()
            except Exception as ex:
                mostrar_feedback(self._page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao excluir. Tente novamente."), "erro")

        def _excluir_proximos(_=None):
            fechar_dialogo(self._page, dlg)
            try:
                sid = str(item.get("serie_id") or item.get("recorrente_id"))
                db.excluir_serie(sid, a_partir_de=str(item.get("data"))[:10])
                mostrar_feedback(self._page, "Série excluída a partir desta data!", "sucesso")
                if callable(self.on_refresh):
                    self.on_refresh()
            except Exception as ex:
                mostrar_feedback(self._page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao excluir série. Tente novamente."), "erro")

        acoes = [
            ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(self._page, dlg)),
            ft.FilledButton(
                "Excluir este",
                style=ft.ButtonStyle(bgcolor=T.DESPESA, color=ft.Colors.WHITE),
                on_click=_excluir_unico,
            ),
        ]
        if tem_serie:
            acoes.append(
                ft.FilledButton(
                    "Este e próximos",
                    style=ft.ButtonStyle(bgcolor=T.WARNING, color=ft.Colors.WHITE),
                    on_click=_excluir_proximos,
                )
            )

        dlg = ft.AlertDialog(
            title=ft.Text("Confirmar Exclusão", color=T.TEXT_PRIMARY, size=16, weight=ft.FontWeight.BOLD),
            content=ft.Text(
                f"Deseja excluir '{item.get('descricao') or 'Lançamento'}' ({self._fmt_moeda(float(item.get('valor', 0) or 0))})?",
                color=T.TEXT_MUTED,
                size=13.5,
            ),
            actions=acoes,
        )
        abrir_dialogo(self._page, dlg)

    async def _editar_item(self, item: dict, _e=None) -> None:
        """Abre o modal de edição sem bloquear o loop (rede em thread)."""
        await abrir_lancamento_async(
            self._page, lancamento=item, on_saved=self.on_refresh,
        )

    def _criar_card_lancamento(self, item: dict) -> ft.Container:
        tipo = item.get("tipo") or "Despesa"
        direcao = item.get("direcao_conta")
        eh_transf = "trans" in tipo.lower()
        eh_rec = (direcao == "Entrada") if direcao else ("rec" in tipo.lower())

        valor = float(item.get("valor", 0) or 0)
        eh_desconto_fatura = (not eh_transf and not eh_rec and valor < 0)

        if eh_transf and not direcao:
            cor_valor = T.INFO
            icone_tipo = ft.Icons.SWAP_HORIZ_ROUNDED
            sinal = "⇄"
        elif eh_rec or eh_desconto_fatura:
            cor_valor = T.RECEITA
            icone_tipo = ft.Icons.SWAP_HORIZ_ROUNDED if eh_transf else ft.Icons.ARROW_UPWARD_ROUNDED
            sinal = "+"
        else:
            cor_valor = T.DESPESA
            icone_tipo = ft.Icons.SWAP_HORIZ_ROUNDED if eh_transf else ft.Icons.ARROW_DOWNWARD_ROUNDED
            sinal = "-"

        valor_abs = abs(valor)
        status = item.get("status") or "Pago"
        eh_pago = (status == "Pago")

        cat_nome = item.get("categoria_nome") or (
            (item.get("categorias") or {}).get("nome") if isinstance(item.get("categorias"), dict) else None
        ) or ("Transferência" if eh_transf else "Sem Categoria")
        subcat_nome = item.get("subcategoria_nome") or (
            (item.get("subcategorias") or {}).get("nome") if isinstance(item.get("subcategorias"), dict) else None
        )
        conta_nome = item.get("conta_nome") or (
            (item.get("contas") or {}).get("nome") if isinstance(item.get("contas"), dict) else None
        )
        destino_nome = item.get("destino_nome")
        cartao_nome = item.get("cartao_nome") or (
            (item.get("cartoes") or {}).get("nome") if isinstance(item.get("cartoes"), dict) else None
        )
        forma = item.get("forma_movimentacao") or "Pix"

        # Identificacao de Perfil Familiar ("Eu, Ela & Nos") — usa mapa pré-carregado (zero N+1)
        membro_nome = item.get("membro_nome")
        membro_cor = item.get("membro_cor")
        if not membro_nome and isinstance(item.get("membros"), dict):
            membro_nome = item["membros"].get("nome")
            membro_cor = item["membros"].get("cor")
        if not membro_nome and item.get("membro_id"):
            m_map = getattr(self, "_membros_lookup", None)
            if m_map is None:
                m_map = {}
                try:
                    for mb in (db.listar_membros() or []):
                        if isinstance(mb, dict) and mb.get("id"):
                            m_map[str(mb["id"])] = mb
                except Exception:
                    pass
                self._membros_lookup = m_map
            m_info = m_map.get(str(item["membro_id"]))
            if m_info is None:
                m_info = db.obter_membro(item["membro_id"])
                if isinstance(m_info, dict):
                    m_map[str(item["membro_id"])] = m_info
            if m_info:
                membro_nome = m_info.get("nome")
                membro_cor = m_info.get("cor")

        badge_membro = None
        if membro_nome:
            cor_mb = membro_cor or "#6366F1"
            badge_membro = ft.Container(
                padding=pad(h=6, v=2),
                bgcolor=T.cor_com_opacidade(cor_mb, 0.10),
                border_radius=6,
                border=borda(1, T.cor_com_opacidade(cor_mb, 0.30)),
                content=ft.Row(
                    spacing=3,
                    tight=True,
                    controls=[
                        ft.Icon(ft.Icons.PERSON_ROUNDED, size=11, color=cor_mb),
                        ft.Text(membro_nome, size=10.5, color=cor_mb, weight=ft.FontWeight.BOLD),
                    ],
                ),
                tooltip=f"Perfil: {membro_nome}",
            )

        badges: list[ft.Control] = []
        if badge_membro:
            badges.append(badge_membro)

        badges.extend([
            ft.Container(
                padding=pad(h=6, v=2),
                bgcolor=T.SURFACE_ALT,
                border_radius=6,
                content=ft.Text(
                    f"{cat_nome} › {subcat_nome}" if subcat_nome else cat_nome,
                    size=10.5,
                    color=T.TEXT_MUTED,
                    weight=ft.FontWeight.W_600,
                ),
            ),
            ft.Container(
                padding=pad(h=6, v=2),
                bgcolor=T.SURFACE_ALT,
                border_radius=6,
                content=ft.Text(forma, size=10.5, color=T.TEXT_MUTED),
            ),
        ])

        if eh_transf and conta_nome and destino_nome:
            badges.append(
                ft.Container(
                    padding=pad(h=6, v=2),
                    bgcolor=T.cor_com_opacidade(T.INFO, 0.09),
                    border_radius=6,
                    content=ft.Text(f"{conta_nome} → {destino_nome}", size=10.5, color=T.INFO, weight=ft.FontWeight.W_600),
                )
            )
        else:
            eh_credito = ("cred" in str(forma).lower()) or bool(item.get("cartao_id")) or bool(cartao_nome)
            parc_atual = item.get("parcela_atual")
            tot_parc = item.get("total_parcelas")
            is_fixa_rec = (item.get("tipo_recorrencia") == "fixa" or bool(item.get("recorrente_id")))

            if eh_credito:
                if cartao_nome:
                    badges.append(
                        ft.Container(
                            padding=pad(h=6, v=2),
                            bgcolor=T.cor_com_opacidade(T.WARNING, 0.09),
                            border_radius=6,
                            content=ft.Text(f"Cartão {cartao_nome}", size=10.5, color=T.WARNING, weight=ft.FontWeight.W_600),
                        )
                    )

                if tot_parc and int(tot_parc) > 1:
                    p_atual_num = parc_atual or 1
                    badges.append(
                        ft.Container(
                            padding=pad(h=7, v=2),
                            bgcolor=T.cor_com_opacidade("#8B5CF6", 0.13),
                            border_radius=6,
                            border=borda(1, T.cor_com_opacidade("#8B5CF6", 0.38)),
                            content=ft.Row(
                                spacing=4,
                                tight=True,
                                controls=[
                                    ft.Icon(ft.Icons.PAYMENTS_ROUNDED, size=11, color="#8B5CF6"),
                                    ft.Text(f"Parcela {p_atual_num} de {tot_parc}", size=10.5, color="#8B5CF6", weight=ft.FontWeight.BOLD),
                                ],
                            ),
                        )
                    )
                elif is_fixa_rec:
                    badges.append(
                        ft.Container(
                            padding=pad(h=7, v=2),
                            bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.13),
                            border_radius=6,
                            border=borda(1, T.cor_com_opacidade(T.PRIMARY, 0.33)),
                            content=ft.Row(
                                spacing=4,
                                tight=True,
                                controls=[
                                    ft.Icon(ft.Icons.ALL_INCLUSIVE_ROUNDED, size=11, color=T.PRIMARY),
                                    ft.Text("Recorrência", size=10.5, color=T.PRIMARY, weight=ft.FontWeight.BOLD),
                                ],
                            ),
                        )
                    )
                else:
                    badges.append(
                        ft.Container(
                            padding=pad(h=6, v=2),
                            bgcolor=T.SURFACE_ALT,
                            border_radius=6,
                            content=ft.Text("À vista", size=10.5, color=T.TEXT_MUTED, weight=ft.FontWeight.W_600),
                        )
                    )
            elif bool(item.get("caixinha_id")) and str(item.get("subtipo") or "").strip().lower() != "provisionamento":
                cx_nome = item.get("caixinha_nome") or (
                    (item.get("caixinhas_teto") or {}).get("nome") if isinstance(item.get("caixinhas_teto"), dict) else None
                ) or "DemBox"
                badges.append(
                    ft.Container(
                        padding=pad(h=7, v=2),
                        bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.10),
                        border_radius=6,
                        border=borda(1, T.cor_com_opacidade(T.PRIMARY, 0.30)),
                        tooltip="Pago via DemBox (já contabilizado na provisão — não desconta da conta/pote)",
                        content=ft.Row(
                            spacing=4,
                            tight=True,
                            controls=[
                                ft.Icon(ft.Icons.INVENTORY_2_ROUNDED, size=11, color=T.PRIMARY),
                                ft.Text(f"DemBox · {cx_nome}", size=10, color=T.PRIMARY, weight=ft.FontWeight.BOLD),
                            ],
                        ),
                    )
                )
            elif not item.get("caixinha_id") and "caixinha" in str(item.get("forma_movimentacao") or "").lower() and str(item.get("subtipo") or "").strip().lower() != "provisionamento":
                badges.append(
                    ft.Container(
                        padding=pad(h=7, v=2),
                        bgcolor=T.cor_com_opacidade(T.ERROR, 0.10),
                        border_radius=6,
                        border=borda(1, T.cor_com_opacidade(T.ERROR, 0.40)),
                        tooltip="Caixinha sem DemBox vinculado. Clique para editar e vincular ou desvincular.",
                        content=ft.Row(
                            spacing=4,
                            tight=True,
                            controls=[
                                ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=11, color=T.ERROR),
                                ft.Text("Sem DemBox · Vincular", size=10, color=T.ERROR, weight=ft.FontWeight.BOLD),
                            ],
                        ),
                    )
                )
            elif conta_nome:
                badges.append(
                    ft.Container(
                        padding=pad(h=6, v=2),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=6,
                        content=ft.Text(conta_nome, size=10.5, color=T.TEXT_MUTED),
                    )
                )

        pote_nome = item.get("pote_nome") or (
            (item.get("potes") or {}).get("nome") if isinstance(item.get("potes"), dict) else None
        )
        pote_cor = item.get("pote_cor") or (
            (item.get("potes") or {}).get("cor") if isinstance(item.get("potes"), dict) else None
        ) or T.PRIMARY
        if not pote_nome and item.get("pote_id"):
            pid_norm = str(item.get("pote_id")).strip().lower()
            p_map = getattr(self, "_potes_lookup", None)
            if p_map is None:
                p_map = {}
                try:
                    for p_db in (db.listar_potes() or []):
                        if isinstance(p_db, dict) and p_db.get("id"):
                            p_map[str(p_db["id"]).strip().lower()] = p_db
                except Exception:
                    pass
                self._potes_lookup = p_map
            pt_match = p_map.get(pid_norm)
            if not pt_match:
                pt_match = next(
                    (p for p in POTES_PADRAO if str(p.get("id") or "").strip().lower() == pid_norm),
                    None,
                )
            if pt_match:
                pote_nome = pt_match.get("nome")
                pote_cor = pt_match.get("cor") or T.PRIMARY

        # Badge de Competência Orçamentária (ex: Pago em 02/12 · Comp. Nov/26)
        comp_raw = str(item.get("competencia_mes") or "")[:10]
        dt_real_raw = str(item.get("data_pagamento") or item.get("data") or "")[:10]
        if comp_raw and len(comp_raw) >= 7 and (not dt_real_raw or comp_raw[:7] != dt_real_raw[:7]):
            try:
                from core.theme_tokens import cor_investimento_adaptativa

                cor_comp = cor_investimento_adaptativa(solido=False)
                m_c = int(comp_raw[5:7])
                a_c = comp_raw[2:4]
                comp_abrev = f"{MESES_NOMES[m_c - 1][:3]}/{a_c}" if 1 <= m_c <= 12 else comp_raw[:7]
                dt_pg_curto = formatar_data_curta_br(dt_real_raw) if dt_real_raw else ""
                lbl_comp_badge = (
                    f"🚀 Pago em {dt_pg_curto} · Comp. {comp_abrev}"
                    if dt_pg_curto
                    else f"🚀 Comp. {comp_abrev}"
                )
                badges.append(
                    ft.Container(
                        padding=pad(h=7, v=2),
                        bgcolor=T.cor_com_opacidade(cor_comp, 0.12),
                        border_radius=6,
                        border=borda(1, T.cor_com_opacidade(cor_comp, 0.30)),
                        content=ft.Text(
                            lbl_comp_badge,
                            size=10.5,
                            color=cor_comp,
                            weight=ft.FontWeight.BOLD,
                        ),
                    )
                )
            except Exception:
                pass

        rastreio_datas_txt = formatar_rastreio_datas(item)
        if rastreio_datas_txt:
            cor_rast = T.RECEITA if eh_pago else T.INFO
            badges.append(
                ft.Container(
                    padding=pad(h=7, v=2),
                    bgcolor=T.cor_com_opacidade(cor_rast, 0.09),
                    border_radius=6,
                    border=borda(1, T.cor_com_opacidade(cor_rast, 0.25)),
                    content=ft.Row(
                        spacing=4,
                        tight=True,
                        controls=[
                            ft.Icon(
                                ft.Icons.EVENT_AVAILABLE_ROUNDED if eh_pago else ft.Icons.DATE_RANGE_ROUNDED,
                                size=11,
                                color=cor_rast,
                            ),
                            ft.Text(
                                rastreio_datas_txt,
                                size=10.5,
                                color=cor_rast,
                                weight=ft.FontWeight.BOLD,
                            ),
                        ],
                    ),
                )
            )
        if pote_nome:
            badges.append(
                ft.Container(
                    padding=pad(h=7, v=3),
                    bgcolor=T.cor_com_opacidade(pote_cor, 0.13),
                    border_radius=8,
                    border=borda(1, T.cor_com_opacidade(pote_cor, 0.27)),
                    on_click=lambda _, it=item: self._abrir_seletor_pote(it),
                    ink=True,
                    tooltip=f"Pote: {pote_nome}. Clique para reclassificar rapidamente",
                    content=ft.Row(
                        spacing=4,
                        tight=True,
                        controls=[
                            ft.Container(width=7, height=7, border_radius=3.5, bgcolor=pote_cor),
                            ft.Text(pote_nome, size=10.5, color=pote_cor, weight=ft.FontWeight.BOLD),
                            ft.Icon(ft.Icons.ARROW_DROP_DOWN_ROUNDED, size=14, color=pote_cor),
                        ],
                    ),
                )
            )
        elif not eh_transf and not eh_rec:
            # Despesa sem pote -> badge de ação rápida chamando a atenção
            badges.append(
                ft.Container(
                    padding=pad(h=7, v=3),
                    bgcolor=T.cor_com_opacidade(T.WARNING, 0.10),
                    border_radius=8,
                    border=borda(1, T.cor_com_opacidade(T.WARNING, 0.31)),
                    on_click=lambda _, it=item: self._abrir_seletor_pote(it),
                    ink=True,
                    tooltip="Despesa sem Pote Financeiro! Clique para classificar",
                    content=ft.Row(
                        spacing=4,
                        tight=True,
                        controls=[
                            ft.Icon(ft.Icons.SAVINGS_OUTLINED, size=12, color=T.WARNING),
                            ft.Text("Definir Pote", size=10, color=T.WARNING, weight=ft.FontWeight.BOLD),
                            ft.Icon(ft.Icons.ARROW_DROP_DOWN_ROUNDED, size=14, color=T.WARNING),
                        ],
                    ),
                )
            )
        elif item.get("regra"):
            regra = item.get("regra")
            cor_r = T.PRIMARY if regra == "Essencial" else (T.WARNING if regra == "Estilo de Vida" else T.SALDO)
            badges.append(
                ft.Container(
                    padding=pad(h=6, v=2),
                    bgcolor=T.cor_com_opacidade(cor_r, 0.09),
                    border_radius=6,
                    content=ft.Text(regra, size=10, color=cor_r, weight=ft.FontWeight.BOLD),
                )
            )

        badge_status = ft.Container(
            padding=pad(h=8, v=4),
            bgcolor=T.cor_com_opacidade(T.RECEITA, 0.09) if eh_pago else T.cor_com_opacidade(T.WARNING, 0.09),
            border_radius=10,
            border=borda(1, T.cor_com_opacidade(T.RECEITA, 0.21) if eh_pago else T.cor_com_opacidade(T.WARNING, 0.21)),
            tooltip="Toque para alternar Pago / Pendente",
            on_click=lambda _, it=item: self._alternar_status(it),
            ink=True,
            content=ft.Row(
                spacing=4,
                tight=True,
                controls=[
                    ft.Icon(
                        ft.Icons.CHECK_CIRCLE_ROUNDED if eh_pago else ft.Icons.SCHEDULE_ROUNDED,
                        size=12,
                        color=T.RECEITA if eh_pago else T.WARNING,
                    ),
                    ft.Text(
                        status,
                        size=10.5,
                        color=T.RECEITA if eh_pago else T.WARNING,
                        weight=ft.FontWeight.BOLD,
                    ),
                ],
            ),
        )

        is_mob = getattr(self, "mobile", False) or is_mobile(self._page)

        if not is_mob:
            # === DESKTOP LAYOUT (100% INTACTO) ===
            area_clicavel_edicao = ft.Container(
                expand=True,
                on_click=partial(self._editar_item, item),
                ink=True,
                tooltip="Clique para editar este lançamento",
                content=ft.Row(
                    spacing=12,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            content=ft.Icon(icone_tipo, color=cor_valor, size=18),
                            bgcolor=T.cor_com_opacidade(cor_valor, 0.10),
                            border_radius=10,
                            padding=pad(all_=9),
                        ),
                        ft.Column(
                            spacing=4,
                            expand=True,
                            controls=[
                                ft.Text(
                                    item.get("descricao") or cat_nome,
                                    color=T.TEXT_PRIMARY,
                                    size=13.5,
                                    weight=ft.FontWeight.W_600,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Row(spacing=5, wrap=True, controls=badges),
                            ],
                        ),
                        ft.Text(
                            "R$ •••" if self._eh_privado() else f"{sinal} {formatar_moeda(valor_abs)}",
                            color=cor_valor,
                            size=15,
                            weight=ft.FontWeight.BOLD,
                        ),
                    ],
                ),
            )

            acoes_direita: list[ft.Control] = []
            if not eh_transf and not eh_rec:
                acoes_direita.append(
                    ft.IconButton(
                        icon=ft.Icons.SAVINGS_ROUNDED,
                        icon_color=pote_cor if pote_nome else T.WARNING,
                        icon_size=18,
                        tooltip=f"Pote: {pote_nome or 'Não classificado'} (toque para alterar rapidamente)",
                        on_click=lambda _, it=item: self._abrir_seletor_pote(it),
                    )
                )
            acoes_direita.append(badge_status)
            acoes_direita.append(
                ft.IconButton(
                    icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                    icon_color=T.TEXT_MUTED,
                    icon_size=18,
                    tooltip="Excluir lançamento",
                    on_click=lambda _, it=item: self._confirmar_exclusao(it),
                )
            )

            return ft.Container(
                padding=pad(h=14, v=10),
                bgcolor=T.SURFACE,
                border_radius=12,
                border=borda(),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        area_clicavel_edicao,
                        *acoes_direita,
                    ],
                ),
            )

        # =========================================================================
        # LAYOUT DEDICADO MOBILE: Compacto, estruturado em 2 linhas, sem estouro vertical
        # =========================================================================
        nome_desc = (item.get("descricao") or "").strip()
        tem_desc = bool(nome_desc and nome_desc.lower() != str(cat_nome).lower())
        nome_principal = nome_desc if tem_desc else cat_nome
        subtitulo = (f"{cat_nome} › {subcat_nome}" if subcat_nome else cat_nome) if tem_desc else (subcat_nome or "")

        col_textos_mobile: list[ft.Control] = [
            ft.Text(
                nome_principal,
                color=T.TEXT_PRIMARY,
                size=13.5,
                weight=ft.FontWeight.W_600,
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        ]
        if subtitulo:
            col_textos_mobile.append(
                ft.Text(
                    subtitulo,
                    color=T.TEXT_MUTED,
                    size=11,
                    weight=ft.FontWeight.W_500,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                )
            )

        linha_topo_mobile = ft.Container(
            on_click=partial(self._editar_item, item),
            ink=True,
            tooltip="Clique para editar este lançamento",
            content=ft.Row(
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        content=ft.Icon(icone_tipo, color=cor_valor, size=16),
                        bgcolor=T.cor_com_opacidade(cor_valor, 0.10),
                        border_radius=8,
                        padding=pad(all_=8),
                    ),
                    ft.Column(
                        spacing=1,
                        expand=True,
                        controls=col_textos_mobile,
                    ),
                    ft.Text(
                        "R$ •••" if self._eh_privado() else f"{sinal} {formatar_moeda(valor_abs)}",
                        color=cor_valor,
                        size=14,
                        weight=ft.FontWeight.BOLD,
                    ),
                ],
            ),
        )

        # Badges contextuais compactos no rodapé mobile
        badges_mobile: list[ft.Control] = []
        if eh_transf and conta_nome and destino_nome:
            badges_mobile.append(
                ft.Container(
                    padding=pad(h=6, v=2),
                    bgcolor=T.cor_com_opacidade(T.INFO, 0.09),
                    border_radius=6,
                    content=ft.Text(f"{conta_nome} → {destino_nome}", size=10, color=T.INFO, weight=ft.FontWeight.W_600),
                )
            )
        else:
            eh_credito = ("cred" in str(forma).lower()) or bool(item.get("cartao_id")) or bool(cartao_nome)
            parc_atual = item.get("parcela_atual")
            tot_parc = item.get("total_parcelas")
            is_fixa_rec = (item.get("tipo_recorrencia") == "fixa" or bool(item.get("recorrente_id")))

            if eh_credito:
                cartao_lbl = f"Cartão {cartao_nome}" if cartao_nome else "Crédito"
                badges_mobile.append(
                    ft.Container(
                        padding=pad(h=6, v=2),
                        bgcolor=T.cor_com_opacidade(T.WARNING, 0.09),
                        border_radius=6,
                        content=ft.Text(cartao_lbl, size=10, color=T.WARNING, weight=ft.FontWeight.W_600),
                    )
                )
                if tot_parc and int(tot_parc) > 1:
                    p_num = parc_atual or 1
                    badges_mobile.append(
                        ft.Container(
                            padding=pad(h=6, v=2),
                            bgcolor=T.cor_com_opacidade("#8B5CF6", 0.13),
                            border_radius=6,
                            content=ft.Text(f"{p_num}/{tot_parc}", size=10, color="#8B5CF6", weight=ft.FontWeight.BOLD),
                        )
                    )
                elif is_fixa_rec:
                    badges_mobile.append(
                        ft.Container(
                            padding=pad(h=6, v=2),
                            bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.13),
                            border_radius=6,
                            content=ft.Text("Recorrência", size=10, color=T.PRIMARY, weight=ft.FontWeight.BOLD),
                        )
                    )
            elif bool(item.get("caixinha_id")) and str(item.get("subtipo") or "").strip().lower() != "provisionamento":
                cx_nome = item.get("caixinha_nome") or (
                    (item.get("caixinhas_teto") or {}).get("nome") if isinstance(item.get("caixinhas_teto"), dict) else None
                ) or "DemBox"
                badges_mobile.append(
                    ft.Container(
                        padding=pad(h=6, v=2),
                        bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.09),
                        border_radius=6,
                        border=borda(1, T.cor_com_opacidade(T.PRIMARY, 0.21)),
                        tooltip="Pago via DemBox (já contabilizado na provisão — não desconta da conta/pote)",
                        content=ft.Row(
                            spacing=3,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(ft.Icons.INVENTORY_2_ROUNDED, size=10, color=T.PRIMARY),
                                ft.Text(f"DemBox · {cx_nome}", size=10, color=T.PRIMARY, weight=ft.FontWeight.BOLD),
                            ],
                        ),
                    )
                )
            elif not item.get("caixinha_id") and "caixinha" in str(item.get("forma_movimentacao") or "").lower() and str(item.get("subtipo") or "").strip().lower() != "provisionamento":
                badges_mobile.append(
                    ft.Container(
                        padding=pad(h=6, v=2),
                        bgcolor=T.cor_com_opacidade(T.ERROR, 0.09),
                        border_radius=6,
                        border=borda(1, T.cor_com_opacidade(T.ERROR, 0.33)),
                        tooltip="Caixinha sem DemBox vinculado. Clique para editar e vincular ou desvincular.",
                        content=ft.Row(
                            spacing=3,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=10, color=T.ERROR),
                                ft.Text("Sem DemBox", size=10, color=T.ERROR, weight=ft.FontWeight.BOLD),
                            ],
                        ),
                    )
                )
            elif conta_nome:
                badges_mobile.append(
                    ft.Container(
                        padding=pad(h=6, v=2),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=6,
                        content=ft.Text(f"{forma} • {conta_nome}", size=10, color=T.TEXT_MUTED),
                    )
                )
            else:
                badges_mobile.append(
                    ft.Container(
                        padding=pad(h=6, v=2),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=6,
                        content=ft.Text(forma, size=10, color=T.TEXT_MUTED),
                    )
                )

        if rastreio_datas_txt:
            cor_rast_m = T.RECEITA if eh_pago else T.INFO
            badges_mobile.append(
                ft.Container(
                    padding=pad(h=6, v=2),
                    bgcolor=T.cor_com_opacidade(cor_rast_m, 0.09),
                    border_radius=6,
                    border=borda(1, T.cor_com_opacidade(cor_rast_m, 0.25)),
                    content=ft.Text(rastreio_datas_txt, size=10, color=cor_rast_m, weight=ft.FontWeight.BOLD),
                )
            )

        if pote_nome:
            badges_mobile.append(
                ft.Container(
                    padding=pad(h=6, v=2),
                    bgcolor=T.cor_com_opacidade(pote_cor, 0.13),
                    border_radius=6,
                    border=borda(1, T.cor_com_opacidade(pote_cor, 0.27)),
                    on_click=lambda _, it=item: self._abrir_seletor_pote(it),
                    ink=True,
                    tooltip=f"Pote: {pote_nome}. Clique para alterar",
                    content=ft.Row(
                        spacing=3,
                        tight=True,
                        controls=[
                            ft.Container(width=6, height=6, border_radius=3, bgcolor=pote_cor),
                            ft.Text(pote_nome, size=10, color=pote_cor, weight=ft.FontWeight.BOLD),
                        ],
                    ),
                )
            )
        elif not eh_transf and not eh_rec:
            badges_mobile.append(
                ft.Container(
                    padding=pad(h=6, v=2),
                    bgcolor=T.cor_com_opacidade(T.WARNING, 0.10),
                    border_radius=6,
                    border=borda(1, T.cor_com_opacidade(T.WARNING, 0.31)),
                    on_click=lambda _, it=item: self._abrir_seletor_pote(it),
                    ink=True,
                    tooltip="Definir Pote",
                    content=ft.Row(
                        spacing=3,
                        tight=True,
                        controls=[
                            ft.Icon(ft.Icons.SAVINGS_OUTLINED, size=11, color=T.WARNING),
                            ft.Text("Definir Pote", size=10, color=T.WARNING, weight=ft.FontWeight.BOLD),
                        ],
                    ),
                )
            )
        elif item.get("regra"):
            regra = item.get("regra")
            cor_r = T.PRIMARY if regra == "Essencial" else (T.WARNING if regra == "Estilo de Vida" else T.SALDO)
            badges_mobile.append(
                ft.Container(
                    padding=pad(h=6, v=2),
                    bgcolor=T.cor_com_opacidade(cor_r, 0.09),
                    border_radius=6,
                    content=ft.Text(regra, size=10, color=cor_r, weight=ft.FontWeight.BOLD),
                )
            )

        badge_status_mobile = ft.Container(
            padding=pad(h=7, v=3),
            bgcolor=T.cor_com_opacidade(T.RECEITA, 0.09) if eh_pago else T.cor_com_opacidade(T.WARNING, 0.09),
            border_radius=8,
            border=borda(1, T.cor_com_opacidade(T.RECEITA, 0.21) if eh_pago else T.cor_com_opacidade(T.WARNING, 0.21)),
            tooltip="Toque para alternar Pago / Pendente",
            on_click=lambda _, it=item: self._alternar_status(it),
            ink=True,
            content=ft.Row(
                spacing=3,
                tight=True,
                controls=[
                    ft.Icon(
                        ft.Icons.CHECK_CIRCLE_ROUNDED if eh_pago else ft.Icons.SCHEDULE_ROUNDED,
                        size=11,
                        color=T.RECEITA if eh_pago else T.WARNING,
                    ),
                    ft.Text(
                        status,
                        size=10,
                        color=T.RECEITA if eh_pago else T.WARNING,
                        weight=ft.FontWeight.BOLD,
                    ),
                ],
            ),
        )

        linha_rodape_mobile = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                # Quebra inteligente: tags nunca são cortadas a seco; se não couberem,
                # descem para a linha seguinte (sem depender de scroll horizontal invisível).
                ft.Row(
                    spacing=4,
                    run_spacing=4,
                    wrap=True,
                    expand=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=badges_mobile,
                ),
                ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        badge_status_mobile,
                        ft.IconButton(
                            icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                            icon_color=T.TEXT_MUTED,
                            icon_size=17,
                            tooltip="Excluir lançamento",
                            on_click=lambda _, it=item: self._confirmar_exclusao(it),
                            style=ft.ButtonStyle(padding=pad(all_=2)),
                        ),
                    ],
                ),
            ],
        )

        return ft.Container(
            padding=pad(h=12, v=10),
            bgcolor=T.SURFACE,
            border_radius=12,
            border=borda(),
            content=ft.Column(
                spacing=8,
                tight=True,
                controls=[
                    linha_topo_mobile,
                    linha_rodape_mobile,
                ],
            ),
        )


def criar_transaction_list(
    page: ft.Page,
    itens: list[dict],
    total_registros: int | None = None,
    pagina_atual: int = 1,
    page_size: int = 25,
    on_page_change: Callable[[int], None] | None = None,
    on_refresh: Callable[[], None] | None = None,
    conta_perspectiva_id: str | None = None,
    mostrar_transferencias_padrao: bool = True,
    titulo_vazio: str | None = None,
    subtitulo_vazio: str | None = None,
    label_cta_vazio: str | None = None,
    on_cta_vazio: Callable | None = None,
) -> TransactionList:
    """Helper de fábrica que instancia e renderiza TransactionList imediatamente."""
    def _ao_carregar_mais():
        if callable(on_page_change):
            on_page_change(pagina_atual + 1)

    tl = TransactionList(
        page=page,
        on_refresh=on_refresh or (lambda: None),
        on_carregar_mais=_ao_carregar_mais if total_registros and len(itens) < total_registros else None,
        on_novo_lancamento=on_cta_vazio,
    )

    # Se informado conta_perspectiva_id, pré-calcula a direção de transferências
    itens_processados = []
    for it in itens:
        it_copia = dict(it)
        if conta_perspectiva_id and "trans" in str(it_copia.get("tipo", "")).lower():
            if str(it_copia.get("conta_id")) == str(conta_perspectiva_id):
                it_copia["direcao_conta"] = "Saida"
            elif str(it_copia.get("destino_id")) == str(conta_perspectiva_id):
                it_copia["direcao_conta"] = "Entrada"
        itens_processados.append(it_copia)

    tl.renderizar(itens_processados, total_registros)
    return tl
