-- =============================================================================
-- DemBase v3 — Migration 046: Agendamento de Provisão em DemBoxes de Dívida
-- =============================================================================
-- 100% aditiva e segura (CREATE OR REPLACE, ADD COLUMN IF NOT EXISTS, zero DROP):
--   1. Colunas aditivas:
--      - lancamentos.abater_ao_confirmar (BOOLEAN DEFAULT FALSE)
--      - lancamentos.provisao_origem_id (UUID FK -> lancamentos.id ON DELETE SET NULL)
--      - transacoes_recorrentes.abater_ao_confirmar (BOOLEAN DEFAULT FALSE)
--   2. Trava anti-órfão reforçada para subtipo = 'Provisionamento' (caixinha_id obrigatório).
--   3. Motor SQL de Teto Inteligente & Recálculo Dinâmico (fn_recalcular_provisoes_divida).
--   4. RPC agendar_provisao_divida(...) (única ou recorrente mensal com auto-stop).
--   5. Trigger fn_trg_caixinhas_teto_sincronizar_provisoes() deixa de apagar provisões
--      pendentes de dívida ativa e passa a recalcular o teto ao editar a dívida.
--   6. Trigger fn_trg_sincronizar_provisionamento_caixinha() suporta:
--      - "Já abater da dívida ao confirmar" (cria Consumo Caixinha vinculado por provisao_origem_id)
--      - Estorno atômico ao reverter/excluir provisão paga (remove injeção + abatimento vinculado
--        e recompõe o saldo da conta + provisões futuras)
--      - Recálculo automático de provisões futuras pendentes após qualquer adiantamento/confirmação.
--   7. get_resumo_demboxes_periodo() preserva acumulativo na virada de mês bidirecional
--      para dívidas e expõe recorrente_id, serie_id e abater_ao_confirmar em provisoes_pendentes.
-- =============================================================================

-- 1. Colunas aditivas seguras
ALTER TABLE public.lancamentos
    ADD COLUMN IF NOT EXISTS abater_ao_confirmar BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE public.lancamentos
    ADD COLUMN IF NOT EXISTS provisao_origem_id UUID REFERENCES public.lancamentos(id) ON DELETE SET NULL;

ALTER TABLE public.transacoes_recorrentes
    ADD COLUMN IF NOT EXISTS abater_ao_confirmar BOOLEAN NOT NULL DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS idx_lancamentos_provisao_origem_id
    ON public.lancamentos (provisao_origem_id)
    WHERE provisao_origem_id IS NOT NULL;

-- 2. Trava anti-órfão reforçada (Caixinha + Provisionamento exigem caixinha_id)
CREATE OR REPLACE FUNCTION public.fn_bloquear_caixinha_orfa()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    IF NEW.caixinha_id IS NULL
       AND lower(COALESCE(NEW.forma_movimentacao, '')) LIKE '%caixinha%'
       AND (TG_OP = 'INSERT'
            OR OLD.caixinha_id IS NOT NULL
            OR lower(COALESCE(OLD.forma_movimentacao, '')) NOT LIKE '%caixinha%') THEN
        RAISE EXCEPTION 'Lançamento na forma Caixinha exige um DemBox vinculado (caixinha_id)'
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.caixinha_id IS NULL
       AND lower(COALESCE(TRIM(NEW.subtipo), '')) = 'provisionamento'
       AND (TG_OP = 'INSERT'
            OR OLD.caixinha_id IS NOT NULL
            OR lower(COALESCE(TRIM(OLD.subtipo), '')) <> 'provisionamento') THEN
        RAISE EXCEPTION 'Provisão de DemBox exige um DemBox vinculado (caixinha_id)'
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$function$;

-- 3. Recálculo dinâmico de provisões futuras pendentes em DemBoxes de Dívida (Teto Inteligente)
CREATE OR REPLACE FUNCTION public.fn_recalcular_provisoes_divida(p_caixinha_id UUID)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_cx                RECORD;
    v_total_guardado    NUMERIC := 0;
    v_falta             NUMERIC := 0;
    v_restante          NUMERIC := 0;
    v_rec_serie         RECORD;
    v_tem_serie         BOOLEAN := FALSE;
    v_valor_serie       NUMERIC := 0;
    v_pend              RECORD;
    v_teto_parcela      NUMERIC := 0;
    v_novo_valor        NUMERIC := 0;
    v_atualizados       INT := 0;
    v_cancelados        INT := 0;
    v_inseridos         INT := 0;
    v_ultima_data       DATE;
    v_dia_alvo          INT;
    v_dt_prox           DATE;
    v_ult_dia           INT;
    v_ano               INT;
    v_mes               INT;
    v_iter              INT := 0;
    v_total_finais      INT := 0;
    v_idx               INT := 0;
    v_lid               UUID;
    v_conta_alvo        UUID;
    v_pote_alvo         UUID;
    v_abater_alvo       BOOLEAN := FALSE;
