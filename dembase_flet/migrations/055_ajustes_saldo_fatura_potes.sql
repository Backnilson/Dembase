-- =============================================================================
-- Migration 055: Ajustes Unificados de Saldo e Fatura nos 6 Potes
--   - Atualiza public.get_potes_resumo (mantendo assinatura canônica única de 3 args)
--     para contabilizar Ajuste de Saldo positivo (tipo='Receita' com pote_id)
--     como abatimento direto no gasto do pote escolhido, sem inflar v_renda.
--   - Protege previsto e percentual_usado contra valores negativos.
--   - Atualiza public.get_relatorio_lancamentos (v_por_pote) com a mesma regra.
-- =============================================================================

CREATE OR REPLACE FUNCTION public.get_potes_resumo(p_data_inicio date, p_data_fim date, p_piso_fixos numeric DEFAULT 1150.00)
 RETURNS jsonb
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
DECLARE
    v_uid               UUID := COALESCE(auth.uid(), (SELECT id FROM public.perfis LIMIT 1));
    v_renda             NUMERIC := 0;
    v_gasto_total       NUMERIC := 0;
    v_mes_ref           SMALLINT := EXTRACT(MONTH FROM COALESCE(p_data_inicio, CURRENT_DATE))::SMALLINT;
    v_ano_ref           SMALLINT := EXTRACT(YEAR  FROM COALESCE(p_data_inicio, CURRENT_DATE))::SMALLINT;
    v_mes_ref_ini       DATE;
    v_ant_ini           DATE;
    v_ant_fim           DATE;
    v_3m_ini            DATE;
    v_potes_mes         JSONB;
    v_personaliz        BOOLEAN := FALSE;
    v_cfg_caixa         JSONB;
    v_slider_inv        NUMERIC := 50.0;
    v_piso_fix          NUMERIC := GREATEST(0, COALESCE(p_piso_fixos, 1150.00));
    v_dia_manual        NUMERIC := NULL;
    v_modos_potes       JSONB := '{}'::jsonb;
    v_eh_mes_fechado    BOOLEAN := FALSE;
    r                   RECORD;

    v_p1_id UUID; v_p1_nome TEXT; v_p1_cor TEXT; v_p1_gasto NUMERIC := 0; v_p1_qtd INT := 0; v_p1_prev NUMERIC := 0; v_p1_pct NUMERIC := 0; v_p1_pct_cfg NUMERIC := 0; v_p1_ant NUMERIC := 0; v_p1_modo TEXT := 'auto';
    v_p2_id UUID; v_p2_nome TEXT; v_p2_cor TEXT; v_p2_gasto NUMERIC := 0; v_p2_qtd INT := 0; v_p2_prev NUMERIC := 0; v_p2_pct NUMERIC := 0; v_p2_pct_cfg NUMERIC := 0; v_p2_ant NUMERIC := 0; v_p2_modo TEXT := 'base_anterior'; v_p2_media3m NUMERIC := 0;
    v_p3_id UUID; v_p3_nome TEXT; v_p3_cor TEXT; v_p3_gasto NUMERIC := 0; v_p3_qtd INT := 0; v_p3_prev NUMERIC := 0; v_p3_pct NUMERIC := 0; v_p3_pct_cfg NUMERIC := 0; v_p3_ant NUMERIC := 0; v_p3_modo TEXT := 'auto';
    v_p4_id UUID; v_p4_nome TEXT; v_p4_cor TEXT; v_p4_gasto NUMERIC := 0; v_p4_qtd INT := 0; v_p4_prev NUMERIC := 0; v_p4_pct NUMERIC := 0; v_p4_pct_cfg NUMERIC := 0; v_p4_ant NUMERIC := 0; v_p4_modo TEXT := 'sobra';
    v_p5_id UUID; v_p5_nome TEXT; v_p5_cor TEXT; v_p5_gasto NUMERIC := 0; v_p5_qtd INT := 0; v_p5_prev NUMERIC := 0; v_p5_pct NUMERIC := 0; v_p5_pct_cfg NUMERIC := 0; v_p5_ant NUMERIC := 0; v_p5_modo TEXT := 'auto';
    v_p6_id UUID; v_p6_nome TEXT; v_p6_cor TEXT; v_p6_gasto NUMERIC := 0; v_p6_qtd INT := 0; v_p6_prev NUMERIC := 0; v_p6_pct NUMERIC := 0; v_p6_pct_cfg NUMERIC := 0; v_p6_ant NUMERIC := 0; v_p6_modo TEXT := 'sobra';

    v_p1_teto_base      NUMERIC := 0;
    v_p2_teto_base      NUMERIC := 0;
    v_p3_teto_base      NUMERIC := 0;
    v_p5_teto_base      NUMERIC := 0;
    v_exc_p1            NUMERIC := 0;
    v_exc_p2            NUMERIC := 0;
    v_exc_p3            NUMERIC := 0;
    v_exc_p5            NUMERIC := 0;
    v_excedente_prio    NUMERIC := 0;
    v_deficit_prio      NUMERIC := 0;
    v_auto_ajuste       BOOLEAN := FALSE;
    v_p4_restante       NUMERIC := 0;
    v_p4_excedido       NUMERIC := 0;

    v_meta_slider_lib   NUMERIC := 0;
    v_comprometido      NUMERIC := 0;
    v_sobra_mes         NUMERIC := 0;
    v_pct_caixa_livre   NUMERIC := 0;
    v_teto_caixa_livre  NUMERIC := 0;
    v_sobra_livre_real  NUMERIC := 0;
    v_retido_total      NUMERIC := 0;
    v_potes             JSONB;
    v_sem               JSONB;
    v_receitas_lista    JSONB;
    v_m_item            JSONB;
