-- =============================================================================
-- DemBase v3 — Migration 047: Painel Interativo de Parcelas + Rebalanceamento Bidirecional
-- =============================================================================
-- 100% aditiva e segura (CREATE OR REPLACE, ADD COLUMN IF NOT EXISTS, zero DROP):
--   1. Colunas aditivas:
--      - lancamentos.valor_personalizado (BOOLEAN NOT NULL DEFAULT FALSE)
--      - caixinhas_teto.meses_pulados (JSONB NOT NULL DEFAULT '[]'::jsonb)
--   2. fn_recalcular_provisoes_divida() evoluída:
--      - Preserva parcelas personalizadas (valor_personalizado = TRUE)
--      - Absorve sobras/faltas nas parcelas automáticas do fim (encolhe ou estende)
--      - Nunca cria parcelas em meses_pulados nem pendências fantasma de R$ 0,00
--      - Mantém invariante 100% exato: Já Guardado + Soma(Pendentes) = Valor Total
--   3. fn_trg_sincronizar_provisionamento_caixinha() evoluída:
--      - Rebalanceamento bidirecional automático quando o valor de uma provisão
--        Pendente de dívida é editado diretamente na tela de Despesas/Lançamentos.
--   4. Novas RPCs:
--      - rebalancear_parcela_divida(p_caixinha_id, p_lancamento_id, p_novo_valor, p_mes_referencia)
--      - deslocar_parcela_divida_mes(p_lancamento_id, p_nova_data, p_modo)
--      - redistribuir_parcelas_divida_padrao(p_caixinha_id, p_valor_base)
-- =============================================================================

-- 1. Colunas aditivas seguras
ALTER TABLE public.lancamentos
    ADD COLUMN IF NOT EXISTS valor_personalizado BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE public.caixinhas_teto
    ADD COLUMN IF NOT EXISTS meses_pulados JSONB NOT NULL DEFAULT '[]'::jsonb;