BEGIN
    IF p_caixinha_id IS NULL THEN
        RETURN jsonb_build_object('sucesso', false, 'motivo', 'id_nulo');
    END IF;

    IF COALESCE(current_setting('dembase.recalculando_divida', true), '') = 'on' THEN
        RETURN jsonb_build_object('sucesso', true, 'ignorado', 'reentrada');
    END IF;

    SELECT * INTO v_cx FROM public.caixinhas_teto WHERE id = p_caixinha_id;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('sucesso', false, 'motivo', 'nao_encontrada');
    END IF;

    IF lower(COALESCE(v_cx.modalidade, 'provisao_mensal')) NOT IN ('divida', 'quitacao') THEN
        RETURN jsonb_build_object('sucesso', true, 'ignorado', 'nao_eh_divida');
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'on', true);

    -- Se inativa, cancela pendentes e desativa série
    IF COALESCE(v_cx.ativo, TRUE) = FALSE THEN
        DELETE FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento';
        GET DIAGNOSTICS v_cancelados = ROW_COUNT;

        UPDATE public.transacoes_recorrentes
           SET ativo = FALSE
         WHERE caixinha_id = p_caixinha_id
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND ativo = TRUE;

        PERFORM set_config('dembase.recalculando_divida', 'off', true);
        RETURN jsonb_build_object('sucesso', true, 'cancelados', v_cancelados, 'serie_encerrada', true);
    END IF;

    -- Total já guardado (acumulado pago = injeções + ajustes; fallback para lançamentos pagos)
    IF EXISTS (
        SELECT 1 FROM public.caixinhas_teto_movimentacoes
         WHERE caixinha_id = p_caixinha_id AND tipo IN ('injecao', 'ajuste')
    ) THEN
        SELECT COALESCE(SUM(valor), 0)
          INTO v_total_guardado
          FROM public.caixinhas_teto_movimentacoes
         WHERE caixinha_id = p_caixinha_id
           AND tipo IN ('injecao', 'ajuste');
    ELSE
        SELECT COALESCE(SUM(valor), 0)
          INTO v_total_guardado
          FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND status = 'Pago';
    END IF;

    v_total_guardado := GREATEST(0, ROUND(COALESCE(v_total_guardado, 0), 2));
    v_falta := GREATEST(0, ROUND(COALESCE(v_cx.valor_meta, 0) - v_total_guardado, 2));

    -- Busca série recorrente ativa mais recente de provisionamento para esta dívida (se houver)
    SELECT *
      INTO v_rec_serie
      FROM public.transacoes_recorrentes
     WHERE caixinha_id = p_caixinha_id
       AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
       AND ativo = TRUE
     ORDER BY criado_em DESC
     LIMIT 1;

    IF FOUND THEN
        v_tem_serie   := TRUE;
        v_valor_serie := ROUND(COALESCE(v_rec_serie.valor, 0), 2);
        v_conta_alvo  := COALESCE(v_rec_serie.conta_id, v_cx.conta_id);
        v_pote_alvo   := COALESCE(v_rec_serie.pote_id, v_cx.pote_id);
        v_abater_alvo := COALESCE(v_rec_serie.abater_ao_confirmar, FALSE);
        v_dia_alvo    := EXTRACT(DAY FROM COALESCE(v_rec_serie.data_inicio, CURRENT_DATE))::INT;
    ELSE
        v_conta_alvo  := v_cx.conta_id;
        v_pote_alvo   := v_cx.pote_id;
    END IF;

    -- Caso 1: Dívida já atingiu 100% -> cancela todas as provisões pendentes e encerra série
    IF v_falta <= 0 THEN
        DELETE FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento';
        GET DIAGNOSTICS v_cancelados = ROW_COUNT;

        IF v_tem_serie THEN
            UPDATE public.transacoes_recorrentes
               SET ativo = FALSE
             WHERE id = v_rec_serie.id;
        END IF;

        PERFORM set_config('dembase.recalculando_divida', 'off', true);
        RETURN jsonb_build_object(
            'sucesso', true,
            'falta_guardar', 0,
            'atualizados', 0,
            'cancelados', v_cancelados,
            'inseridos', 0,
            'serie_encerrada', true
        );
    END IF;

    -- Caso 2: Percorre provisões pendentes cronologicamente ajustando ao teto restante
    v_restante := v_falta;

    FOR v_pend IN
        SELECT id, valor, COALESCE(data_vencimento, data) AS dt_ref, recorrente_id, conta_id, pote_id, abater_ao_confirmar
          FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
         ORDER BY COALESCE(data_vencimento, data) ASC, criado_em ASC, id ASC
    LOOP
        IF v_restante <= 0 THEN
            DELETE FROM public.lancamentos WHERE id = v_pend.id;
            v_cancelados := v_cancelados + 1;
            CONTINUE;
        END IF;

        v_teto_parcela := ROUND(COALESCE(v_pend.valor, 0), 2);
        IF v_tem_serie AND v_pend.recorrente_id = v_rec_serie.id AND v_valor_serie > 0 THEN
            v_teto_parcela := GREATEST(v_teto_parcela, v_valor_serie);
        END IF;

        IF v_teto_parcela <= 0 THEN
            DELETE FROM public.lancamentos WHERE id = v_pend.id;
            v_cancelados := v_cancelados + 1;
            CONTINUE;
        END IF;

        v_novo_valor := LEAST(v_teto_parcela, v_restante);
        v_restante := ROUND(v_restante - v_novo_valor, 2);
        v_ultima_data := v_pend.dt_ref;

        IF ABS(v_novo_valor - ROUND(COALESCE(v_pend.valor, 0), 2)) >= 0.01 THEN
            UPDATE public.lancamentos
               SET valor = v_novo_valor,
                   atualizado_em = NOW()
             WHERE id = v_pend.id;
            v_atualizados := v_atualizados + 1;
        END IF;
    END LOOP;

    -- Caso 3: Se ainda sobrou saldo restante (ex: estorno de parcela paga ou aumento de meta)
    -- e há série recorrente ativa, projeta parcelas extras até completar exatamente 100%
    IF v_restante > 0 AND v_tem_serie AND v_valor_serie > 0 AND v_conta_alvo IS NOT NULL THEN
        IF v_ultima_data IS NULL THEN
            v_ultima_data := COALESCE(v_rec_serie.ultimo_lancamento, v_rec_serie.data_inicio, CURRENT_DATE);
        END IF;

        WHILE v_restante > 0 AND v_iter < 120 LOOP
            v_iter := v_iter + 1;
            v_dt_prox := (date_trunc('month', v_ultima_data) + (v_iter || ' month')::interval)::DATE;
            v_ano := EXTRACT(YEAR FROM v_dt_prox)::INT;
            v_mes := EXTRACT(MONTH FROM v_dt_prox)::INT;
            v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
            v_dt_prox := make_date(v_ano, v_mes, LEAST(COALESCE(v_dia_alvo, EXTRACT(DAY FROM v_ultima_data)::INT), v_ult_dia));

            v_novo_valor := LEAST(v_valor_serie, v_restante);
            v_restante := ROUND(v_restante - v_novo_valor, 2);

            INSERT INTO public.lancamentos (
                user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
                valor, data, data_vencimento, descricao, status,
                recorrente_id, serie_id, tipo_recorrencia, abater_ao_confirmar
            ) VALUES (
                v_cx.user_id, v_cx.user_id, 'Despesa', 'Provisionamento', 'Débito',
                v_conta_alvo, v_cx.categoria_id, v_cx.subcategoria_id, v_pote_alvo, p_caixinha_id,
                v_novo_valor, v_dt_prox, v_dt_prox,
                COALESCE(v_rec_serie.descricao, 'Provisão Dívida · ' || v_cx.nome),
                'Pendente',
                v_rec_serie.id, v_rec_serie.id, 'fixa', v_abater_alvo
            )
            ON CONFLICT (recorrente_id, data) WHERE (recorrente_id IS NOT NULL) DO NOTHING;

            IF FOUND THEN
                v_inseridos := v_inseridos + 1;
            END IF;
        END LOOP;
    END IF;

    -- Renumera parcela_atual / total_parcelas e sincroniza data_fim da série
    SELECT COUNT(*)::INT
      INTO v_total_finais
      FROM public.lancamentos
     WHERE caixinha_id = p_caixinha_id
       AND status = 'Pendente'
       AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento';

    IF v_total_finais > 0 THEN
        v_idx := 0;
        FOR v_lid IN
            SELECT id
              FROM public.lancamentos
             WHERE caixinha_id = p_caixinha_id
               AND status = 'Pendente'
               AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
             ORDER BY COALESCE(data_vencimento, data) ASC, criado_em ASC, id ASC
        LOOP
            v_idx := v_idx + 1;
            UPDATE public.lancamentos
               SET parcela_atual = v_idx,
                   total_parcelas = v_total_finais
             WHERE id = v_lid
               AND (parcela_atual IS DISTINCT FROM v_idx OR total_parcelas IS DISTINCT FROM v_total_finais);
        END LOOP;

        IF v_tem_serie THEN
            SELECT MAX(COALESCE(data_vencimento, data))
              INTO v_ultima_data
              FROM public.lancamentos
             WHERE recorrente_id = v_rec_serie.id
               AND status = 'Pendente';

            UPDATE public.transacoes_recorrentes
               SET data_fim = COALESCE(v_ultima_data, data_fim),
                   ultimo_lancamento = COALESCE(v_ultima_data, ultimo_lancamento),
                   quantidade = v_total_finais
             WHERE id = v_rec_serie.id;
        END IF;
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'off', true);

    RETURN jsonb_build_object(
        'sucesso', true,
        'falta_guardar', v_falta,
        'atualizados', v_atualizados,
        'cancelados', v_cancelados,
        'inseridos', v_inseridos,
        'total_pendentes', v_total_finais,
        'serie_encerrada', (v_falta <= 0)
    );
