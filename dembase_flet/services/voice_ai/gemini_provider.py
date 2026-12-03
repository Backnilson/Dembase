"""
=============================================================================
DemBase v3 — services/voice_ai/gemini_provider.py
Provedor Gemini (google-genai) para transcrição e extração estruturada
de lançamentos financeiros a partir de áudio ou texto.
=============================================================================
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Optional

from services.voice_ai.base import VoiceAIError, VoiceUserContext

try:
    from dotenv import load_dotenv as _load_dotenv

    _load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
    _load_dotenv(override=False)
except Exception:
    pass

_MODELO_PADRAO = "gemini-2.5-flash"
_MODELOS_FALLBACK = ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-flash-latest", "gemini-2.0-flash")
_TERMOS_MODELO_NAO_GERAL = ("image", "omni", "tts", "embedding", "robotics", "computer-use", "audio-dialog")


def _normalizar_mime_audio(mime_type: Optional[str]) -> str:
    """Normaliza MIME types de navegadores mobile (ex: 'audio/webm;codecs=opus' -> 'audio/webm')."""
    bruto = str(mime_type or "").strip().lower()
    if not bruto:
        return "audio/wav"
    base = bruto.split(";", 1)[0].strip()
    return base or "audio/wav"


def _sanitizar_detalhe_erro(exc: Exception, limite: int = 140) -> str:
    """Remove possíveis segredos/chaves de uma mensagem de erro para exibição segura."""
    texto = str(exc or "").replace("\r", " ").replace("\n", " ").strip()
    texto = re.sub(r"AIza[0-9A-Za-z\-_]{10,}", "[CHAVE_OCULTA]", texto)
    texto = re.sub(r"(?i)(api[_-]?key\s*[=:]\s*)[^\s,;\"']+", r"\1[OCULTA]", texto)
    texto = re.sub(r"\s+", " ", texto).strip()
    if len(texto) > limite:
        texto = texto[: limite - 1].rstrip() + "…"
    return texto


def _resumir_contexto_para_prompt(contexto: VoiceUserContext) -> dict[str, Any]:
    """Compacta o contexto real do usuário para envio seguro no prompt (grounding)."""
    return {
        "data_referencia": contexto.data_referencia,
        "contas": [
            {"id": str(c.get("id")), "nome": c.get("nome")}
            for c in (contexto.contas or [])
            if isinstance(c, dict) and c.get("id")
        ],
        "cartoes": [
            {"id": str(c.get("id")), "nome": c.get("nome")}
            for c in (contexto.cartoes or [])
            if isinstance(c, dict) and c.get("id")
        ],
        "categorias": [
            {
                "id": str(c.get("id")),
                "nome": c.get("nome"),
                "tipo": c.get("tipo"),
            }
            for c in (contexto.categorias or [])
            if isinstance(c, dict) and c.get("id")
        ],
        "subcategorias": [
            {
                "id": str(s.get("id")),
                "nome": s.get("nome"),
                "categoria_id": str(s.get("categoria_id")) if s.get("categoria_id") else None,
            }
            for s in (contexto.subcategorias or [])
            if isinstance(s, dict) and s.get("id")
        ],
        "potes": [
            {
                "id": str(p.get("id")),
                "nome": p.get("nome"),
                "posicao": int(p.get("posicao") or 0),
            }
            for p in (contexto.potes or [])
            if isinstance(p, dict) and p.get("id")
        ],
        "caixinhas_dembox": [
            {
                "id": str(cx.get("id")),
                "nome": cx.get("nome"),
                "pote_id": str(cx.get("pote_id")) if cx.get("pote_id") else None,
                "categoria_id": str(cx.get("categoria_id")) if cx.get("categoria_id") else None,
            }
            for cx in (contexto.caixinhas or [])
            if isinstance(cx, dict) and cx.get("id")
        ],
        "membros": [
            {"id": str(m.get("id")), "nome": m.get("nome")}
            for m in (contexto.membros or [])
            if isinstance(m, dict) and m.get("id")
        ],
    }


def _construir_prompt(contexto: VoiceUserContext, *, modo_texto: Optional[str] = None) -> str:
    ctx_json = json.dumps(_resumir_contexto_para_prompt(contexto), ensure_ascii=False)
    bloco_entrada = (
        f'TEXTO DO USUÁRIO:\n"""{modo_texto}"""\n'
        if modo_texto is not None
        else "ENTRADA: Ouça o áudio anexado em português do Brasil, transcreva fielmente e extraia o lançamento."
    )
    return f"""Você é o assistente financeiro do DemBase. Sua tarefa é extrair UM ÚNICO lançamento financeiro em JSON estrito.

