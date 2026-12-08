-- =============================================================================
-- DemBase v3 — Migration 053: DemBox Fatura — Débito Real de Conta & Anti-Duplo-Débito
-- =============================================================================
-- Causa raiz corrigida:
--   1. `dembox_fatura_registrar` registrava aportes/retiradas apenas em
--      `public.dembox_fatura_movs`, sem debitar/devolver o saldo da conta bancária
--      de origem (ex.: Santander), deixando o Saldo Atual inflado.
--   2. `dembox_fatura_pagar` lançava a Transferência 'Pagamento de Fatura' pelo
--      valor total da fatura debitando `p_conta_id`. Com o aporte debitando a conta,
--      isso causaria dupla cobrança se não descontasse a parcela já reservada no Box.
--
-- Fluxo contábil corrigido (100% idempotente, zero impacto nos 6 Potes / Categorias):
--   - `+ Guardar` (aporte efetivado): cria Transferência 'Reserva DemBox Fatura'
--     com `conta_id = v_conta_id` (debita Saldo Atual da conta) e vincula em
--     `dembox_fatura_movs (conta_id, lancamento_id)`. Não cria Despesa nos 6 Potes.
--   - `Retirar` (retirada efetivada): cria Transferência 'Resgate DemBox Fatura'
--     com `destino_id = v_conta_id` (devolve ao Saldo Atual da conta).
--   - `Mover p/ outro Box`: estritamente interno entre DemBoxes (saldo bancário inalterado).
--   - `Pagar Fatura`: a parcela coberta pelo saldo guardado no Box (`v_debito_box`)
--     registra Transferência 'Pagamento de Fatura' com `conta_id = NULL` (zero novo
--     débito bancário); apenas a diferença descoberta (`v_debito_conta = valor - v_debito_box`)
--     debita `p_conta_id`.
--   - Reconciliação idempotente dos R$ 614,95 já guardados nas DemBoxes de Fatura
--     (MercadoPago 110,16 + Itaú 383,89 + Inter 120,90) debitando do Santander.
-- =============================================================================

ALTER TABLE public.dembox_fatura_movs
    ADD COLUMN IF NOT EXISTS conta_id UUID REFERENCES public.contas(id) ON DELETE SET NULL;