END;
$$;

-- 4. RPC agendar_provisao_divida (única ou recorrente mensal com teto inteligente e vínculo real)
CREATE OR REPLACE FUNCTION public.agendar_provisao_divida(
    p_caixinha_id UUID,
    p_valor NUMERIC,
    p_data_inicio DATE,
    p_conta_id UUID,
    p_pote_id UUID DEFAULT NULL,
    p_recorrente BOOLEAN DEFAULT FALSE,
    p_dia_vencimento INT DEFAULT NULL,
    p_abater_ao_confirmar BOOLEAN DEFAULT FALSE,
    p_substituir_pendentes BOOLEAN DEFAULT FALSE,
    p_descricao TEXT DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_cx                RECORD;
    v_uid               UUID;
    v_pote_alvo         UUID;
    v_total_guardado    NUMERIC := 0;
    v_falta             NUMERIC := 0;
    v_restante          NUMERIC := 0;
    v_valor_parcela     NUMERIC := ROUND(COALESCE(p_valor, 0), 2);
    v_desc              TEXT;
    v_dia_alvo          INT;
    v_dt_base           DATE;
    v_dt_parcela        DATE;
    v_ano               INT;
    v_mes               INT;
    v_ult_dia           INT;
    v_rec_id            UUID := NULL;
    v_qtd_parcelas      INT := 0;
    v_idx               INT := 0;
    v_val_atual         NUMERIC := 0;
    v_ids_criados       UUID[] := ARRAY[]::UUID[];
    v_novo_id           UUID;
    v_ultima_dt         DATE;
BEGIN
    IF p_caixinha_id IS NULL THEN
        RAISE EXCEPTION 'Provisão de dívida exige um DemBox vinculado (caixinha_id)' USING ERRCODE = 'check_violation';
    END IF;
    IF p_conta_id IS NULL THEN
        RAISE EXCEPTION 'Provisão de dívida exige uma conta bancária de origem (conta_id)' USING ERRCODE = 'check_violation';
    END IF;
    IF v_valor_parcela <= 0 THEN
        RAISE EXCEPTION 'Valor da provisão deve ser maior que zero';
    END IF;

    SELECT * INTO v_cx FROM public.caixinhas_teto WHERE id = p_caixinha_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'DemBox de dívida não encontrado';
    END IF;

    v_uid := COALESCE(v_cx.user_id, auth.uid());
    v_pote_alvo := COALESCE(p_pote_id, v_cx.pote_id);
    v_desc := COALESCE(NULLIF(TRIM(p_descricao), ''), 'Provisão Dívida · ' || v_cx.nome);
    v_dt_base := COALESCE(p_data_inicio, CURRENT_DATE);
    v_dia_alvo := LEAST(31, GREATEST(1, COALESCE(p_dia_vencimento, EXTRACT(DAY FROM v_dt_base)::INT)));

    -- Calcula quanto já foi guardado (acumulado pago)
    IF EXISTS (
        SELECT 1 FROM public.caixinhas_teto_movimentacoes
         WHERE caixinha_id = p_caixinha_id AND tipo IN ('injecao', 'ajuste')
    ) THEN
        SELECT COALESCE(SUM(valor), 0)
          INTO v_total_guardado
          FROM public.caixinhas_teto_movimentacoes
         WHERE caixinha_id = p_caixinha_id
           AND tipo IN ('injecao', 'ajuste');
    ELSE
        SELECT COALESCE(SUM(valor), 0)
          INTO v_total_guardado
          FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND status = 'Pago';
    END IF;

    v_total_guardado := GREATEST(0, ROUND(COALESCE(v_total_guardado, 0), 2));
    v_falta := GREATEST(0, ROUND(COALESCE(v_cx.valor_meta, 0) - v_total_guardado, 2));

    IF COALESCE(v_cx.valor_meta, 0) > 0 AND v_falta <= 0 THEN
        RETURN jsonb_build_object(
            'sucesso', true,
            'qtd_criadas', 0,
            'falta_guardar', 0,
            'mensagem', 'Dívida já atingiu 100% do valor total.'
        );
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'on', true);

    IF p_substituir_pendentes THEN
        DELETE FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento';

        UPDATE public.transacoes_recorrentes
           SET ativo = FALSE
         WHERE caixinha_id = p_caixinha_id
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND ativo = TRUE;
    END IF;

    -- Atualiza vínculos padrão do DemBox se necessário
    UPDATE public.caixinhas_teto
       SET conta_id = COALESCE(p_conta_id, conta_id),
           pote_id  = COALESCE(v_pote_alvo, pote_id),
           atualizado_em = NOW()
     WHERE id = p_caixinha_id;

    -- Caso A: Provisão única agendada
    IF NOT COALESCE(p_recorrente, FALSE) THEN
        v_val_atual := CASE
            WHEN COALESCE(v_cx.valor_meta, 0) > 0 THEN LEAST(v_valor_parcela, v_falta)
            ELSE v_valor_parcela
        END;

        v_ano := EXTRACT(YEAR FROM v_dt_base)::INT;
        v_mes := EXTRACT(MONTH FROM v_dt_base)::INT;
        v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
        v_dt_parcela := make_date(v_ano, v_mes, LEAST(v_dia_alvo, v_ult_dia));

        INSERT INTO public.lancamentos (
            user_id, perfil_id, tipo, subtipo, forma_movimentacao,
            conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
            valor, data, data_vencimento, descricao, status,
            tipo_recorrencia, abater_ao_confirmar, parcela_atual, total_parcelas
        ) VALUES (
            v_uid, v_uid, 'Despesa', 'Provisionamento', 'Débito',
            p_conta_id, v_cx.categoria_id, v_cx.subcategoria_id, v_pote_alvo, p_caixinha_id,
            v_val_atual, v_dt_parcela, v_dt_parcela, v_desc, 'Pendente',
            'unica', COALESCE(p_abater_ao_confirmar, FALSE), 1, 1
        )
        RETURNING id INTO v_novo_id;

        v_ids_criados := array_append(v_ids_criados, v_novo_id);
        PERFORM set_config('dembase.recalculando_divida', 'off', true);

        RETURN jsonb_build_object(
            'sucesso', true,
            'recorrente', false,
            'qtd_criadas', 1,
            'lancamento_ids', to_jsonb(v_ids_criados),
            'valor_total_agendado', v_val_atual,
            'falta_guardar', v_falta
        );
    END IF;

    -- Caso B: Provisão recorrente mensal com Teto Inteligente & Auto-Stop
    IF COALESCE(v_cx.valor_meta, 0) <= 0 THEN
        PERFORM set_config('dembase.recalculando_divida', 'off', true);
        RAISE EXCEPTION 'Defina o Valor Total da Dívida para agendar provisão recorrente';
    END IF;

    v_qtd_parcelas := LEAST(120, CEIL(v_falta / v_valor_parcela)::INT);

    v_ano := EXTRACT(YEAR FROM v_dt_base)::INT;
    v_mes := EXTRACT(MONTH FROM v_dt_base)::INT;
    v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
    v_dt_parcela := make_date(v_ano, v_mes, LEAST(v_dia_alvo, v_ult_dia));

    INSERT INTO public.transacoes_recorrentes (
        user_id, tipo, subtipo, forma_movimentacao,
        conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
        valor, descricao, frequencia, data_inicio, ativo, modo,
        status_padrao, quantidade, abater_ao_confirmar
    ) VALUES (
        v_uid, 'Despesa', 'Provisionamento', 'Débito',
        p_conta_id, v_cx.categoria_id, v_cx.subcategoria_id, v_pote_alvo, p_caixinha_id,
        v_valor_parcela, v_desc, 'mensal', v_dt_parcela, TRUE, 'fixa',
        'Pendente', v_qtd_parcelas, COALESCE(p_abater_ao_confirmar, FALSE)
    )
    RETURNING id INTO v_rec_id;

    v_restante := v_falta;
    v_ultima_dt := v_dt_parcela;

    FOR v_idx IN 0..(v_qtd_parcelas - 1) LOOP
        EXIT WHEN v_restante <= 0;

        v_dt_parcela := (make_date(EXTRACT(YEAR FROM v_dt_base)::INT, EXTRACT(MONTH FROM v_dt_base)::INT, 1) + (v_idx || ' month')::interval)::DATE;
        v_ano := EXTRACT(YEAR FROM v_dt_parcela)::INT;
        v_mes := EXTRACT(MONTH FROM v_dt_parcela)::INT;
        v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
        v_dt_parcela := make_date(v_ano, v_mes, LEAST(v_dia_alvo, v_ult_dia));

        v_val_atual := LEAST(v_valor_parcela, v_restante);
        v_restante := ROUND(v_restante - v_val_atual, 2);
        v_ultima_dt := v_dt_parcela;

        INSERT INTO public.lancamentos (
            user_id, perfil_id, tipo, subtipo, forma_movimentacao,
            conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
            valor, data, data_vencimento, descricao, status,
            recorrente_id, serie_id, tipo_recorrencia, abater_ao_confirmar,
            parcela_atual, total_parcelas
        ) VALUES (
            v_uid, v_uid, 'Despesa', 'Provisionamento', 'Débito',
            p_conta_id, v_cx.categoria_id, v_cx.subcategoria_id, v_pote_alvo, p_caixinha_id,
            v_val_atual, v_dt_parcela, v_dt_parcela, v_desc, 'Pendente',
            v_rec_id, v_rec_id, 'fixa', COALESCE(p_abater_ao_confirmar, FALSE),
            v_idx + 1, v_qtd_parcelas
        )
        RETURNING id INTO v_novo_id;

        v_ids_criados := array_append(v_ids_criados, v_novo_id);
    END LOOP;

    UPDATE public.transacoes_recorrentes
       SET data_fim = v_ultima_dt,
           ultimo_lancamento = v_ultima_dt,
           quantidade = array_length(v_ids_criados, 1)
     WHERE id = v_rec_id;

    PERFORM set_config('dembase.recalculando_divida', 'off', true);

    RETURN jsonb_build_object(
        'sucesso', true,
        'recorrente', true,
        'recorrente_id', v_rec_id,
        'qtd_criadas', COALESCE(array_length(v_ids_criados, 1), 0),
        'lancamento_ids', to_jsonb(v_ids_criados),
        'data_fim', v_ultima_dt::TEXT,
        'valor_total_agendado', v_falta,
        'falta_guardar', v_falta
    );