-- 2. Motor SQL de Rebalanceamento (Preserva Personalizadas + Respeita Meses Pulados + Invariante 100%)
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
    v_soma_custom       NUMERIC := 0;
    v_restante          NUMERIC := 0;
    v_rec_serie         RECORD;
    v_tem_serie         BOOLEAN := FALSE;
    v_valor_base        NUMERIC := 0;
    v_pend              RECORD;
    v_novo_valor        NUMERIC := 0;
    v_atualizados       INT := 0;
    v_cancelados        INT := 0;
    v_inseridos         INT := 0;
    v_ultima_data       DATE;
    v_dia_alvo          INT := 10;
    v_dt_prox           DATE;
    v_ult_dia           INT;
    v_ano               INT;
    v_mes               INT;
    v_ym_str            TEXT;
    v_passo             INT := 0;
    v_iter              INT := 0;
    v_total_finais      INT := 0;
    v_idx               INT := 0;
    v_lid               UUID;
    v_conta_alvo        UUID;
    v_pote_alvo         UUID;
    v_abater_alvo       BOOLEAN := FALSE;
    v_pulados           TEXT[] := ARRAY[]::TEXT[];
    v_ocupados          TEXT[] := ARRAY[]::TEXT[];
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

    -- Carrega meses pulados da dívida
    SELECT COALESCE(array_agg(DISTINCT LEFT(TRIM(elem), 7)), ARRAY[]::TEXT[])
      INTO v_pulados
      FROM jsonb_array_elements_text(COALESCE(v_cx.meses_pulados, '[]'::jsonb)) elem
     WHERE LENGTH(TRIM(elem)) >= 7;

    -- Calcula total já guardado (acumulado pago, imutável)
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

    -- Busca série recorrente ativa mais recente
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
        v_valor_base  := ROUND(COALESCE(v_rec_serie.valor, 0), 2);
        v_conta_alvo  := COALESCE(v_rec_serie.conta_id, v_cx.conta_id);
        v_pote_alvo   := COALESCE(v_rec_serie.pote_id, v_cx.pote_id);
        v_abater_alvo := COALESCE(v_rec_serie.abater_ao_confirmar, FALSE);
        v_dia_alvo    := EXTRACT(DAY FROM COALESCE(v_rec_serie.data_inicio, CURRENT_DATE))::INT;
    ELSE
        v_conta_alvo  := v_cx.conta_id;
        v_pote_alvo   := v_cx.pote_id;
    END IF;

    -- Caso 1: Dívida atingiu 100% -> cancela pendentes e encerra série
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

    -- Fallback de valor-base caso não haja série recorrente formal mas existam parcelas pendentes
    IF v_valor_base <= 0 THEN
        SELECT COALESCE(MAX(valor), 0)
          INTO v_valor_base
          FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND COALESCE(valor_personalizado, FALSE) = FALSE;
    END IF;

    -- Soma das parcelas personalizadas pendentes
    SELECT COALESCE(SUM(valor), 0)
      INTO v_soma_custom
      FROM public.lancamentos
     WHERE caixinha_id = p_caixinha_id
       AND status = 'Pendente'
       AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
       AND COALESCE(valor_personalizado, FALSE) = TRUE;

    v_soma_custom := ROUND(COALESCE(v_soma_custom, 0), 2);

    IF v_soma_custom > v_falta THEN
        -- Excesso mesmo entre personalizadas: remove todas as automáticas e corta personalizadas pelo fim
        DELETE FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND COALESCE(valor_personalizado, FALSE) = FALSE;
        GET DIAGNOSTICS v_cancelados = ROW_COUNT;

        v_restante := v_falta;
        FOR v_pend IN
            SELECT id, valor
              FROM public.lancamentos
             WHERE caixinha_id = p_caixinha_id
               AND status = 'Pendente'
               AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
               AND COALESCE(valor_personalizado, FALSE) = TRUE
             ORDER BY COALESCE(data_vencimento, data) ASC, criado_em ASC, id ASC
        LOOP
            IF v_restante <= 0 THEN
                DELETE FROM public.lancamentos WHERE id = v_pend.id;
                v_cancelados := v_cancelados + 1;
                CONTINUE;
            END IF;
            v_novo_valor := LEAST(ROUND(COALESCE(v_pend.valor, 0), 2), v_restante);
            v_restante := ROUND(v_restante - v_novo_valor, 2);
            IF ABS(v_novo_valor - ROUND(COALESCE(v_pend.valor, 0), 2)) >= 0.01 THEN
                UPDATE public.lancamentos
                   SET valor = v_novo_valor,
                       atualizado_em = NOW()
                 WHERE id = v_pend.id;
                v_atualizados := v_atualizados + 1;
            END IF;
        END LOOP;
    ELSE
        -- Preserva 100% das personalizadas e absorve o restante nas parcelas automáticas
        v_restante := ROUND(v_falta - v_soma_custom, 2);

        FOR v_pend IN
            SELECT id, valor, COALESCE(data_vencimento, data) AS dt_ref
              FROM public.lancamentos
             WHERE caixinha_id = p_caixinha_id
               AND status = 'Pendente'
               AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
               AND COALESCE(valor_personalizado, FALSE) = FALSE
             ORDER BY COALESCE(data_vencimento, data) ASC, criado_em ASC, id ASC
        LOOP
            IF v_restante <= 0 THEN
                DELETE FROM public.lancamentos WHERE id = v_pend.id;
                v_cancelados := v_cancelados + 1;
                CONTINUE;
            END IF;

            v_novo_valor := CASE
                WHEN v_valor_base > 0 THEN LEAST(v_valor_base, v_restante)
                ELSE LEAST(ROUND(COALESCE(v_pend.valor, 0), 2), v_restante)
            END;
            v_restante := ROUND(v_restante - v_novo_valor, 2);

            IF ABS(v_novo_valor - ROUND(COALESCE(v_pend.valor, 0), 2)) >= 0.01 THEN
                UPDATE public.lancamentos
                   SET valor = v_novo_valor,
                       atualizado_em = NOW()
                 WHERE id = v_pend.id;
                v_atualizados := v_atualizados + 1;
            END IF;
        END LOOP;

        -- Se ainda falta saldo a planejar e há série recorrente ativa (ou valor-base),
        -- adiciona novas parcelas automáticas no final (pulando meses já ocupados ou pulados)
        IF v_restante > 0 AND v_tem_serie AND v_valor_base > 0 AND v_conta_alvo IS NOT NULL THEN
            SELECT COALESCE(array_agg(DISTINCT to_char(COALESCE(data_vencimento, data), 'YYYY-MM')), ARRAY[]::TEXT[]),
                   MAX(COALESCE(data_vencimento, data))
              INTO v_ocupados, v_ultima_data
              FROM public.lancamentos
             WHERE caixinha_id = p_caixinha_id
               AND status = 'Pendente'
               AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento';

            IF v_ultima_data IS NULL THEN
                v_ultima_data := COALESCE(v_rec_serie.ultimo_lancamento, v_rec_serie.data_inicio, CURRENT_DATE);
            END IF;

            v_passo := 0;
            v_iter := 0;
            WHILE v_restante > 0 AND v_iter < 120 LOOP
                v_passo := v_passo + 1;
                v_dt_prox := (date_trunc('month', v_ultima_data) + (v_passo || ' month')::interval)::DATE;
                v_ano := EXTRACT(YEAR FROM v_dt_prox)::INT;
                v_mes := EXTRACT(MONTH FROM v_dt_prox)::INT;
                v_ym_str := LPAD(v_ano::TEXT, 4, '0') || '-' || LPAD(v_mes::TEXT, 2, '0');

                IF v_ym_str = ANY(v_ocupados) OR v_ym_str = ANY(v_pulados) THEN
                    IF v_passo > 240 THEN EXIT; END IF;
                    CONTINUE;
                END IF;

                v_iter := v_iter + 1;
                v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
                v_dt_prox := make_date(v_ano, v_mes, LEAST(COALESCE(v_dia_alvo, 10), v_ult_dia));

                v_novo_valor := LEAST(v_valor_base, v_restante);
                v_restante := ROUND(v_restante - v_novo_valor, 2);
                v_ocupados := array_append(v_ocupados, v_ym_str);

                INSERT INTO public.lancamentos (
                    user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                    conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
                    valor, data, data_vencimento, descricao, status,
                    recorrente_id, serie_id, tipo_recorrencia,
                    abater_ao_confirmar, valor_personalizado
                ) VALUES (
                    v_cx.user_id, v_cx.user_id, 'Despesa', 'Provisionamento', 'Débito',
                    v_conta_alvo, v_cx.categoria_id, v_cx.subcategoria_id, v_pote_alvo, p_caixinha_id,
                    v_novo_valor, v_dt_prox, v_dt_prox,
                    COALESCE(v_rec_serie.descricao, 'Provisão Dívida · ' || v_cx.nome),
                    'Pendente',
                    v_rec_serie.id, v_rec_serie.id, 'fixa',
                    v_abater_alvo, FALSE
                )
                ON CONFLICT (recorrente_id, data) WHERE (recorrente_id IS NOT NULL) DO NOTHING;

                IF FOUND THEN
                    v_inseridos := v_inseridos + 1;
                END IF;
            END LOOP;
        END IF;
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

