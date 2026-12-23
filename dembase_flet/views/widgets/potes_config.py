"""
=============================================================================
DemBase v3 — views/widgets/potes_config.py  (Flet 1.0.1)
Modal / Aba "Ajustar metas do mês" sincronizado com o Novo Motor Dinâmico:
  1. Contas Fixas (1), Metas (3), Evolução (5): exibidos em Modo Auto (Zero Retenção)
     por padrão, com opção 1-clique para destravar para valor manual no mês.
  2. Dia a Dia (2): campo editável em R$ com botão 1-clique 'Usar mês anterior'.
  3. Controle integrado de '% Guardar' (Liberdade vs Prazeres) como fonte única
     da verdade entre este modal e o Dashboard.
  4. Espelho em tempo real + gráfico de rosca das porcentagens resultantes.
  5. Meses passados fechados preservam seu histórico salvo sem quebrar.
=============================================================================
"""
from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal

import flet as ft
from core import security as _sec
try:
    import flet_charts as fch
except ImportError:
    class _MockPieChart(ft.Container):
        def __init__(self, *args, **kwargs):
            super().__init__(
                width=200,
                height=200,
                alignment=ft.Alignment(0, 0),
                content=ft.Icon(ft.Icons.PIE_CHART_ROUNDED, size=64, color=T.PRIMARY),
            )
            self.sections = []

    class _MockSection:
        def __init__(self, *args, **kwargs):
            pass

    class _MockFch:
        PieChart = _MockPieChart
        PieChartSection = _MockSection

    fch = _MockFch()

from core import theme as T
from core.theme import pad, borda, mostrar_feedback
from core.constants import formatar_moeda, formatar_data_br, MESES_NOMES
from core import potes as P
from core import storage
from core import theme_tokens as TT
from services import potes_service as svc
from views.shell_view import obter_estado_periodo_atual

COR_ALERTA = "#F97316"
COR_INVESTIMENTO = "#10B981"
COR_PRAZERES = "#8B5CF6"


def _fmt_perc(v: Decimal | float) -> str:
    val = round(float(v), 2)
    if abs(val - round(val)) < 0.005:
        return f"{int(round(val))}%"
    if abs(val * 10 - round(val * 10)) < 0.05:
        return f"{val:.1f}%".replace(".", ",")
    return f"{val:.2f}%".replace(".", ",")


def _parse_rs(texto: str | None) -> float:
    bruto = str(texto or "").replace("R$", "").replace(" ", "").strip()
    if not bruto:
        return 0.0
    if "," in bruto:
        bruto = bruto.replace(".", "").replace(",", ".")
    try:
        return round(max(0.0, float(bruto)), 2)
    except ValueError:
        return 0.0


def _fmt_rs_input(val: float) -> str:
    return f"{max(0.0, float(val or 0.0)):.2f}".replace(".", ",")


def _intervalo_mes(m: int, a: int) -> tuple[str, str]:
    ult = calendar.monthrange(a, m)[1]
    return f"{a:04d}-{m:02d}-01", f"{a:04d}-{m:02d}-{ult:02d}"


def _iso(d) -> str:
    return d.isoformat() if hasattr(d, "isoformat") else str(d)[:10]