END;
$$;

-- 5. Corrige fn_trg_caixinhas_teto_sincronizar_provisoes: NUNCA apagar provisões pendentes de dívida ativa
CREATE OR REPLACE FUNCTION public.fn_trg_caixinhas_teto_sincronizar_provisoes()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
BEGIN
    IF COALESCE(current_setting('dembase.pular_recalculo', true), '') = 'on' THEN
        RETURN COALESCE(NEW, OLD);
    END IF;

    IF TG_OP = 'DELETE' THEN
        DELETE FROM public.lancamentos
        WHERE caixinha_id = OLD.id
          AND status = 'Pendente'
          AND LOWER(COALESCE(subtipo, '')) = 'provisionamento';
        RETURN OLD;
    ELSE
        IF LOWER(COALESCE(NEW.modalidade, 'provisao_mensal')) IN ('divida', 'quitacao') THEN
            IF COALESCE(NEW.ativo, TRUE) = FALSE THEN
                DELETE FROM public.lancamentos
                WHERE caixinha_id = NEW.id
                  AND status = 'Pendente'
                  AND LOWER(COALESCE(subtipo, '')) = 'provisionamento';
                UPDATE public.transacoes_recorrentes
                   SET ativo = FALSE
                 WHERE caixinha_id = NEW.id
                   AND LOWER(COALESCE(subtipo, '')) = 'provisionamento'
                   AND ativo = TRUE;
            ELSIF TG_OP = 'UPDATE' AND (NEW.valor_meta IS DISTINCT FROM OLD.valor_meta) THEN
                PERFORM public.fn_recalcular_provisoes_divida(NEW.id);
            END IF;
            RETURN NEW;
        END IF;

        PERFORM public.fn_sincronizar_provisoes_caixinha(NEW.id, 12);
        RETURN NEW;
    END IF;
END;
$function$;

