"""
=============================================================================
DemBase v3 — services/relatorios_export_service.py
Exportação de Relatórios & Auditoria em CSV (UTF-8 com BOM) e PDF 1.4 nativo
(zero dependências externas — compatível com Excel PT-BR e leitores PDF padrão).
=============================================================================
"""
from __future__ import annotations

import csv
import io
import math
import os
import re
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

from core import security as _sec
from core.relatorios_engine import (
    RelatoriosFilterState,
    calcular_metricas_recorte,
    data_competencia_item,
    eh_movimento_interno_dembox,
    eh_transferencia,
    normalizar_texto_busca,
)

# =============================================================================
# HELPERS DE FORMATAÇÃO BRASILEIRA
# =============================================================================
def _to_float(valor: Any) -> float:
    if isinstance(valor, bool):
        return 0.0
    try:
        num = float(valor or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return num if math.isfinite(num) else 0.0


def _to_int(valor: Any, default: int = 0) -> int:
    if isinstance(valor, bool) or valor is None:
        return default
    try:
        num = float(valor)
        if not math.isfinite(num):
            return default
        return int(num)
    except (TypeError, ValueError):
        return default


def _formatar_moeda_br(valor: float, *, com_sinal: bool = False) -> str:
    v = round(_to_float(valor), 2)
    abs_v = abs(v)
    inteiro, dec = f"{abs_v:.2f}".split(".")
    inteiro_fmt = f"{int(inteiro):,}".replace(",", ".")
    if v < 0:
        return f"-R$ {inteiro_fmt},{dec}"
    if com_sinal and v > 0:
        return f"+R$ {inteiro_fmt},{dec}"
    return f"R$ {inteiro_fmt},{dec}"


def _formatar_valor_item_br(item: dict) -> str:
    val = abs(round(_to_float(item.get("valor")), 2))
    if eh_transferencia(item) or eh_movimento_interno_dembox(item):
        return _formatar_moeda_br(val, com_sinal=False)
    tipo_n = normalizar_texto_busca(item.get("tipo"))
    if tipo_n.startswith("rec") or tipo_n == "entrada":
        return _formatar_moeda_br(val, com_sinal=True)
    if tipo_n.startswith("desp") or tipo_n == "saida":
        return _formatar_moeda_br(-val, com_sinal=False)
    return _formatar_moeda_br(val, com_sinal=False)


def _formatar_data_item_br(item: dict) -> str:
    dt = data_competencia_item(item)
    if dt is not None:
        return dt.strftime("%d/%m/%Y")
    raw = str(item.get("data") or item.get("data_vencimento") or "")[:10]
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        return f"{raw[8:10]}/{raw[5:7]}/{raw[0:4]}"
    return raw or "-"


def _rotulo_conta_cartao(item: dict) -> str:
    cartao = str(item.get("cartao_nome") or "").strip()
    if cartao:
        return cartao
    conta = str(item.get("conta_nome") or "").strip()
    destino = str(item.get("destino_nome") or "").strip()
    if eh_transferencia(item) and conta and destino:
        return f"{conta} -> {destino}"
    if conta:
        return conta
    caixinha = str(item.get("caixinha_nome") or "").strip()
    if caixinha:
        return f"DemBox: {caixinha}"
    forma = str(item.get("forma_movimentacao") or "").strip()
    return forma or "-"


def _rotulo_pote(item: dict) -> str:
    pote = str(item.get("pote_nome") or "").strip()
    if pote:
        return pote
    if eh_transferencia(item):
        return "Transferência"
    if eh_movimento_interno_dembox(item):
        return "DemBox (Interno)"
    tipo_n = normalizar_texto_busca(item.get("tipo"))
    if tipo_n.startswith("rec") or tipo_n == "entrada":
        return "Entrada"
    return "-"


def _rotulo_tipo(item: dict) -> str:
    if eh_transferencia(item):
        return "Transferência"
    if eh_movimento_interno_dembox(item):
        return "DemBox"
    if item.get("is_emprestimo"):
        return "Empréstimo"
    if item.get("is_reembolso"):
        return "Reembolso"
    raw = str(item.get("tipo") or "").strip()
    return raw or "-"


def _resumo_filtros_ativos(state: RelatoriosFilterState) -> str:
    partes: list[str] = [
        f"Período: {state.data_inicio.strftime('%d/%m/%Y')} a {state.data_fim.strftime('%d/%m/%Y')}"
    ]
    if state.preset_ativo:
        mapa_preset = {
            "receitas": "Só Receitas",
            "despesas": "Só Despesas",
            "pendentes": "Pendentes",
            "maiores_gastos": "Maiores Gastos",
        }
        partes.append(f"Atalho: {mapa_preset.get(state.preset_ativo, state.preset_ativo)}")
    elif state.tipo:
        partes.append(f"Tipo: {state.tipo.capitalize()}")
    if state.status != "todos":
        partes.append(f"Status: {state.status.capitalize()}")
    if state.conta_cartao_id:
        partes.append(f"Conta/Cartão filtrado")
    if state.categoria_nome_filtro:
        partes.append(f"Categoria: {state.categoria_nome_filtro}")
    elif state.categoria_id:
        partes.append("Categoria filtrada")
    if state.pote_id:
        partes.append("Pote filtrado")
    if state.busca_texto.strip():
        partes.append(f"Busca: \"{state.busca_texto.strip()}\"")
    if state.incluir_transferencias_demboxes:
        partes.append("Inclui Transferências/DemBoxes")
    return " | ".join(partes)


# =============================================================================
# EXPORTAÇÃO CSV (UTF-8 COM BOM, SEPARADOR ';')
# =============================================================================
CSV_COLUNAS = (
    "Data",
    "Descrição",
    "Categoria",
    "Subcategoria",
    "Conta/Cartão",
    "Pote",
    "Tipo",
    "Status",
    "Valor",
)


def gerar_csv_relatorio(
    lancamentos: list[dict],
    state: RelatoriosFilterState,
    metricas: Optional[dict] = None,
) -> bytes:
    """
    Gera CSV do extrato filtrado em UTF-8 com BOM (`utf-8-sig`) e delimitador `;`
    para abertura direta sem perda de acentuação no Excel em Português (BR).
    """
    _ = state, metricas
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=";", quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow(CSV_COLUNAS)

    for item in lancamentos or []:
        if not isinstance(item, dict):
            continue
        desc = str(item.get("descricao") or item.get("categoria_nome") or "-").strip()
        tp_val = _to_int(item.get("total_parcelas"), 0)
        if tp_val > 1:
            pa = _to_int(item.get("parcela_atual"), 1)
            sufixo = f"({pa}/{tp_val})"
            if sufixo not in desc:
                desc = f"{desc} {sufixo}"

        cat = str(item.get("categoria_nome") or "Sem Categoria").strip()
        subcat = str(item.get("subcategoria_nome") or "").strip()
        conta_cartao = _rotulo_conta_cartao(item)
        pote = _rotulo_pote(item)
        tipo = _rotulo_tipo(item)
        status = str(item.get("status") or "Pendente").strip()
        valor_fmt = _formatar_valor_item_br(item)

        writer.writerow(
            [
                _sec.sanitizar_celula_csv(_formatar_data_item_br(item)),
                _sec.sanitizar_celula_csv(desc),
                _sec.sanitizar_celula_csv(cat),
                _sec.sanitizar_celula_csv(subcat),
                _sec.sanitizar_celula_csv(conta_cartao),
                _sec.sanitizar_celula_csv(pote),
                _sec.sanitizar_celula_csv(tipo),
                _sec.sanitizar_celula_csv(status),
                valor_fmt,
            ]
        )

    return buf.getvalue().encode("utf-8-sig")


# =============================================================================
# EXPORTAÇÃO PDF 1.4 PURO (ZERO DEPENDÊNCIAS EXTERNAS)
# =============================================================================
_A4_W = 595.28
_A4_H = 841.89
_MARGIN_X = 34.0
_CONTENT_W = _A4_W - 2 * _MARGIN_X


def _sanitizar_cp1252(texto: Any) -> str:
    s = str(texto if texto is not None else "")
    s = s.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    # Substituições amigáveis fora do CP1252 (ex.: emojis/setas unicode)
    s = s.replace("→", "->").replace("↓", "v").replace("↑", "^").replace("•", "-")
    # Codifica e decodifica em cp1252 substituindo qualquer caractere incompatível por '?'
    return s.encode("cp1252", errors="replace").decode("cp1252")


def _pdf_literal(texto: Any) -> bytes:
    """Converte string em literal PDF `(...)` codificado em WinAnsi (cp1252)."""
    limpo = _sanitizar_cp1252(texto)
    raw = limpo.encode("cp1252", errors="replace")
    out = bytearray(b"(")
    for b in raw:
        if b in (0x28, 0x29, 0x5C):  # '(', ')', '\'
            out.append(0x5C)
        out.append(b)
    out.append(0x29)
    return bytes(out)


def _truncar_texto(texto: str, max_chars: int) -> str:
    s = " ".join(str(texto or "").split())
    if len(s) <= max_chars:
        return s
    if max_chars <= 3:
        return s[:max_chars]
    return s[: max_chars - 3].rstrip() + "..."


def _largura_aprox_pt(texto: str, font_size: float) -> float:
    """Estimativa conservadora de largura de texto Helvetica para alinhamento à direita."""
    estreitos = set(" iljtfrI.,:;|!1'")
    largos = set("MWmw@#%&QGOD")
    total = 0.0
    for ch in texto:
        if ch in estreitos:
            total += 0.30
        elif ch in largos:
            total += 0.72
        elif ch.isupper():
            total += 0.62
        else:
            total += 0.50
    return total * font_size


class _PdfPageCanvas:
    """Construtor mínimo de stream de conteúdo PDF 1.4."""

    def __init__(self) -> None:
        self._ops: list[bytes] = []

    def rect_fill(self, x: float, y: float, w: float, h: float, rgb: tuple[float, float, float]) -> None:
        r, g, b = rgb
        self._ops.append(f"{r:.3f} {g:.3f} {b:.3f} rg {x:.2f} {y:.2f} {w:.2f} {h:.2f} re f\n".encode("ascii"))

    def rect_stroke(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        rgb: tuple[float, float, float],
        line_width: float = 0.6,
    ) -> None:
        r, g, b = rgb
        self._ops.append(
            f"{line_width:.2f} w {r:.3f} {g:.3f} {b:.3f} RG {x:.2f} {y:.2f} {w:.2f} {h:.2f} re S\n".encode("ascii")
        )

    def line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        rgb: tuple[float, float, float],
        line_width: float = 0.5,
    ) -> None:
        r, g, b = rgb
        self._ops.append(
            f"{line_width:.2f} w {r:.3f} {g:.3f} {b:.3f} RG {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S\n".encode("ascii")
        )

    def text(
        self,
        x: float,
        y: float,
        texto: str,
        *,
        font: str = "F1",
        size: float = 9.0,
        rgb: tuple[float, float, float] = (0.06, 0.09, 0.16),
    ) -> None:
        r, g, b = rgb
        lit = _pdf_literal(texto)
        self._ops.append(
            b"BT "
            + f"/{font} {size:.2f} Tf {r:.3f} {g:.3f} {b:.3f} rg 1 0 0 1 {x:.2f} {y:.2f} Tm ".encode("ascii")
            + lit
            + b" Tj ET\n"
        )

    def text_right(
        self,
        x_right: float,
        y: float,
        texto: str,
        *,
        font: str = "F1",
        size: float = 9.0,
        rgb: tuple[float, float, float] = (0.06, 0.09, 0.16),
    ) -> None:
        w = _largura_aprox_pt(_sanitizar_cp1252(texto), size)
        self.text(max(_MARGIN_X, x_right - w), y, texto, font=font, size=size, rgb=rgb)

    def build(self) -> bytes:
        return b"".join(self._ops)