ALTER TABLE public.dembox_fatura_movs
    ADD COLUMN IF NOT EXISTS lancamento_id UUID REFERENCES public.lancamentos(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_dfm_conta
    ON public.dembox_fatura_movs (conta_id)
    WHERE conta_id IS NOT NULL;

-- Remover assinatura antiga de 6 parâmetros para evitar sobrecarga PostgREST (PGRST203)
DROP FUNCTION IF EXISTS public.dembox_fatura_registrar(UUID, TEXT, NUMERIC, DATE, TEXT, TEXT);

-- Assinatura canônica única de `dembox_fatura_registrar` com `p_conta_id`
CREATE OR REPLACE FUNCTION public.dembox_fatura_registrar(
    p_caixinha_id UUID,
    p_tipo TEXT,
    p_valor NUMERIC,
    p_data DATE DEFAULT CURRENT_DATE,
    p_status TEXT DEFAULT 'efetivado',
    p_descricao TEXT DEFAULT NULL,
    p_conta_id UUID DEFAULT NULL
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_uid       UUID := auth.uid();
    v_cx        RECORD;
    v_conta     RECORD;
    v_conta_id  UUID := NULL;
    v_saldo     NUMERIC;
    v_id        UUID;
    v_lanc_id   UUID := NULL;
    v_dt        DATE := COALESCE(p_data, CURRENT_DATE);
    v_val       NUMERIC := ROUND(p_valor, 2);
BEGIN
    IF v_uid IS NULL THEN RAISE EXCEPTION 'Sessao invalida'; END IF;
    IF p_tipo NOT IN ('aporte', 'retirada') THEN RAISE EXCEPTION 'Tipo invalido'; END IF;
    IF p_status NOT IN ('pendente', 'efetivado') THEN RAISE EXCEPTION 'Status invalido'; END IF;
    IF COALESCE(p_valor, 0) <= 0 THEN RAISE EXCEPTION 'Valor deve ser maior que zero'; END IF;
    IF p_tipo = 'retirada' AND p_status <> 'efetivado' THEN RAISE EXCEPTION 'Retirada nao pode ser agendada'; END IF;

    SELECT * INTO v_cx FROM public.caixinhas_teto
     WHERE id = p_caixinha_id AND user_id = v_uid AND tipo_box = 'fatura' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Box de fatura nao encontrado'; END IF;

    v_saldo := public.fn_dembox_fatura_saldo(p_caixinha_id);
    IF p_tipo = 'retirada' AND v_val > v_saldo + 0.004 THEN
        RAISE EXCEPTION 'Saldo insuficiente no box (disponivel: %)', v_saldo;
    END IF;

    -- Resolve conta bancária vinculada (explícita ou conta_debito_id do cartão)
    IF p_conta_id IS NOT NULL THEN
        SELECT * INTO v_conta FROM public.contas
         WHERE id = p_conta_id AND (user_id = v_uid OR perfil_id = v_uid);
        IF NOT FOUND THEN RAISE EXCEPTION 'Conta bancaria nao encontrada'; END IF;
        v_conta_id := v_conta.id;
    ELSIF p_status = 'efetivado' AND v_cx.cartao_id IS NOT NULL THEN
        SELECT c.id INTO v_conta_id
          FROM public.cartoes ct
          JOIN public.contas c ON c.id = ct.conta_debito_id
         WHERE ct.id = v_cx.cartao_id
           AND (c.user_id = v_uid OR c.perfil_id = v_uid)
           AND c.ativo = TRUE
         LIMIT 1;
    END IF;

    -- Movimentação bancária real apenas quando efetivado e conta identificada (neutra nos 6 Potes)
    IF p_status = 'efetivado' AND v_conta_id IS NOT NULL THEN
        IF p_tipo = 'aporte' THEN
            INSERT INTO public.lancamentos (
                user_id, perfil_id, membro_id, tipo, subtipo, forma_movimentacao,
                conta_id, destino_id, caixinha_id, valor, data, hora, descricao,
                status, fonte_importacao
            ) VALUES (
                v_uid, v_uid, v_cx.membro_id, 'Transferência', 'Reserva DemBox Fatura', 'DemBox',
                v_conta_id, NULL, NULL, v_val, v_dt, COALESCE(EXTRACT(HOUR FROM NOW())::INT, 12),
                COALESCE(NULLIF(TRIM(p_descricao), ''), 'Reserva DemBox Fatura · ' || v_cx.nome),
                'Pago'::public.status_lancamento, 'manual'
            ) RETURNING id INTO v_lanc_id;
        ELSIF p_tipo = 'retirada' THEN
            INSERT INTO public.lancamentos (
                user_id, perfil_id, membro_id, tipo, subtipo, forma_movimentacao,
                conta_id, destino_id, caixinha_id, valor, data, hora, descricao,
                status, fonte_importacao
            ) VALUES (
                v_uid, v_uid, v_cx.membro_id, 'Transferência', 'Resgate DemBox Fatura', 'DemBox',
                NULL, v_conta_id, NULL, v_val, v_dt, COALESCE(EXTRACT(HOUR FROM NOW())::INT, 12),
                COALESCE(NULLIF(TRIM(p_descricao), ''), 'Resgate DemBox Fatura · ' || v_cx.nome),
                'Pago'::public.status_lancamento, 'manual'
            ) RETURNING id INTO v_lanc_id;
        END IF;
    END IF;

    INSERT INTO public.dembox_fatura_movs (
        user_id, caixinha_id, membro_id, tipo, valor, data_prevista,
        status, efetivado_em, descricao, conta_id, lancamento_id
    ) VALUES (
        v_uid, p_caixinha_id, v_cx.membro_id, p_tipo, v_val, v_dt,
        p_status, CASE WHEN p_status = 'efetivado' THEN NOW() END,
        p_descricao, v_conta_id, v_lanc_id
    ) RETURNING id INTO v_id;

    IF v_lanc_id IS NOT NULL THEN
        PERFORM public.fn_recalcular_saldos_usuario(v_uid);
    END IF;

    RETURN jsonb_build_object(
        'sucesso', TRUE,
        'mov_id', v_id,
        'lancamento_id', v_lanc_id,
        'conta_id', v_conta_id,
        'saldo', public.fn_dembox_fatura_saldo(p_caixinha_id)
    );
END $$;

-- Pagamento de fatura usando saldo guardado no DemBox Fatura (TRAVA ANTI-DUPLO-DÉBITO):
--   - Parcela coberta pelo Box (`v_debito_box`): Transferência com `conta_id = NULL`
--     (NÃO debita a conta bancária novamente, pois já saiu no `+ Guardar`).
--   - Diferença descoberta (`v_debito_conta = p_valor - v_debito_box`): debita apenas
--     a diferença da conta bancária `p_conta_id`.
CREATE OR REPLACE FUNCTION public.dembox_fatura_pagar(
    p_caixinha_id UUID,
    p_fatura_id UUID,
    p_conta_id UUID,
    p_valor NUMERIC,
    p_data DATE DEFAULT CURRENT_DATE
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_uid          UUID := auth.uid();
    v_cx           RECORD;
    v_f            RECORD;
    v_ct           RECORD;
    v_conta        RECORD;
    v_conta_nome   TEXT := NULL;
    v_total        NUMERIC;
    v_pago_antes   NUMERIC;
    v_restante     NUMERIC;
    v_saldo        NUMERIC;
    v_val          NUMERIC := ROUND(p_valor, 2);
    v_debito_box   NUMERIC := 0;
    v_debito_conta NUMERIC := 0;
    v_lanc_box     UUID := NULL;
    v_lanc_conta   UUID := NULL;
    v_lanc         UUID := NULL;
    v_quitada      BOOLEAN := FALSE;
    v_dt           DATE := COALESCE(p_data, CURRENT_DATE);
    v_sufixo_parc  TEXT := '';
BEGIN
    IF v_uid IS NULL THEN RAISE EXCEPTION 'Sessao invalida'; END IF;
    IF COALESCE(p_valor, 0) <= 0 THEN RAISE EXCEPTION 'Valor deve ser maior que zero'; END IF;

    SELECT * INTO v_cx FROM public.caixinhas_teto
     WHERE id = p_caixinha_id AND user_id = v_uid AND tipo_box = 'fatura' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Box de fatura nao encontrado'; END IF;

    SELECT * INTO v_f FROM public.faturas WHERE id = p_fatura_id AND user_id = v_uid FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Fatura nao encontrada'; END IF;
    IF v_f.cartao_id IS DISTINCT FROM v_cx.cartao_id THEN RAISE EXCEPTION 'Fatura nao pertence ao cartao do box'; END IF;
    IF v_f.status = 'paga' THEN RAISE EXCEPTION 'Fatura ja esta paga'; END IF;

    SELECT * INTO v_ct FROM public.cartoes WHERE id = v_f.cartao_id;

    SELECT COALESCE(SUM(valor), 0) INTO v_total FROM public.lancamentos
     WHERE fatura_id = p_fatura_id AND tipo = 'Despesa';
    SELECT COALESCE(SUM(valor), 0) INTO v_pago_antes FROM public.lancamentos
     WHERE fatura_id = p_fatura_id AND tipo = 'Transferência' AND subtipo = 'Pagamento de Fatura' AND status = 'Pago';
    v_restante := GREATEST(0, v_total - v_pago_antes);

    IF v_restante <= 0.004 THEN RAISE EXCEPTION 'Fatura sem valor a pagar'; END IF;
    IF v_val > v_restante + 0.004 THEN
        RAISE EXCEPTION 'Valor maior que o restante da fatura (restante: %)', v_restante;
    END IF;

    -- Calcula split exato: primeiro consome o guardado no Box; só a diferença sai da conta bancária
    v_saldo := GREATEST(0, public.fn_dembox_fatura_saldo(p_caixinha_id));
    v_debito_box := ROUND(LEAST(v_val, v_saldo), 2);
    v_debito_conta := ROUND(GREATEST(0, v_val - v_debito_box), 2);

    IF p_conta_id IS NOT NULL THEN
        SELECT * INTO v_conta FROM public.contas
         WHERE id = p_conta_id AND (user_id = v_uid OR perfil_id = v_uid);
        IF FOUND THEN
            v_conta_nome := v_conta.nome;
        ELSIF v_debito_conta > 0 THEN
            RAISE EXCEPTION 'Conta de origem nao encontrada';
        END IF;
    ELSIF v_debito_conta > 0 THEN
        RAISE EXCEPTION 'Conta de origem obrigatoria para cobrir a diferenca de %', v_debito_conta;
    END IF;

    IF v_val + 0.004 < v_restante THEN
        v_sufixo_parc := ' - parcial';
    END IF;

    PERFORM set_config('dembase.fluxo_fatura', 'on', true);

    -- 1) Parcela coberta pelo saldo guardado no DemBox Fatura (conta_id = NULL -> ZERO novo débito bancário)
    IF v_debito_box > 0 THEN
        INSERT INTO public.lancamentos (
            user_id, perfil_id, membro_id, tipo, subtipo, forma_movimentacao,
            conta_id, caixinha_id, fatura_id, valor, data, hora, descricao,
            status, fonte_importacao
        ) VALUES (
            v_uid, v_uid, v_cx.membro_id, 'Transferência', 'Pagamento de Fatura', 'DemBox',
            NULL, NULL, p_fatura_id, v_debito_box, v_dt, COALESCE(EXTRACT(HOUR FROM NOW())::INT, 12),
            'Pagamento Fatura ' || v_ct.nome || ' (' || LPAD(v_f.mes::TEXT, 2, '0') || '/' || v_f.ano::TEXT || ') · DemBox' || v_sufixo_parc,
            'Pago'::public.status_lancamento, 'manual'
        ) RETURNING id INTO v_lanc_box;

        INSERT INTO public.dembox_fatura_movs (
            user_id, caixinha_id, membro_id, tipo, valor, data_prevista,
            status, efetivado_em, fatura_id, conta_id, lancamento_id, descricao
        ) VALUES (
            v_uid, p_caixinha_id, v_cx.membro_id, 'pagamento', v_debito_box, v_dt,
            'efetivado', NOW(), p_fatura_id, NULL, v_lanc_box,
            'Pagamento fatura ' || v_ct.nome
        );
    END IF;

    -- 2) Diferença descoberta debitada da conta bancária (somente quando valor_fatura > guardado_no_box)
    IF v_debito_conta > 0 THEN
        INSERT INTO public.lancamentos (
            user_id, perfil_id, membro_id, tipo, subtipo, forma_movimentacao,
            conta_id, caixinha_id, fatura_id, valor, data, hora, descricao,
            status, fonte_importacao
        ) VALUES (
            v_uid, v_uid, v_cx.membro_id, 'Transferência', 'Pagamento de Fatura', 'Pix',
            p_conta_id, NULL, p_fatura_id, v_debito_conta, v_dt, COALESCE(EXTRACT(HOUR FROM NOW())::INT, 12),
            'Pagamento Fatura ' || v_ct.nome || ' (' || LPAD(v_f.mes::TEXT, 2, '0') || '/' || v_f.ano::TEXT || ')'
              || CASE WHEN v_debito_box > 0 THEN ' · complemento conta' ELSE '' END || v_sufixo_parc,
            'Pago'::public.status_lancamento, 'manual'
        ) RETURNING id INTO v_lanc_conta;
    END IF;

    v_lanc := COALESCE(v_lanc_conta, v_lanc_box);

    IF v_val + 0.004 >= v_restante THEN
        v_quitada := TRUE;
        UPDATE public.lancamentos
           SET status = 'Pago'::public.status_lancamento,
               data_pagamento = v_dt,
               atualizado_em = NOW()
         WHERE fatura_id = p_fatura_id AND tipo = 'Despesa' AND status <> 'Pago';

        UPDATE public.faturas
           SET status = 'paga',
               valor_pago = v_total,
               data_pagamento = v_dt,
               conta_pagamento_id = CASE WHEN v_debito_conta > 0 THEN p_conta_id ELSE NULL END,
               pagamento_lancamento_id = v_lanc,
               atualizado_em = NOW()
         WHERE id = p_fatura_id;
    END IF;

    PERFORM public.fn_recalcular_saldos_usuario(v_uid);
    PERFORM set_config('dembase.fluxo_fatura', 'off', true);

    RETURN jsonb_build_object(
        'sucesso', TRUE,
        'lancamento_id', v_lanc,
        'valor_pago', v_val,
        'data_pagamento', v_dt,
        'quitada', v_quitada,
        'restante', ROUND(GREATEST(0, v_restante - v_val), 2),
        'debitado_do_box', v_debito_box,
        'debitado_da_conta', v_debito_conta,
        'saldo_box', public.fn_dembox_fatura_saldo(p_caixinha_id),
        'conta_nome', COALESCE(v_conta_nome, 'DemBox Fatura'),
        'cartao_nome', v_ct.nome
    );
END $$;

GRANT EXECUTE ON FUNCTION public.dembox_fatura_registrar(UUID, TEXT, NUMERIC, DATE, TEXT, TEXT, UUID) TO authenticated;
GRANT EXECUTE ON FUNCTION public.dembox_fatura_pagar(UUID, UUID, UUID, NUMERIC, DATE) TO authenticated;

-- =============================================================================
-- Reconciliação idempotente dos R$ 614,95 já guardados hoje (MercadoPago + Itaú + Inter)
-- vinculando à conta Santander do usuário para refletir o saldo real (R$ 398,82).
-- =============================================================================
DO $$
DECLARE
    v_uid         UUID := '07614dd5-3a3a-4538-8cc0-915a18c1fd85';
    v_santander   UUID := 'e1587577-c59b-4fba-ad39-33985c029e88';
    v_rec         RECORD;
    v_lanc_id     UUID;
    v_reconciliou BOOLEAN := FALSE;
BEGIN
    IF EXISTS (SELECT 1 FROM public.contas WHERE id = v_santander AND user_id = v_uid) THEN
        FOR v_rec IN
            SELECT m.id, m.caixinha_id, m.membro_id, m.valor, m.data_prevista, ct.nome AS box_nome
              FROM public.dembox_fatura_movs m
              JOIN public.caixinhas_teto ct ON ct.id = m.caixinha_id
             WHERE m.user_id = v_uid
               AND m.tipo = 'aporte'
               AND m.status = 'efetivado'
               AND m.lancamento_id IS NULL
             ORDER BY m.criado_em
        LOOP
            INSERT INTO public.lancamentos (
                user_id, perfil_id, membro_id, tipo, subtipo, forma_movimentacao,
                conta_id, destino_id, caixinha_id, valor, data, hora, descricao,
                status, fonte_importacao
            ) VALUES (
                v_uid, v_uid, v_rec.membro_id, 'Transferência', 'Reserva DemBox Fatura', 'DemBox',
                v_santander, NULL, NULL, v_rec.valor, COALESCE(v_rec.data_prevista, CURRENT_DATE), 12,
                'Reserva DemBox Fatura · ' || v_rec.box_nome,
                'Pago'::public.status_lancamento, 'manual'
            ) RETURNING id INTO v_lanc_id;

            UPDATE public.dembox_fatura_movs
               SET conta_id = v_santander,
                   lancamento_id = v_lanc_id
             WHERE id = v_rec.id;

            v_reconciliou := TRUE;
        END LOOP;

        IF v_reconciliou THEN
            PERFORM public.fn_recalcular_saldos_usuario(v_uid);
        END IF;
    END IF;
END $$;

NOTIFY pgrst, 'reload schema';