-- 6. Atualiza fn_trg_sincronizar_provisionamento_caixinha com:
--    - "Já abater ao confirmar" (criação/atualização idempotente de Consumo Caixinha vinculado)
--    - Estorno atômico ao reverter/excluir provisão paga (remove injeção + abatimento vinculado)
--    - Recálculo automático do cronograma de provisões futuras em DemBoxes de Dívida
CREATE OR REPLACE FUNCTION public.fn_trg_sincronizar_provisionamento_caixinha()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_anterior      NUMERIC := 0;
    v_data_efetiva  DATE;
    v_old_eh_prov   BOOLEAN := FALSE;
    v_new_eh_prov   BOOLEAN := FALSE;
    v_old_eh_divida BOOLEAN := FALSE;
    v_new_eh_divida BOOLEAN := FALSE;
    v_cx_nome       TEXT;
    v_abat_id       UUID;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.caixinha_id IS NOT NULL AND LOWER(COALESCE(TRIM(OLD.subtipo), '')) = 'provisionamento' THEN
            SELECT (LOWER(COALESCE(modalidade, 'provisao_mensal')) IN ('divida', 'quitacao'))
              INTO v_old_eh_divida
              FROM public.caixinhas_teto
             WHERE id = OLD.caixinha_id;

            -- Remove injeção vinculada
            DELETE FROM public.caixinhas_teto_movimentacoes
             WHERE lancamento_id = OLD.id
               AND tipo = 'injecao';

            -- Estorno atômico de eventual abatimento automático vinculado a esta provisão
            FOR v_abat_id IN
                SELECT id FROM public.lancamentos WHERE provisao_origem_id = OLD.id
            LOOP
                DELETE FROM public.caixinhas_teto_movimentacoes WHERE lancamento_id = v_abat_id;
                DELETE FROM public.lancamentos WHERE id = v_abat_id;
            END LOOP;

            PERFORM public.fn_recalcular_saldo_caixinha(OLD.caixinha_id);

            IF v_old_eh_divida AND OLD.status = 'Pago' THEN
                PERFORM public.fn_recalcular_provisoes_divida(OLD.caixinha_id);
            END IF;
        END IF;
        RETURN OLD;
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.caixinha_id IS NOT NULL
           AND LOWER(COALESCE(TRIM(NEW.subtipo), '')) = 'provisionamento'
           AND NEW.status = 'Pago' THEN
            v_data_efetiva := COALESCE(NEW.data_pagamento, NEW.data, CURRENT_DATE);

            SELECT (LOWER(COALESCE(modalidade, 'provisao_mensal')) IN ('divida', 'quitacao')), nome
              INTO v_new_eh_divida, v_cx_nome
              FROM public.caixinhas_teto
             WHERE id = NEW.caixinha_id;

            IF NOT EXISTS (
                SELECT 1 FROM public.caixinhas_teto_movimentacoes
                 WHERE lancamento_id = NEW.id AND tipo = 'injecao'
            ) THEN
                SELECT COALESCE(saldo_atual, 0) INTO v_anterior
                  FROM public.caixinhas_teto WHERE id = NEW.caixinha_id;

                INSERT INTO public.caixinhas_teto_movimentacoes (
                    caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, data, lancamento_id
                ) VALUES (
                    NEW.caixinha_id,
                    NEW.user_id,
                    'injecao',
                    NEW.valor,
                    v_anterior,
                    v_anterior + NEW.valor,
                    COALESCE(NEW.descricao, 'Aporte / Provisão no DemBox'),
                    v_data_efetiva,
                    NEW.id
                );
            ELSE
                UPDATE public.caixinhas_teto_movimentacoes
                   SET caixinha_id = NEW.caixinha_id,
                       valor       = NEW.valor,
                       data        = v_data_efetiva,
                       descricao   = COALESCE(NEW.descricao, descricao)
                 WHERE lancamento_id = NEW.id
                   AND tipo = 'injecao';
            END IF;

            -- Opção "Já abater da dívida ao confirmar"
            IF COALESCE(NEW.abater_ao_confirmar, FALSE) AND v_new_eh_divida THEN
                IF NOT EXISTS (
                    SELECT 1 FROM public.lancamentos WHERE provisao_origem_id = NEW.id
                ) THEN
                    INSERT INTO public.lancamentos (
                        user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                        conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
                        membro_id, valor, data, data_vencimento, data_pagamento,
                        descricao, status, provisao_origem_id
                    ) VALUES (
                        NEW.user_id, COALESCE(NEW.perfil_id, NEW.user_id), 'Despesa', 'Consumo Caixinha', 'Caixinha',
                        NULL, NEW.categoria_id, NEW.subcategoria_id, NEW.pote_id, NEW.caixinha_id,
                        NEW.membro_id, NEW.valor, v_data_efetiva, v_data_efetiva, v_data_efetiva,
                        'Abatimento automático · ' || COALESCE(v_cx_nome, 'Dívida'), 'Pago', NEW.id
                    )
                    RETURNING id INTO v_abat_id;

                    INSERT INTO public.caixinhas_teto_movimentacoes (
                        caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, data, lancamento_id
                    ) VALUES (
                        NEW.caixinha_id, NEW.user_id, 'deducao', NEW.valor,
                        v_anterior + NEW.valor, v_anterior,
                        'Abatimento automático · ' || COALESCE(v_cx_nome, 'Dívida'),
                        v_data_efetiva, v_abat_id
                    );
                END IF;
            END IF;

            PERFORM public.fn_recalcular_saldo_caixinha(NEW.caixinha_id);

            IF v_new_eh_divida THEN
                PERFORM public.fn_recalcular_provisoes_divida(NEW.caixinha_id);
            END IF;
        END IF;
        RETURN NEW;
    END IF;

    -- TG_OP = 'UPDATE'
    v_old_eh_prov := (OLD.caixinha_id IS NOT NULL AND LOWER(COALESCE(TRIM(OLD.subtipo), '')) = 'provisionamento');
    v_new_eh_prov := (NEW.caixinha_id IS NOT NULL AND LOWER(COALESCE(TRIM(NEW.subtipo), '')) = 'provisionamento');

    IF OLD.caixinha_id IS NOT NULL THEN
        SELECT (LOWER(COALESCE(modalidade, 'provisao_mensal')) IN ('divida', 'quitacao'))
          INTO v_old_eh_divida
          FROM public.caixinhas_teto
         WHERE id = OLD.caixinha_id;
    END IF;

    IF NEW.caixinha_id IS NOT NULL THEN
        SELECT (LOWER(COALESCE(modalidade, 'provisao_mensal')) IN ('divida', 'quitacao')), nome
          INTO v_new_eh_divida, v_cx_nome
          FROM public.caixinhas_teto
         WHERE id = NEW.caixinha_id;
    END IF;

    -- Caso A: deixou de ser provisionamento pago ou mudou de caixinha -> estorno atômico
    IF v_old_eh_prov AND (
        NOT v_new_eh_prov
        OR NEW.caixinha_id IS DISTINCT FROM OLD.caixinha_id
        OR NEW.status <> 'Pago'
    ) THEN
        DELETE FROM public.caixinhas_teto_movimentacoes
         WHERE lancamento_id = OLD.id
           AND tipo = 'injecao';

        FOR v_abat_id IN
            SELECT id FROM public.lancamentos WHERE provisao_origem_id = OLD.id
        LOOP
            DELETE FROM public.caixinhas_teto_movimentacoes WHERE lancamento_id = v_abat_id;
            DELETE FROM public.lancamentos WHERE id = v_abat_id;
        END LOOP;

        PERFORM public.fn_recalcular_saldo_caixinha(OLD.caixinha_id);

        IF v_old_eh_divida AND OLD.status = 'Pago' THEN
            PERFORM public.fn_recalcular_provisoes_divida(OLD.caixinha_id);
        END IF;
    END IF;

    -- Caso B: é provisionamento Pago (Pendente → Pago, ou edição de valor/data/caixinha/abater enquanto Pago)
    IF v_new_eh_prov AND NEW.status = 'Pago' THEN
        v_data_efetiva := COALESCE(NEW.data_pagamento, NEW.data, CURRENT_DATE);

        IF EXISTS (
            SELECT 1 FROM public.caixinhas_teto_movimentacoes
             WHERE lancamento_id = NEW.id AND tipo = 'injecao'
        ) THEN
            UPDATE public.caixinhas_teto_movimentacoes
               SET caixinha_id = NEW.caixinha_id,
                   valor       = NEW.valor,
                   data        = v_data_efetiva,
                   descricao   = COALESCE(NEW.descricao, descricao)
             WHERE lancamento_id = NEW.id
               AND tipo = 'injecao';
        ELSE
            SELECT COALESCE(saldo_atual, 0) INTO v_anterior
              FROM public.caixinhas_teto WHERE id = NEW.caixinha_id;

            INSERT INTO public.caixinhas_teto_movimentacoes (
                caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, data, lancamento_id
            ) VALUES (
                NEW.caixinha_id,
                NEW.user_id,
                'injecao',
                NEW.valor,
                v_anterior,
                v_anterior + NEW.valor,
                COALESCE(NEW.descricao, 'Aporte / Provisão no DemBox'),
                v_data_efetiva,
                NEW.id
            );
        END IF;

        -- Sincroniza abatimento automático vinculado se abater_ao_confirmar = TRUE
        IF COALESCE(NEW.abater_ao_confirmar, FALSE) AND v_new_eh_divida THEN
            SELECT id INTO v_abat_id
              FROM public.lancamentos
             WHERE provisao_origem_id = NEW.id
             LIMIT 1;

            IF v_abat_id IS NULL THEN
                INSERT INTO public.lancamentos (
                    user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                    conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
                    membro_id, valor, data, data_vencimento, data_pagamento,
                    descricao, status, provisao_origem_id
                ) VALUES (
                    NEW.user_id, COALESCE(NEW.perfil_id, NEW.user_id), 'Despesa', 'Consumo Caixinha', 'Caixinha',
                    NULL, NEW.categoria_id, NEW.subcategoria_id, NEW.pote_id, NEW.caixinha_id,
                    NEW.membro_id, NEW.valor, v_data_efetiva, v_data_efetiva, v_data_efetiva,
                    'Abatimento automático · ' || COALESCE(v_cx_nome, 'Dívida'), 'Pago', NEW.id
                )
                RETURNING id INTO v_abat_id;

                INSERT INTO public.caixinhas_teto_movimentacoes (
                    caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, data, lancamento_id
                ) VALUES (
                    NEW.caixinha_id, NEW.user_id, 'deducao', NEW.valor,
                    v_anterior + NEW.valor, v_anterior,
                    'Abatimento automático · ' || COALESCE(v_cx_nome, 'Dívida'),
                    v_data_efetiva, v_abat_id
                );
            ELSE
                UPDATE public.lancamentos
                   SET caixinha_id = NEW.caixinha_id,
                       valor = NEW.valor,
                       data = v_data_efetiva,
                       data_vencimento = v_data_efetiva,
                       data_pagamento = v_data_efetiva,
                       atualizado_em = NOW()
                 WHERE id = v_abat_id;

                UPDATE public.caixinhas_teto_movimentacoes
                   SET caixinha_id = NEW.caixinha_id,
                       valor = NEW.valor,
                       data = v_data_efetiva
                 WHERE lancamento_id = v_abat_id
                   AND tipo = 'deducao';
            END IF;
        ELSIF NOT COALESCE(NEW.abater_ao_confirmar, FALSE) AND COALESCE(OLD.abater_ao_confirmar, FALSE) THEN
            FOR v_abat_id IN
                SELECT id FROM public.lancamentos WHERE provisao_origem_id = NEW.id
            LOOP
                DELETE FROM public.caixinhas_teto_movimentacoes WHERE lancamento_id = v_abat_id;
                DELETE FROM public.lancamentos WHERE id = v_abat_id;
            END LOOP;
        END IF;

        PERFORM public.fn_recalcular_saldo_caixinha(NEW.caixinha_id);

        IF v_new_eh_divida AND (OLD.status IS DISTINCT FROM NEW.status OR OLD.valor IS DISTINCT FROM NEW.valor) THEN
            PERFORM public.fn_recalcular_provisoes_divida(NEW.caixinha_id);
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