REGRAS OBRIGATÓRIAS:
1. ZERO ALUCINAÇÃO: Você SÓ pode preencher `conta_id`, `cartao_id`, `caixinha_id`, `categoria_id`, `subcategoria_id`, `pote_id` e `membro_id` usando UUIDs EXATOS presentes no JSON de CONTEXTO DO USUÁRIO abaixo. Se o usuário mencionar algo que não existe no contexto, ou não mencionar, retorne `null`. NUNCA invente UUIDs.
2. APENAS 1 LANÇAMENTO POR ÁUDIO/COMANDO: Se o usuário citar mais de um lançamento na mesma fala, extraia apenas o primeiro/principal, marque `"multiplos_lancamentos": true` e adicione um aviso amigável em `"avisos"` lembrando de gravar 1 lançamento por vez.
3. ÁUDIO INAUDÍVEL: Se o áudio estiver mudo, só ruído ou incompreensível, retorne `"inaudivel": true` e `"transcricao": ""`.
4. DATAS: Resolva expressões relativas ("hoje", "ontem", "anteontem", "dia 10") com base em `data_referencia` ({contexto.data_referencia}) no formato ISO `YYYY-MM-DD`. Se não citada, use `data_referencia`.
5. FORMAS DE MOVIMENTAÇÃO: Apenas `"Pix"`, `"Débito"`, `"Crédito"`, `"Dinheiro"`, `"Caixinha"` ou `null`.
   - Compras no cartão de crédito (à vista ou parceladas): `forma_movimentacao = "Crédito"`, preencha `cartao_id`, `total_parcelas` (>= 1) e `valor` sendo o VALOR TOTAL da compra (se o usuário disser "3 parcelas de 100", `total_parcelas = 3` e `valor = 300.0`).
   - Gastos usando DemBox/Caixinha: `forma_movimentacao = "Caixinha"` e preencha `caixinha_id`.
   - Receitas (salário, pix recebido, renda extra, reembolso): `tipo = "Receita"`, preencha `conta_id` e `categoria_id` (categoria do tipo Receita); deixe `pote_id`, `regra`, `cartao_id`, `caixinha_id` e `competencia_mes` como `null`.
6. POTE 6 (INVESTIMENTO / LIBERDADE): Identifique o Pote 6 SEMPRE pelo campo `"posicao": 6` no contexto (NUNCA pelo nome). Se o usuário mencionar "sobra do mês passado" ou "sobra do mês anterior", defina `"sobra_mes_anterior": true`.
7. DESCRIÇÃO: Curta, clara e natural em português (ex: "Almoço no restaurante", "Mercado", "Tênis parcelado").

CONTEXTO DO USUÁRIO (APENAS ESTES IDS SÃO VÁLIDOS):
{ctx_json}

{bloco_entrada}

