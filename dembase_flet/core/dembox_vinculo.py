"""
Regras puras (sem I/O) do vinculo lancamento <-> DemBox.

- Trava anti-"Caixinha orfa": forma Caixinha exige DemBox (caixinha_id) valido.
- Classificacao da mudanca de vinculo (vincular / trocar / desvincular).
- Validacao da desvinculacao: exige forma de pagamento e conta/cartao reais.
"""
from __future__ import annotations

from typing import Optional, Tuple

VINCULAR = "vincular"
TROCAR = "trocar"
DESVINCULAR = "desvincular"

ESCOPO_SOMENTE_ESTE = "individual"
ESCOPO_ESTE_E_FUTUROS = "proximos"

MSG_ANTI_ORFAO = "Lançamento na forma Caixinha exige um DemBox vinculado."

_ROTULOS_ESCOPO = {
    ESCOPO_SOMENTE_ESTE: "Aplicar somente neste mês",
    ESCOPO_ESTE_E_FUTUROS: "Aplicar neste e em todos os meses futuros",
}


def _norm(texto: Optional[str]) -> str:
    return str(texto or "").strip().lower()


def eh_forma_caixinha(forma: Optional[str]) -> bool:
    return "caixinha" in _norm(forma)


def eh_provisionamento(subtipo: Optional[str]) -> bool:
    return _norm(subtipo) == "provisionamento"


def validar_anti_orfao(dados: dict) -> None:
    """Levanta ValueError se o payload for 'Caixinha' sem DemBox vinculado."""
    if not isinstance(dados, dict):
        return
    if eh_provisionamento(dados.get("subtipo")):
        return
    if eh_forma_caixinha(dados.get("forma_movimentacao")) and not str(dados.get("caixinha_id") or "").strip():
        raise ValueError(MSG_ANTI_ORFAO)


def classificar_mudanca_vinculo(original: Optional[str], novo: Optional[str]) -> Optional[str]:
    """Retorna VINCULAR/TROCAR/DESVINCULAR ou None quando o vinculo nao mudou."""
    o = str(original or "").strip() or None
    n = str(novo or "").strip() or None
    if o == n:
        return None
    if o is None:
        return VINCULAR
    if n is None:
        return DESVINCULAR
    return TROCAR


def validar_desvinculo(
    forma: Optional[str], conta_id: Optional[str], cartao_id: Optional[str]
) -> Tuple[bool, Optional[str]]:
    """Ao desvincular, a despesa volta a ser comum: exige forma real e conta/cartao de origem."""
    if not _norm(forma) or eh_forma_caixinha(forma):
        return False, "Escolha a forma de pagamento (Pix, Débito, Dinheiro ou Crédito)."
    if "cr" in _norm(forma) and "dito" in _norm(forma):
        if not str(cartao_id or "").strip():
            return False, "Selecione o cartão de crédito de origem."
        return True, None
    if not str(conta_id or "").strip():
        return False, "Selecione a conta bancária de origem."
    return True, None


def exige_confirmacao_escopo(eh_serie: bool, mudanca: Optional[str]) -> bool:
    """Mudanca de vinculo em recorrente sempre pede escopo explicito."""
    return bool(eh_serie and mudanca)


def rotulo_escopo(escopo: str) -> str:
    return _ROTULOS_ESCOPO.get(escopo, escopo)
