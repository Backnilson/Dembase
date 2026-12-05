-- =============================================================================
-- DemBase v3 — Migration 048: Security Hardening (RLS, Anti-IDOR & Least Privilege)
-- Idempotente e aditiva (sem DROP destrutivo).
--
-- O que esta migration corrige e blinda:
--   1. Garante `ENABLE ROW LEVEL SECURITY` em TODAS as tabelas de dados de
--      usuário no schema `public` (incluindo tabelas legadas criadas antes da 001).
--   2. Bloqueia acesso de `PUBLIC`, `anon` e `authenticated` ao schema interno
--      de backup `bkp_faxina` (caso exista).
--   3. Corrige vulnerabilidades Anti-IDOR em funções `SECURITY DEFINER` que
--      aceitavam `p_user_id` / `p_user` arbitrário sem validar `auth.uid()`:
--        - public.fn_recalcular_saldos_usuario(uuid)
--        - public.fn_garantir_cofres_padrao(uuid)  (+ SET search_path = public)
--        - public.seed_potes_usuario(uuid)
--   4. Revoga `EXECUTE` de `anon` nas funções RPC financeiras privadas.
-- =============================================================================

-- 1. Garantir RLS habilitado em TODAS as tabelas de usuário em `public`
DO $$
DECLARE
    v_tbl TEXT;
    v_tabelas TEXT[] := ARRAY[
        'perfis',
        'contas',
        'categorias',
        'subcategorias',
        'destinos',
        'lancamentos',
        'cartoes',
        'faturas',
        'transacoes_recorrentes',
        'objetivos',
        'potes',
        'potes_mensais',
        'distribuicoes_receita',
        'caixinhas_teto',
        'caixinhas_teto_movimentacoes',
        'dembox_fatura_movs',
        'config_caixa_livre_mensal',
        'cofres_investimento',
        'cofres_movimentacoes',
        'cofres_config',
        'membros',
        'visao_ativa',
        'lancamentos_inbox',
        'perfis_trabalho',
        'trabalho_fontes',
        'trabalho_fechamentos_diarios'
    ];
BEGIN
    FOREACH v_tbl IN ARRAY v_tabelas LOOP
        IF EXISTS (
            SELECT 1
              FROM information_schema.tables
             WHERE table_schema = 'public'
               AND table_name = v_tbl
               AND table_type = 'BASE TABLE'
        ) THEN
            EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', v_tbl);
        END IF;
    END LOOP;
END $$;

-- 2. Garantir isolamento do schema de backup `bkp_faxina` (se existir)
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.schemata WHERE schema_name = 'bkp_faxina'
    ) THEN
        REVOKE ALL ON SCHEMA bkp_faxina FROM PUBLIC, anon, authenticated;
        REVOKE ALL ON ALL TABLES IN SCHEMA bkp_faxina FROM PUBLIC, anon, authenticated;
    END IF;
END $$;

-- 3. Anti-IDOR em `fn_recalcular_saldos_usuario(p_user_id uuid)`
CREATE OR REPLACE FUNCTION public.fn_recalcular_saldos_usuario(p_user_id uuid DEFAULT NULL::uuid)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
DECLARE
    v_auth_uid UUID := auth.uid();
    v_uid UUID;
BEGIN
    -- Anti-IDOR: quando invocado por sessão autenticada (PostgREST), nunca permite
    -- recalcular saldos de outro usuário. Triggers internos (v_auth_uid IS NULL) continuam operando.
    IF v_auth_uid IS NOT NULL AND p_user_id IS NOT NULL AND p_user_id IS DISTINCT FROM v_auth_uid THEN
        RAISE EXCEPTION 'Acesso negado: operacao nao permitida para outro usuario.'
            USING ERRCODE = '42501';
    END IF;

    v_uid := COALESCE(v_auth_uid, p_user_id);
    IF v_uid IS NULL THEN
        RETURN;
    END IF;

    UPDATE public.contas c
    SET
        saldo_atual = COALESCE(c.saldo_inicial, 0)
            + COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                WHERE l.conta_id = c.id AND l.tipo = 'Receita' AND l.status = 'Pago'
            ), 0)
            - COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                WHERE l.conta_id = c.id AND l.tipo = 'Despesa' AND l.cartao_id IS NULL AND l.status = 'Pago'
                  AND NOT public.fn_eh_consumo_caixinha_neutro(l.caixinha_id, l.subtipo)
            ), 0)
            - COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                WHERE l.conta_id = c.id AND l.tipo = 'Transferência' AND l.status = 'Pago'
            ), 0)
            + COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                WHERE l.destino_id = c.id AND l.tipo = 'Transferência' AND l.status = 'Pago'
            ), 0),

        saldo_previsto = COALESCE(c.saldo_inicial, 0)
            + COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                WHERE l.conta_id = c.id AND l.tipo = 'Receita'
            ), 0)
            - COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                WHERE l.conta_id = c.id AND l.tipo = 'Despesa' AND l.cartao_id IS NULL
                  AND NOT public.fn_eh_consumo_caixinha_neutro(l.caixinha_id, l.subtipo)
            ), 0)
            - COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                WHERE l.conta_id = c.id AND l.tipo = 'Transferência'
            ), 0)
            + COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                WHERE l.destino_id = c.id AND l.tipo = 'Transferência'
            ), 0)
    WHERE c.user_id = v_uid;

    -- Fatura comanda o status: nunca promove fatura aberta para 'paga' sem liquidacao formal
    UPDATE public.faturas f
    SET
        valor_total = COALESCE((
            SELECT SUM(l.valor) FROM public.lancamentos l
            WHERE l.fatura_id = f.id AND l.tipo = 'Despesa'
        ), 0),
        valor_pago = CASE
            WHEN f.status = 'paga' AND (
                f.pagamento_lancamento_id IS NOT NULL
                OR f.data_pagamento IS NOT NULL
                OR f.conta_pagamento_id IS NOT NULL
                OR f.ano < 2026
                OR (f.ano = 2026 AND f.mes <= 10)
            )
            THEN COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                WHERE l.fatura_id = f.id AND l.tipo = 'Despesa'
            ), 0)
            ELSE 0.00
        END,
        status = CASE
            WHEN COALESCE((SELECT SUM(l.valor) FROM public.lancamentos l WHERE l.fatura_id = f.id AND l.tipo = 'Despesa'), 0) <= 0.01
            THEN 'paga'
            WHEN f.status = 'paga' AND (
                f.pagamento_lancamento_id IS NOT NULL
                OR f.data_pagamento IS NOT NULL
                OR f.conta_pagamento_id IS NOT NULL
                OR f.ano < 2026
                OR (f.ano = 2026 AND f.mes <= 10)
            )
            THEN 'paga'
            WHEN f.status = 'paga'
            THEN 'aberta'
            ELSE f.status
        END
    FROM public.cartoes ct
    WHERE f.cartao_id = ct.id AND ct.user_id = v_uid;

    UPDATE public.cartoes ct
    SET
        limite_disponivel = COALESCE(ct.limite_total, 0) - COALESCE((
            SELECT SUM(l.valor) FROM public.lancamentos l
            WHERE l.cartao_id = ct.id AND l.tipo = 'Despesa' AND l.status = 'Pendente'
        ), 0)
    WHERE ct.user_id = v_uid;