BEGIN
    IF v_uid IS NOT NULL THEN
        PERFORM public.seed_potes_usuario(v_uid);
    END IF;

    IF p_data_inicio IS NOT NULL AND p_data_fim IS NOT NULL THEN
        v_mes_ref := EXTRACT(MONTH FROM (p_data_inicio + ((p_data_fim - p_data_inicio) / 2)))::SMALLINT;
        v_ano_ref := EXTRACT(YEAR  FROM (p_data_inicio + ((p_data_fim - p_data_inicio) / 2)))::SMALLINT;
    END IF;

    v_mes_ref_ini := make_date(v_ano_ref::INT, v_mes_ref::INT, 1);
    v_ant_ini     := (v_mes_ref_ini - INTERVAL '1 month')::DATE;
    v_ant_fim     := (v_mes_ref_ini - INTERVAL '1 day')::DATE;
    v_3m_ini      := (v_mes_ref_ini - INTERVAL '3 months')::DATE;

    v_potes_mes := public.listar_potes_mes(v_mes_ref, v_ano_ref);
    IF v_potes_mes IS NULL OR jsonb_typeof(v_potes_mes) <> 'array' OR jsonb_array_length(v_potes_mes) = 0 THEN
        SELECT COALESCE(jsonb_agg(to_jsonb(p) ORDER BY p.posicao), '[]'::jsonb)
          INTO v_potes_mes
          FROM (
              SELECT id, posicao, nome, percentual, cor
                FROM public.potes
               WHERE user_id = v_uid OR perfil_id = v_uid
          ) p;
    END IF;

    SELECT COALESCE(bool_or((elem->>'personalizado_no_mes')::BOOLEAN), FALSE)
      INTO v_personaliz
      FROM jsonb_array_elements(v_potes_mes) elem;

    v_cfg_caixa := public.obter_config_caixa_livre_mes(v_mes_ref, v_ano_ref);
    IF v_cfg_caixa IS NOT NULL THEN
        IF v_cfg_caixa ? 'pct_investimento' THEN
            v_slider_inv := GREATEST(0, LEAST(100, (v_cfg_caixa->>'pct_investimento')::NUMERIC));
        END IF;
        IF v_cfg_caixa ? 'dia_a_dia_teto_manual' AND (v_cfg_caixa->>'dia_a_dia_teto_manual') IS NOT NULL THEN
            v_dia_manual := (v_cfg_caixa->>'dia_a_dia_teto_manual')::NUMERIC;
        END IF;
        IF v_cfg_caixa ? 'modos_potes' AND jsonb_typeof(v_cfg_caixa->'modos_potes') = 'object' THEN
            v_modos_potes := v_cfg_caixa->'modos_potes';
        END IF;
    END IF;

    v_eh_mes_fechado := (v_mes_ref_ini < date_trunc('month', CURRENT_DATE)::DATE);

    SELECT
        COALESCE(SUM(valor), 0),
        COALESCE(
            jsonb_agg(
                jsonb_build_object(
                    'id',               id,
                    'data',             COALESCE(data_vencimento, data)::TEXT,
                    'data_lancamento',  data::TEXT,
                    'data_vencimento',  COALESCE(data_vencimento, data)::TEXT,
                    'descricao',        descricao,
                    'valor',            valor,
                    'tipo_recorrencia', COALESCE(tipo_recorrencia, 'unica'),
                    'recorrente_id',    recorrente_id,
                    'serie_id',         serie_id,
                    'subtipo',          subtipo,
                    'status',           status::TEXT
                )
                ORDER BY COALESCE(data_vencimento, data), valor DESC
            ),
            '[]'::jsonb
        )
      INTO v_renda, v_receitas_lista
      FROM public.lancamentos
     WHERE (user_id = v_uid OR perfil_id = v_uid)
       AND public.fn_membro_visivel(membro_id)
       AND (lower(tipo) LIKE 'receita%' OR lower(tipo) = 'receita')
       AND COALESCE(is_reembolso, FALSE) = FALSE
       AND NOT (pote_id IS NOT NULL AND lower(COALESCE(TRIM(subtipo), '')) = 'ajuste de saldo')
       AND data_vencimento BETWEEN p_data_inicio AND p_data_fim;

    SELECT COALESCE(SUM(
        CASE
            WHEN lower(tipo) LIKE 'receita%' THEN -valor
            ELSE valor
        END
    ), 0) INTO v_gasto_total
      FROM public.lancamentos
     WHERE (user_id = v_uid OR perfil_id = v_uid)
       AND public.fn_membro_visivel(membro_id)
       AND (
           (
               (lower(tipo) LIKE 'despesa%' OR lower(tipo) = 'despesa')
               AND COALESCE(is_emprestimo, FALSE) = FALSE
               AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim
               AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)
           )
           OR (
               lower(tipo) LIKE 'receita%'
               AND pote_id IS NOT NULL
               AND lower(COALESCE(TRIM(subtipo), '')) = 'ajuste de saldo'
               AND data_vencimento BETWEEN p_data_inicio AND p_data_fim
           )
       );

    FOR r IN SELECT * FROM jsonb_to_recordset(v_potes_mes) AS pm(
        id UUID, posicao SMALLINT, nome TEXT, percentual NUMERIC, cor TEXT
    ) LOOP
        IF r.posicao = 1 THEN
            v_p1_id := r.id; v_p1_nome := r.nome; v_p1_cor := r.cor; v_p1_pct_cfg := r.percentual;
        ELSIF r.posicao = 2 THEN
            v_p2_id := r.id; v_p2_nome := r.nome; v_p2_cor := r.cor; v_p2_pct_cfg := r.percentual;
        ELSIF r.posicao = 3 THEN
            v_p3_id := r.id; v_p3_nome := r.nome; v_p3_cor := r.cor; v_p3_pct_cfg := r.percentual;
        ELSIF r.posicao = 4 THEN
            v_p4_id := r.id; v_p4_nome := r.nome; v_p4_cor := r.cor; v_p4_pct_cfg := r.percentual;
        ELSIF r.posicao = 5 THEN
            v_p5_id := r.id; v_p5_nome := r.nome; v_p5_cor := r.cor; v_p5_pct_cfg := r.percentual;
        ELSIF r.posicao = 6 THEN
            v_p6_id := r.id; v_p6_nome := r.nome; v_p6_cor := r.cor; v_p6_pct_cfg := r.percentual;
        END IF;
    END LOOP;

    SELECT
        COALESCE(SUM(CASE WHEN pote_id = v_p1_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN p_data_inicio AND p_data_fim THEN (CASE WHEN lower(tipo) LIKE 'receita%' THEN -valor ELSE valor END) ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p1_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p1_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN v_ant_ini AND v_ant_fim THEN (CASE WHEN lower(tipo) LIKE 'receita%' THEN -valor ELSE valor END) ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p2_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN p_data_inicio AND p_data_fim THEN (CASE WHEN lower(tipo) LIKE 'receita%' THEN -valor ELSE valor END) ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p2_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p2_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN v_ant_ini AND v_ant_fim THEN (CASE WHEN lower(tipo) LIKE 'receita%' THEN -valor ELSE valor END) ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p3_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN p_data_inicio AND p_data_fim THEN (CASE WHEN lower(tipo) LIKE 'receita%' THEN -valor ELSE valor END) ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p3_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p3_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN v_ant_ini AND v_ant_fim THEN (CASE WHEN lower(tipo) LIKE 'receita%' THEN -valor ELSE valor END) ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p4_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN p_data_inicio AND p_data_fim THEN (CASE WHEN lower(tipo) LIKE 'receita%' THEN -valor ELSE valor END) ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p4_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p4_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN v_ant_ini AND v_ant_fim THEN (CASE WHEN lower(tipo) LIKE 'receita%' THEN -valor ELSE valor END) ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p5_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN p_data_inicio AND p_data_fim THEN (CASE WHEN lower(tipo) LIKE 'receita%' THEN -valor ELSE valor END) ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p5_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p5_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN v_ant_ini AND v_ant_fim THEN (CASE WHEN lower(tipo) LIKE 'receita%' THEN -valor ELSE valor END) ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p6_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN p_data_inicio AND p_data_fim THEN (CASE WHEN lower(tipo) LIKE 'receita%' THEN -valor ELSE valor END) ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p6_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p6_id AND (CASE WHEN lower(tipo) LIKE 'receita%' THEN data_vencimento ELSE public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) END) BETWEEN v_ant_ini AND v_ant_fim THEN (CASE WHEN lower(tipo) LIKE 'receita%' THEN -valor ELSE valor END) ELSE 0 END), 0)
      INTO
        v_p1_gasto, v_p1_qtd, v_p1_ant,
        v_p2_gasto, v_p2_qtd, v_p2_ant,
        v_p3_gasto, v_p3_qtd, v_p3_ant,
        v_p4_gasto, v_p4_qtd, v_p4_ant,
        v_p5_gasto, v_p5_qtd, v_p5_ant,
        v_p6_gasto, v_p6_qtd, v_p6_ant
      FROM public.lancamentos
     WHERE (user_id = v_uid OR perfil_id = v_uid)
       AND public.fn_membro_visivel(membro_id)
       AND (
           (
               lower(tipo) LIKE 'despesa%'
               AND COALESCE(is_emprestimo, FALSE) = FALSE
               AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN LEAST(p_data_inicio, v_ant_ini) AND GREATEST(p_data_fim, v_ant_fim)
               AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)
           )
           OR (
               lower(tipo) LIKE 'receita%'
               AND pote_id IS NOT NULL
               AND lower(COALESCE(TRIM(subtipo), '')) = 'ajuste de saldo'
               AND data_vencimento BETWEEN LEAST(p_data_inicio, v_ant_ini) AND GREATEST(p_data_fim, v_ant_fim)
           )
       );

    IF v_p2_ant <= 0 AND v_p2_id IS NOT NULL THEN
        SELECT COALESCE(ROUND(AVG(mes_tot), 2), 0)
          INTO v_p2_media3m
          FROM (
              SELECT date_trunc('month', public.fn_data_competencia_orcamento(data_vencimento, competencia_mes)) AS m, SUM(valor) AS mes_tot
                FROM public.lancamentos
               WHERE (user_id = v_uid OR perfil_id = v_uid)
                 AND public.fn_membro_visivel(membro_id)
                 AND lower(tipo) LIKE 'despesa%'
                 AND COALESCE(is_emprestimo, FALSE) = FALSE
                 AND pote_id = v_p2_id
                 AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN v_3m_ini AND v_ant_fim
                 AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)
               GROUP BY 1
          ) sub_m
         WHERE mes_tot > 0;
    END IF;

    SELECT jsonb_build_object('qtd', COUNT(*)::int, 'total', COALESCE(SUM(valor), 0)) INTO v_sem
      FROM public.lancamentos
     WHERE (user_id = v_uid OR perfil_id = v_uid)
       AND public.fn_membro_visivel(membro_id)
       AND lower(tipo) LIKE 'despesa%'
       AND COALESCE(is_emprestimo, FALSE) = FALSE
       AND pote_id IS NULL
       AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim
       AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text);

    IF v_eh_mes_fechado THEN
        v_p1_modo := 'auto'; v_p1_prev := GREATEST(0, ROUND(v_p1_gasto, 2));
        v_p2_modo := 'auto'; v_p2_prev := GREATEST(0, ROUND(v_p2_gasto, 2));
        v_p3_modo := 'auto'; v_p3_prev := GREATEST(0, ROUND(v_p3_gasto, 2));
        v_p5_modo := 'auto'; v_p5_prev := GREATEST(0, ROUND(v_p5_gasto, 2));
        v_comprometido := v_p1_prev + v_p2_prev + v_p3_prev + v_p5_prev;
        v_sobra_mes := GREATEST(0, ROUND(v_renda - v_comprometido, 2));
        v_p6_modo := 'fechado';
        v_p6_prev := GREATEST(0, ROUND(v_p6_gasto, 2));
        v_p4_modo := 'fechado';
        v_deficit_prio := GREATEST(0, ROUND((v_comprometido + v_p6_prev) - v_renda, 2));
        v_p4_prev := GREATEST(0, ROUND(v_renda - (v_comprometido + v_p6_prev), 2));
    ELSE
        v_m_item := v_modos_potes->'1';
        IF v_m_item IS NOT NULL AND (v_m_item->>'modo') = 'manual' AND (v_m_item->>'valor') IS NOT NULL THEN
            v_p1_modo := 'manual';
            v_p1_teto_base := GREATEST(0, ROUND((v_m_item->>'valor')::NUMERIC, 2));
            v_p1_prev := GREATEST(v_p1_teto_base, ROUND(v_p1_gasto, 2));
            v_exc_p1 := GREATEST(0, ROUND(v_p1_gasto - v_p1_teto_base, 2));
        ELSE
            v_p1_modo := 'auto';
            v_p1_prev := GREATEST(0, ROUND(v_p1_gasto, 2));
        END IF;

        IF v_dia_manual IS NOT NULL THEN
            v_p2_modo := 'manual';
            v_p2_teto_base := GREATEST(0, ROUND(v_dia_manual, 2));
        ELSIF v_p2_ant > 0 THEN
            v_p2_modo := 'base_anterior';
            v_p2_teto_base := ROUND(v_p2_ant, 2);
        ELSIF v_p2_media3m > 0 THEN
            v_p2_modo := 'media_3m';
            v_p2_teto_base := ROUND(v_p2_media3m, 2);
        ELSIF v_renda > 0 THEN
            v_p2_modo := 'percentual';
            v_p2_teto_base := ROUND(v_renda * v_p2_pct_cfg / 100.0, 2);
        ELSE
            v_p2_modo := 'base_anterior';
            v_p2_teto_base := 0;
        END IF;
        v_p2_prev := GREATEST(v_p2_teto_base, ROUND(v_p2_gasto, 2));
        v_exc_p2 := GREATEST(0, ROUND(v_p2_gasto - v_p2_teto_base, 2));

        v_m_item := v_modos_potes->'3';
        IF v_m_item IS NOT NULL AND (v_m_item->>'modo') = 'manual' AND (v_m_item->>'valor') IS NOT NULL THEN
            v_p3_modo := 'manual';
            v_p3_teto_base := GREATEST(0, ROUND((v_m_item->>'valor')::NUMERIC, 2));
            v_p3_prev := GREATEST(v_p3_teto_base, ROUND(v_p3_gasto, 2));
            v_exc_p3 := GREATEST(0, ROUND(v_p3_gasto - v_p3_teto_base, 2));
        ELSE
            v_p3_modo := 'auto';
            v_p3_prev := GREATEST(0, ROUND(v_p3_gasto, 2));
        END IF;

        v_m_item := v_modos_potes->'5';
        IF v_m_item IS NOT NULL AND (v_m_item->>'modo') = 'manual' AND (v_m_item->>'valor') IS NOT NULL THEN
            v_p5_modo := 'manual';
            v_p5_teto_base := GREATEST(0, ROUND((v_m_item->>'valor')::NUMERIC, 2));
            v_p5_prev := GREATEST(v_p5_teto_base, ROUND(v_p5_gasto, 2));
            v_exc_p5 := GREATEST(0, ROUND(v_p5_gasto - v_p5_teto_base, 2));
        ELSE
            v_p5_modo := 'auto';
            v_p5_prev := GREATEST(0, ROUND(v_p5_gasto, 2));
        END IF;

        v_excedente_prio := ROUND(v_exc_p1 + v_exc_p2 + v_exc_p3 + v_exc_p5, 2);
        v_comprometido := v_p1_prev + v_p2_prev + v_p3_prev + v_p5_prev;
        v_sobra_mes := GREATEST(0, ROUND(v_renda - v_comprometido, 2));

        v_p6_modo := 'sobra';
        v_p4_modo := 'sobra';
        v_meta_slider_lib := ROUND(v_sobra_mes * (v_slider_inv / 100.0), 2);
        v_p6_prev := GREATEST(v_meta_slider_lib, ROUND(v_p6_gasto, 2));

        v_deficit_prio := GREATEST(0, ROUND((v_comprometido + v_p6_prev) - v_renda, 2));
        v_p4_prev := GREATEST(0, ROUND(v_renda - (v_comprometido + v_p6_prev), 2));
    END IF;

    v_auto_ajuste := (v_deficit_prio > 0.005 OR v_excedente_prio > 0.005);
    v_p4_restante := ROUND(v_p4_prev - v_p4_gasto - v_deficit_prio, 2);
    v_p4_excedido := GREATEST(0, ROUND((v_p4_gasto + v_deficit_prio) - v_p4_prev, 2));

    v_retido_total := GREATEST(0, v_p1_prev - v_p1_gasto)
                    + GREATEST(0, v_p2_prev - v_p2_gasto)
                    + GREATEST(0, v_p3_prev - v_p3_gasto)
                    + GREATEST(0, v_p5_prev - v_p5_gasto);

    v_teto_caixa_livre := v_sobra_mes;
    v_sobra_livre_real := GREATEST(0, v_p4_restante) + GREATEST(0, v_p6_prev - v_p6_gasto);

    IF v_renda > 0 THEN
        v_p1_pct := ROUND((v_p1_prev / v_renda) * 100.0, 2);
        v_p2_pct := ROUND((v_p2_prev / v_renda) * 100.0, 2);
        v_p3_pct := ROUND((v_p3_prev / v_renda) * 100.0, 2);
        v_p4_pct := ROUND((v_p4_prev / v_renda) * 100.0, 2);
        v_p5_pct := ROUND((v_p5_prev / v_renda) * 100.0, 2);
        v_p6_pct := ROUND((v_p6_prev / v_renda) * 100.0, 2);
        v_pct_caixa_livre := ROUND((v_sobra_mes / v_renda) * 100.0, 2);
    ELSE
        v_p1_pct := 0; v_p2_pct := 0; v_p3_pct := 0;
        v_p4_pct := 0; v_p5_pct := 0; v_p6_pct := 0;
        v_pct_caixa_livre := 0;
    END IF;

    v_potes := jsonb_build_array(
        jsonb_build_object('id', v_p1_id, 'posicao', 1, 'nome', v_p1_nome, 'cor', v_p1_cor, 'percentual', v_p1_pct, 'percentual_configurado', v_p1_pct_cfg, 'previsto', v_p1_prev, 'gasto', v_p1_gasto, 'gasto_mes_anterior', v_p1_ant, 'qtd_transacoes', v_p1_qtd, 'restante', ROUND(v_p1_prev - v_p1_gasto, 2), 'disponivel_retido', GREATEST(0, ROUND(v_p1_prev - v_p1_gasto, 2)), 'excedente_coberto', v_exc_p1, 'percentual_usado', CASE WHEN v_p1_prev > 0 THEN GREATEST(0, ROUND(v_p1_gasto / v_p1_prev * 100, 2)) ELSE 0 END, 'modo_pote', v_p1_modo, 'tipo_comportamento', CASE WHEN v_p1_modo = 'auto' THEN 'auto_ajustavel' ELSE 'retido_intocavel' END, 'piso_configurado', v_piso_fix),
        jsonb_build_object('id', v_p2_id, 'posicao', 2, 'nome', v_p2_nome, 'cor', v_p2_cor, 'percentual', v_p2_pct, 'percentual_configurado', v_p2_pct_cfg, 'previsto', v_p2_prev, 'gasto', v_p2_gasto, 'gasto_mes_anterior', v_p2_ant, 'media_3m', v_p2_media3m, 'qtd_transacoes', v_p2_qtd, 'restante', ROUND(v_p2_prev - v_p2_gasto, 2), 'disponivel_retido', GREATEST(0, ROUND(v_p2_prev - v_p2_gasto, 2)), 'excedente_coberto', v_exc_p2, 'percentual_usado', CASE WHEN v_p2_prev > 0 THEN GREATEST(0, ROUND(v_p2_gasto / v_p2_prev * 100, 2)) ELSE 0 END, 'modo_pote', v_p2_modo, 'tipo_comportamento', CASE WHEN v_p2_modo = 'auto' THEN 'auto_ajustavel' ELSE 'base_mes_anterior' END),
        jsonb_build_object('id', v_p3_id, 'posicao', 3, 'nome', v_p3_nome, 'cor', v_p3_cor, 'percentual', v_p3_pct, 'percentual_configurado', v_p3_pct_cfg, 'previsto', v_p3_prev, 'gasto', v_p3_gasto, 'gasto_mes_anterior', v_p3_ant, 'qtd_transacoes', v_p3_qtd, 'restante', ROUND(v_p3_prev - v_p3_gasto, 2), 'disponivel_retido', GREATEST(0, ROUND(v_p3_prev - v_p3_gasto, 2)), 'excedente_coberto', v_exc_p3, 'percentual_usado', CASE WHEN v_p3_prev > 0 THEN GREATEST(0, ROUND(v_p3_gasto / v_p3_prev * 100, 2)) ELSE 0 END, 'modo_pote', v_p3_modo, 'tipo_comportamento', CASE WHEN v_p3_modo = 'auto' THEN 'auto_ajustavel' ELSE 'retido_intocavel' END),
        jsonb_build_object('id', v_p4_id, 'posicao', 4, 'nome', v_p4_nome, 'cor', v_p4_cor, 'percentual', v_p4_pct, 'percentual_configurado', v_p4_pct_cfg, 'previsto', v_p4_prev, 'gasto', v_p4_gasto, 'gasto_mes_anterior', v_p4_ant, 'qtd_transacoes', v_p4_qtd, 'restante', v_p4_restante, 'excedido_valor', v_p4_excedido, 'excedido', (v_p4_excedido > 0.005), 'deficit_coberto_por_prazeres', v_deficit_prio, 'excedente_prioritarios', v_excedente_prio, 'auto_ajuste_ativo', v_auto_ajuste, 'percentual_usado', CASE WHEN v_p4_prev > 0 THEN GREATEST(0, ROUND(v_p4_gasto / v_p4_prev * 100, 2)) ELSE 0 END, 'modo_pote', v_p4_modo, 'tipo_comportamento', 'caixa_livre_prazeres'),
        jsonb_build_object('id', v_p5_id, 'posicao', 5, 'nome', v_p5_nome, 'cor', v_p5_cor, 'percentual', v_p5_pct, 'percentual_configurado', v_p5_pct_cfg, 'previsto', v_p5_prev, 'gasto', v_p5_gasto, 'gasto_mes_anterior', v_p5_ant, 'qtd_transacoes', v_p5_qtd, 'restante', ROUND(v_p5_prev - v_p5_gasto, 2), 'disponivel_retido', GREATEST(0, ROUND(v_p5_prev - v_p5_gasto, 2)), 'excedente_coberto', v_exc_p5, 'percentual_usado', CASE WHEN v_p5_prev > 0 THEN GREATEST(0, ROUND(v_p5_gasto / v_p5_prev * 100, 2)) ELSE 0 END, 'modo_pote', v_p5_modo, 'tipo_comportamento', CASE WHEN v_p5_modo = 'auto' THEN 'auto_ajustavel' ELSE 'retido_intocavel' END),
        jsonb_build_object('id', v_p6_id, 'posicao', 6, 'nome', v_p6_nome, 'cor', v_p6_cor, 'percentual', v_p6_pct, 'percentual_configurado', v_p6_pct_cfg, 'previsto', v_p6_prev, 'gasto', v_p6_gasto, 'gasto_mes_anterior', v_p6_ant, 'qtd_transacoes', v_p6_qtd, 'restante', ROUND(v_p6_prev - v_p6_gasto, 2), 'percentual_usado', CASE WHEN v_p6_prev > 0 THEN GREATEST(0, ROUND(v_p6_gasto / v_p6_prev * 100, 2)) ELSE 0 END, 'modo_pote', v_p6_modo, 'tipo_comportamento', 'caixa_livre_investimento')
    );

    RETURN jsonb_build_object(
        'renda', v_renda, 'base_utilizada', v_renda, 'total_gasto', v_gasto_total, 'saldo', ROUND(v_renda - v_gasto_total, 2),
        'percentual_renda_usado', CASE WHEN v_renda > 0 THEN ROUND(v_gasto_total / v_renda * 100, 2) ELSE 0 END,
        'mes_ref', v_mes_ref, 'ano_ref', v_ano_ref, 'mes_referencia', v_mes_ref, 'ano_referencia', v_ano_ref,
        'personalizado_no_mes', v_personaliz, 'eh_mes_fechado', v_eh_mes_fechado, 'pct_investimento', v_slider_inv,
        'piso_custos_fixos', v_piso_fix, 'deficit_coberto_por_prazeres', v_deficit_prio, 'excedente_prioritarios', v_excedente_prio,
        'auto_ajuste_ativo', v_auto_ajuste, 'potes', v_potes, 'sem_pote', v_sem,
        'gastos_mes_anterior', jsonb_build_object('1', v_p1_ant, '2', v_p2_ant, '3', v_p3_ant, '4', v_p4_ant, '5', v_p5_ant, '6', v_p6_ant),
        'media_3m_dia_a_dia', v_p2_media3m, 'receitas_periodo', COALESCE(v_receitas_lista, '[]'::jsonb), 'config_dinamica', COALESCE(v_cfg_caixa, '{}'::jsonb),
        'caixa_livre', jsonb_build_object('teto_orcamento', v_teto_caixa_livre, 'sobra_mes', v_sobra_mes, 'pct_orcamento', v_pct_caixa_livre, 'pct_slider_investimento', v_slider_inv, 'pct_slider_livre', 100.0 - v_slider_inv, 'retido_outros_potes', v_retido_total, 'sobra_livre_disponivel', v_sobra_livre_real, 'prazeres_teto', v_p4_prev, 'prazeres_gasto', v_p4_gasto, 'prazeres_restante', v_p4_restante, 'prazeres_excedido', v_p4_excedido, 'prazeres_gasto_mes_anterior', v_p4_ant, 'deficit_coberto_por_prazeres', v_deficit_prio, 'excedente_prioritarios', v_excedente_prio, 'auto_ajuste_ativo', v_auto_ajuste, 'liberdade_teto', v_p6_prev, 'investimento_teto', v_p6_prev, 'liberdade_gasto', v_p6_gasto, 'dia_a_dia_base_anterior', v_p2_ant)
    );
