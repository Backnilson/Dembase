-- =============================================================================
-- DemBase v3 — Migration 052: Plano de Ondas & DemBox Ponte de Onda
-- =============================================================================
-- 100% aditiva e idempotente (sem DROP, sem DISABLE TRIGGER, sem sobrecarga de RPC).
--
-- O que esta migration faz:
--   1. Cria tabela public.ondas_config_mensal com RLS completo (auth.uid() = user_id)
--      para persistir alocações manuais ("brincar com as ondas") e configuração da
--      Ponte da Virada por (user_id, ano, mes).
--   2. Adiciona coluna aditiva origem_sistema TEXT DEFAULT NULL em public.caixinhas_teto
--      + índice único parcial por (user_id, origem_sistema) WHERE origem_sistema IS NOT NULL AND ativo = TRUE
--      para identificação determinística e idempotente de DemBoxes Ponte de Onda.
-- =============================================================================

-- 1. Tabela de configuração mensal do Plano de Ondas
CREATE TABLE IF NOT EXISTS public.ondas_config_mensal (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    ano SMALLINT NOT NULL CHECK (ano >= 2000 AND ano <= 2100),
    mes SMALLINT NOT NULL CHECK (mes >= 1 AND mes <= 12),
    alocacoes_manuais JSONB NOT NULL DEFAULT '{}'::jsonb,
    ponte_virada_ativa BOOLEAN NOT NULL DEFAULT FALSE,
    ponte_virada_dias INTEGER NOT NULL DEFAULT 3 CHECK (ponte_virada_dias >= 1 AND ponte_virada_dias <= 5),
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_ondas_config_mensal_user_ano_mes UNIQUE (user_id, ano, mes)
);

CREATE INDEX IF NOT EXISTS idx_ondas_config_mensal_user_periodo
    ON public.ondas_config_mensal (user_id, ano, mes);

-- RLS completo na tabela ondas_config_mensal (idempotente sem DROP)
ALTER TABLE public.ondas_config_mensal ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'ondas_config_mensal'
          AND policyname = 'ondas_config_mensal_select_own'
    ) THEN
        CREATE POLICY ondas_config_mensal_select_own
            ON public.ondas_config_mensal
            FOR SELECT
            USING (auth.uid() = user_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'ondas_config_mensal'
          AND policyname = 'ondas_config_mensal_insert_own'
    ) THEN
        CREATE POLICY ondas_config_mensal_insert_own
            ON public.ondas_config_mensal
            FOR INSERT
            WITH CHECK (auth.uid() = user_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'ondas_config_mensal'
          AND policyname = 'ondas_config_mensal_update_own'
    ) THEN
        CREATE POLICY ondas_config_mensal_update_own
            ON public.ondas_config_mensal
            FOR UPDATE
            USING (auth.uid() = user_id)
            WITH CHECK (auth.uid() = user_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'ondas_config_mensal'
          AND policyname = 'ondas_config_mensal_delete_own'
    ) THEN
        CREATE POLICY ondas_config_mensal_delete_own
            ON public.ondas_config_mensal
            FOR DELETE
            USING (auth.uid() = user_id);
    END IF;
END
$$;

-- 2. Coluna aditiva origem_sistema em public.caixinhas_teto para DemBox Ponte de Onda
ALTER TABLE public.caixinhas_teto
    ADD COLUMN IF NOT EXISTS origem_sistema TEXT DEFAULT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_caixinhas_teto_user_origem_sistema_ativo
    ON public.caixinhas_teto (user_id, origem_sistema)
    WHERE origem_sistema IS NOT NULL AND ativo = TRUE;