-- 3. Trigger de Provisionamento evoluído: sync bidirecional ao editar valor de Pendente nas Despesas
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

    -- Caso B: é provisionamento Pago (Pendente → Pago, ou edição enquanto Pago)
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

    -- Caso C (NOVO - Sync Bidirecional): edição manual do valor de uma provisão Pendente de Dívida
    IF v_new_eh_prov
       AND v_new_eh_divida
       AND NEW.status = 'Pendente'
       AND OLD.status = 'Pendente'
       AND (OLD.valor IS DISTINCT FROM NEW.valor)
       AND COALESCE(current_setting('dembase.recalculando_divida', true), '') <> 'on' THEN
        IF NOT COALESCE(NEW.valor_personalizado, FALSE) THEN
            PERFORM set_config('dembase.recalculando_divida', 'on', true);
            UPDATE public.lancamentos
               SET valor_personalizado = TRUE
             WHERE id = NEW.id;
            PERFORM set_config('dembase.recalculando_divida', 'off', true);
        END IF;
        PERFORM public.fn_recalcular_provisoes_divida(NEW.caixinha_id);
    END IF;

    RETURN NEW;
END;
$$;

-- 4. RPC rebalancear_parcela_divida (aumentar, diminuir, pular/zerar ou reativar mês pulado)
CREATE OR REPLACE FUNCTION public.rebalancear_parcela_divida(
    p_caixinha_id UUID,
    p_lancamento_id UUID DEFAULT NULL,
    p_novo_valor NUMERIC DEFAULT 0,
    p_mes_referencia TEXT DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_cx            RECORD;
    v_lanc          RECORD;
    v_rec           RECORD;
    v_val           NUMERIC := ROUND(COALESCE(p_novo_valor, 0), 2);
    v_ym            TEXT;
    v_pulados       TEXT[] := ARRAY[]::TEXT[];
    v_ano           INT;
    v_mes           INT;
    v_dia_alvo      INT := 10;
    v_ult_dia       INT;
    v_dt_nova       DATE;
    v_res_recalc    JSONB;
BEGIN
    SELECT * INTO v_cx FROM public.caixinhas_teto WHERE id = p_caixinha_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'DemBox de dívida não encontrado';
    END IF;

    SELECT COALESCE(array_agg(DISTINCT LEFT(TRIM(elem), 7)), ARRAY[]::TEXT[])
      INTO v_pulados
      FROM jsonb_array_elements_text(COALESCE(v_cx.meses_pulados, '[]'::jsonb)) elem
     WHERE LENGTH(TRIM(elem)) >= 7;

    IF p_lancamento_id IS NOT NULL THEN
        SELECT * INTO v_lanc FROM public.lancamentos WHERE id = p_lancamento_id AND caixinha_id = p_caixinha_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Parcela pendente não encontrada nesta dívida';
        END IF;
        IF v_lanc.status = 'Pago' THEN
            RAISE EXCEPTION 'Parcelas já Pagas são imutáveis e não podem ser alteradas pelo rebalanceamento';
        END IF;
        v_ym := to_char(COALESCE(v_lanc.data_vencimento, v_lanc.data), 'YYYY-MM');
    ELSE
        v_ym := LEFT(TRIM(COALESCE(p_mes_referencia, '')), 7);
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'on', true);

    IF v_val <= 0 THEN
        -- Pular mês: remove pendência fantasma (zero R$ 0,00 em Despesas) e registra mês em meses_pulados
        IF p_lancamento_id IS NOT NULL THEN
            DELETE FROM public.lancamentos WHERE id = p_lancamento_id;
        END IF;
        IF v_ym IS NOT NULL AND LENGTH(v_ym) = 7 AND NOT (v_ym = ANY(v_pulados)) THEN
            v_pulados := array_append(v_pulados, v_ym);
        END IF;
        UPDATE public.caixinhas_teto
           SET meses_pulados = to_jsonb(ARRAY(SELECT DISTINCT unnest(v_pulados) ORDER BY 1)),
               atualizado_em = NOW()
         WHERE id = p_caixinha_id;
    ELSE
        -- Valor > 0: remove eventual marcação de pulado e atualiza/insere parcela personalizada
        IF v_ym IS NOT NULL AND LENGTH(v_ym) = 7 THEN
            v_pulados := array_remove(v_pulados, v_ym);
            UPDATE public.caixinhas_teto
               SET meses_pulados = to_jsonb(ARRAY(SELECT DISTINCT unnest(v_pulados) ORDER BY 1)),
                   atualizado_em = NOW()
             WHERE id = p_caixinha_id;
        END IF;

        IF p_lancamento_id IS NOT NULL THEN
            UPDATE public.lancamentos
               SET valor = v_val,
                   valor_personalizado = TRUE,
                   atualizado_em = NOW()
             WHERE id = p_lancamento_id;
        ELSIF v_ym IS NOT NULL AND LENGTH(v_ym) = 7 THEN
            -- Reativar mês pulado
            SELECT *
              INTO v_rec
              FROM public.transacoes_recorrentes
             WHERE caixinha_id = p_caixinha_id
               AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
             ORDER BY ativo DESC, criado_em DESC
             LIMIT 1;

            v_ano := SUBSTRING(v_ym FROM 1 FOR 4)::INT;
            v_mes := SUBSTRING(v_ym FROM 6 FOR 2)::INT;
            v_dia_alvo := COALESCE(EXTRACT(DAY FROM v_rec.data_inicio)::INT, 10);
            v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
            v_dt_nova := make_date(v_ano, v_mes, LEAST(v_dia_alvo, v_ult_dia));

            INSERT INTO public.lancamentos (
                user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
                valor, data, data_vencimento, descricao, status,
                recorrente_id, serie_id, tipo_recorrencia,
                abater_ao_confirmar, valor_personalizado
            ) VALUES (
                v_cx.user_id, v_cx.user_id, 'Despesa', 'Provisionamento', 'Débito',
                COALESCE(v_rec.conta_id, v_cx.conta_id), v_cx.categoria_id, v_cx.subcategoria_id,
                COALESCE(v_rec.pote_id, v_cx.pote_id), p_caixinha_id,
                v_val, v_dt_nova, v_dt_nova,
                COALESCE(v_rec.descricao, 'Provisão Dívida · ' || v_cx.nome),
                'Pendente',
                v_rec.id, v_rec.id, CASE WHEN v_rec.id IS NOT NULL THEN 'fixa' ELSE 'unica' END,
                COALESCE(v_rec.abater_ao_confirmar, FALSE), TRUE
            );
        END IF;
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'off', true);
    v_res_recalc := public.fn_recalcular_provisoes_divida(p_caixinha_id);

    RETURN jsonb_build_object(
        'sucesso', true,
        'caixinha_id', p_caixinha_id,
        'mes_ref', v_ym,
        'novo_valor', v_val,
        'recalculo', v_res_recalc
    );
