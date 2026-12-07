-- =============================================================================
-- DemBase v3 — Migration 048: Sistemática Mensal Auditável de DemBoxes
-- =============================================================================
-- Fórmula Mensal por Competência (modalidade = provisao_mensal):
--   Saldo(M) = Saldo_Anterior_Puxado(M-1)
--            + Provisoes_Aportes(M)
--            + Ajustes_Fechamento(M)
--            - Gastos_Reais_DemBox(M)
--
-- Mudanças:
--   1. get_resumo_demboxes_periodo(p_data_inicio, p_data_fim):
--      - Para provisao_mensal, saldo_disponivel NÃO soma mais saldo_anterior
--        implicitamente; o saldo anterior só entra no mês M quando puxado
--        explicitamente (gravando ajuste +X em M e -X no último dia de M-1).
--      - Inclui deduções avulsas (lancamento_id IS NULL) do período em
--        valor_consumido_periodo.
--      - Preserva 100% o modo cumulativo para DemBoxes de Dívida / Quitação.
--   2. transferir_saldo_mes_dembox(...):
--      - Ao transferir de um mês anterior (M-1) para mês posterior (M), grava
--        a saída no último dia de M-1 (ex: 30/11) e a entrada no primeiro dia
--        de M (ex: 01/12), fechando M-1 limpo e zerando saldo_anterior em M.
-- =============================================================================