END;
$function$;

CREATE OR REPLACE FUNCTION public.get_relatorio_lancamentos(p_data_inicio date, p_data_fim date, p_filtros jsonb DEFAULT '{}'::jsonb, p_limite integer DEFAULT 50, p_offset integer DEFAULT 0)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
DECLARE
    v_user_id        UUID := COALESCE(auth.uid(), NULLIF(p_filtros->>'user_id', '')::uuid);
    v_inicio         DATE := COALESCE(p_data_inicio, DATE_TRUNC('month', CURRENT_DATE)::DATE);
    v_fim            DATE := COALESCE(p_data_fim, (DATE_TRUNC('month', CURRENT_DATE) + INTERVAL '1 month' - INTERVAL '1 day')::DATE);
    v_tipo           TEXT := NULLIF(trim(COALESCE(p_filtros->>'tipo', '')), '');
    v_conta_id       UUID := NULLIF(trim(COALESCE(p_filtros->>'conta_id', '')), '')::uuid;
    v_cartao_id      UUID := NULLIF(trim(COALESCE(p_filtros->>'cartao_id', '')), '')::uuid;
    v_fatura_id      UUID := NULLIF(trim(COALESCE(p_filtros->>'fatura_id', '')), '')::uuid;
    v_categoria_id   UUID := NULLIF(trim(COALESCE(p_filtros->>'categoria_id', '')), '')::uuid;
    v_subcat_id      UUID := NULLIF(trim(COALESCE(p_filtros->>'subcategoria_id', '')), '')::uuid;
    v_pote_id        UUID := NULLIF(trim(COALESCE(p_filtros->>'pote_id', '')), '')::uuid;
    v_caixinha_id    UUID := NULLIF(trim(COALESCE(p_filtros->>'caixinha_id', '')), '')::uuid;
    v_modalidade_box TEXT := NULLIF(lower(trim(COALESCE(p_filtros->>'modalidade_box', ''))), '');
    v_tratamento_box TEXT := NULLIF(lower(trim(COALESCE(p_filtros->>'tratamento_box', ''))), '');
    v_membro_id      UUID := NULLIF(trim(COALESCE(p_filtros->>'membro_id', '')), '')::uuid;
    v_regra          TEXT := NULLIF(trim(COALESCE(p_filtros->>'regra', '')), '');
    v_status         TEXT := NULLIF(trim(COALESCE(p_filtros->>'status', '')), '');
    v_forma          TEXT := NULLIF(trim(COALESCE(p_filtros->>'forma', '')), '');
    v_busca          TEXT := NULLIF(trim(COALESCE(p_filtros->>'busca', '')), '');
    v_dias_periodo   INT;
    v_receitas       NUMERIC := 0;
    v_despesas       NUMERIC := 0;
    v_transf         NUMERIC := 0;
    v_pago           NUMERIC := 0;
    v_pendente       NUMERIC := 0;
    v_qtd            INT := 0;
    v_base_total     NUMERIC := 0;
    v_por_cat        JSONB;
    v_por_subcat     JSONB;
    v_por_pote       JSONB;
    v_por_dia        JSONB;
    v_por_forma      JSONB;
    v_lancamentos    JSONB;