END;
$$;

-- 5. RPC deslocar_parcela_divida_mes (Sync Bidirecional por mudança de data nas Despesas)
CREATE OR REPLACE FUNCTION public.deslocar_parcela_divida_mes(
    p_lancamento_id UUID,
    p_nova_data DATE,
    p_modo TEXT DEFAULT 'cascata'
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_lanc          RECORD;
    v_cx            RECORD;
    v_dt_orig       DATE;
    v_ym_orig       TEXT;
    v_ym_dest       TEXT;
    v_delta_meses   INT;
    v_pulados       TEXT[] := ARRAY[]::TEXT[];
    v_item          RECORD;
    v_dt_novo       DATE;
    v_ano           INT;
    v_mes           INT;
    v_ult_dia       INT;
    v_dest_id       UUID;
    v_dest_val      NUMERIC;
    v_res_recalc    JSONB;
BEGIN
    SELECT * INTO v_lanc FROM public.lancamentos WHERE id = p_lancamento_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Lançamento de provisão não encontrado';
    END IF;
    IF v_lanc.status = 'Pago' THEN
        RAISE EXCEPTION 'Parcela já Paga não pode ser deslocada em cascata';
    END IF;
    IF v_lanc.caixinha_id IS NULL THEN
        RAISE EXCEPTION 'Provisão sem DemBox vinculado';
    END IF;

    SELECT * INTO v_cx FROM public.caixinhas_teto WHERE id = v_lanc.caixinha_id;
    v_dt_orig := COALESCE(v_lanc.data_vencimento, v_lanc.data);
    v_ym_orig := to_char(v_dt_orig, 'YYYY-MM');
    v_ym_dest := to_char(p_nova_data, 'YYYY-MM');

    -- Mesmo mês: apenas muda o dia sem alterar valores ou meses pulados
    IF v_ym_orig = v_ym_dest THEN
        UPDATE public.lancamentos
           SET data = p_nova_data,
               data_vencimento = p_nova_data,
               atualizado_em = NOW()
         WHERE id = p_lancamento_id;
        RETURN jsonb_build_object('sucesso', true, 'acao', 'apenas_dia', 'nova_data', p_nova_data::TEXT);
    END IF;

    v_delta_meses := (EXTRACT(YEAR FROM p_nova_data)::INT - EXTRACT(YEAR FROM v_dt_orig)::INT) * 12
                   + (EXTRACT(MONTH FROM p_nova_data)::INT - EXTRACT(MONTH FROM v_dt_orig)::INT);

    SELECT COALESCE(array_agg(DISTINCT LEFT(TRIM(elem), 7)), ARRAY[]::TEXT[])
      INTO v_pulados
      FROM jsonb_array_elements_text(COALESCE(v_cx.meses_pulados, '[]'::jsonb)) elem
     WHERE LENGTH(TRIM(elem)) >= 7;

    IF NOT (v_ym_orig = ANY(v_pulados)) THEN
        v_pulados := array_append(v_pulados, v_ym_orig);
    END IF;
    v_pulados := array_remove(v_pulados, v_ym_dest);

    PERFORM set_config('dembase.recalculando_divida', 'on', true);

    UPDATE public.caixinhas_teto
       SET meses_pulados = to_jsonb(ARRAY(SELECT DISTINCT unnest(v_pulados) ORDER BY 1)),
           atualizado_em = NOW()
     WHERE id = v_lanc.caixinha_id;

    IF lower(COALESCE(p_modo, 'cascata')) = 'cascata' THEN
        -- Desloca em ordem reversa (quando delta > 0) ou crescente (quando delta < 0) para evitar colisão de unique(recorrente_id, data)
        IF v_delta_meses >= 0 THEN
            FOR v_item IN
                SELECT id, COALESCE(data_vencimento, data) AS dt_ref
                  FROM public.lancamentos
                 WHERE caixinha_id = v_lanc.caixinha_id
                   AND status = 'Pendente'
                   AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
                   AND COALESCE(data_vencimento, data) >= v_dt_orig
                 ORDER BY COALESCE(data_vencimento, data) DESC, id DESC
            LOOP
                IF v_item.id = p_lancamento_id THEN
                    v_dt_novo := p_nova_data;
                ELSE
                    v_dt_novo := (date_trunc('month', v_item.dt_ref) + (v_delta_meses || ' month')::interval)::DATE;
                    v_ano := EXTRACT(YEAR FROM v_dt_novo)::INT;
                    v_mes := EXTRACT(MONTH FROM v_dt_novo)::INT;
                    v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
                    v_dt_novo := make_date(v_ano, v_mes, LEAST(EXTRACT(DAY FROM v_item.dt_ref)::INT, v_ult_dia));
                END IF;
                UPDATE public.lancamentos
                   SET data = v_dt_novo,
                       data_vencimento = v_dt_novo,
                       atualizado_em = NOW()
                 WHERE id = v_item.id;
            END LOOP;
        ELSE
            FOR v_item IN
                SELECT id, COALESCE(data_vencimento, data) AS dt_ref
                  FROM public.lancamentos
                 WHERE caixinha_id = v_lanc.caixinha_id
                   AND status = 'Pendente'
                   AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
                   AND COALESCE(data_vencimento, data) >= v_dt_orig
                 ORDER BY COALESCE(data_vencimento, data) ASC, id ASC
            LOOP
                IF v_item.id = p_lancamento_id THEN
                    v_dt_novo := p_nova_data;
                ELSE
                    v_dt_novo := (date_trunc('month', v_item.dt_ref) + (v_delta_meses || ' month')::interval)::DATE;
                    v_ano := EXTRACT(YEAR FROM v_dt_novo)::INT;
                    v_mes := EXTRACT(MONTH FROM v_dt_novo)::INT;
                    v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
                    v_dt_novo := make_date(v_ano, v_mes, LEAST(EXTRACT(DAY FROM v_item.dt_ref)::INT, v_ult_dia));
                END IF;
                UPDATE public.lancamentos
                   SET data = v_dt_novo,
                       data_vencimento = v_dt_novo,
                       atualizado_em = NOW()
                 WHERE id = v_item.id;
            END LOOP;
        END IF;
    ELSE
        -- Modo acumular: se já existe parcela no mês destino, soma nela e remove a original
        SELECT id, valor
          INTO v_dest_id, v_dest_val
          FROM public.lancamentos
         WHERE caixinha_id = v_lanc.caixinha_id
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND id <> p_lancamento_id
           AND to_char(COALESCE(data_vencimento, data), 'YYYY-MM') = v_ym_dest
         ORDER BY COALESCE(data_vencimento, data) ASC
         LIMIT 1;

        IF v_dest_id IS NOT NULL THEN
            UPDATE public.lancamentos
               SET valor = ROUND(COALESCE(v_dest_val, 0) + COALESCE(v_lanc.valor, 0), 2),
                   valor_personalizado = TRUE,
                   atualizado_em = NOW()
             WHERE id = v_dest_id;
            DELETE FROM public.lancamentos WHERE id = p_lancamento_id;
        ELSE
            UPDATE public.lancamentos
               SET data = p_nova_data,
                   data_vencimento = p_nova_data,
                   atualizado_em = NOW()
             WHERE id = p_lancamento_id;
        END IF;
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'off', true);
    v_res_recalc := public.fn_recalcular_provisoes_divida(v_lanc.caixinha_id);

    RETURN jsonb_build_object(
        'sucesso', true,
        'acao', lower(COALESCE(p_modo, 'cascata')),
        'delta_meses', v_delta_meses,
        'mes_pulado', v_ym_orig,
        'recalculo', v_res_recalc
    );