Retorne APENAS um objeto JSON válido com exatamente estas chaves:
{{
  "inaudivel": false,
  "transcricao": "texto transcrito fielmente em português",
  "multiplos_lancamentos": false,
  "avisos": [],
  "tipo": "Despesa" | "Receita",
  "descricao": "string ou null",
  "valor": 0.0,
  "data": "YYYY-MM-DD",
  "forma_movimentacao": "Pix" | "Débito" | "Crédito" | "Dinheiro" | "Caixinha" | null,
  "conta_id": "uuid-ou-null",
  "cartao_id": "uuid-ou-null",
  "caixinha_id": "uuid-ou-null",
  "categoria_id": "uuid-ou-null",
  "subcategoria_id": "uuid-ou-null",
  "pote_id": "uuid-ou-null",
  "regra": "Essencial" | "Estilo de Vida" | "Investimento" | null,
  "membro_id": "uuid-ou-null",
  "total_parcelas": 1,
  "sobra_mes_anterior": false,
  "competencia_mes": "YYYY-MM-01 ou null",
  "status": "Pago" | "Pendente" | null
}}"""


def _extrair_json_resposta(texto: str) -> dict[str, Any]:
    limpo = (texto or "").strip()
    if limpo.startswith("```"):
        limpo = re.sub(r"^```(?:json)?\s*", "", limpo, flags=re.IGNORECASE)
        limpo = re.sub(r"\s*```$", "", limpo)
    try:
        parsed = json.loads(limpo)
    except json.JSONDecodeError as exc:
        # Tenta recuperar primeiro bloco JSON delimitado por { ... }
        m = re.search(r"\{.*\}", limpo, flags=re.DOTALL)
        if not m:
            raise VoiceAIError(
                "A IA retornou uma resposta inesperada. Tente gravar novamente.",
                codigo="resposta_invalida",
            ) from exc
        try:
            parsed = json.loads(m.group(0))
        except json.JSONDecodeError as exc2:
            raise VoiceAIError(
                "Não foi possível interpretar a resposta da IA. Tente novamente.",
                codigo="resposta_invalida",
            ) from exc2
    if not isinstance(parsed, dict):
        raise VoiceAIError(
            "A resposta da IA não está no formato esperado. Tente novamente.",
            codigo="resposta_invalida",
        )
    return parsed


def _eh_erro_modelo_indisponivel(exc: Exception) -> bool:
    """Retorna True apenas quando a API indica modelo inexistente/indisponível (404)."""
    msg = str(exc or "").lower()
    if any(
        k in msg
        for k in (
            "400",
            "401",
            "403",
            "api key",
            "api_key",
            "permission_denied",
            "unauthenticated",
            "invalid_argument",
            "bad request",
            "unsupported mime",
        )
    ):
        return False
    codigo = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if codigo == 404:
        return True
    return any(
        k in msg
        for k in ("404", "not_found", "not found", "is not found", "model_not_found")
    )


def _descobrir_modelos_flash(client: Any, ja_tentados: set[str]) -> list[str]:
    """Consulta a API Gemini para descobrir modelos Flash ativos compatíveis com generateContent."""
    try:
        modelos_api = list(client.models.list())
    except Exception as exc:
        print(
            f"[DemBase Voz] Falha ao listar modelos Gemini: "
            f"{type(exc).__name__}: {_sanitizar_detalhe_erro(exc, 200)}"
        )
        return []

    candidatos: list[str] = []
    for item in modelos_api:
        nome_bruto = str(getattr(item, "name", "") or "").strip()
        if not nome_bruto:
            continue
        nome = nome_bruto.removeprefix("models/")
        nome_lower = nome.lower()
        if "flash" not in nome_lower:
            continue
        if any(termo in nome_lower for termo in _TERMOS_MODELO_NAO_GERAL):
            continue
        acoes = getattr(item, "supported_actions", None) or getattr(item, "supported_generation_methods", None)
        if acoes is not None:
            acoes_lower = {str(a).lower() for a in acoes}
            if "generatecontent" not in acoes_lower and "generate_content" not in acoes_lower:
                continue
        if nome not in ja_tentados and nome not in candidatos:
            candidatos.append(nome)

    def _prioridade(n: str) -> tuple[int, str]:
        nl = n.lower()
        if "lite" not in nl and "preview" not in nl:
            return (0, nl)
        if "lite" in nl and "preview" not in nl:
            return (1, nl)
        return (2, nl)

    candidatos.sort(key=_prioridade)
    return candidatos


def _traduzir_erro_api(exc: Exception, *, modelo: str = "") -> VoiceAIError:
    msg = str(exc or "").lower()
    detalhe = _sanitizar_detalhe_erro(exc)
    if any(k in msg for k in ("429", "quota", "resource_exhausted", "rate limit")):
        return VoiceAIError(
            "Limite temporário da IA atingido. Aguarde alguns instantes e tente novamente.",
            codigo="cota_excedida",
        )
    if any(k in msg for k in ("401", "403", "api key", "api_key", "permission_denied", "unauthenticated")):
        return VoiceAIError(
            "Chave da IA (GEMINI_API_KEY) inválida ou sem permissão. Verifique as variáveis de ambiente do servidor.",
            codigo="chave_invalida",
        )
    if _eh_erro_modelo_indisponivel(exc):
        sufixo = f" ({modelo})" if modelo else ""
        return VoiceAIError(
            f"Modelo de IA configurado{sufixo} indisponível na API. Verifique GEMINI_VOICE_MODEL no servidor.",
            codigo="modelo_indisponivel",
        )
    if any(k in msg for k in ("400", "invalid_argument", "bad request", "unsupported mime", "unable to process input")):
        return VoiceAIError(
            f"O áudio enviado não pôde ser reconhecido pela IA ({detalhe or 'formato inválido'}). "
            "Tente gravar novamente falando mais perto do microfone.",
            codigo="audio_invalido",
        )
    if any(k in msg for k in ("500", "502", "503", "504", "unavailable", "overloaded", "internal error")):
        return VoiceAIError(
            "O serviço de IA está temporariamente instável. Tente novamente em alguns segundos.",
            codigo="servico_indisponivel",
        )
    if any(k in msg for k in ("timeout", "timed out", "connection", "network", "dns", "connecterror", "offline")):
        return VoiceAIError(
            "Sem conexão com o serviço de IA. Verifique sua internet e tente novamente.",
            codigo="erro_rede",
        )
    sufixo_diag = f" [{detalhe}]" if detalhe else ""
    return VoiceAIError(
        f"Não foi possível processar seu comando agora{sufixo_diag}. Tente novamente em instantes.",
        codigo="erro_api",
    )


class GeminiVoiceProvider:
    """Implementação do `VoiceProvider` usando o SDK oficial `google-genai`."""

    nome: str = "gemini"

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
    ) -> None:
        self._api_key_override = api_key
        self._model_override = model

    def _obter_api_key(self) -> str:
        chave = (self._api_key_override or os.getenv("GEMINI_API_KEY") or "").strip()
        if not chave:
            raise VoiceAIError(
                "Chave da IA (GEMINI_API_KEY) não configurada. Adicione-a ao arquivo .env para usar o lançamento por voz.",
                codigo="chave_ausente",
            )
        return chave

    def _obter_modelo(self) -> str:
        return (self._model_override or os.getenv("GEMINI_VOICE_MODEL") or _MODELO_PADRAO).strip()

    def _executar_chamada(self, contents: list[Any]) -> dict[str, Any]:
        api_key = self._obter_api_key()
        modelo = self._obter_modelo()

        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise VoiceAIError(
                "Dependência `google-genai` não instalada no ambiente Python.",
                codigo="dependencia_ausente",
            ) from exc

        try:
            client = genai.Client(api_key=api_key)
            cfg = types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            )
            modelos_tentar = [modelo]
            for fb in _MODELOS_FALLBACK:
                if fb not in modelos_tentar:
                    modelos_tentar.append(fb)

            texto_resp = ""
            ultimo_erro: Optional[Exception] = None
            modelo_usado = modelo
            tentados: set[str] = set()
            descoberta_executada = False

            idx = 0
            while idx < len(modelos_tentar):
                mod_atual = modelos_tentar[idx]
                idx += 1
                modelo_usado = mod_atual
                tentados.add(mod_atual)
                try:
                    response = client.models.generate_content(
                        model=mod_atual,
                        contents=contents,
                        config=cfg,
                    )
                    texto_resp = getattr(response, "text", None) or ""
                    ultimo_erro = None
                    break
                except Exception as exc:
                    ultimo_erro = exc
                    print(
                        f"[DemBase Voz] Erro Gemini ({mod_atual}): "
                        f"{type(exc).__name__}: {_sanitizar_detalhe_erro(exc, 240)}"
                    )
                    if not _eh_erro_modelo_indisponivel(exc):
                        raise _traduzir_erro_api(exc, modelo=mod_atual) from exc

                    if idx >= len(modelos_tentar) and not descoberta_executada:
                        descoberta_executada = True
                        novos = _descobrir_modelos_flash(client, tentados)
                        if novos:
                            print(f"[DemBase Voz] Modelos Flash descobertos via API: {novos}")
                            modelos_tentar.extend(novos)

            if ultimo_erro is not None:
                raise _traduzir_erro_api(ultimo_erro, modelo=modelo_usado) from ultimo_erro
        except VoiceAIError:
            raise
        except Exception as exc:
            print(
                f"[DemBase Voz] Erro inesperado Gemini ({modelo}): "
                f"{type(exc).__name__}: {_sanitizar_detalhe_erro(exc, 240)}"
            )
            raise _traduzir_erro_api(exc, modelo=modelo) from exc

        dados = _extrair_json_resposta(texto_resp)
        if dados.get("inaudivel") is True:
            raise VoiceAIError(
                "Não consegui entender o áudio. Tente gravar novamente falando mais perto do microfone.",
                codigo="inaudivel",
            )
        return dados

    def transcrever_e_extrair_audio(
        self,
        audio_bytes: bytes,
        mime_type: str,
        contexto: VoiceUserContext,
    ) -> dict[str, Any]:
        if not audio_bytes:
            raise VoiceAIError(
                "Áudio vazio ou inaudível. Tente gravar novamente.",
                codigo="audio_vazio",
            )

        try:
            from google.genai import types
        except ImportError as exc:
            raise VoiceAIError(
                "Dependência `google-genai` não instalada no ambiente Python.",
                codigo="dependencia_ausente",
            ) from exc

        prompt = _construir_prompt(contexto)
        mime_normalizado = _normalizar_mime_audio(mime_type)
        parte_audio = types.Part.from_bytes(
            data=audio_bytes,
            mime_type=mime_normalizado,
        )
        return self._executar_chamada([parte_audio, prompt])

    def extrair_texto(
        self,
        texto: str,
        contexto: VoiceUserContext,
    ) -> dict[str, Any]:
        texto_limpo = str(texto or "").strip()
        if not texto_limpo:
            raise VoiceAIError(
                "Digite ou fale um lançamento antes de enviar.",
                codigo="texto_vazio",
            )
        prompt = _construir_prompt(contexto, modo_texto=texto_limpo)
        dados = self._executar_chamada([prompt])
        if not dados.get("transcricao"):
            dados["transcricao"] = texto_limpo
        return dados