-- 7. Atualiza gerar_lancamentos_recorrentes para não gerar além do teto de dívida
CREATE OR REPLACE FUNCTION public.gerar_lancamentos_recorrentes(p_ate date DEFAULT ((CURRENT_DATE + '1 year'::interval))::date)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_user_id UUID := auth.uid();
    rec RECORD;
    v_dt DATE;
    v_max_dt DATE;
    v_fatura_id UUID;
    v_inseridos INT := 0;
    v_passo INT;
    v_consumo BOOLEAN;
    v_eh_prov_divida BOOLEAN;
BEGIN
    FOR rec IN
        SELECT *
        FROM public.transacoes_recorrentes
        WHERE ativo = TRUE
          AND modo = 'fixa'
          AND (v_user_id IS NULL OR user_id = v_user_id)
    LOOP
        -- Provisões recorrentes de Dívida são gerenciadas exclusivamente pelo Teto Inteligente
        v_eh_prov_divida := FALSE;
        IF rec.caixinha_id IS NOT NULL AND lower(COALESCE(rec.subtipo, '')) = 'provisionamento' THEN
            SELECT (lower(COALESCE(modalidade, 'provisao_mensal')) IN ('divida', 'quitacao'))
              INTO v_eh_prov_divida
              FROM public.caixinhas_teto
             WHERE id = rec.caixinha_id;
        END IF;
        IF COALESCE(v_eh_prov_divida, FALSE) THEN
            CONTINUE;
        END IF;

        v_consumo := rec.caixinha_id IS NOT NULL
                     AND lower(COALESCE(rec.subtipo, '')) <> 'provisionamento';
        v_dt := COALESCE(rec.ultimo_lancamento, rec.data_inicio);
        v_max_dt := v_dt;
        v_passo := 1;

        LOOP
            v_dt := fn_calcular_proxima_data(COALESCE(rec.ultimo_lancamento, rec.data_inicio), rec.frequencia, v_passo);
            EXIT WHEN v_dt > p_ate OR (rec.data_fim IS NOT NULL AND v_dt > rec.data_fim);

            v_fatura_id := NULL;
            IF rec.cartao_id IS NOT NULL AND NOT v_consumo THEN
                v_fatura_id := fn_obter_ou_criar_fatura_para_compra(rec.cartao_id, rec.user_id, v_dt);
            END IF;

            INSERT INTO public.lancamentos (
                user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                conta_id, cartao_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
                valor, data, hora, descricao, status, regra,
                fatura_id, recorrente_id, tipo_recorrencia
            ) VALUES (
                rec.user_id, rec.user_id, rec.tipo,
                CASE WHEN v_consumo THEN 'Consumo Caixinha' ELSE COALESCE(rec.subtipo, rec.tipo, 'Geral') END,
                CASE WHEN v_consumo THEN 'Caixinha' ELSE rec.forma_movimentacao END,
                CASE WHEN v_consumo THEN NULL ELSE rec.conta_id END,
                CASE WHEN v_consumo THEN NULL ELSE rec.cartao_id END,
                rec.categoria_id, rec.subcategoria_id, rec.pote_id, rec.caixinha_id,
                rec.valor, v_dt, rec.hora, COALESCE(rec.descricao, rec.tipo, 'Lançamento'),
                COALESCE(rec.status_padrao, 'Pendente')::status_lancamento,
                CASE WHEN rec.regra IS NOT NULL AND rec.regra <> '' THEN rec.regra::regra_financeira ELSE NULL END,
                v_fatura_id, rec.id, 'fixa'
            )
            ON CONFLICT (recorrente_id, data) WHERE (recorrente_id IS NOT NULL) DO NOTHING;

            IF FOUND THEN
                v_inseridos := v_inseridos + 1;
            END IF;

            v_max_dt := v_dt;
            v_passo := v_passo + 1;
        END LOOP;

        IF v_max_dt > COALESCE(rec.ultimo_lancamento, rec.data_inicio) THEN
            UPDATE public.transacoes_recorrentes
            SET ultimo_lancamento = v_max_dt
            WHERE id = rec.id;
        END IF;
    END LOOP;

    RETURN jsonb_build_object('sucesso', true, 'total_gerados', v_inseridos);