END;
$$;

-- 6. RPC redistribuir_parcelas_divida_padrao (atalho "Redistribuir igualmente")
CREATE OR REPLACE FUNCTION public.redistribuir_parcelas_divida_padrao(
    p_caixinha_id UUID,
    p_valor_base NUMERIC DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_res JSONB;
BEGIN
    PERFORM set_config('dembase.recalculando_divida', 'on', true);

    UPDATE public.caixinhas_teto
       SET meses_pulados = '[]'::jsonb,
           atualizado_em = NOW()
     WHERE id = p_caixinha_id;

    UPDATE public.lancamentos
       SET valor_personalizado = FALSE,
           atualizado_em = NOW()
     WHERE caixinha_id = p_caixinha_id
       AND status = 'Pendente'
       AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento';

    IF p_valor_base IS NOT NULL AND p_valor_base > 0 THEN
        UPDATE public.transacoes_recorrentes
           SET valor = ROUND(p_valor_base, 2)
         WHERE caixinha_id = p_caixinha_id
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND ativo = TRUE;
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'off', true);
    v_res := public.fn_recalcular_provisoes_divida(p_caixinha_id);
    RETURN jsonb_build_object('sucesso', true, 'caixinha_id', p_caixinha_id, 'recalculo', v_res);
END;
$$;

NOTIFY pgrst, 'reload schema';
