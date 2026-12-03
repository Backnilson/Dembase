-- =============================================================================
-- DemBase v3 — Migration 042: Provisão Agendada (Pendente → Pago) em DemBoxes
-- =============================================================================
-- Escopo (100% aditivo, CREATE OR REPLACE, sem DROP destrutivo e sem tocar em contas):
--   1. fn_eh_despesa_orcamento_ativa(): Provisionamento (Pago OU Pendente) conta no
--      orçamento dos 6 Potes; Consumo Caixinha continua neutro (zero dupla contagem).
--   2. fn_trg_sincronizar_provisionamento_caixinha():
--      - Enquanto Pendente: NÃO cria injeção em caixinhas_teto_movimentacoes.
--      - Ao ir para Pago (INSERT Pago ou UPDATE Pendente → Pago): cria injeção
--        idempotente (por lancamento_id) com data = COALESCE(data_pagamento, data, CURRENT_DATE)
--        e recalcula saldo do DemBox.
--      - Ao reverter Pago → Pendente ou DELETE: remove injeção vinculada e recalcula.
--      - Ao editar valor/caixinha enquanto Pago: atualiza injeção e recalcula origem/destino.
--   3. get_resumo_demboxes_periodo(): adiciona provisao_agendada e provisoes_pendentes
--      por DemBox + total_provisao_agendada no resumo_executivo.
-- =============================================================================

-- 1. Invariante 6 Potes: Provisionamento (Pago ou Pendente) reserva orçamento; Consumo Caixinha é neutro
CREATE OR REPLACE FUNCTION public.fn_eh_despesa_orcamento_ativa(
    p_caixinha_id UUID,
    p_subtipo TEXT,
    p_status TEXT
)
RETURNS BOOLEAN
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT CASE
        WHEN p_caixinha_id IS NULL THEN TRUE
        WHEN LOWER(COALESCE(TRIM(p_subtipo), '')) = 'provisionamento' THEN TRUE
        ELSE FALSE
    END;
$$;

-- 2. Trigger AFTER INSERT OR UPDATE OR DELETE em public.lancamentos para Provisionamento Agendado
CREATE OR REPLACE FUNCTION public.fn_trg_sincronizar_provisionamento_caixinha()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_anterior     NUMERIC := 0;
    v_data_efetiva DATE;
    v_old_eh_prov  BOOLEAN := FALSE;
    v_new_eh_prov  BOOLEAN := FALSE;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.caixinha_id IS NOT NULL AND LOWER(COALESCE(TRIM(OLD.subtipo), '')) = 'provisionamento' THEN
            DELETE FROM public.caixinhas_teto_movimentacoes
             WHERE lancamento_id = OLD.id
               AND tipo = 'injecao';
            PERFORM public.fn_recalcular_saldo_caixinha(OLD.caixinha_id);
        END IF;
        RETURN OLD;
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.caixinha_id IS NOT NULL
           AND LOWER(COALESCE(TRIM(NEW.subtipo), '')) = 'provisionamento'
           AND NEW.status = 'Pago' THEN
            v_data_efetiva := COALESCE(NEW.data_pagamento, NEW.data, CURRENT_DATE);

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

            PERFORM public.fn_recalcular_saldo_caixinha(NEW.caixinha_id);
        END IF;
        RETURN NEW;
    END IF;

    -- TG_OP = 'UPDATE'
    v_old_eh_prov := (OLD.caixinha_id IS NOT NULL AND LOWER(COALESCE(TRIM(OLD.subtipo), '')) = 'provisionamento');
    v_new_eh_prov := (NEW.caixinha_id IS NOT NULL AND LOWER(COALESCE(TRIM(NEW.subtipo), '')) = 'provisionamento');

    -- Caso A: deixou de ser provisionamento pago ou mudou de caixinha -> remove injeção anterior e recalcula caixinha antiga
    IF v_old_eh_prov AND (
        NOT v_new_eh_prov
        OR NEW.caixinha_id IS DISTINCT FROM OLD.caixinha_id
        OR NEW.status <> 'Pago'
    ) THEN
        DELETE FROM public.caixinhas_teto_movimentacoes
         WHERE lancamento_id = OLD.id
           AND tipo = 'injecao';
        PERFORM public.fn_recalcular_saldo_caixinha(OLD.caixinha_id);
    END IF;

    -- Caso B: é provisionamento Pago (Pendente → Pago, ou edição de valor/data/caixinha enquanto Pago)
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

        PERFORM public.fn_recalcular_saldo_caixinha(NEW.caixinha_id);
    END IF;

    RETURN NEW;
END;
$$;

-- 3. Atualiza get_resumo_demboxes_periodo para expor provisao_agendada e provisoes_pendentes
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
            -- Provisão agendada (Provisionamento Pendente no período)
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
                        'id',              l.id,
                        'valor',           l.valor,
                        'data',            l.data::TEXT,
                        'data_vencimento', COALESCE(l.data_vencimento, l.data)::TEXT,
                        'conta_id',        l.conta_id,
                        'descricao',       l.descricao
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
          AND public.fn_membro_visivel(cx.membro_id)
    ),
    calc AS (
        SELECT
            d.*,
            ROUND(d.saldo_anterior + d.aportes_periodo - d.valor_consumido_periodo, 2) AS saldo_disponivel,
            ROUND((d.saldo_anterior + d.aportes_periodo - d.valor_consumido_periodo) - d.valor_previsto_periodo, 2) AS cobertura,
            ROUND(
                GREATEST(0, d.valor_previsto_periodo - GREATEST(0, d.saldo_anterior + d.aportes_periodo - d.valor_consumido_periodo))
                + ABS(LEAST(0, d.saldo_anterior + d.aportes_periodo - d.valor_consumido_periodo)),
                2
            ) AS falta_provisionar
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
                'valor_consumido',         c.valor_consumido_periodo,
                'total_gasto',             c.valor_consumido_periodo,
                'valor_previsto',          c.valor_previsto_periodo,
                'total_previsto',          c.valor_previsto_periodo,
                'saldo_disponivel',        c.saldo_disponivel,
                'saldo_atual',             c.saldo_disponivel,
                'cobertura',               c.cobertura,
                'falta_provisionar',       c.falta_provisionar,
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
