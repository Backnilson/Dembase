"""
=============================================================================
DemBase v3 — services/voice_ai/base.py
Contratos, dataclasses e exceções da engine desacoplada de Voz/IA.
Zero dependências de Flet ou de provedor específico.
=============================================================================
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol, runtime_checkable


class VoiceAIError(Exception):
    """Erro amigável para falhas da engine de Voz/IA (rede, cota, chave, áudio)."""

    def __init__(self, message: str, *, codigo: str = "erro_voz") -> None:
        super().__init__(message)
        self.message = message
        self.codigo = codigo


@dataclass
class VoiceUserContext:
    """Contexto real do usuário usado para grounding e anti-alucinação."""

    contas: list[dict[str, Any]] = field(default_factory=list)
    cartoes: list[dict[str, Any]] = field(default_factory=list)
    categorias: list[dict[str, Any]] = field(default_factory=list)
    subcategorias: list[dict[str, Any]] = field(default_factory=list)
    potes: list[dict[str, Any]] = field(default_factory=list)
    caixinhas: list[dict[str, Any]] = field(default_factory=list)
    membros: list[dict[str, Any]] = field(default_factory=list)
    perfis_trabalho: list[dict[str, Any]] = field(default_factory=list)
    fontes_trabalho: list[dict[str, Any]] = field(default_factory=list)
    historico_recente: list[dict[str, Any]] = field(default_factory=list)
    data_referencia: str = field(default_factory=lambda: date.today().isoformat())


@dataclass
class VoiceParseResult:
    """Resultado validado e normalizado de um comando de voz ou texto."""

    transcricao: str
    dados_estruturados: dict[str, Any]
    campos_faltantes: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    completo: bool = False
    provedor: str = "gemini"


@dataclass
class VoiceBatchParseResult:
    """Resultado validado em lote (1 ou múltiplos lançamentos) de um comando de voz ou texto."""

    transcricao: str
    itens: list[VoiceParseResult] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    provedor: str = "gemini"
    latencia_ms: int = 0


@runtime_checkable
class VoiceProvider(Protocol):
    """Interface plugável para provedores de transcrição e extração estruturada."""

    nome: str

    def transcrever_e_extrair_audio(
        self,
        audio_bytes: bytes,
        mime_type: str,
        contexto: VoiceUserContext,
    ) -> dict[str, Any]:
        """Transcreve o áudio em memória e retorna dicionário bruto extraído."""
        ...

    def extrair_texto(
        self,
        texto: str,
        contexto: VoiceUserContext,
    ) -> dict[str, Any]:
        """Extrai lançamento estruturado a partir de texto já transcrito/digitado."""
        ...