BEGIN
    IF v_fim < v_inicio THEN
        v_fim := v_inicio;
    END IF;
    v_dias_periodo := GREATEST(1, (v_fim - v_inicio) + 1);

    IF v_tipo IS NOT NULL THEN
        IF lower(v_tipo) IN ('todos', 'all') THEN
            v_tipo := NULL;
        ELSIF lower(v_tipo) LIKE 'trans%' THEN
            v_tipo := 'Transferência';
        ELSIF lower(v_tipo) LIKE 'rec%' THEN
            v_tipo := 'Receita';
        ELSIF lower(v_tipo) LIKE 'desp%' THEN
            v_tipo := 'Despesa';
        END IF;
    END IF;

    WITH base AS (
        SELECT
            l.*,
            CASE WHEN l.tipo = 'Despesa'
                THEN public.fn_data_competencia_orcamento(l.data_vencimento, l.competencia_mes)
                ELSE l.data_vencimento
            END AS _data_comp,
            cat.nome AS _cat_nome,
            cx.modalidade AS _cx_mod,
            cx.tipo_box AS _cx_tipo
        FROM public.lancamentos l
        LEFT JOIN public.categorias cat ON cat.id = l.categoria_id
        LEFT JOIN public.caixinhas_teto cx ON cx.id = l.caixinha_id
        WHERE (l.user_id = v_user_id OR l.perfil_id = v_user_id)
          AND public.fn_membro_visivel(l.membro_id)
          AND (
              CASE WHEN l.tipo = 'Despesa'
                  THEN public.fn_data_competencia_orcamento(l.data_vencimento, l.competencia_mes)
                  ELSE l.data_vencimento
              END
          ) BETWEEN v_inicio AND v_fim
          AND (
              (v_tipo IS NULL AND l.tipo IN ('Receita', 'Despesa'))
              OR (v_tipo IS NOT NULL AND (l.tipo = v_tipo OR (v_tipo = 'Transferência' AND l.tipo = 'Transferencia')))
          )
          AND (v_conta_id IS NULL OR l.conta_id = v_conta_id OR l.destino_id = v_conta_id)
          AND (v_cartao_id IS NULL OR l.cartao_id = v_cartao_id)
          AND (v_fatura_id IS NULL OR l.fatura_id = v_fatura_id)
          AND (v_categoria_id IS NULL OR l.categoria_id = v_categoria_id)
          AND (v_subcat_id IS NULL OR l.subcategoria_id = v_subcat_id)
          AND (v_pote_id IS NULL OR l.pote_id = v_pote_id)
          AND (v_caixinha_id IS NULL OR l.caixinha_id = v_caixinha_id)
          AND (v_membro_id IS NULL OR l.membro_id = v_membro_id)
          AND (
              v_modalidade_box IS NULL
              OR (v_modalidade_box = 'fatura' AND cx.tipo_box = 'fatura')
              OR (v_modalidade_box = 'divida' AND l.caixinha_id IS NOT NULL AND COALESCE(cx.tipo_box, 'padrao') <> 'fatura' AND lower(COALESCE(cx.modalidade, 'provisao_mensal')) IN ('divida', 'quitacao'))
              OR (v_modalidade_box = 'provisao_mensal' AND l.caixinha_id IS NOT NULL AND COALESCE(cx.tipo_box, 'padrao') <> 'fatura' AND lower(COALESCE(cx.modalidade, 'provisao_mensal')) NOT IN ('divida', 'quitacao'))
          )
          AND (
              v_tratamento_box IS NULL
              OR (v_tratamento_box = 'apenas_box' AND l.caixinha_id IS NOT NULL)
              OR (v_tratamento_box = 'ocultar_neutros' AND NOT public.fn_eh_consumo_caixinha_neutro(l.caixinha_id, l.subtipo))
          )
          AND (v_regra IS NULL OR l.regra::text = v_regra)
          AND (
              v_status IS NULL
              OR (v_status = 'Agendado' AND l.status::text = 'Pendente' AND l.data_vencimento > CURRENT_DATE)
              OR (v_status <> 'Agendado' AND l.status::text = v_status)
          )
          AND (v_forma IS NULL OR lower(l.forma_movimentacao) = lower(v_forma))
          AND (
              v_busca IS NULL
              OR COALESCE(l.descricao, '') ILIKE '%' || v_busca || '%'
              OR COALESCE(l.subtipo, '') ILIKE '%' || v_busca || '%'
              OR COALESCE(l.emprestimo_pessoa, '') ILIKE '%' || v_busca || '%'
              OR COALESCE(cat.nome, '') ILIKE '%' || v_busca || '%'
          )
    )
    SELECT
        COALESCE(SUM(CASE WHEN tipo = 'Receita' AND COALESCE(is_reembolso, FALSE) = FALSE THEN valor ELSE 0 END), 0),
        COALESCE(SUM(CASE WHEN tipo = 'Despesa' AND COALESCE(is_emprestimo, FALSE) = FALSE AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text) THEN valor ELSE 0 END), 0),
        COALESCE(SUM(CASE WHEN tipo IN ('Transferência', 'Transferencia') THEN valor ELSE 0 END), 0),
        COALESCE(SUM(CASE WHEN status = 'Pago' AND ((tipo = 'Receita' AND COALESCE(is_reembolso, FALSE) = FALSE) OR (tipo = 'Despesa' AND COALESCE(is_emprestimo, FALSE) = FALSE AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)) OR tipo IN ('Transferência', 'Transferencia')) THEN valor ELSE 0 END), 0),
        COALESCE(SUM(CASE WHEN status = 'Pendente' AND ((tipo = 'Receita' AND COALESCE(is_reembolso, FALSE) = FALSE) OR (tipo = 'Despesa' AND COALESCE(is_emprestimo, FALSE) = FALSE AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)) OR tipo IN ('Transferência', 'Transferencia')) THEN valor ELSE 0 END), 0),
        COUNT(*)::INT
    INTO v_receitas, v_despesas, v_transf, v_pago, v_pendente, v_qtd
    FROM base;

    v_base_total := CASE
        WHEN v_tipo = 'Receita' THEN v_receitas
        WHEN v_tipo = 'Despesa' THEN v_despesas
        WHEN v_tipo = 'Transferência' THEN v_transf
        ELSE (v_receitas + v_despesas)
    END;

    WITH base AS (
        SELECT
            l.*,
            CASE WHEN l.tipo = 'Despesa'
                THEN public.fn_data_competencia_orcamento(l.data_vencimento, l.competencia_mes)
                ELSE l.data_vencimento
            END AS _data_comp
        FROM public.lancamentos l
        LEFT JOIN public.categorias cat ON cat.id = l.categoria_id
        LEFT JOIN public.caixinhas_teto cx ON cx.id = l.caixinha_id
        WHERE (l.user_id = v_user_id OR l.perfil_id = v_user_id)
          AND public.fn_membro_visivel(l.membro_id)
          AND (
              CASE WHEN l.tipo = 'Despesa'
                  THEN public.fn_data_competencia_orcamento(l.data_vencimento, l.competencia_mes)
                  ELSE l.data_vencimento
              END
          ) BETWEEN v_inicio AND v_fim
          AND (
              (v_tipo IS NULL AND l.tipo IN ('Receita', 'Despesa'))
              OR (v_tipo IS NOT NULL AND (l.tipo = v_tipo OR (v_tipo = 'Transferência' AND l.tipo = 'Transferencia')))
          )
          AND (v_conta_id IS NULL OR l.conta_id = v_conta_id OR l.destino_id = v_conta_id)
          AND (v_cartao_id IS NULL OR l.cartao_id = v_cartao_id)
          AND (v_fatura_id IS NULL OR l.fatura_id = v_fatura_id)
          AND (v_categoria_id IS NULL OR l.categoria_id = v_categoria_id)
          AND (v_subcat_id IS NULL OR l.subcategoria_id = v_subcat_id)
          AND (v_pote_id IS NULL OR l.pote_id = v_pote_id)
          AND (v_caixinha_id IS NULL OR l.caixinha_id = v_caixinha_id)
          AND (v_membro_id IS NULL OR l.membro_id = v_membro_id)
          AND (
              v_modalidade_box IS NULL
              OR (v_modalidade_box = 'fatura' AND cx.tipo_box = 'fatura')
              OR (v_modalidade_box = 'divida' AND l.caixinha_id IS NOT NULL AND COALESCE(cx.tipo_box, 'padrao') <> 'fatura' AND lower(COALESCE(cx.modalidade, 'provisao_mensal')) IN ('divida', 'quitacao'))
              OR (v_modalidade_box = 'provisao_mensal' AND l.caixinha_id IS NOT NULL AND COALESCE(cx.tipo_box, 'padrao') <> 'fatura' AND lower(COALESCE(cx.modalidade, 'provisao_mensal')) NOT IN ('divida', 'quitacao'))
          )
          AND (
              v_tratamento_box IS NULL
              OR (v_tratamento_box = 'apenas_box' AND l.caixinha_id IS NOT NULL)
              OR (v_tratamento_box = 'ocultar_neutros' AND NOT public.fn_eh_consumo_caixinha_neutro(l.caixinha_id, l.subtipo))
          )
          AND (v_regra IS NULL OR l.regra::text = v_regra)
          AND (
              v_status IS NULL
              OR (v_status = 'Agendado' AND l.status::text = 'Pendente' AND l.data_vencimento > CURRENT_DATE)
              OR (v_status <> 'Agendado' AND l.status::text = v_status)
          )
          AND (v_forma IS NULL OR lower(l.forma_movimentacao) = lower(v_forma))
          AND (
              v_busca IS NULL
              OR COALESCE(l.descricao, '') ILIKE '%' || v_busca || '%'
              OR COALESCE(l.subtipo, '') ILIKE '%' || v_busca || '%'
              OR COALESCE(l.emprestimo_pessoa, '') ILIKE '%' || v_busca || '%'
              OR COALESCE(cat.nome, '') ILIKE '%' || v_busca || '%'
          )
    )
    SELECT
        (SELECT COALESCE(JSONB_AGG(row ORDER BY row.total DESC), '[]'::jsonb) FROM (
            SELECT cat.id AS categoria_id, COALESCE(cat.nome, 'Sem Categoria') AS nome, COALESCE(cat.cor, '#94A3B8') AS cor, COALESCE(cat.icone, 'category') AS icone,
                   SUM(b.valor) AS total, COUNT(*)::INT AS qtd, COALESCE(ROUND(SUM(b.valor) / NULLIF(v_base_total, 0) * 100, 1), 0) AS percentual
            FROM base b LEFT JOIN public.categorias cat ON cat.id = b.categoria_id
            WHERE (b.tipo <> 'Despesa' OR (COALESCE(b.is_emprestimo, FALSE) = FALSE AND public.fn_eh_despesa_orcamento_ativa(b.caixinha_id, b.subtipo, b.status::text)))
              AND (b.tipo <> 'Receita' OR COALESCE(b.is_reembolso, FALSE) = FALSE)
            GROUP BY cat.id, cat.nome, cat.cor, cat.icone
        ) row),
        (SELECT COALESCE(JSONB_AGG(row ORDER BY row.total DESC), '[]'::jsonb) FROM (
            SELECT sub.id AS subcategoria_id, COALESCE(sub.nome, 'Geral (Sem subcategoria)') AS nome,
                   SUM(b.valor) AS total, COUNT(*)::INT AS qtd, COALESCE(ROUND(SUM(b.valor) / NULLIF(v_base_total, 0) * 100, 1), 0) AS percentual
            FROM base b LEFT JOIN public.subcategorias sub ON sub.id = b.subcategoria_id
            WHERE (b.tipo <> 'Despesa' OR (COALESCE(b.is_emprestimo, FALSE) = FALSE AND public.fn_eh_despesa_orcamento_ativa(b.caixinha_id, b.subtipo, b.status::text)))
              AND (b.tipo <> 'Receita' OR COALESCE(b.is_reembolso, FALSE) = FALSE)
            GROUP BY sub.id, sub.nome
        ) row),
        (SELECT COALESCE(JSONB_AGG(row ORDER BY row.posicao), '[]'::jsonb) FROM (
            SELECT pot.id AS pote_id, COALESCE(pot.posicao, 99) AS posicao, COALESCE(pot.nome, 'Sem Pote') AS nome, COALESCE(pot.cor, '#94A3B8') AS cor,
                   SUM(CASE WHEN b.tipo = 'Receita' THEN -b.valor ELSE b.valor END) AS total, COUNT(*)::INT AS qtd,
                   GREATEST(0, COALESCE(ROUND(SUM(CASE WHEN b.tipo = 'Receita' THEN -b.valor ELSE b.valor END) / NULLIF(v_despesas, 0) * 100, 1), 0)) AS percentual
            FROM base b LEFT JOIN public.potes pot ON pot.id = b.pote_id
            WHERE (
                (
                    b.tipo = 'Despesa'
                    AND COALESCE(b.is_emprestimo, FALSE) = FALSE
                    AND (v_tipo IS NULL OR v_tipo = 'Despesa')
                    AND public.fn_eh_despesa_orcamento_ativa(b.caixinha_id, b.subtipo, b.status::text)
                )
                OR (
                    b.tipo = 'Receita'
                    AND b.pote_id IS NOT NULL
                    AND lower(COALESCE(TRIM(b.subtipo), '')) = 'ajuste de saldo'
                    AND (v_tipo IS NULL OR v_tipo = 'Receita')
                )
            )
            GROUP BY pot.id, pot.posicao, pot.nome, pot.cor
        ) row),
        (SELECT COALESCE(JSONB_AGG(row ORDER BY row.data), '[]'::jsonb) FROM (
            SELECT b._data_comp AS data, TO_CHAR(b._data_comp, 'DD/MM') AS label,
                   SUM(CASE WHEN b.tipo = 'Receita' AND COALESCE(b.is_reembolso, FALSE) = FALSE THEN b.valor ELSE 0 END) AS receitas,
                   SUM(CASE WHEN b.tipo = 'Despesa' AND COALESCE(b.is_emprestimo, FALSE) = FALSE THEN b.valor ELSE 0 END) AS despesas,
                   SUM(CASE WHEN b.tipo = 'Despesa' AND COALESCE(b.is_emprestimo, FALSE) = FALSE AND public.fn_eh_despesa_orcamento_ativa(b.caixinha_id, b.subtipo, b.status::text) THEN b.valor ELSE 0 END) AS despesas_orcamento,
                   SUM(CASE WHEN b.tipo = 'Despesa' AND public.fn_eh_consumo_caixinha_neutro(b.caixinha_id, b.subtipo) THEN b.valor ELSE 0 END) AS consumo_caixinha,
                   SUM(b.valor) AS total
            FROM base b GROUP BY b._data_comp
        ) row),
        (SELECT COALESCE(JSONB_AGG(row ORDER BY row.total DESC), '[]'::jsonb) FROM (
            SELECT COALESCE(b.forma_movimentacao, 'Outros') AS forma, SUM(b.valor) AS total, COUNT(*)::INT AS qtd,
                   COALESCE(ROUND(SUM(b.valor) / NULLIF(v_base_total, 0) * 100, 1), 0) AS percentual
            FROM base b
            WHERE (b.tipo <> 'Despesa' OR (COALESCE(b.is_emprestimo, FALSE) = FALSE AND public.fn_eh_despesa_orcamento_ativa(b.caixinha_id, b.subtipo, b.status::text)))
              AND (b.tipo <> 'Receita' OR COALESCE(b.is_reembolso, FALSE) = FALSE)
            GROUP BY b.forma_movimentacao
        ) row),
        (SELECT COALESCE(JSONB_AGG(row), '[]'::jsonb) FROM (
            SELECT
                b.id, b.tipo, b.subtipo, b.forma_movimentacao, b.valor,
                b.data, b.data_vencimento, b.data_pagamento, b.competencia_mes, b.hora, b.descricao,
                b.status::text AS status, b.regra::text AS regra,
                COALESCE(b.is_emprestimo, FALSE) AS is_emprestimo,
                COALESCE(b.is_reembolso, FALSE) AS is_reembolso,
                b.emprestimo_pessoa,
                b.emprestimo_origem_id,
                b.fatura_id, f.mes AS fatura_mes, f.ano AS fatura_ano, f.status AS fatura_status,
                f.data_vencimento AS fatura_data_vencimento, f.data_pagamento AS fatura_data_pagamento,
                f.valor_total AS fatura_valor_total,
                b.pote_id, pot.posicao AS pote_posicao, pot.nome AS pote_nome, pot.cor AS pote_cor,
                b.conta_id, co.nome AS conta_nome, co.cor AS conta_cor,
                b.destino_id, cd.nome AS destino_nome,
                b.cartao_id, ca.nome AS cartao_nome, ca.cor AS cartao_cor,
                b.caixinha_id, cx.nome AS caixinha_nome, cx.cor AS caixinha_cor,
                b.membro_id, mb.nome AS membro_nome, mb.cor AS membro_cor,
                public.fn_eh_consumo_caixinha_neutro(b.caixinha_id, b.subtipo) AS neutro_caixinha,
                b.categoria_id, COALESCE(cat.nome, 'Sem Categoria') AS categoria_nome, COALESCE(cat.cor, '#94A3B8') AS categoria_cor, COALESCE(cat.icone, 'category') AS categoria_icone,
                b.subcategoria_id, sub.nome AS subcategoria_nome,
                b.parcela_atual, b.total_parcelas, b.serie_id, b.recorrente_id, b.tipo_recorrencia
            FROM base b
            LEFT JOIN public.faturas f ON f.id = b.fatura_id
            LEFT JOIN public.potes pot ON pot.id = b.pote_id
            LEFT JOIN public.contas co ON co.id = b.conta_id
            LEFT JOIN public.contas cd ON cd.id = b.destino_id
            LEFT JOIN public.cartoes ca ON ca.id = b.cartao_id
            LEFT JOIN public.caixinhas_teto cx ON cx.id = b.caixinha_id
            LEFT JOIN public.membros mb ON mb.id = b.membro_id
            LEFT JOIN public.categorias cat ON cat.id = b.categoria_id
            LEFT JOIN public.subcategorias sub ON sub.id = b.subcategoria_id
            ORDER BY b._data_comp DESC, b.data DESC, b.hora DESC, b.criado_em DESC
            LIMIT GREATEST(1, COALESCE(p_limite, 50))
            OFFSET GREATEST(0, COALESCE(p_offset, 0))
        ) row)
    INTO v_por_cat, v_por_subcat, v_por_pote, v_por_dia, v_por_forma, v_lancamentos;

    RETURN JSONB_BUILD_OBJECT(
        'totais', JSONB_BUILD_OBJECT(
            'receitas', v_receitas,
            'despesas', v_despesas,
            'transferencias', v_transf,
            'saldo', v_receitas - v_despesas,
            'total_filtrado', v_base_total,
            'pago', v_pago,
            'pendente', v_pendente,
            'qtd', v_qtd,
            'media_diaria', ROUND(v_base_total / v_dias_periodo, 2)
        ),
        'por_categoria', v_por_cat,
        'por_subcategoria', v_por_subcat,
        'por_pote', v_por_pote,
        'por_dia', v_por_dia,
        'por_forma', v_por_forma,
        'lancamentos', v_lancamentos,
        'total_registros', v_qtd
    );
END;
$function$;