def _montar_documento_pdf(streams_paginas: list[bytes]) -> bytes:
    """Empacota streams de páginas em um arquivo PDF 1.4 válido com tabela xref exata."""
    # Objetos fixos:
    # 1: Catalog
    # 2: Pages
    # 3: Font F1 (Helvetica / WinAnsiEncoding)
    # 4: Font F2 (Helvetica-Bold / WinAnsiEncoding)
    # A partir do 5: pares (Page obj, Content stream obj)
    objetos: dict[int, bytes] = {}
    objetos[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    objetos[4] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"

    page_ids: list[int] = []
    next_id = 5
    for stream in streams_paginas:
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_ids.append(page_id)

        objetos[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_A4_W:.2f} {_A4_H:.2f}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("ascii")
        objetos[content_id] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream"
        )

    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objetos[2] = f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_ids)} >>".encode("ascii")
    objetos[1] = b"<< /Type /Catalog /Pages 2 0 R >>"

    total_objs = next_id - 1
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}

    for obj_id in range(1, total_objs + 1):
        offsets[obj_id] = len(out)
        out.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        out.extend(objetos[obj_id])
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {total_objs + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for obj_id in range(1, total_objs + 1):
        out.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))

    out.extend(
        (
            f"trailer\n<< /Size {total_objs + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


def gerar_pdf_relatorio(
    lancamentos: list[dict],
    state: RelatoriosFilterState,
    metricas: Optional[dict] = None,
    titulo: str = "Relatórios & Auditoria",
) -> bytes:
    """
    Gera PDF 1.4 tabular multi-página com cabeçalho institucional DemBase,
    resumo de filtros ativos, faixa de 4 KPIs e tabela do extrato filtrado.
    """
    m = metricas if isinstance(metricas, dict) else calcular_metricas_recorte(
        lancamentos, incluir_transferencias_demboxes=state.incluir_transferencias_demboxes
    )
    itens = [it for it in (lancamentos or []) if isinstance(it, dict)]

    # Paleta RGB (0..1)
    cor_header = (0.016, 0.471, 0.341)      # #047857
    cor_branco = (1.0, 1.0, 1.0)
    cor_texto = (0.059, 0.090, 0.165)       # #0F172A
    cor_muted = (0.392, 0.455, 0.545)       # #64748B
    cor_borda = (0.886, 0.910, 0.941)       # #E2E8F0
    cor_subtle = (0.973, 0.980, 0.988)      # #F8FAFC
    cor_verde = (0.016, 0.471, 0.341)       # #047857
    cor_vermelho = (0.725, 0.110, 0.110)    # #B91C1C
    cor_ambar = (0.706, 0.325, 0.035)       # #B45309

    # Colunas da tabela (largura total = 527.28pt)
    # Data(52) | Descrição(156) | Categoria(84) | Conta/Cartão(76) | Pote(62) | Status(42) | Valor(55.28)
    cols = [
        ("Data", _MARGIN_X, 52.0, False),
        ("Descrição", _MARGIN_X + 52.0, 154.0, False),
        ("Categoria", _MARGIN_X + 206.0, 84.0, False),
        ("Conta/Cartão", _MARGIN_X + 290.0, 76.0, False),
        ("Pote", _MARGIN_X + 366.0, 62.0, False),
        ("Status", _MARGIN_X + 428.0, 40.0, False),
        ("Valor", _MARGIN_X + 468.0, _CONTENT_W - 468.0, True),
    ]

    row_h = 18.0
    bottom_limit = 46.0
    gerado_em = datetime.now().strftime("%d/%m/%Y %H:%M")
    periodo_txt = f"{state.data_inicio.strftime('%d/%m/%Y')} a {state.data_fim.strftime('%d/%m/%Y')}"
    filtros_txt = _resumo_filtros_ativos(state)

    def _desenhar_cabecalho_tabela(cv: _PdfPageCanvas, y_top: float) -> float:
        h_hdr = 20.0
        cv.rect_fill(_MARGIN_X, y_top - h_hdr, _CONTENT_W, h_hdr, cor_subtle)
        cv.rect_stroke(_MARGIN_X, y_top - h_hdr, _CONTENT_W, h_hdr, cor_borda, 0.6)
        for label, cx, cw, alinhado_dir in cols:
            if alinhado_dir:
                cv.text_right(cx + cw - 4.0, y_top - 13.5, label, font="F2", size=7.8, rgb=cor_muted)
            else:
                cv.text(cx + 4.0, y_top - 13.5, label, font="F2", size=7.8, rgb=cor_muted)
        return y_top - h_hdr

    def _iniciar_pagina(eh_primeira: bool) -> tuple[_PdfPageCanvas, float]:
        cv = _PdfPageCanvas()
        if eh_primeira:
            # Faixa de cabeçalho principal
            banner_h = 52.0
            banner_y = _A4_H - 28.0 - banner_h
            cv.rect_fill(_MARGIN_X, banner_y, _CONTENT_W, banner_h, cor_header)
            cv.text(_MARGIN_X + 14.0, banner_y + 30.0, f"DemBase - {titulo}", font="F2", size=14.0, rgb=cor_branco)
            cv.text(
                _MARGIN_X + 14.0,
                banner_y + 13.0,
                f"Período: {periodo_txt}",
                font="F1",
                size=8.8,
                rgb=(0.82, 0.98, 0.90),
            )
            cv.text_right(
                _MARGIN_X + _CONTENT_W - 14.0,
                banner_y + 13.0,
                f"Gerado em {gerado_em}",
                font="F1",
                size=8.0,
                rgb=(0.82, 0.98, 0.90),
            )

            # Resumo dos filtros ativos
            y_cur = banner_y - 14.0
            cv.text(
                _MARGIN_X,
                y_cur,
                _truncar_texto(filtros_txt, 118),
                font="F1",
                size=7.8,
                rgb=cor_muted,
            )

            # 4 KPI boxes
            y_cur -= 10.0
            kpi_h = 40.0
            kpi_gap = 8.0
            kpi_w = (_CONTENT_W - 3 * kpi_gap) / 4.0
            saldo_val = _to_float(m.get("saldo_recorte"))
            cor_saldo = cor_verde if saldo_val > 0 else (cor_vermelho if saldo_val < 0 else cor_muted)

            kpis = [
                ("Lançamentos Filtrados", str(_to_int(m.get("quantidade"), len(itens))), cor_texto),
                ("Total Entradas", _formatar_moeda_br(_to_float(m.get("total_entradas")), com_sinal=True), cor_verde),
                ("Total Saídas", _formatar_moeda_br(-abs(_to_float(m.get("total_saidas")))), cor_vermelho),
                ("Saldo do Recorte", _formatar_moeda_br(saldo_val, com_sinal=True), cor_saldo),
            ]
            for idx, (k_lbl, k_val, k_cor) in enumerate(kpis):
                kx = _MARGIN_X + idx * (kpi_w + kpi_gap)
                ky = y_cur - kpi_h
                cv.rect_fill(kx, ky, kpi_w, kpi_h, cor_subtle if idx < 3 else cor_branco)
                borda_cor = k_cor if idx == 3 else cor_borda
                cv.rect_stroke(kx, ky, kpi_w, kpi_h, borda_cor, 0.8 if idx == 3 else 0.6)
                cv.text(kx + 8.0, ky + 26.0, k_lbl, font="F1", size=7.5, rgb=cor_muted)
                cv.text(kx + 8.0, ky + 10.0, k_val, font="F2", size=10.5, rgb=k_cor)

            y_table = y_cur - kpi_h - 14.0
            y_next = _desenhar_cabecalho_tabela(cv, y_table)
            return cv, y_next

        # Páginas seguintes: cabeçalho compacto + cabeçalho de tabela
        y_top = _A4_H - 36.0
        cv.text(_MARGIN_X, y_top, f"DemBase - {titulo} ({periodo_txt})", font="F2", size=9.5, rgb=cor_header)
        cv.line(_MARGIN_X, y_top - 5.0, _MARGIN_X + _CONTENT_W, y_top - 5.0, cor_borda, 0.6)
        y_next = _desenhar_cabecalho_tabela(cv, y_top - 12.0)
        return cv, y_next

    paginas: list[_PdfPageCanvas] = []
    cv_atual, y_cursor = _iniciar_pagina(eh_primeira=True)
    paginas.append(cv_atual)

    if not itens:
        cv_atual.text(
            _MARGIN_X + 10.0,
            y_cursor - 20.0,
            "Nenhum lançamento encontrado para os filtros aplicados.",
            font="F1",
            size=9.5,
            rgb=cor_muted,
        )
    else:
        for idx_row, item in enumerate(itens):
            if y_cursor - row_h < bottom_limit:
                cv_atual, y_cursor = _iniciar_pagina(eh_primeira=False)
                paginas.append(cv_atual)

            row_bottom = y_cursor - row_h
            if idx_row % 2 == 1:
                cv_atual.rect_fill(_MARGIN_X, row_bottom, _CONTENT_W, row_h, cor_subtle)
            cv_atual.line(_MARGIN_X, row_bottom, _MARGIN_X + _CONTENT_W, row_bottom, cor_borda, 0.4)

            dt_txt = _formatar_data_item_br(item)
            desc = str(item.get("descricao") or item.get("categoria_nome") or "-").strip()
            tp_pdf = _to_int(item.get("total_parcelas"), 0)
            if tp_pdf > 1:
                pa = _to_int(item.get("parcela_atual"), 1)
                sufixo = f"({pa}/{tp_pdf})"
                if sufixo not in desc:
                    desc = f"{desc} {sufixo}"
            cat_txt = str(item.get("categoria_nome") or "Sem Categoria").strip()
            conta_txt = _rotulo_conta_cartao(item)
            pote_txt = _rotulo_pote(item)
            status_txt = str(item.get("status") or "Pendente").strip()
            val_txt = _formatar_valor_item_br(item)

            if eh_transferencia(item) or eh_movimento_interno_dembox(item):
                cor_val = cor_muted
            elif val_txt.startswith("+"):
                cor_val = cor_verde
            elif val_txt.startswith("-"):
                cor_val = cor_vermelho
            else:
                cor_val = cor_texto

            cor_status = cor_verde if normalizar_texto_busca(status_txt) == "pago" else cor_ambar
            y_txt = row_bottom + 5.8

            cv_atual.text(cols[0][1] + 4.0, y_txt, dt_txt, font="F1", size=7.8, rgb=cor_muted)
            cv_atual.text(cols[1][1] + 4.0, y_txt, _truncar_texto(desc, 34), font="F1", size=8.0, rgb=cor_texto)
            cv_atual.text(cols[2][1] + 4.0, y_txt, _truncar_texto(cat_txt, 17), font="F1", size=7.8, rgb=cor_muted)
            cv_atual.text(cols[3][1] + 4.0, y_txt, _truncar_texto(conta_txt, 16), font="F1", size=7.8, rgb=cor_texto)
            cv_atual.text(cols[4][1] + 4.0, y_txt, _truncar_texto(pote_txt, 13), font="F1", size=7.6, rgb=cor_muted)
            cv_atual.text(cols[5][1] + 4.0, y_txt, _truncar_texto(status_txt, 9), font="F2", size=7.5, rgb=cor_status)
            cv_atual.text_right(
                cols[6][1] + cols[6][2] - 4.0,
                y_txt,
                val_txt,
                font="F2",
                size=8.0,
                rgb=cor_val,
            )
            y_cursor = row_bottom

    total_pags = len(paginas)
    streams: list[bytes] = []
    for num_pag, cv in enumerate(paginas, start=1):
        cv.line(_MARGIN_X, 34.0, _MARGIN_X + _CONTENT_W, 34.0, cor_borda, 0.5)
        cv.text(
            _MARGIN_X,
            22.0,
            f"DemBase - {titulo}",
            font="F1",
            size=7.5,
            rgb=cor_muted,
        )
        cv.text_right(
            _MARGIN_X + _CONTENT_W,
            22.0,
            f"Página {num_pag} de {total_pags}",
            font="F1",
            size=7.5,
            rgb=cor_muted,
        )
        streams.append(cv.build())

    return _montar_documento_pdf(streams)


# =============================================================================
# NOMEAÇÃO E GRAVAÇÃO SEGURA DE ARQUIVOS EXPORTADOS
# =============================================================================
def nome_arquivo_exportacao(state: RelatoriosFilterState, extensao: str) -> str:
    """Gera nome de arquivo seguro e descritivo para o recorte exportado."""
    ext = re.sub(r"[^a-z0-9]", "", str(extensao or "csv").strip().lower().lstrip("."))
    if not ext:
        ext = "csv"

    partes = ["dembase_relatorio"]
    if state.preset_ativo:
        partes.append(re.sub(r"[^a-z0-9_-]", "", state.preset_ativo.lower()))
    elif state.tipo:
        partes.append(re.sub(r"[^a-z0-9_-]", "", state.tipo.lower()))
    elif state.view_mode != "extrato_geral":
        partes.append(re.sub(r"[^a-z0-9_-]", "", state.view_mode.lower()))

    partes.append(state.data_inicio.isoformat())
    partes.append("a")
    partes.append(state.data_fim.isoformat())
    return f"{'_'.join(p for p in partes if p)}.{ext}"


def salvar_arquivo_exportacao(
    conteudo: bytes,
    nome_arquivo: str,
    diretorio: Optional[str] = None,
) -> str:
    """
    Salva os bytes exportados no diretório informado (ou pasta Downloads/temp padrão)
    e retorna o caminho absoluto do arquivo gravado.
    Em modo Web, bloqueia escrita no disco do servidor (download ocorre via navegador).
    """
    if _sec.eh_modo_web():
        raise PermissionError(
            "Exportação direta em disco não permitida no modo Web. Utilize o download pelo navegador."
        )

    nome_bruto = str(nome_arquivo if nome_arquivo is not None else "").strip()
    if not nome_bruto or nome_bruto in (".", ".."):
        raise ValueError("Nome de arquivo de exportação inválido.")

    if diretorio:
        base_dir = Path(diretorio)
    else:
        downloads = Path.home() / "Downloads"
        base_dir = downloads if downloads.exists() and downloads.is_dir() else Path(tempfile.gettempdir())

    base_dir.mkdir(parents=True, exist_ok=True)
    base_resolvido = base_dir.resolve()

    # Sanitiza basename contra path traversal e nomes especiais
    nome_base = os.path.basename(nome_bruto).strip()
    if not nome_base or nome_base in (".", ".."):
        raise ValueError("Nome de arquivo de exportação inválido.")
    nome_seguro = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nome_base).strip()
    if not nome_seguro or nome_seguro in (".", ".."):
        raise ValueError("Nome de arquivo de exportação inválido.")

    destino = (base_resolvido / nome_seguro).resolve()
    if destino.parent != base_resolvido or destino == base_resolvido:
        raise ValueError("Caminho de arquivo fora do diretório permitido.")

    destino.write_bytes(conteudo)
    return str(destino)
