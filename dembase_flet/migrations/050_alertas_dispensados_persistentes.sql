-- =============================================================================
-- DemBase v3 — Migration 050: Persistência de Alertas Dispensados (Sininho)
-- =============================================================================
-- Garante que avisos dispensados (adiados ou silenciados definitivamente) sejam
-- persistidos no Supabase por usuário e chave_ciclo, nunca apenas em memória.
-- =============================================================================

CREATE TABLE IF NOT EXISTS public.alertas_dispensados (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    chave_ciclo TEXT NOT NULL,
    modo        TEXT NOT NULL DEFAULT 'permanente' CHECK (modo IN ('adiado', 'permanente')),
    expira_em   TIMESTAMPTZ NULL,
    criado_em   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_alertas_dispensados_user_chave UNIQUE (user_id, chave_ciclo)
);

CREATE INDEX IF NOT EXISTS idx_alertas_dispensados_user
    ON public.alertas_dispensados (user_id, chave_ciclo);

ALTER TABLE public.alertas_dispensados ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'alertas_dispensados'
          AND policyname = 'alertas_dispensados_own_all'
    ) THEN
        CREATE POLICY alertas_dispensados_own_all
            ON public.alertas_dispensados
            FOR ALL
            USING (auth.uid() = user_id)
            WITH CHECK (auth.uid() = user_id);
    END IF;
END;
$$;

NOTIFY pgrst, 'reload schema';