def montar_aba_potes(
    page: ft.Page,
    mes: int | None = None,
    ano: int | None = None,
    data_ini: str | None = None,
    data_fim: str | None = None,
    ao_salvar=None,
) -> ft.Control:
    """
    Configurador de metas dos 6 potes alinhado 100% ao Novo Motor Dinâmico do Dashboard:
      - Contas Fixas (1), Metas (3), Evolução (5): Modo Auto por padrão, destravável p/ manual.
      - Dia a Dia (2): Base Mês Anterior editável + botão 1 clique 'Usar base do mês anterior'.
      - Liberdade (6) & Prazeres (4): Slider '% Guardar' como fonte única da verdade.
    """
    est_periodo = obter_estado_periodo_atual(page)
    mes_ini = int(mes or est_periodo.get("mes") or date.today().month)
    ano_ini = int(ano or est_periodo.get("ano") or date.today().year)
    if data_ini and data_fim:
        di_ini, df_ini = str(data_ini)[:10], str(data_fim)[:10]
    elif mes is None and est_periodo.get("data_inicio") and est_periodo.get("data_fim"):
        di_ini, df_ini = _iso(est_periodo["data_inicio"]), _iso(est_periodo["data_fim"])
    else:
        di_ini, df_ini = _intervalo_mes(mes_ini, ano_ini)

    estado_periodo = {"mes": mes_ini, "ano": ano_ini, "herdado": False, "di": di_ini, "df": df_ini}
    piso_fixos_atual = storage.obter_piso_custos_fixos(page, 1150.0)
    ctx_ref: list[dict] = [{
        "renda": 0.0,
        "gastos": {},
        "gastos_mes_anterior": {},
        "media_3m_dia_a_dia": 0.0,
        "qtd": {},
        "tem_receita": False,
        "config_dinamica": {},
        "eh_mes_fechado": False,
    }]
    simulando = [False]
    fonte_renda = ["real"]

    def _definir_renda_base() -> Decimal:
        real = float(ctx_ref[0].get("renda") or 0.0)
        if real > 0:
            fonte_renda[0] = "real"
            return Decimal(str(round(real, 2)))
        try:
            ref = svc.ler_renda_referencia()
        except Exception:
            ref = Decimal("0")
        if ref > 0:
            fonte_renda[0] = "referencia"
            return ref
        fonte_renda[0] = "padrao"
        return Decimal("5000.00")

    try:
        potes, herdado_ini = svc.carregar_potes_com_meta_mes(
            mes=estado_periodo["mes"], ano=estado_periodo["ano"]
        )
        estado_periodo["herdado"] = herdado_ini
        ctx_ref[0] = svc.carregar_contexto_mes(di_ini, df_ini, piso_fixos_atual)
        renda = _definir_renda_base()
    except Exception as ex:
        mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao carregar metas. Tente novamente."), "erro")
        return ft.Container(
            padding=pad(all_=24), bgcolor=T.SURFACE, border_radius=16, border=borda(),
            content=ft.Text("Não foi possível carregar os potes.", color=T.TEXT_MUTED),
        )

    renda_ref = [renda]
    _syncing = [False]

    # Estado em memória do Motor Dinâmico para o mês selecionado
    def _carregar_estado_dinamico_mes(m: int, a: int) -> dict:
        cfg_ctx = ctx_ref[0].get("config_dinamica") if isinstance(ctx_ref[0].get("config_dinamica"), dict) else {}
        pct_inv = storage.obter_percentual_sobra_investimento(page, 50.0, mes=m, ano=a)
        if cfg_ctx and "pct_investimento" in cfg_ctx and (cfg_ctx.get("personalizado_no_mes") or pct_inv == 50.0):
            pct_inv = float(cfg_ctx.get("pct_investimento", pct_inv))
        else:
            pdb, pers = svc.obter_pct_investimento_db(m, a)
            if pdb is not None and (pers or pct_inv == 50.0):
                pct_inv = float(pdb)

        dia_manual = storage.obter_dia_a_dia_teto_manual(page, m, a)
        if dia_manual is None and cfg_ctx.get("dia_a_dia_teto_manual") is not None:
            dia_manual = float(cfg_ctx["dia_a_dia_teto_manual"])

        modos = storage.obter_modos_potes_mes(page, m, a)
        if not modos and isinstance(cfg_ctx.get("modos_potes"), dict) and cfg_ctx["modos_potes"]:
            modos = dict(cfg_ctx["modos_potes"])

        return {
            "pct_investimento": round(max(0.0, min(100.0, float(pct_inv))), 1),
            "dia_a_dia_teto_manual": dia_manual,
            "modos_potes": dict(modos),
            "eh_mes_fechado": bool(ctx_ref[0].get("eh_mes_fechado", False)),
        }

    est_din = _carregar_estado_dinamico_mes(mes_ini, ano_ini)
    potes_por_pos: dict[int, P.Pote] = {p.posicao: p for p in potes}

    # ── Cabeçalho de Mês/Ano ──────────────────────────────────────────────────
    txt_mes_ano = ft.Text("", size=15, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY)
    txt_badge_escopo = ft.Text("", size=11, weight=ft.FontWeight.W_600, color=T.RECEITA)
    box_badge_escopo = ft.Container(
        padding=pad(h=10, v=4),
        border_radius=20,
        bgcolor=T.cor_com_opacidade(T.RECEITA, 0.09),
        border=borda(color=T.cor_com_opacidade(T.RECEITA, 0.33)),
        content=ft.Row(
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.AUTO_AWESOME_ROUNDED, size=13, color=T.RECEITA),
                txt_badge_escopo,
            ],
        ),
    )

    def _nome_mes_ano(m: int, a: int) -> str:
        nm = MESES_NOMES[m - 1] if 1 <= m <= 12 else f"Mês {m}"
        return f"{nm} / {a}"

    btn_salvar = ft.FilledButton(
        content="Salvar Metas",
        expand=True,
        style=ft.ButtonStyle(
            bgcolor=T.PRIMARY,
            color=ft.Colors.WHITE,
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=pad(v=15),
        ),
    )

    def _atualizar_cabecalho_mes():
        m, a = estado_periodo["mes"], estado_periodo["ano"]
        rot = _nome_mes_ano(m, a)
        txt_mes_ano.value = rot
        if est_din["eh_mes_fechado"]:
            txt_badge_escopo.value = f"Histórico fechado · {rot}"
            txt_badge_escopo.color = T.TEXT_MUTED
            box_badge_escopo.bgcolor = T.SURFACE_ALT
            box_badge_escopo.border = borda()
        else:
            txt_badge_escopo.value = f"Motor Dinâmico · {rot}"
            txt_badge_escopo.color = T.RECEITA
            box_badge_escopo.bgcolor = T.cor_com_opacidade(T.RECEITA, 0.09)
            box_badge_escopo.border = borda(color=T.cor_com_opacidade(T.RECEITA, 0.33))
        btn_salvar.content = f"Salvar Metas de {rot}"

    # ── Receita Base ──────────────────────────────────────────────────────────
    def _ao_alterar_renda(e):
        try:
            val = P.para_decimal(txt_renda.value, default=Decimal("0"))
            renda_ref[0] = max(Decimal("0"), val)
        except Exception:
            pass
        _atualizar_tela()

    txt_renda = ft.TextField(
        value=formatar_moeda(float(renda)),
        keyboard_type=ft.KeyboardType.NUMBER,
        text_style=ft.TextStyle(size=16, weight=ft.FontWeight.BOLD),
        on_change=_ao_alterar_renda,
        read_only=True,
        **T.campo_estilo(),
    )
    txt_titulo_renda = ft.Text("", size=10, color=T.TEXT_MUTED, weight=ft.FontWeight.W_600)
    txt_info_renda = ft.Text("", size=11, color=T.TEXT_MUTED)

    def _atualizar_info_renda():
        m, a = estado_periodo["mes"], estado_periodo["ano"]
        rot = _nome_mes_ano(m, a)
        if simulando[0]:
            txt_titulo_renda.value = "RECEITA SIMULADA (MANUAL)"
            txt_info_renda.value = "Valor simulado. Desligue a simulação para voltar à receita real."
            txt_info_renda.color = T.WARNING
        elif fonte_renda[0] == "real":
            txt_titulo_renda.value = f"RECEITA REAL DE {rot.upper()}"
            txt_info_renda.value = (
                f"Mesma base do Dashboard · {formatar_data_br(estado_periodo['di'])} "
                f"a {formatar_data_br(estado_periodo['df'])}"
            )
            txt_info_renda.color = T.TEXT_MUTED
        else:
            txt_titulo_renda.value = f"SEM RECEITA REGISTRADA EM {rot.upper()}"
            txt_info_renda.value = "Usando renda de referência apenas para visualização."
            txt_info_renda.color = T.WARNING
        txt_renda.read_only = not simulando[0]

    def _ao_alternar_simulacao(e):
        simulando[0] = bool(e.control.value)
        if not simulando[0]:
            renda_ref[0] = _definir_renda_base()
            txt_renda.value = formatar_moeda(float(renda_ref[0]))
        _atualizar_info_renda()
        _atualizar_tela()

    sw_simular = ft.Switch(label="Simular receita", value=False, on_change=_ao_alternar_simulacao)

    # ── Controles dos 6 Potes (Auto / Base Anterior / Sobra) ─────────────────
    linhas_ctrl: dict[int, dict] = {}
    for pos in range(1, 7):
        pote = potes_por_pos[pos]
        g_real = float(ctx_ref[0]["gastos"].get(pos, 0.0))
        g_ant = float(ctx_ref[0].get("gastos_mes_anterior", {}).get(pos, 0.0))

        tf_nome = ft.TextField(
            value=pote.nome,
            max_length=P.NOME_MAX,
            counter=ft.Text(""),
            text_style=ft.TextStyle(size=13, weight=ft.FontWeight.W_600),
            on_change=lambda _: _atualizar_tela(),
            expand=True,
            **T.campo_estilo(border_color="transparent", fill_color="transparent", content_padding=pad(h=0, v=4)),
        )
        preview = ft.Text("", size=11, color=T.TEXT_MUTED)
        txt_pct_res = ft.Text("0%", size=11.5, weight=ft.FontWeight.BOLD, color=T.TEXT_MUTED)

        info_linha: dict = {
            "pote": pote,
            "nome": tf_nome,
            "preview": preview,
            "txt_pct": txt_pct_res,
        }

        if pos in (1, 3, 5):
            # Modo Auto (Zero Retenção) com switch opcional para destravar manual
            mod_cfg = est_din["modos_potes"].get(str(pos)) or {}
            eh_manual = str(mod_cfg.get("modo") or "") == "manual"
            val_man_ini = float(mod_cfg.get("valor", g_real) or 0.0) if eh_manual else g_real

            tf_manual = ft.TextField(
                value=_fmt_rs_input(val_man_ini),
                width=112,
                visible=eh_manual,
                prefix=ft.Text("R$ ", size=11, color=T.TEXT_MUTED),
                text_align=ft.TextAlign.RIGHT,
                keyboard_type=ft.KeyboardType.NUMBER,
                on_change=lambda e, p_pos=pos: _ao_digitar_manual_auto(p_pos, e.control.value),
                **T.campo_estilo(content_padding=pad(h=6, v=5)),
            )
            sw_auto = ft.Switch(
                value=not eh_manual,
                scale=0.78,
                active_color=T.PRIMARY,
                tooltip="Auto: acompanha o gasto real do mês (+R$ 0,00 retido). Desligue para definir valor manual.",
                on_change=lambda e, p_pos=pos: _ao_alternar_auto(p_pos, bool(e.control.value)),
            )
            lbl_modo = ft.Text(
                "Auto" if not eh_manual else "Manual",
                size=10.5,
                weight=ft.FontWeight.BOLD,
                color=T.PRIMARY if not eh_manual else T.WARNING,
            )
            info_linha.update({
                "sw_auto": sw_auto,
                "lbl_modo": lbl_modo,
                "tf_manual": tf_manual,
            })
        elif pos == 2:
            # Dia a Dia: Base Mês Anterior + campo editável + botão 1 clique "Usar mês anterior"
            val_base_ini = (
                float(est_din["dia_a_dia_teto_manual"])
                if est_din["dia_a_dia_teto_manual"] is not None
                else (g_ant if g_ant > 0 else float(ctx_ref[0].get("media_3m_dia_a_dia") or 0.0))
            )
            tf_dia = ft.TextField(
                value=_fmt_rs_input(val_base_ini),
                width=120,
                prefix=ft.Text("R$ ", size=11, color=T.TEXT_MUTED),
                text_align=ft.TextAlign.RIGHT,
                keyboard_type=ft.KeyboardType.NUMBER,
                on_change=lambda e: _ao_digitar_dia_a_dia(e.control.value),
                **T.campo_estilo(content_padding=pad(h=6, v=5)),
            )
            btn_base_ant = ft.OutlinedButton(
                content=ft.Text(
                    f"Usar mês anterior ({formatar_moeda(g_ant)})" if g_ant > 0 else "Base mês anterior",
                    size=11,
                ),
                visible=g_ant > 0.005,
                on_click=lambda _: _usar_base_mes_anterior(),
                style=ft.ButtonStyle(
                    side=ft.BorderSide(1, T.BORDER),
                    shape=ft.RoundedRectangleBorder(radius=8),
                    padding=pad(h=10, v=6),
                ),
            )
            info_linha.update({
                "tf_dia": tf_dia,
                "btn_base_ant": btn_base_ant,
            })

        linhas_ctrl[pos] = info_linha

    # ── Controle Integrado '% Guardar' (Liberdade vs Prazeres) ───────────────
    txt_sobra_modal = ft.Text("Sobra do mês: R$ 0,00", size=12.5, weight=ft.FontWeight.BOLD, color="#06B6D4")
    txt_pct_guardar = ft.Text(
        f"{int(round(est_din['pct_investimento']))}% Guardar",
        size=12.5,
        weight=ft.FontWeight.BOLD,
        color=COR_INVESTIMENTO,
    )
    slider_guardar = ft.Slider(
        min=0,
        max=100,
        divisions=20,
        value=est_din["pct_investimento"],
        active_color=COR_INVESTIMENTO,
        inactive_color=T.cor_com_opacidade(COR_PRAZERES, 0.27),
        thumb_color=COR_INVESTIMENTO,
        label="{value}% Guardar",
    )
    row_chips_guardar = ft.Row(spacing=6, run_spacing=6, wrap=True)

    def _construir_chips_guardar():
        chips = []
        for v in (0.0, 20.0, 30.0, 50.0, 70.0, 100.0):
            ativo = abs(est_din["pct_investimento"] - v) < 0.5
            chips.append(
                ft.Container(
                    padding=pad(h=9, v=4),
                    border_radius=14,
                    bgcolor=COR_INVESTIMENTO if ativo else T.BG,
                    border=borda(1, COR_INVESTIMENTO if ativo else T.BORDER),
                    ink=True,
                    on_click=lambda _, val=v: _definir_pct_guardar(val),
                    content=ft.Text(
                        f"{int(v)}%",
                        size=11,
                        weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_500,
                        color="#FFFFFF" if ativo else T.TEXT_MUTED,
                    ),
                )
            )
        row_chips_guardar.controls = chips

    def _definir_pct_guardar(val: float, sync_slider: bool = True):
        est_din["pct_investimento"] = round(max(0.0, min(100.0, float(val))), 1)
        if sync_slider:
            slider_guardar.value = est_din["pct_investimento"]
        txt_pct_guardar.value = f"{_fmt_perc(est_din['pct_investimento'])} Guardar"
        _construir_chips_guardar()
        _atualizar_tela()

    def _on_slider_guardar(e):
        if _syncing[0]:
            return
        _definir_pct_guardar(round(float(e.control.value or 0.0), 0), sync_slider=False)

    slider_guardar.on_change = _on_slider_guardar
    _construir_chips_guardar()

    # ── Handlers dos modos Auto e Dia a Dia ──────────────────────────────────
    def _ao_alternar_auto(pos: int, auto_on: bool):
        if _syncing[0]:
            return
        l = linhas_ctrl[pos]
        if auto_on:
            est_din["modos_potes"].pop(str(pos), None)
            l["tf_manual"].visible = False
            l["lbl_modo"].value = "Auto"
            l["lbl_modo"].color = T.PRIMARY
        else:
            g_r = float(ctx_ref[0]["gastos"].get(pos, 0.0))
            val_man = _parse_rs(l["tf_manual"].value) or g_r
            est_din["modos_potes"][str(pos)] = {"modo": "manual", "valor": val_man}
            l["tf_manual"].value = _fmt_rs_input(val_man)
            l["tf_manual"].visible = True
            l["lbl_modo"].value = "Manual"
            l["lbl_modo"].color = T.WARNING
        _atualizar_tela()

    def _ao_digitar_manual_auto(pos: int, txt: str):
        if _syncing[0]:
            return
        est_din["modos_potes"][str(pos)] = {"modo": "manual", "valor": _parse_rs(txt)}
        _atualizar_tela()

    def _ao_digitar_dia_a_dia(txt: str):
        if _syncing[0]:
            return
        est_din["dia_a_dia_teto_manual"] = _parse_rs(txt)
        _atualizar_tela()

    def _usar_base_mes_anterior():
        g_ant2 = float(ctx_ref[0].get("gastos_mes_anterior", {}).get(2, 0.0))
        est_din["dia_a_dia_teto_manual"] = None
        _syncing[0] = True
        try:
            linhas_ctrl[2]["tf_dia"].value = _fmt_rs_input(g_ant2)
        finally:
            _syncing[0] = False
        _atualizar_tela()

    # ── Donut & Legenda ───────────────────────────────────────────────────────
    donut = fch.PieChart(
        sections=[],
        sections_space=2,
        center_space_radius=70,
        start_degree_offset=-90,
        animation=ft.Animation(220, ft.AnimationCurve.EASE_OUT),
    )
    txt_centro_valor = ft.Text("100%", size=22, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY)
    txt_centro_sub = ft.Text("Receita", size=11, color=T.TEXT_MUTED)
    legenda = ft.ResponsiveRow(spacing=6, run_spacing=6)
    reflexo_col = ft.Column(spacing=6)
    ultimo_arch: list[dict] = [{}]

    def _calcular_arch_atual() -> dict:
        rec = float(renda_ref[0])
        ctx = ctx_ref[0]
        potes_in = [
            {
                "id": linhas_ctrl[pos]["pote"].id,
                "posicao": pos,
                "nome": linhas_ctrl[pos]["nome"].value or linhas_ctrl[pos]["pote"].nome,
                "cor": linhas_ctrl[pos]["pote"].cor,
                "percentual": float(linhas_ctrl[pos]["pote"].percentual),
                "gasto": float(ctx["gastos"].get(pos, 0.0)),
                "gasto_mes_anterior": float(ctx.get("gastos_mes_anterior", {}).get(pos, 0.0)),
                "qtd_transacoes": int(ctx["qtd"].get(pos, 0)),
            }
            for pos in range(1, 7)
        ]
        return P.calcular_arquitetura_unificada_potes(
            receitas=rec,
            potes=potes_in,
            piso_custos_fixos=piso_fixos_atual,
            slider_pct_investimento=est_din["pct_investimento"],
            protecao_fluxo=None,
            travar_pelo_teto_seguro=False,
            gastos_mes_anterior=ctx.get("gastos_mes_anterior"),
            media_3m_dia_a_dia=float(ctx.get("media_3m_dia_a_dia") or 0.0),
            dia_a_dia_teto_manual=est_din["dia_a_dia_teto_manual"],
            modos_potes=est_din["modos_potes"],
            eh_mes_fechado=False,  # Ao editar no modal, mostra a simulação dinâmica em tempo real
        )

    def _linha_reflexo(rotulo: str, valor: str, cor: str = T.TEXT_PRIMARY, sub: str = "", negrito: bool = False):
        return ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=[
                ft.Column(spacing=0, expand=True, controls=[
                    ft.Text(rotulo, size=12, color=T.TEXT_PRIMARY,
                            weight=ft.FontWeight.BOLD if negrito else ft.FontWeight.W_500),
                    *([ft.Text(sub, size=10.5, color=T.TEXT_MUTED)] if sub else []),
                ]),
                ft.Text(valor, size=13, color=cor, weight=ft.FontWeight.BOLD),
            ],
        )

    def _atualizar_tela(montado: bool = True):
        arch = _calcular_arch_atual()
        ultimo_arch[0] = arch
        por_pos = {p["posicao"]: p for p in arch["potes"]}
        cl = arch["caixa_livre"]
        rec = float(renda_ref[0])

        txt_sobra_modal.value = f"Sobra do mês: {formatar_moeda(cl['sobra_mes'])}"

        for pos in range(1, 7):
            p = por_pos[pos]
            l = linhas_ctrl[pos]
            l["txt_pct"].value = _fmt_perc(p["percentual"])
            g = p["gasto"]
            lim = p["previsto"]
            rest = p["restante"]
            g_ant = p.get("gasto_mes_anterior", 0.0)

            if pos in (1, 3, 5) and p.get("modo_pote") == "auto":
                l["preview"].spans = [
                    ft.TextSpan(f"Auto: {formatar_moeda(lim)} ({_fmt_perc(p['percentual'])})", style=ft.TextStyle(color=T.TEXT_PRIMARY)),
                    ft.TextSpan("  ·  +R$ 0,00 retido", style=ft.TextStyle(color=T.TEXT_MUTED)),
                ]
            elif pos == 2:
                cor_r = COR_ALERTA if rest < -0.005 else T.RECEITA
                txt_r = f"{formatar_moeda(abs(rest))} acima" if rest < -0.005 else f"+{formatar_moeda(rest)} retido (colchão)"
                l["preview"].spans = [
                    ft.TextSpan(f"Teto {formatar_moeda(lim)} ({_fmt_perc(p['percentual'])})", style=ft.TextStyle(color=T.TEXT_PRIMARY)),
                    ft.TextSpan(f"  ·  Gasto {formatar_moeda(g)}  ·  ", style=ft.TextStyle(color=T.TEXT_MUTED)),
                    ft.TextSpan(txt_r, style=ft.TextStyle(color=cor_r, weight=ft.FontWeight.W_600)),
                ]
            elif pos == 4:
                estourou = rest < -0.005
                cor_r = COR_ALERTA if estourou else COR_PRAZERES
                txt_r = f"{formatar_moeda(abs(rest))} acima do limite (isolado)" if estourou else f"+{formatar_moeda(rest)} livre"
                ant_txt = f"  ·  Mês passado: {formatar_moeda(g_ant)}" if g_ant > 0.005 else ""
                l["preview"].spans = [
                    ft.TextSpan(f"Teto {formatar_moeda(lim)} ({_fmt_perc(p['percentual'])})", style=ft.TextStyle(color=T.TEXT_PRIMARY)),
                    ft.TextSpan(f"  ·  Gasto {formatar_moeda(g)}  ·  ", style=ft.TextStyle(color=T.TEXT_MUTED)),
                    ft.TextSpan(txt_r, style=ft.TextStyle(color=cor_r, weight=ft.FontWeight.W_600)),
                    ft.TextSpan(ant_txt, style=ft.TextStyle(color=T.TEXT_MUTED)),
                ]
            elif pos == 6:
                l["preview"].spans = [
                    ft.TextSpan(f"Meta {formatar_moeda(lim)} ({_fmt_perc(p['percentual'])})", style=ft.TextStyle(color=T.TEXT_PRIMARY)),
                    ft.TextSpan(f"  ·  Guardado {formatar_moeda(g)}  ·  ", style=ft.TextStyle(color=T.TEXT_MUTED)),
                    ft.TextSpan(f"Falta {formatar_moeda(max(0.0, rest))}", style=ft.TextStyle(color=COR_INVESTIMENTO, weight=ft.FontWeight.W_600)),
                ]
            else:
                cor_r = COR_ALERTA if rest < -0.005 else T.RECEITA
                txt_r = f"{formatar_moeda(abs(rest))} acima" if rest < -0.005 else f"+{formatar_moeda(rest)} retido"
                l["preview"].spans = [
                    ft.TextSpan(f"Manual {formatar_moeda(lim)} ({_fmt_perc(p['percentual'])})", style=ft.TextStyle(color=T.TEXT_PRIMARY)),
                    ft.TextSpan(f"  ·  Gasto {formatar_moeda(g)}  ·  ", style=ft.TextStyle(color=T.TEXT_MUTED)),
                    ft.TextSpan(txt_r, style=ft.TextStyle(color=cor_r, weight=ft.FontWeight.W_600)),
                ]

        soma_pct = arch["soma_percentuais"]
        donut.sections = [
            fch.PieChartSection(
                value=max(0.01, float(por_pos[pos]["percentual"])) if soma_pct > 0 else 1,
                color=TT.cor_pote_adaptativa(pos, linhas_ctrl[pos]["nome"].value or por_pos[pos]["nome"], linhas_ctrl[pos]["pote"].cor),
                radius=30,
                title="",
            )
            for pos in range(1, 7)
        ]
        txt_centro_valor.value = _fmt_perc(soma_pct)
        legenda.controls = [
            ft.Container(
                col={"xs": 12, "sm": 6},
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Row(
                            spacing=6,
                            expand=True,
                            controls=[
                                ft.Container(
                                    width=8,
                                    height=8,
                                    bgcolor=TT.cor_pote_adaptativa(pos, linhas_ctrl[pos]["nome"].value or por_pos[pos]["nome"], linhas_ctrl[pos]["pote"].cor),
                                    border_radius=4,
                                ),
                                ft.Text(
                                    linhas_ctrl[pos]["nome"].value or por_pos[pos]["nome"],
                                    size=11.5,
                                    color=T.TEXT_PRIMARY,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    expand=True,
                                ),
                            ],
                        ),
                        ft.Text(_fmt_perc(por_pos[pos]["percentual"]), size=11.5, color=T.TEXT_MUTED),
                    ],
                ),
            )
            for pos in range(1, 7)
        ]

        reflexo_col.controls = [
            _linha_reflexo("Receita do mês", formatar_moeda(rec), T.PRIMARY, negrito=True),
            _linha_reflexo(
                "Compromissos (Fixos + Dia a Dia + Metas + Evolução)",
                formatar_moeda(por_pos[1]["previsto"] + por_pos[2]["previsto"] + por_pos[3]["previsto"] + por_pos[5]["previsto"]),
                T.TEXT_PRIMARY,
                sub=f"Retido em colchão: {formatar_moeda(arch['retido_outros_potes'])}",
            ),
            ft.Divider(color=T.BORDER, height=8),
            _linha_reflexo(
                "Sobra do Mês (Caixa Livre)",
                formatar_moeda(cl["sobra_mes"]),
                "#06B6D4",
                negrito=True,
                sub=f"Slider: {_fmt_perc(cl['pct_slider_investimento'])} Guardar / {_fmt_perc(cl['pct_slider_livre'])} Prazeres",
            ),
            _linha_reflexo(
                f"🚀 {por_pos[6]['nome']}",
                formatar_moeda(cl["liberdade_teto"]),
                COR_INVESTIMENTO,
                sub=f"Guardado {formatar_moeda(cl['liberdade_gasto'])} · Falta {formatar_moeda(cl['liberdade_restante_projetado'])}",
            ),
            _linha_reflexo(
                f"🎉 {por_pos[4]['nome']}",
                formatar_moeda(cl["prazeres_teto"]),
                COR_PRAZERES,
                sub=f"Gasto {formatar_moeda(cl['prazeres_gasto'])} · Livre {formatar_moeda(cl['prazeres_restante_projetado'])}",
            ),
        ]

        if montado:
            try:
                page.update()
            except Exception:
                pass

    # ── Troca de Mês no Modal ────────────────────────────────────────────────
    def _recarregar_mes_selecionado():
        m, a = estado_periodo["mes"], estado_periodo["ano"]
        try:
            novos_potes, herd = svc.carregar_potes_com_meta_mes(mes=m, ano=a)
            estado_periodo["herdado"] = herd
            estado_periodo["di"], estado_periodo["df"] = _intervalo_mes(m, a)
            ctx_ref[0] = svc.carregar_contexto_mes(estado_periodo["di"], estado_periodo["df"], piso_fixos_atual)
            if not simulando[0]:
                renda_ref[0] = _definir_renda_base()
                txt_renda.value = formatar_moeda(float(renda_ref[0]))
            est_novo = _carregar_estado_dinamico_mes(m, a)
            est_din.update(est_novo)

            por_pos_novo = {p.posicao: p for p in novos_potes}
            _syncing[0] = True
            try:
                for pos in range(1, 7):
                    if pos in por_pos_novo:
                        linhas_ctrl[pos]["pote"] = por_pos_novo[pos]
                        linhas_ctrl[pos]["nome"].value = por_pos_novo[pos].nome
                    g_r = float(ctx_ref[0]["gastos"].get(pos, 0.0))
                    g_a = float(ctx_ref[0].get("gastos_mes_anterior", {}).get(pos, 0.0))
                    if pos in (1, 3, 5):
                        mod_c = est_din["modos_potes"].get(str(pos)) or {}
                        eh_man = str(mod_c.get("modo") or "") == "manual"
                        linhas_ctrl[pos]["sw_auto"].value = not eh_man
                        linhas_ctrl[pos]["tf_manual"].visible = eh_man
                        linhas_ctrl[pos]["tf_manual"].value = _fmt_rs_input(float(mod_c.get("valor", g_r) or 0.0))
                        linhas_ctrl[pos]["lbl_modo"].value = "Manual" if eh_man else "Auto"
                        linhas_ctrl[pos]["lbl_modo"].color = T.WARNING if eh_man else T.PRIMARY
                    elif pos == 2:
                        val_d = (
                            float(est_din["dia_a_dia_teto_manual"])
                            if est_din["dia_a_dia_teto_manual"] is not None
                            else (g_a if g_a > 0 else float(ctx_ref[0].get("media_3m_dia_a_dia") or 0.0))
                        )
                        linhas_ctrl[2]["tf_dia"].value = _fmt_rs_input(val_d)
                        linhas_ctrl[2]["btn_base_ant"].visible = g_a > 0.005
                        if g_a > 0.005:
                            linhas_ctrl[2]["btn_base_ant"].content = ft.Text(
                                f"Usar mês anterior ({formatar_moeda(g_a)})", size=11
                            )
                slider_guardar.value = est_din["pct_investimento"]
                txt_pct_guardar.value = f"{_fmt_perc(est_din['pct_investimento'])} Guardar"
                _construir_chips_guardar()
            finally:
                _syncing[0] = False

            _atualizar_cabecalho_mes()
            _atualizar_info_renda()
            _atualizar_tela(montado=True)
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao carregar metas de {_nome_mes_ano(m, a)}. Tente novamente."), "erro")

    def _mudar_mes(delta: int):
        m = estado_periodo["mes"] + delta
        a = estado_periodo["ano"]
        if m < 1:
            m, a = 12, a - 1
        elif m > 12:
            m, a = 1, a + 1
        estado_periodo["mes"] = m
        estado_periodo["ano"] = a
        _recarregar_mes_selecionado()

    # ── Salvar Metas (Fonte Única da Verdade) ────────────────────────────────
    def _salvar_metas(_):
        m_alvo, a_alvo = estado_periodo["mes"], estado_periodo["ano"]
        rot_alvo = _nome_mes_ano(m_alvo, a_alvo)
        btn_salvar.disabled = True
        btn_salvar.content = f"Salvando {rot_alvo}..."
        try:
            btn_salvar.update()
        except Exception:
            pass

        try:
            # 1. Salva no storage local (instantâneo para o Dashboard)
            storage.salvar_percentual_sobra_investimento_sync(page, est_din["pct_investimento"], mes=m_alvo, ano=a_alvo)
            storage.salvar_dia_a_dia_teto_manual_sync(page, est_din["dia_a_dia_teto_manual"], mes=m_alvo, ano=a_alvo)
            storage.salvar_modos_potes_mes_sync(page, est_din["modos_potes"], mes=m_alvo, ano=a_alvo)

            # 2. Persiste no Supabase (config dinâmica + pct_investimento)
            svc.salvar_config_dinamica_db(
                m_alvo,
                a_alvo,
                pct_investimento=est_din["pct_investimento"],
                dia_a_dia_teto_manual=est_din["dia_a_dia_teto_manual"],
                limpar_dia_a_dia_manual=(est_din["dia_a_dia_teto_manual"] is None),
                modos_potes=est_din["modos_potes"],
            )

            # 3. Persiste nomes + percentuais normalizados (100% exato) p/ compatibilidade histórica
            arch = ultimo_arch[0] or _calcular_arch_atual()
            por_pos = {p["posicao"]: p for p in arch["potes"]}
            raw_pcts = [max(0.0, float(por_pos[pos]["percentual"])) for pos in range(1, 7)]
            soma_r = sum(raw_pcts)
            if soma_r > 0:
                norm_pcts = [round((v / soma_r) * 100.0, 2) for v in raw_pcts]
            else:
                norm_pcts = [float(d["percentual"]) for d in P.POTES_PADRAO]
            diff = round(100.0 - sum(norm_pcts), 2)
            if diff != 0:
                idx_m = max(range(6), key=lambda i: norm_pcts[i])
                norm_pcts[idx_m] = round(norm_pcts[idx_m] + diff, 2)

            itens_salvar = [
                {
                    "id": linhas_ctrl[pos]["pote"].id,
                    "nome": (linhas_ctrl[pos]["nome"].value or linhas_ctrl[pos]["pote"].nome).strip(),
                    "percentual": Decimal(str(norm_pcts[pos - 1])),
                }
                for pos in range(1, 7)
            ]
            svc.salvar_configuracao(itens_salvar, mes=m_alvo, ano=a_alvo)
            try:
                from services.dashboard_service import invalidate_dashboard_cache
                invalidate_dashboard_cache(page)
            except Exception:
                pass

            btn_salvar.disabled = False
            _atualizar_cabecalho_mes()
            mostrar_feedback(page, f"Metas de {rot_alvo} salvas e sincronizadas com o Dashboard!", "sucesso")
            _atualizar_tela()
            if callable(ao_salvar):
                ao_salvar()
        except Exception as ex:
            btn_salvar.disabled = False
            _atualizar_cabecalho_mes()
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar metas. Tente novamente."), "erro")
            _atualizar_tela()

    def _resetar_dinamico(_):
        est_din["modos_potes"] = {}
        est_din["dia_a_dia_teto_manual"] = None
        est_din["pct_investimento"] = 50.0
        g_ant2 = float(ctx_ref[0].get("gastos_mes_anterior", {}).get(2, 0.0))
        _syncing[0] = True
        try:
            for pos in (1, 3, 5):
                linhas_ctrl[pos]["sw_auto"].value = True
                linhas_ctrl[pos]["tf_manual"].visible = False
                linhas_ctrl[pos]["lbl_modo"].value = "Auto"
                linhas_ctrl[pos]["lbl_modo"].color = T.PRIMARY
            linhas_ctrl[2]["tf_dia"].value = _fmt_rs_input(g_ant2)
            slider_guardar.value = 50.0
            txt_pct_guardar.value = "50% Guardar"
            _construir_chips_guardar()
        finally:
            _syncing[0] = False
        _atualizar_tela()

    btn_salvar.on_click = _salvar_metas

    # ── Montagem Visual Limpa ─────────────────────────────────────────────────
    card_escopo_mes = ft.Container(
        padding=pad(h=16, v=12),
        bgcolor=T.SURFACE,
        border_radius=14,
        border=borda(color=T.cor_com_opacidade(T.PRIMARY, 0.31)),
        content=ft.ResponsiveRow(
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=10,
            run_spacing=8,
            controls=[
                ft.Column(
                    col={"xs": 12, "md": 6},
                    spacing=2,
                    controls=[
                        ft.Row(spacing=6, controls=[
                            ft.Icon(ft.Icons.AUTO_AWESOME_ROUNDED, size=16, color=T.PRIMARY),
                            ft.Text("METAS DINÂMICAS DO MÊS", size=11, color=T.PRIMARY, weight=ft.FontWeight.BOLD),
                        ]),
                        ft.Text(
                            "Fixos, Metas e Evolução se ajustam sozinhos. Edite Dia a Dia ou o % Guardar.",
                            size=11, color=T.TEXT_MUTED,
                        ),
                    ],
                ),
                ft.Container(
                    col={"xs": 12, "md": 6},
                    alignment=ft.Alignment(1, 0),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.END,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        wrap=True,
                        controls=[
                            box_badge_escopo,
                            ft.Container(
                                padding=pad(h=4, v=2),
                                bgcolor=T.SURFACE_ALT,
                                border_radius=10,
                                border=borda(),
                                content=ft.Row(
                                    spacing=2,
                                    tight=True,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.IconButton(icon=ft.Icons.CHEVRON_LEFT_ROUNDED, icon_size=18, on_click=lambda _: _mudar_mes(-1)),
                                        ft.Container(padding=pad(h=6, v=2), content=txt_mes_ano),
                                        ft.IconButton(icon=ft.Icons.CHEVRON_RIGHT_ROUNDED, icon_size=18, on_click=lambda _: _mudar_mes(1)),
                                    ],
                                ),
                            ),
                        ],
                    ),
                ),
            ],
        ),
    )

    card_renda = ft.Container(
        padding=pad(all_=16), bgcolor=T.SURFACE, border_radius=14, border=borda(),
        content=ft.ResponsiveRow(
            vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=16, run_spacing=8,
            controls=[
                ft.Column(col={"xs": 12, "md": 8}, spacing=4, controls=[
                    txt_titulo_renda,
                    txt_renda,
                    txt_info_renda,
                ]),
                ft.Container(col={"xs": 12, "md": 4}, alignment=ft.Alignment(1, 0), content=sw_simular),
            ],
        ),
    )

    def _bloco_pote_auto(pos: int) -> ft.Container:
        l = linhas_ctrl[pos]
        return ft.Container(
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
                                spacing=8,
                                expand=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(width=10, height=10, bgcolor=l["pote"].cor, border_radius=5),
                                    l["nome"],
                                ],
                            ),
                            ft.Row(
                                spacing=6,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    l["tf_manual"],
                                    l["lbl_modo"],
                                    l["sw_auto"],
                                    l["txt_pct"],
                                ],
                            ),
                        ],
                    ),
                    l["preview"],
                ],
            ),
        )

    def _bloco_dia_a_dia() -> ft.Container:
        l = linhas_ctrl[2]
        return ft.Container(
            padding=pad(h=12, v=10),
            bgcolor=T.BG,
            border_radius=10,
            border=borda(color=T.cor_com_opacidade(l['pote'].cor, 0.33)),
            content=ft.Column(
                spacing=6,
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
                                    ft.Container(width=10, height=10, bgcolor=l["pote"].cor, border_radius=5),
                                    l["nome"],
                                    ft.Container(
                                        padding=pad(h=7, v=2),
                                        border_radius=8,
                                        bgcolor=T.cor_com_opacidade(T.RECEITA, 0.09),
                                        content=ft.Text("Colchão", size=10, color=T.RECEITA, weight=ft.FontWeight.BOLD),
                                    ),
                                ],
                            ),
                            ft.Row(
                                spacing=6,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    l["tf_dia"],
                                    l["txt_pct"],
                                ],
                            ),
                        ],
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(expand=True, content=l["preview"]),
                            l["btn_base_ant"],
                        ],
                    ),
                ],
            ),
        )

    bloco_divisao_sobra = ft.Container(
        padding=pad(h=12, v=11),
        bgcolor=T.BG,
        border_radius=10,
        border=borda(color=T.cor_com_opacidade(COR_INVESTIMENTO, 0.31)),
        content=ft.Column(
            spacing=6,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        txt_sobra_modal,
                        txt_pct_guardar,
                    ],
                ),
                slider_guardar,
                row_chips_guardar,
                ft.Divider(color=T.BORDER, height=8),
                ft.Row(spacing=8, controls=[
                    ft.Container(width=9, height=9, bgcolor=linhas_ctrl[6]["pote"].cor, border_radius=5),
                    linhas_ctrl[6]["nome"],
                    linhas_ctrl[6]["txt_pct"],
                ]),
                linhas_ctrl[6]["preview"],
                ft.Row(spacing=8, controls=[
                    ft.Container(width=9, height=9, bgcolor=linhas_ctrl[4]["pote"].cor, border_radius=5),
                    linhas_ctrl[4]["nome"],
                    linhas_ctrl[4]["txt_pct"],
                ]),
                linhas_ctrl[4]["preview"],
            ],
        ),
    )

    card_donut = ft.Container(
        col={"xs": 12, "md": 5}, padding=pad(all_=16), bgcolor=T.SURFACE, border_radius=14, border=borda(),
        content=ft.Column(spacing=12, controls=[
            ft.Text("Distribuição Resultante", size=14.5, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
            ft.Container(
                height=220,
                content=ft.Stack(alignment=ft.Alignment(0, 0), controls=[
                    donut,
                    ft.Column(
                        alignment=ft.MainAxisAlignment.CENTER,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=0,
                        controls=[txt_centro_valor, txt_centro_sub],
                    ),
                ]),
            ),
            legenda,
            ft.OutlinedButton(
                content="Restaurar Modo Auto Padrão",
                on_click=_resetar_dinamico,
                style=ft.ButtonStyle(
                    color=T.TEXT_MUTED,
                    side=ft.BorderSide(1, T.BORDER),
                    shape=ft.RoundedRectangleBorder(radius=9),
                    padding=pad(h=14, v=12),
                ),
            ),
        ]),
    )

    card_controle = ft.Container(
        col={"xs": 12, "md": 7}, padding=pad(all_=16), bgcolor=T.SURFACE, border_radius=14, border=borda(),
        content=ft.Column(spacing=10, controls=[
            ft.Text("Modos Inteligentes por Pote", size=14.5, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
            _bloco_pote_auto(1),
            _bloco_dia_a_dia(),
            _bloco_pote_auto(3),
            _bloco_pote_auto(5),
            bloco_divisao_sobra,
            ft.Row(controls=[btn_salvar]),
        ]),
    )

    card_reflexo = ft.Container(
        padding=pad(all_=16), bgcolor=T.SURFACE, border_radius=14, border=borda(color=T.cor_com_opacidade(T.PRIMARY, 0.25)),
        content=ft.Column(spacing=8, controls=[
            ft.Row(spacing=8, controls=[
                ft.Icon(ft.Icons.SYNC_ALT_ROUNDED, size=17, color=T.PRIMARY),
                ft.Text("Espelho do Dashboard em tempo real", size=14.5, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
            ]),
            reflexo_col,
        ]),
    )

    conteudo = ft.Column(spacing=14, controls=[
        card_escopo_mes,
        card_renda,
        ft.ResponsiveRow(spacing=14, run_spacing=14, controls=[card_donut, card_controle]),
        card_reflexo,
    ])

    _atualizar_cabecalho_mes()
    _atualizar_info_renda()
    _atualizar_tela(montado=False)
    return conteudo
