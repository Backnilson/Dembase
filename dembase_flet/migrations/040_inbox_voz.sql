-- =============================================================================
-- DemBase v3 — Migração 040: Caixa de Entrada / Inbox de Lançamentos por Voz
-- =============================================================================
-- Tabela de staging (rascunhos) para lançamentos capturados por voz (/voz) ou
-- outras origens de entrada rápida.
--
-- Garantias de Arquitetura e Privacidade:
--   1. ZERO colunas de áudio bruto (áudio nunca é persistido no banco/storage).
--   2. Nenhum dado entra diretamente em `public.lancamentos`, contas, faturas,
--      DemBoxes ou 6 Potes até aprovação explícita do usuário.
--   3. Isolamento total por usuário via RLS (`auth.uid()`).
--   4. Script 100% idempotente (seguro para re-execução).
-- =============================================================================

CREATE TABLE IF NOT EXISTS public.lancamentos_inbox (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    transcricao        TEXT NOT NULL,
    origem             TEXT NOT NULL DEFAULT 'voz',
    status             TEXT NOT NULL DEFAULT 'pendente'
                           CHECK (status IN ('pendente', 'aprovado', 'descartado')),
    dados_estruturados JSONB NOT NULL DEFAULT '{}'::jsonb,
    campos_faltantes   TEXT[] NOT NULL DEFAULT '{}',
    avisos             TEXT[] NOT NULL DEFAULT '{}',
    completo           BOOLEAN NOT NULL DEFAULT FALSE,
    lancamento_id      UUID NULL REFERENCES public.lancamentos(id) ON DELETE SET NULL,
    criado_em          TIMESTAMPTZ NOT NULL DEFAULT now(),
    atualizado_em      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_lancamentos_inbox_user_status_criado
    ON public.lancamentos_inbox (user_id, status, criado_em DESC);

-- RLS estrito por usuário autenticado
ALTER TABLE public.lancamentos_inbox ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS inbox_user_isolation ON public.lancamentos_inbox;
CREATE POLICY inbox_user_isolation
    ON public.lancamentos_inbox
    FOR ALL
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (user_id = (SELECT auth.uid()));

-- Trigger para manter atualizado_em sincronizado em qualquer UPDATE
CREATE OR REPLACE FUNCTION public.fn_trg_lancamentos_inbox_touch()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    NEW.atualizado_em := now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_lancamentos_inbox_touch ON public.lancamentos_inbox;
CREATE TRIGGER trg_lancamentos_inbox_touch
    BEFORE UPDATE ON public.lancamentos_inbox
    FOR EACH ROW
    EXECUTE FUNCTION public.fn_trg_lancamentos_inbox_touch();