CREATE OR REPLACE FUNCTION public.get_resumo_demboxes_periodo(
    p_data_inicio date,
    p_data_fim date
)
RETURNS jsonb
LANGUAGE plpgsql
STABLE SECURITY DEFINER
SET search_path TO 'public'
AS $function$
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
            -- Saldo anterior não puxado / não zerado estritamente antes de v_ini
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
            -- Aportes, saldos puxados e ajustes estritamente na competência [v_ini, v_fim]
            ROUND(COALESCE((
                SELECT SUM(m.valor) FROM public.caixinhas_teto_movimentacoes m
                 WHERE m.caixinha_id = cx.id AND m.tipo IN ('injecao', 'ajuste') AND m.data BETWEEN v_ini AND v_fim
            ), 0), 2) AS aportes_periodo,
            -- Total guardado acumulado global (usado em Dívida / Quitação)
            ROUND(COALESCE((
                SELECT SUM(m.valor) FROM public.caixinhas_teto_movimentacoes m
                 WHERE m.caixinha_id = cx.id AND m.tipo IN ('injecao', 'ajuste')
            ), 0), 2) AS total_guardado_global,
            -- Provisões agendadas (Pendente) no período
            ROUND(COALESCE((
                SELECT SUM(l.valor) FROM public.lancamentos l
                 WHERE l.caixinha_id = cx.id
                   AND LOWER(COALESCE(TRIM(l.subtipo), '')) = 'provisionamento'
                   AND l.status = 'Pendente'
                   AND COALESCE(l.data_vencimento, l.data) BETWEEN v_ini AND v_fim
            ), 0), 2) AS provisao_agendada,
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
            -- Gastos reais consumidos (Pago) + deduções avulsas estritamente na competência [v_ini, v_fim]
            ROUND(
                COALESCE((
                    SELECT SUM(l.valor) FROM public.lancamentos l
                     WHERE l.caixinha_id = cx.id
                       AND lower(l.tipo) LIKE 'despesa%'
                       AND LOWER(COALESCE(TRIM(l.subtipo), '')) <> 'provisionamento'
                       AND l.status = 'Pago'
                       AND COALESCE(l.data_vencimento, l.data) BETWEEN v_ini AND v_fim
                ), 0)
                + COALESCE((
                    SELECT SUM(m.valor) FROM public.caixinhas_teto_movimentacoes m
                     WHERE m.caixinha_id = cx.id
                       AND m.tipo = 'deducao'
                       AND m.lancamento_id IS NULL
                       AND m.data BETWEEN v_ini AND v_fim
                ), 0),
                2
            ) AS valor_consumido_periodo,
            -- Gastos previstos (Pendente) na competência [v_ini, v_fim]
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
                ELSE ROUND(d.aportes_periodo - d.valor_consumido_periodo, 2)
            END AS saldo_disponivel,
            CASE
                WHEN d.eh_divida THEN ROUND(d.saldo_disponivel_global - d.valor_previsto_periodo, 2)
                ELSE ROUND((d.aportes_periodo - d.valor_consumido_periodo) - d.valor_previsto_periodo, 2)
            END AS cobertura,
            CASE
                WHEN d.eh_divida THEN GREATEST(0, ROUND(d.valor_meta - GREATEST(0, d.total_guardado_global), 2))
                ELSE ROUND(
                    GREATEST(0, d.valor_previsto_periodo - GREATEST(0, d.aportes_periodo - d.valor_consumido_periodo))
                    + ABS(LEAST(0, d.aportes_periodo - d.valor_consumido_periodo)),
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
$function$;

CREATE OR REPLACE FUNCTION public.transferir_saldo_mes_dembox(
    p_caixinha_id uuid,
    p_mes_origem text,
    p_mes_destino text,
    p_valor numeric,
    p_descricao text DEFAULT NULL::text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_uid         UUID := auth.uid();
    v_cx_uid      UUID;
    v_cx_saldo    NUMERIC;
    v_data_orig   DATE;
    v_data_dest   DATE;
    v_desc_orig   TEXT;
    v_desc_dest   TEXT;
    v_res         JSONB;
BEGIN
    IF p_caixinha_id IS NULL THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'DemBox obrigatório.');
    END IF;
    IF COALESCE(p_valor, 0) <= 0 THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'Valor deve ser maior que zero.');
    END IF;

    SELECT user_id, COALESCE(saldo_atual, 0)
      INTO v_cx_uid, v_cx_saldo
      FROM public.caixinhas_teto
     WHERE id = p_caixinha_id;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'DemBox não encontrado.');
    END IF;
    IF v_uid IS NOT NULL AND v_cx_uid <> v_uid THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'Sem permissão para este DemBox.');
    END IF;

    v_data_orig := CASE
        WHEN length(trim(p_mes_origem)) = 7 THEN (trim(p_mes_origem) || '-01')::DATE
        ELSE trim(p_mes_origem)::DATE
    END;
    v_data_dest := CASE
        WHEN length(trim(p_mes_destino)) = 7 THEN (trim(p_mes_destino) || '-01')::DATE
        ELSE trim(p_mes_destino)::DATE
    END;

    -- Garante que a saída fique no último dia do mês de origem e a entrada no dia 01 do mês de destino
    IF date_trunc('month', v_data_orig) < date_trunc('month', v_data_dest) THEN
        v_data_orig := (date_trunc('month', v_data_orig) + INTERVAL '1 month' - INTERVAL '1 day')::DATE;
        v_data_dest := date_trunc('month', v_data_dest)::DATE;
    END IF;

    v_desc_orig := COALESCE(NULLIF(TRIM(p_descricao), ''), 'Virada de saldo (' || to_char(v_data_orig, 'MM/YYYY') || ' → ' || to_char(v_data_dest, 'MM/YYYY') || ')');
    v_desc_dest := COALESCE(NULLIF(TRIM(p_descricao), ''), 'Saldo recebido de ' || to_char(v_data_orig, 'MM/YYYY'));

    INSERT INTO public.caixinhas_teto_movimentacoes (
        caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, data
    ) VALUES (
        p_caixinha_id, v_cx_uid, 'ajuste', -ROUND(p_valor, 2), v_cx_saldo, ROUND(v_cx_saldo - p_valor, 2), v_desc_orig, v_data_orig
    );

    INSERT INTO public.caixinhas_teto_movimentacoes (
        caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, data
    ) VALUES (
        p_caixinha_id, v_cx_uid, 'ajuste', ROUND(p_valor, 2), ROUND(v_cx_saldo - p_valor, 2), v_cx_saldo, v_desc_dest, v_data_dest
    );

    v_res := public.fn_recalcular_saldo_caixinha(p_caixinha_id);

    RETURN jsonb_build_object(
        'sucesso',     true,
        'caixinha_id', p_caixinha_id,
        'mes_origem',  to_char(v_data_orig, 'YYYY-MM'),
        'mes_destino', to_char(v_data_dest, 'YYYY-MM'),
        'valor',       ROUND(p_valor, 2),
        'dembox',      v_res
    );
END;
$function$;

NOTIFY pgrst, 'reload schema';