END;
$function$;

-- 8. Atualiza get_resumo_demboxes_periodo para preservar acumulativo em Dívidas na virada de mês
--    e expor recorrente_id, serie_id, abater_ao_confirmar, parcela_atual e total_parcelas
CREATE OR REPLACE FUNCTION public.get_resumo_demboxes_periodo(
    p_data_inicio date,
    p_data_fim date
)
RETURNS jsonb
LANGUAGE plpgsql
STABLE SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid        UUID := COALESCE(auth.uid(), (SELECT id FROM public.perfis LIMIT 1));
    v_ini        DATE := COALESCE(p_data_inicio, date_trunc('month', CURRENT_DATE)::DATE);
    v_fim        DATE := COALESCE(p_data_fim, (date_trunc('month', CURRENT_DATE) + INTERVAL '1 month' - INTERVAL '1 day')::DATE);
    v_demboxes   JSONB := '[]'::jsonb;
    v_resumo     JSONB;
BEGIN
    WITH dados AS (
        SELECT
            cx.id,
            cx.nome,
            cx.cor,
            cx.icone,
            COALESCE(cx.modalidade, 'provisao_mensal') AS modalidade,
            (LOWER(COALESCE(cx.modalidade, 'provisao_mensal')) IN ('divida', 'quitacao')) AS eh_divida,
            cx.credor,
            COALESCE(cx.valor_meta, 0) AS valor_meta,
            cx.pote_id,
            p.nome AS pote_nome,
            p.cor  AS pote_cor,
            cx.conta_id,
            -- Saldo anterior ao início do período (carry-over)
            ROUND(
                COALESCE((
                    SELECT SUM(m.valor) FROM public.caixinhas_teto_movimentacoes m
                     WHERE m.caixinha_id = cx.id AND m.tipo IN ('injecao', 'ajuste') AND m.data < v_ini
                ), 0)
                - COALESCE((
                    SELECT SUM(l.valor) FROM public.lancamentos l
                     WHERE l.caixinha_id = cx.id
                       AND lower(l.tipo) LIKE 'despesa%'
                       AND LOWER(COALESCE(TRIM(l.subtipo), '')) <> 'provisionamento'
                       AND l.status = 'Pago'
                       AND COALESCE(l.data_vencimento, l.data) < v_ini
                ), 0)
                - COALESCE((
                    SELECT SUM(m.valor) FROM public.caixinhas_teto_movimentacoes m
                     WHERE m.caixinha_id = cx.id AND m.tipo = 'deducao' AND m.lancamento_id IS NULL AND m.data < v_ini
                ), 0),
                2
            ) AS saldo_anterior,
            -- Aportes/ajustes efetivados no período
            ROUND(COALESCE((
                SELECT SUM(m.valor) FROM public.caixinhas_teto_movimentacoes m
                 WHERE m.caixinha_id = cx.id AND m.tipo IN ('injecao', 'ajuste') AND m.data BETWEEN v_ini AND v_fim
            ), 0), 2) AS aportes_periodo,
            -- Total guardado acumulativo global (para dívidas)
            ROUND(COALESCE((
                SELECT SUM(m.valor) FROM public.caixinhas_teto_movimentacoes m
                 WHERE m.caixinha_id = cx.id AND m.tipo IN ('injecao', 'ajuste')
            ), 0), 2) AS total_guardado_global,
            -- Provisão agendada (Provisionamento Pendente estritamente no período)
            ROUND(COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                 WHERE l.caixinha_id = cx.id
                   AND LOWER(COALESCE(TRIM(l.subtipo), '')) = 'provisionamento'
                   AND l.status = 'Pendente'
                   AND COALESCE(l.data_vencimento, l.data) BETWEEN v_ini AND v_fim
            ), 0), 2) AS provisao_agendada,
            -- Lista de provisões pendentes no período para baixa em 1 clique
            COALESCE((
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'id',                  l.id,
                        'valor',               l.valor,
                        'data',                l.data::TEXT,
                        'data_vencimento',     COALESCE(l.data_vencimento, l.data)::TEXT,
                        'conta_id',            l.conta_id,
                        'descricao',           l.descricao,
                        'recorrente_id',       l.recorrente_id,
                        'serie_id',            l.serie_id,
                        'tipo_recorrencia',    COALESCE(l.tipo_recorrencia, 'unica'),
                        'abater_ao_confirmar', COALESCE(l.abater_ao_confirmar, FALSE),
                        'parcela_atual',       l.parcela_atual,
                        'total_parcelas',      l.total_parcelas
                    )
                    ORDER BY COALESCE(l.data_vencimento, l.data) ASC, l.criado_em ASC
                )
                FROM public.lancamentos l
                WHERE l.caixinha_id = cx.id
                  AND LOWER(COALESCE(TRIM(l.subtipo), '')) = 'provisionamento'
                  AND l.status = 'Pendente'
                  AND COALESCE(l.data_vencimento, l.data) BETWEEN v_ini AND v_fim
            ), '[]'::jsonb) AS provisoes_pendentes,
            -- Consumido (Pago) no período
            ROUND(COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                 WHERE l.caixinha_id = cx.id
                   AND lower(l.tipo) LIKE 'despesa%'
                   AND LOWER(COALESCE(TRIM(l.subtipo), '')) <> 'provisionamento'
                   AND l.status = 'Pago'
                   AND COALESCE(l.data_vencimento, l.data) BETWEEN v_ini AND v_fim
            ), 0), 2) AS valor_consumido_periodo,
            -- Previsto (Pendente) no período
            ROUND(COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                 WHERE l.caixinha_id = cx.id
                   AND lower(l.tipo) LIKE 'despesa%'
                   AND LOWER(COALESCE(TRIM(l.subtipo), '')) <> 'provisionamento'
                   AND l.status = 'Pendente'
                   AND COALESCE(l.data_vencimento, l.data) BETWEEN v_ini AND v_fim
            ), 0), 2) AS valor_previsto_periodo,
            COALESCE(cx.saldo_atual, 0)    AS saldo_disponivel_global,
            COALESCE(cx.valor_abatido, 0)  AS valor_consumido_global,
            COALESCE(cx.valor_previsto, 0) AS valor_previsto_global
        FROM public.caixinhas_teto cx
        LEFT JOIN public.potes p ON p.id = cx.pote_id
        WHERE cx.user_id = v_uid
          AND COALESCE(cx.ativo, TRUE) = TRUE
          AND COALESCE(cx.tipo_box, 'padrao') <> 'fatura'
          AND public.fn_membro_visivel(cx.membro_id)
    ),
    calc AS (
        SELECT
            d.*,
            CASE
                WHEN d.eh_divida THEN ROUND(d.saldo_disponivel_global, 2)
                ELSE ROUND(d.saldo_anterior + d.aportes_periodo - d.valor_consumido_periodo, 2)
            END AS saldo_disponivel,
            CASE
                WHEN d.eh_divida THEN ROUND(d.saldo_disponivel_global - d.valor_previsto_periodo, 2)
                ELSE ROUND((d.saldo_anterior + d.aportes_periodo - d.valor_consumido_periodo) - d.valor_previsto_periodo, 2)
            END AS cobertura,
            CASE
                WHEN d.eh_divida THEN GREATEST(0, ROUND(d.valor_meta - GREATEST(0, d.total_guardado_global), 2))
                ELSE ROUND(
                    GREATEST(0, d.valor_previsto_periodo - GREATEST(0, d.saldo_anterior + d.aportes_periodo - d.valor_consumido_periodo))
                    + ABS(LEAST(0, d.saldo_anterior + d.aportes_periodo - d.valor_consumido_periodo)),
                    2
                )
            END AS falta_provisionar
        FROM dados d
    )
    SELECT
        COALESCE(jsonb_agg(
            jsonb_build_object(
                'id',                      c.id,
                'nome',                    c.nome,
                'cor',                     c.cor,
                'icone',                   c.icone,
                'modalidade',              c.modalidade,
                'credor',                  c.credor,
                'valor_meta',              c.valor_meta,
                'pote_id',                 c.pote_id,
                'pote_nome',               c.pote_nome,
                'pote_cor',                c.pote_cor,
                'conta_id',                c.conta_id,
                'saldo_anterior',          c.saldo_anterior,
                'aportes_periodo',         c.aportes_periodo,
                'provisao_agendada',       c.provisao_agendada,
                'provisoes_pendentes',     c.provisoes_pendentes,
                'valor_consumido',         CASE WHEN c.eh_divida THEN c.valor_consumido_global ELSE c.valor_consumido_periodo END,
                'total_gasto',             CASE WHEN c.eh_divida THEN c.valor_consumido_global ELSE c.valor_consumido_periodo END,
                'valor_previsto',          c.valor_previsto_periodo,
                'total_previsto',          c.valor_previsto_periodo,
                'saldo_disponivel',        c.saldo_disponivel,
                'saldo_atual',             c.saldo_disponivel,
                'cobertura',               c.cobertura,
                'falta_provisionar',       c.falta_provisionar,
                'total_guardado_global',   GREATEST(0, c.total_guardado_global),
                'saldo_disponivel_global', c.saldo_disponivel_global,
                'valor_consumido_global',  c.valor_consumido_global,
                'valor_previsto_global',   c.valor_previsto_global
            ) ORDER BY c.nome
        ), '[]'::jsonb),
        jsonb_build_object(
            'total_compromissos',      COALESCE(SUM(c.valor_consumido_periodo + c.valor_previsto_periodo), 0),
            'total_guardado',          COALESCE(SUM(GREATEST(0, c.saldo_disponivel)), 0),
            'total_saldo_liquido',     COALESCE(SUM(c.saldo_disponivel), 0),
            'total_falta_guardar',     COALESCE(SUM(c.falta_provisionar), 0),
            'total_consumido',         COALESCE(SUM(c.valor_consumido_periodo), 0),
            'total_previsto',          COALESCE(SUM(c.valor_previsto_periodo), 0),
            'total_provisao_agendada', COALESCE(SUM(c.provisao_agendada), 0),
            'total_cobertura',         COALESCE(SUM(c.cobertura), 0),
            'qtd_demboxes',            COUNT(*)::INT
        )
    INTO v_demboxes, v_resumo
    FROM calc c;

    RETURN jsonb_build_object(
        'data_inicio',      v_ini::TEXT,
        'data_fim',         v_fim::TEXT,
        'demboxes',         v_demboxes,
        'resumo_executivo', COALESCE(v_resumo, '{}'::jsonb)
    );
END;
$$;

NOTIFY pgrst, 'reload schema';