END;
$function$;

-- 4. Anti-IDOR + search_path seguro em `fn_garantir_cofres_padrao(p_user_id UUID)`
CREATE OR REPLACE FUNCTION public.fn_garantir_cofres_padrao(p_user_id UUID)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_auth_uid UUID := auth.uid();
    v_uid UUID;
BEGIN
    IF v_auth_uid IS NOT NULL AND p_user_id IS NOT NULL AND p_user_id IS DISTINCT FROM v_auth_uid THEN
        RAISE EXCEPTION 'Acesso negado: operacao nao permitida para outro usuario.'
            USING ERRCODE = '42501';
    END IF;

    v_uid := COALESCE(v_auth_uid, p_user_id);
    IF v_uid IS NULL THEN
        RETURN;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM public.cofres_investimento
        WHERE user_id = v_uid AND tipo = 'reserva_emergencia' AND ativo = TRUE
    ) THEN
        INSERT INTO public.cofres_investimento (
            user_id, nome, tipo, cor, icone, meta_valor, percentual_cdi, ordem
        ) VALUES (
            v_uid, 'Porquinho (Reserva de Emergência)', 'reserva_emergencia', '#10B981', 'savings', 10000.00, 100.00, 1
        );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM public.cofres_investimento
        WHERE user_id = v_uid AND tipo = 'renda_fixa' AND ativo = TRUE
    ) THEN
        INSERT INTO public.cofres_investimento (
            user_id, nome, tipo, cor, icone, meta_valor, percentual_cdi, ordem
        ) VALUES (
            v_uid, 'Renda Fixa (102% CDI)', 'renda_fixa', '#00E676', 'trending_up', 50000.00, 102.00, 2
        );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM public.cofres_config WHERE user_id = v_uid
    ) THEN
        INSERT INTO public.cofres_config (user_id, taxa_cdi_anual)
        VALUES (v_uid, 10.75);
    END IF;
END;
$$;

-- 5. Anti-IDOR em `seed_potes_usuario(p_user uuid)`
CREATE OR REPLACE FUNCTION public.seed_potes_usuario(p_user uuid)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
DECLARE
    v_auth_uid UUID := auth.uid();
    v_uid UUID;
BEGIN
    IF v_auth_uid IS NOT NULL AND p_user IS NOT NULL AND p_user IS DISTINCT FROM v_auth_uid THEN
        RAISE EXCEPTION 'Acesso negado: operacao nao permitida para outro usuario.'
            USING ERRCODE = '42501';
    END IF;

    v_uid := COALESCE(v_auth_uid, p_user);
    IF v_uid IS NULL THEN
        RETURN;
    END IF;

    IF EXISTS (SELECT 1 FROM public.potes WHERE user_id = v_uid) THEN
        RETURN;
    END IF;

    INSERT INTO public.potes (user_id, posicao, nome, percentual, cor) VALUES
      (v_uid, 1, 'Contas Fixas', 35, '#007AFF'),
      (v_uid, 2, 'Dia a Dia',    15, '#FF69B4'),
      (v_uid, 3, 'Metas',        10, '#800080'),
      (v_uid, 4, 'Prazeres',     20, '#FF7A00'),
      (v_uid, 5, 'Evolução',      5, '#FFD60A'),
      (v_uid, 6, 'Liberdade',    15, '#6C5CE7');
END $function$;

-- 6. Privilégio mínimo: revogar EXECUTE de `PUBLIC` e `anon` nas funções corrigidas
REVOKE ALL ON FUNCTION public.fn_recalcular_saldos_usuario(uuid) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.fn_recalcular_saldos_usuario(uuid) TO authenticated;

REVOKE ALL ON FUNCTION public.fn_garantir_cofres_padrao(uuid) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.fn_garantir_cofres_padrao(uuid) TO authenticated;

REVOKE ALL ON FUNCTION public.seed_potes_usuario(uuid) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.seed_potes_usuario(uuid) TO authenticated;
