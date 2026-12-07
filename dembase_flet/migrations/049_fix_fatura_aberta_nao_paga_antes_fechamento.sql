-- =============================================================================
-- DemBase v3 — Migration 049: Proteção de Fatura Aberta Antes do Fechamento
-- =============================================================================
-- Correção:
--   1. fn_trg_fatura_zerada_paga():
--      Nunca marca como 'paga' uma fatura zerada cujo fechamento ou vencimento
--      ainda está no futuro / em aberto (ex.: fatura criada com R$ 0,00 antes da
--      primeira compra do mês entrar). Só marca 'paga' quando já fechou E venceu.
--   2. fn_recalcular_saldos_usuario():
--      Aplica a mesma proteção ao recalcular faturas e preserva integralmente o
--      hardening anti-IDOR (auth.uid()).
-- =============================================================================

CREATE OR REPLACE FUNCTION public.fn_trg_fatura_zerada_paga()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'public'
AS $function$
BEGIN
    IF COALESCE(NEW.valor_total, 0) <= 0.01 THEN
        IF NEW.data_fechamento IS NOT NULL
           AND NEW.data_vencimento IS NOT NULL
           AND NEW.data_fechamento < CURRENT_DATE
           AND NEW.data_vencimento < CURRENT_DATE THEN
            NEW.status := 'paga';
            NEW.valor_pago := 0.00;
        ELSIF NEW.status = 'paga'
              AND NEW.data_pagamento IS NULL
              AND COALESCE(NEW.valor_pago, 0) <= 0.01 THEN
            NEW.status := 'aberta';
            NEW.valor_pago := 0.00;
        END IF;
    END IF;
    RETURN NEW;
END;
$function$;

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

    -- Fatura comanda o status: nunca promove fatura aberta para 'paga' sem liquidação formal
    -- e nunca marca fatura zerada futura/aberta como 'paga' antes do fechamento e vencimento.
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
            THEN CASE
                WHEN f.data_fechamento IS NOT NULL
                     AND f.data_vencimento IS NOT NULL
                     AND f.data_fechamento < CURRENT_DATE
                     AND f.data_vencimento < CURRENT_DATE
                THEN 'paga'
                ELSE 'aberta'
            END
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

NOTIFY pgrst, 'reload schema';
