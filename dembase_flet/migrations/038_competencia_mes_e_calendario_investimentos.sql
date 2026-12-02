-- =============================================================================
-- Migration 038: Competência Orçamentária (competencia_mes) para Pote 6 / Aportes
--                + Identificação por posicao = 6 no Calendário Financeiro
-- =============================================================================
-- Regra Contábil Inviolável:
--   1. `data` / `data_pagamento` continuam sendo o dia REAL em que o dinheiro
--      saiu do banco (extrato e saldo bancário 100% fiéis ao banco real).
--   2. `competencia_mes` (DATE NULL, 1º dia do mês escolhido, ex: '2026-11-01'):
--      quando NULL, comportamento padrão = mesmo mês de `data_vencimento`.
--      Quando preenchida, 6 Potes, Meta de Guardar (Pote 6), Caixa Livre,
--      Dashboard e Regra 50/30/20 contabilizam o lançamento na competência escolhida.
--   3. Detecção de Investimento/Aporte SEMPRE por `potes.posicao = 6` (ou
--      `subtipo IN ('investimento', 'aporte')`), NUNCA por nome fixo de pote.
-- =============================================================================

-- 1. Coluna aditiva segura e retrocompatível
ALTER TABLE public.lancamentos
    ADD COLUMN IF NOT EXISTS competencia_mes DATE NULL;

CREATE INDEX IF NOT EXISTS idx_lancamentos_competencia_mes
    ON public.lancamentos (competencia_mes)
    WHERE competencia_mes IS NOT NULL;

COMMENT ON COLUMN public.lancamentos.competencia_mes IS
    'Mês de competência orçamentária (1º dia do mês, ex: 2026-11-01). NULL = usa data_vencimento/data.';

-- 2. Função auxiliar pura de data de competência orçamentária
CREATE OR REPLACE FUNCTION public.fn_data_competencia_orcamento(
    p_data_vencimento DATE,
    p_competencia_mes DATE
)
RETURNS DATE
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT COALESCE(p_competencia_mes, p_data_vencimento);
$$;

-- 3. Atualização da RPC canônica única: get_potes_resumo (assinatura única preservada)
CREATE OR REPLACE FUNCTION public.get_potes_resumo(
    p_data_inicio date,
    p_data_fim date,
    p_piso_fixos numeric DEFAULT 1150.00
)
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

    v_p2_teto_base      NUMERIC := 0;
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
       AND data_vencimento BETWEEN p_data_inicio AND p_data_fim;

    SELECT COALESCE(SUM(valor), 0) INTO v_gasto_total
      FROM public.lancamentos
     WHERE (user_id = v_uid OR perfil_id = v_uid)
       AND public.fn_membro_visivel(membro_id)
       AND (lower(tipo) LIKE 'despesa%' OR lower(tipo) = 'despesa')
       AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim
       AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text);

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
        COALESCE(SUM(CASE WHEN pote_id = v_p1_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim THEN valor ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p1_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p1_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN v_ant_ini AND v_ant_fim THEN valor ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p2_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim THEN valor ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p2_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p2_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN v_ant_ini AND v_ant_fim THEN valor ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p3_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim THEN valor ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p3_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p3_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN v_ant_ini AND v_ant_fim THEN valor ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p4_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim THEN valor ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p4_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p4_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN v_ant_ini AND v_ant_fim THEN valor ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p5_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim THEN valor ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p5_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p5_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN v_ant_ini AND v_ant_fim THEN valor ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p6_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim THEN valor ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p6_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p6_id AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN v_ant_ini AND v_ant_fim THEN valor ELSE 0 END), 0)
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
       AND lower(tipo) LIKE 'despesa%'
       AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN LEAST(p_data_inicio, v_ant_ini) AND GREATEST(p_data_fim, v_ant_fim)
       AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text);

    IF v_p2_ant <= 0 AND v_p2_id IS NOT NULL THEN
        SELECT COALESCE(ROUND(AVG(mes_tot), 2), 0)
          INTO v_p2_media3m
          FROM (
              SELECT date_trunc('month', public.fn_data_competencia_orcamento(data_vencimento, competencia_mes)) AS m, SUM(valor) AS mes_tot
                FROM public.lancamentos
               WHERE (user_id = v_uid OR perfil_id = v_uid)
                 AND public.fn_membro_visivel(membro_id)
                 AND lower(tipo) LIKE 'despesa%'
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
       AND pote_id IS NULL
       AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN p_data_inicio AND p_data_fim
       AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text);

    IF v_eh_mes_fechado THEN
        v_p1_modo := 'auto'; v_p1_prev := ROUND(v_p1_gasto, 2);
        v_p2_modo := 'auto'; v_p2_prev := ROUND(v_p2_gasto, 2);
        v_p3_modo := 'auto'; v_p3_prev := ROUND(v_p3_gasto, 2);
        v_p5_modo := 'auto'; v_p5_prev := ROUND(v_p5_gasto, 2);

        v_comprometido := v_p1_prev + v_p2_prev + v_p3_prev + v_p5_prev;
        v_sobra_mes := GREATEST(0, ROUND(v_renda - v_comprometido, 2));

        v_p6_modo := 'fechado';
        v_p6_prev := ROUND(v_p6_gasto, 2);
        v_p4_modo := 'fechado';
        v_p4_prev := GREATEST(0, ROUND(v_renda - (v_comprometido + v_p6_prev), 2));
    ELSE
        v_m_item := v_modos_potes->'1';
        IF v_m_item IS NOT NULL AND (v_m_item->>'modo') = 'manual' AND (v_m_item->>'valor') IS NOT NULL THEN
            v_p1_modo := 'manual';
            v_p1_prev := GREATEST(ROUND(v_p1_gasto, 2), GREATEST(0, ROUND((v_m_item->>'valor')::NUMERIC, 2)));
        ELSE
            v_p1_modo := 'auto';
            v_p1_prev := ROUND(v_p1_gasto, 2);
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

        v_m_item := v_modos_potes->'3';
        IF v_m_item IS NOT NULL AND (v_m_item->>'modo') = 'manual' AND (v_m_item->>'valor') IS NOT NULL THEN
            v_p3_modo := 'manual';
            v_p3_prev := GREATEST(ROUND(v_p3_gasto, 2), GREATEST(0, ROUND((v_m_item->>'valor')::NUMERIC, 2)));
        ELSE
            v_p3_modo := 'auto';
            v_p3_prev := ROUND(v_p3_gasto, 2);
        END IF;

        v_m_item := v_modos_potes->'5';
        IF v_m_item IS NOT NULL AND (v_m_item->>'modo') = 'manual' AND (v_m_item->>'valor') IS NOT NULL THEN
            v_p5_modo := 'manual';
            v_p5_prev := GREATEST(ROUND(v_p5_gasto, 2), GREATEST(0, ROUND((v_m_item->>'valor')::NUMERIC, 2)));
        ELSE
            v_p5_modo := 'auto';
            v_p5_prev := ROUND(v_p5_gasto, 2);
        END IF;

        v_comprometido := v_p1_prev + v_p2_prev + v_p3_prev + v_p5_prev;
        v_sobra_mes := GREATEST(0, ROUND(v_renda - v_comprometido, 2));

        v_p6_modo := 'sobra';
        v_p4_modo := 'sobra';
        v_meta_slider_lib := ROUND(v_sobra_mes * (v_slider_inv / 100.0), 2);
        v_p6_prev := GREATEST(v_meta_slider_lib, ROUND(v_p6_gasto, 2));
        v_p4_prev := GREATEST(0, ROUND(v_renda - (v_comprometido + v_p6_prev), 2));
    END IF;

    v_retido_total := GREATEST(0, v_p1_prev - v_p1_gasto)
                    + GREATEST(0, v_p2_prev - v_p2_gasto)
                    + GREATEST(0, v_p3_prev - v_p3_gasto)
                    + GREATEST(0, v_p5_prev - v_p5_gasto);

    v_teto_caixa_livre := v_sobra_mes;
    v_sobra_livre_real := GREATEST(0, v_p4_prev - v_p4_gasto) + GREATEST(0, v_p6_prev - v_p6_gasto);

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
        jsonb_build_object(
            'id', v_p1_id, 'posicao', 1, 'nome', v_p1_nome, 'cor', v_p1_cor,
            'percentual', v_p1_pct, 'percentual_configurado', v_p1_pct_cfg,
            'previsto', v_p1_prev, 'gasto', v_p1_gasto, 'gasto_mes_anterior', v_p1_ant,
            'qtd_transacoes', v_p1_qtd, 'restante', ROUND(v_p1_prev - v_p1_gasto, 2),
            'disponivel_retido', GREATEST(0, ROUND(v_p1_prev - v_p1_gasto, 2)),
            'percentual_usado', CASE WHEN v_p1_prev > 0 THEN ROUND(v_p1_gasto / v_p1_prev * 100, 2) ELSE 0 END,
            'modo_pote', v_p1_modo,
            'tipo_comportamento', CASE WHEN v_p1_modo = 'auto' THEN 'auto_ajustavel' ELSE 'retido_intocavel' END,
            'piso_configurado', v_piso_fix
        ),
        jsonb_build_object(
            'id', v_p2_id, 'posicao', 2, 'nome', v_p2_nome, 'cor', v_p2_cor,
            'percentual', v_p2_pct, 'percentual_configurado', v_p2_pct_cfg,
            'previsto', v_p2_prev, 'gasto', v_p2_gasto, 'gasto_mes_anterior', v_p2_ant,
            'media_3m', v_p2_media3m,
            'qtd_transacoes', v_p2_qtd, 'restante', ROUND(v_p2_prev - v_p2_gasto, 2),
            'disponivel_retido', GREATEST(0, ROUND(v_p2_prev - v_p2_gasto, 2)),
            'percentual_usado', CASE WHEN v_p2_prev > 0 THEN ROUND(v_p2_gasto / v_p2_prev * 100, 2) ELSE 0 END,
            'modo_pote', v_p2_modo,
            'tipo_comportamento', CASE WHEN v_p2_modo = 'auto' THEN 'auto_ajustavel' ELSE 'base_mes_anterior' END
        ),
        jsonb_build_object(
            'id', v_p3_id, 'posicao', 3, 'nome', v_p3_nome, 'cor', v_p3_cor,
            'percentual', v_p3_pct, 'percentual_configurado', v_p3_pct_cfg,
            'previsto', v_p3_prev, 'gasto', v_p3_gasto, 'gasto_mes_anterior', v_p3_ant,
            'qtd_transacoes', v_p3_qtd, 'restante', ROUND(v_p3_prev - v_p3_gasto, 2),
            'disponivel_retido', GREATEST(0, ROUND(v_p3_prev - v_p3_gasto, 2)),
            'percentual_usado', CASE WHEN v_p3_prev > 0 THEN ROUND(v_p3_gasto / v_p3_prev * 100, 2) ELSE 0 END,
            'modo_pote', v_p3_modo,
            'tipo_comportamento', CASE WHEN v_p3_modo = 'auto' THEN 'auto_ajustavel' ELSE 'retido_intocavel' END
        ),
        jsonb_build_object(
            'id', v_p4_id, 'posicao', 4, 'nome', v_p4_nome, 'cor', v_p4_cor,
            'percentual', v_p4_pct, 'percentual_configurado', v_p4_pct_cfg,
            'previsto', v_p4_prev, 'gasto', v_p4_gasto, 'gasto_mes_anterior', v_p4_ant,
            'qtd_transacoes', v_p4_qtd, 'restante', ROUND(v_p4_prev - v_p4_gasto, 2),
            'excedido_valor', GREATEST(0, ROUND(v_p4_gasto - v_p4_prev, 2)),
            'percentual_usado', CASE WHEN v_p4_prev > 0 THEN ROUND(v_p4_gasto / v_p4_prev * 100, 2) ELSE 0 END,
            'modo_pote', v_p4_modo,
            'tipo_comportamento', 'caixa_livre_prazeres'
        ),
        jsonb_build_object(
            'id', v_p5_id, 'posicao', 5, 'nome', v_p5_nome, 'cor', v_p5_cor,
            'percentual', v_p5_pct, 'percentual_configurado', v_p5_pct_cfg,
            'previsto', v_p5_prev, 'gasto', v_p5_gasto, 'gasto_mes_anterior', v_p5_ant,
            'qtd_transacoes', v_p5_qtd, 'restante', ROUND(v_p5_prev - v_p5_gasto, 2),
            'disponivel_retido', GREATEST(0, ROUND(v_p5_prev - v_p5_gasto, 2)),
            'percentual_usado', CASE WHEN v_p5_prev > 0 THEN ROUND(v_p5_gasto / v_p5_prev * 100, 2) ELSE 0 END,
            'modo_pote', v_p5_modo,
            'tipo_comportamento', CASE WHEN v_p5_modo = 'auto' THEN 'auto_ajustavel' ELSE 'retido_intocavel' END
        ),
        jsonb_build_object(
            'id', v_p6_id, 'posicao', 6, 'nome', v_p6_nome, 'cor', v_p6_cor,
            'percentual', v_p6_pct, 'percentual_configurado', v_p6_pct_cfg,
            'previsto', v_p6_prev, 'gasto', v_p6_gasto, 'gasto_mes_anterior', v_p6_ant,
            'qtd_transacoes', v_p6_qtd, 'restante', ROUND(v_p6_prev - v_p6_gasto, 2),
            'percentual_usado', CASE WHEN v_p6_prev > 0 THEN ROUND(v_p6_gasto / v_p6_prev * 100, 2) ELSE 0 END,
            'modo_pote', v_p6_modo,
            'tipo_comportamento', 'caixa_livre_investimento'
        )
    );

    RETURN jsonb_build_object(
        'renda',                  v_renda,
        'base_utilizada',         v_renda,
        'total_gasto',            v_gasto_total,
        'saldo',                  ROUND(v_renda - v_gasto_total, 2),
        'percentual_renda_usado', CASE WHEN v_renda > 0 THEN ROUND(v_gasto_total / v_renda * 100, 2) ELSE 0 END,
        'mes_ref',                v_mes_ref,
        'ano_ref',                v_ano_ref,
        'mes_referencia',         v_mes_ref,
        'ano_referencia',         v_ano_ref,
        'personalizado_no_mes',   v_personaliz,
        'eh_mes_fechado',         v_eh_mes_fechado,
        'pct_investimento',       v_slider_inv,
        'piso_custos_fixos',      v_piso_fix,
        'potes',                  v_potes,
        'sem_pote',               v_sem,
        'gastos_mes_anterior',    jsonb_build_object(
            '1', v_p1_ant, '2', v_p2_ant, '3', v_p3_ant,
            '4', v_p4_ant, '5', v_p5_ant, '6', v_p6_ant
        ),
        'media_3m_dia_a_dia',     v_p2_media3m,
        'receitas_periodo',       COALESCE(v_receitas_lista, '[]'::jsonb),
        'config_dinamica',        COALESCE(v_cfg_caixa, '{}'::jsonb),
        'caixa_livre',            jsonb_build_object(
            'teto_orcamento',               v_teto_caixa_livre,
            'sobra_mes',                    v_sobra_mes,
            'pct_orcamento',                v_pct_caixa_livre,
            'pct_slider_investimento',      v_slider_inv,
            'pct_slider_livre',             100.0 - v_slider_inv,
            'retido_outros_potes',          v_retido_total,
            'sobra_livre_disponivel',       v_sobra_livre_real,
            'prazeres_teto',                v_p4_prev,
            'prazeres_gasto',               v_p4_gasto,
            'prazeres_excedido',            GREATEST(0, ROUND(v_p4_gasto - v_p4_prev, 2)),
            'prazeres_gasto_mes_anterior',  v_p4_ant,
            'liberdade_teto',               v_p6_prev,
            'investimento_teto',            v_p6_prev,
            'liberdade_gasto',              v_p6_gasto,
            'dia_a_dia_base_anterior',      v_p2_ant
        )
    );
END;
$function$;

-- 4. Atualização de get_dashboard_periodo (competência orçamentária para despesas)
CREATE OR REPLACE FUNCTION public.get_dashboard_periodo(p_data_inicio date, p_data_fim date)
RETURNS json
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
  v_user_id        UUID := auth.uid();
  v_inicio         DATE := COALESCE(p_data_inicio, DATE_TRUNC('month', CURRENT_DATE)::DATE);
  v_fim            DATE := COALESCE(p_data_fim, (DATE_TRUNC('month', CURRENT_DATE) + INTERVAL '1 month' - INTERVAL '1 day')::DATE);
  v_receitas       NUMERIC;
  v_despesas       NUMERIC;
  v_receitas_pagas NUMERIC;
  v_despesas_pagas NUMERIC;
  v_saldo_contas   NUMERIC;
  v_total_faturas  NUMERIC;
  v_desp_cat       JSON;
  v_rec_cat        JSON;
  v_freq           JSON;
  v_formas         JSON;
  v_mes_ref        SMALLINT := EXTRACT(MONTH FROM v_fim)::SMALLINT;
  v_ano_ref        SMALLINT := EXTRACT(YEAR  FROM v_fim)::SMALLINT;
BEGIN
  SELECT
    COALESCE(SUM(CASE WHEN tipo = 'Receita' AND data_vencimento BETWEEN v_inicio AND v_fim THEN valor ELSE 0 END), 0),
    COALESCE(SUM(CASE WHEN tipo = 'Despesa' AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN v_inicio AND v_fim AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text) THEN valor ELSE 0 END), 0),
    COALESCE(SUM(CASE WHEN tipo = 'Receita' AND status = 'Pago' AND data_vencimento BETWEEN v_inicio AND v_fim THEN valor ELSE 0 END), 0),
    COALESCE(SUM(CASE WHEN tipo = 'Despesa' AND status = 'Pago' AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN v_inicio AND v_fim AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text) THEN valor ELSE 0 END), 0)
  INTO v_receitas, v_despesas, v_receitas_pagas, v_despesas_pagas
  FROM public.lancamentos
  WHERE (user_id = v_user_id OR perfil_id = v_user_id)
    AND public.fn_membro_visivel(membro_id)
    AND (
      data_vencimento BETWEEN v_inicio AND v_fim
      OR public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN v_inicio AND v_fim
    );

  SELECT COALESCE(SUM(saldo_atual), 0) INTO v_saldo_contas
  FROM public.contas
  WHERE user_id = v_user_id AND public.fn_membro_visivel(membro_id) AND ativo = TRUE;

  SELECT COALESCE(SUM(valor_total - valor_pago), 0) INTO v_total_faturas
  FROM public.faturas f
  JOIN public.cartoes c ON c.id = f.cartao_id
  WHERE c.user_id = v_user_id AND public.fn_membro_visivel(c.membro_id)
    AND f.status IN ('aberta','fechada','vencida')
    AND f.mes = v_mes_ref
    AND f.ano = v_ano_ref;

  SELECT JSON_AGG(row ORDER BY row.valor DESC) INTO v_desp_cat
  FROM (
    SELECT
      c.id                               AS categoria_id,
      COALESCE(c.nome, 'Sem Categoria')  AS categoria,
      COALESCE(c.nome, 'Sem Categoria')  AS nome,
      COALESCE(c.cor, '#94A3B8')         AS cor,
      COALESCE(c.icone, 'category')      AS icone,
      SUM(l.valor)                       AS valor,
      SUM(l.valor)                       AS total,
      COUNT(*)::INT                      AS qtd,
      ROUND(SUM(l.valor) / NULLIF(v_despesas, 0) * 100, 1) AS percentual
    FROM public.lancamentos l
    LEFT JOIN public.categorias c ON c.id = l.categoria_id
    WHERE (l.user_id = v_user_id OR l.perfil_id = v_user_id) AND public.fn_membro_visivel(l.membro_id)
      AND l.tipo = 'Despesa'
      AND public.fn_data_competencia_orcamento(l.data_vencimento, l.competencia_mes) BETWEEN v_inicio AND v_fim
      AND public.fn_eh_despesa_orcamento_ativa(l.caixinha_id, l.subtipo, l.status::text)
    GROUP BY c.id, c.nome, c.cor, c.icone
  ) row;

  SELECT JSON_AGG(row ORDER BY row.valor DESC) INTO v_rec_cat
  FROM (
    SELECT
      c.id                               AS categoria_id,
      COALESCE(c.nome, 'Sem Categoria')  AS categoria,
      COALESCE(c.nome, 'Sem Categoria')  AS nome,
      COALESCE(c.cor, '#10B981')         AS cor,
      COALESCE(c.icone, 'category')      AS icone,
      SUM(l.valor)                       AS valor,
      SUM(l.valor)                       AS total,
      COUNT(*)::INT                      AS qtd,
      ROUND(SUM(l.valor) / NULLIF(v_receitas, 0) * 100, 1) AS percentual
    FROM public.lancamentos l
    LEFT JOIN public.categorias c ON c.id = l.categoria_id
    WHERE (l.user_id = v_user_id OR l.perfil_id = v_user_id) AND public.fn_membro_visivel(l.membro_id)
      AND l.tipo = 'Receita'
      AND l.data_vencimento BETWEEN v_inicio AND v_fim
    GROUP BY c.id, c.nome, c.cor, c.icone
  ) row;

  SELECT JSON_AGG(row ORDER BY row.data) INTO v_freq
  FROM (
    SELECT
      dt_ref AS data,
      EXTRACT(DAY FROM dt_ref)::INT AS dia,
      TO_CHAR(dt_ref, 'DD/MM')      AS label,
      SUM(desp_v) AS despesas,
      SUM(rec_v)  AS receitas
    FROM (
      SELECT
        CASE WHEN tipo = 'Despesa'
          THEN public.fn_data_competencia_orcamento(data_vencimento, competencia_mes)
          ELSE data_vencimento
        END AS dt_ref,
        CASE WHEN tipo = 'Despesa' AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text) THEN valor ELSE 0 END AS desp_v,
        CASE WHEN tipo = 'Receita' THEN valor ELSE 0 END AS rec_v
      FROM public.lancamentos
      WHERE (user_id = v_user_id OR perfil_id = v_user_id) AND public.fn_membro_visivel(membro_id)
        AND (
          (tipo = 'Receita' AND data_vencimento BETWEEN v_inicio AND v_fim)
          OR (tipo = 'Despesa' AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN v_inicio AND v_fim)
        )
    ) sub_f
    GROUP BY dt_ref
  ) row;

  SELECT JSON_AGG(row ORDER BY row.valor DESC) INTO v_formas
  FROM (
    SELECT
      COALESCE(forma_movimentacao, 'Outros') AS forma,
      SUM(valor) AS valor,
      COUNT(*)::INT AS qtd,
      ROUND(SUM(valor) / NULLIF(v_despesas, 0) * 100, 1) AS percentual
    FROM public.lancamentos
    WHERE (user_id = v_user_id OR perfil_id = v_user_id) AND public.fn_membro_visivel(membro_id)
      AND tipo = 'Despesa'
      AND public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) BETWEEN v_inicio AND v_fim
      AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)
    GROUP BY forma_movimentacao
  ) row;

  RETURN JSON_BUILD_OBJECT(
    'overview', JSON_BUILD_OBJECT(
      'receitas',        v_receitas,
      'despesas',        v_despesas,
      'receitas_pagas',  v_receitas_pagas,
      'despesas_pagas',  v_despesas_pagas,
      'saldo',           v_receitas - v_despesas,
      'saldo_contas',    v_saldo_contas,
      'total_faturas',   v_total_faturas,
      'periodo_inicio',  v_inicio,
      'periodo_fim',     v_fim
    ),
    'despesas_por_categoria', JSON_BUILD_OBJECT('total', v_despesas, 'categorias', COALESCE(v_desp_cat, '[]'::JSON)),
    'receitas_por_categoria', JSON_BUILD_OBJECT('total', v_receitas, 'categorias', COALESCE(v_rec_cat, '[]'::JSON)),
    'frequencia_diaria',      COALESCE(v_freq, '[]'::JSON),
    'despesas_por_forma',     COALESCE(v_formas, '[]'::JSON)
  );
END;
$function$;

-- 5. Atualização de get_financial_totals
CREATE OR REPLACE FUNCTION public.get_financial_totals(
    p_data_inicio date DEFAULT NULL::date,
    p_data_fim date DEFAULT NULL::date
)
RETURNS json
LANGUAGE plpgsql
SET search_path TO 'public'
AS $function$
DECLARE
    v_receitas DECIMAL(12,2);
    v_despesas DECIMAL(12,2);
    v_uid UUID;
BEGIN
    v_uid := auth.uid();

    SELECT COALESCE(SUM(valor), 0) INTO v_receitas
    FROM public.lancamentos
    WHERE (perfil_id = v_uid OR user_id = v_uid) AND public.fn_membro_visivel(membro_id)
      AND tipo = 'Receita'
      AND (p_data_inicio IS NULL OR data_vencimento >= p_data_inicio)
      AND (p_data_fim IS NULL OR data_vencimento <= p_data_fim);

    SELECT COALESCE(SUM(valor), 0) INTO v_despesas
    FROM public.lancamentos
    WHERE (perfil_id = v_uid OR user_id = v_uid) AND public.fn_membro_visivel(membro_id)
      AND tipo = 'Despesa'
      AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)
      AND (p_data_inicio IS NULL OR public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) >= p_data_inicio)
      AND (p_data_fim IS NULL OR public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) <= p_data_fim);

    RETURN json_build_object(
        'receitas', v_receitas,
        'despesas', v_despesas,
        'saldo', v_receitas - v_despesas
    );
END;
$function$;

-- 6. Atualização de get_regra_50_30_20_summary
CREATE OR REPLACE FUNCTION public.get_regra_50_30_20_summary(
    p_data_inicio date DEFAULT NULL::date,
    p_data_fim date DEFAULT NULL::date
)
RETURNS json
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_receita_total      DECIMAL(12,2);
    v_gasto_essencial    DECIMAL(12,2);
    v_gasto_estilo       DECIMAL(12,2);
    v_gasto_investimento DECIMAL(12,2);
    v_uid                UUID := auth.uid();
BEGIN
    SELECT COALESCE(SUM(valor), 0) INTO v_receita_total
    FROM public.lancamentos
    WHERE (user_id = v_uid OR perfil_id = v_uid) AND public.fn_membro_visivel(membro_id) AND tipo = 'Receita'
      AND (p_data_inicio IS NULL OR data_vencimento >= p_data_inicio)
      AND (p_data_fim IS NULL OR data_vencimento <= p_data_fim);

    SELECT COALESCE(SUM(valor), 0) INTO v_gasto_essencial
    FROM public.lancamentos
    WHERE (user_id = v_uid OR perfil_id = v_uid) AND public.fn_membro_visivel(membro_id)
      AND tipo = 'Despesa' AND regra = 'Essencial'
      AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)
      AND (p_data_inicio IS NULL OR public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) >= p_data_inicio)
      AND (p_data_fim IS NULL OR public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) <= p_data_fim);

    SELECT COALESCE(SUM(valor), 0) INTO v_gasto_estilo
    FROM public.lancamentos
    WHERE (user_id = v_uid OR perfil_id = v_uid) AND public.fn_membro_visivel(membro_id)
      AND tipo = 'Despesa' AND regra = 'Estilo de Vida'
      AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)
      AND (p_data_inicio IS NULL OR public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) >= p_data_inicio)
      AND (p_data_fim IS NULL OR public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) <= p_data_fim);

    SELECT COALESCE(SUM(valor), 0) INTO v_gasto_investimento
    FROM public.lancamentos
    WHERE (user_id = v_uid OR perfil_id = v_uid) AND public.fn_membro_visivel(membro_id)
      AND tipo = 'Despesa' AND regra = 'Investimento'
      AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)
      AND (p_data_inicio IS NULL OR public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) >= p_data_inicio)
      AND (p_data_fim IS NULL OR public.fn_data_competencia_orcamento(data_vencimento, competencia_mes) <= p_data_fim);

    RETURN json_build_object(
        'receita_total', v_receita_total,
        'essencial', json_build_object(
            'gasto', v_gasto_essencial,
            'orcamento', v_receita_total * 0.50,
            'percentual_usado', CASE WHEN v_receita_total > 0
                THEN ROUND((v_gasto_essencial / v_receita_total) * 100, 1) ELSE 0 END
        ),
        'estilo_vida', json_build_object(
            'gasto', v_gasto_estilo,
            'orcamento', v_receita_total * 0.30,
            'percentual_usado', CASE WHEN v_receita_total > 0
                THEN ROUND((v_gasto_estilo / v_receita_total) * 100, 1) ELSE 0 END
        ),
        'investimento', json_build_object(
            'gasto', v_gasto_investimento,
            'orcamento', v_receita_total * 0.20,
            'percentual_usado', CASE WHEN v_receita_total > 0
                THEN ROUND((v_gasto_investimento / v_receita_total) * 100, 1) ELSE 0 END
        )
    );
END;
$function$;

-- 7. Atualização de get_calendario_financeiro_mes:
--    - Identifica Investimentos/Aportes por `potes.posicao = 6` (ou subtipo investimento/aporte)
--    - Separa `total_despesas_consumo`, `total_investimentos`, `total_investimentos_outra_comp`
--      e `total_despesas_outra_comp`
--    - Heatmap (`maior_saida_dia`) considera apenas despesas de consumo (nunca pinta aportes de vermelho)
--    - Expõe `pote_posicao`, `competencia_mes` e `eh_investimento` em cada lançamento
CREATE OR REPLACE FUNCTION public.get_calendario_financeiro_mes(
    p_mes smallint,
    p_ano smallint,
    p_data_inicio date DEFAULT NULL::date,
    p_data_fim date DEFAULT NULL::date
)
RETURNS json
LANGUAGE plpgsql
SECURITY DEFINER
AS $function$
DECLARE
  v_user_id      UUID := COALESCE(auth.uid(), (SELECT user_id FROM public.lancamentos LIMIT 1));
  v_inicio_mes   DATE := make_date(p_ano::INT, p_mes::INT, 1);
  v_fim_mes      DATE := (v_inicio_mes + INTERVAL '1 month' - INTERVAL '1 day')::DATE;
  v_d_ini        DATE := COALESCE(p_data_inicio, v_inicio_mes);
  v_d_fim        DATE := COALESCE(p_data_fim, v_fim_mes);
  v_base_ini     DATE := LEAST(v_inicio_mes, v_d_ini);
  v_base_fim     DATE := GREATEST(v_fim_mes, v_d_fim);
  v_grid_inicio  DATE := v_base_ini - (EXTRACT(DOW FROM v_base_ini)::INT);
  v_grid_fim     DATE := GREATEST(
                           v_grid_inicio + 41,
                           v_base_fim + (6 - EXTRACT(DOW FROM v_base_fim)::INT)
                         );
  v_kpis         JSON;
  v_dias         JSON;
  v_faturas      JSON;
  v_desp_cat     JSON;
  v_rec_cat      JSON;
  v_tot_desp     NUMERIC := 0;
  v_tot_consumo  NUMERIC := 0;
  v_tot_inv      NUMERIC := 0;
  v_tot_rec      NUMERIC := 0;
BEGIN
  IF v_d_fim < v_d_ini THEN
    v_d_fim := v_d_ini;
  END IF;

  WITH lancs_efetivos AS (
    SELECT
      l.*,
      pt.posicao AS pote_posicao,
      (
        l.tipo = 'Despesa'
        AND NOT public.fn_eh_consumo_caixinha_neutro(l.caixinha_id, l.subtipo)
        AND (
          COALESCE(pt.posicao, 0) = 6
          OR LOWER(COALESCE(TRIM(l.subtipo), '')) IN ('investimento', 'aporte')
        )
      ) AS eh_investimento,
      f.data_pagamento AS fatura_data_pagamento,
      COALESCE(
        f.data_vencimento,
        l.data_vencimento,
        CASE
          WHEN COALESCE(c.dia_vencimento, 10) < COALESCE(c.dia_fechamento, 1) THEN
            (date_trunc('month', l.data)::DATE + INTERVAL '1 month'
             + (LEAST(
                  COALESCE(c.dia_vencimento, 10)::INT,
                  EXTRACT(DAY FROM (date_trunc('month', l.data) + INTERVAL '2 months - 1 day'))::INT
                ) - 1) * INTERVAL '1 day')::DATE
          ELSE
            make_date(
              EXTRACT(YEAR FROM l.data)::INT,
              EXTRACT(MONTH FROM l.data)::INT,
              LEAST(
                COALESCE(c.dia_vencimento, 10)::INT,
                EXTRACT(DAY FROM (date_trunc('month', l.data) + INTERVAL '1 month - 1 day'))::INT
              )
            )
        END
      ) AS data_vencimento_orig,
      CASE
        WHEN l.cartao_id IS NOT NULL THEN
          CASE
            WHEN COALESCE(f.status::TEXT, '') = 'paga' AND f.data_pagamento IS NOT NULL THEN
              f.data_pagamento
            WHEN l.status::TEXT = 'Pago' AND l.data_pagamento IS NOT NULL THEN
              l.data_pagamento
            ELSE
              COALESCE(
                f.data_vencimento,
                l.data_vencimento,
                CASE
                  WHEN COALESCE(c.dia_vencimento, 10) < COALESCE(c.dia_fechamento, 1) THEN
                    (date_trunc('month', l.data)::DATE + INTERVAL '1 month'
                     + (LEAST(
                          COALESCE(c.dia_vencimento, 10)::INT,
                          EXTRACT(DAY FROM (date_trunc('month', l.data) + INTERVAL '2 months - 1 day'))::INT
                        ) - 1) * INTERVAL '1 day')::DATE
                  ELSE
                    make_date(
                      EXTRACT(YEAR FROM l.data)::INT,
                      EXTRACT(MONTH FROM l.data)::INT,
                      LEAST(
                        COALESCE(c.dia_vencimento, 10)::INT,
                        EXTRACT(DAY FROM (date_trunc('month', l.data) + INTERVAL '1 month - 1 day'))::INT
                      )
                    )
                END
              )
          END
        ELSE l.data
      END AS data_efetiva
    FROM public.lancamentos l
    LEFT JOIN public.faturas f ON f.id = l.fatura_id
    LEFT JOIN public.cartoes c ON c.id = l.cartao_id
    LEFT JOIN public.potes pt  ON pt.id = l.pote_id
    WHERE l.user_id = v_user_id
      AND public.fn_membro_visivel(l.membro_id)
      AND NOT (l.tipo IN ('Transferência', 'Transferencia') AND COALESCE(l.subtipo, '') = 'Pagamento de Fatura')
  )
  SELECT
    COALESCE(SUM(CASE WHEN le.tipo = 'Receita' THEN le.valor ELSE 0 END), 0),
    COALESCE(SUM(CASE WHEN le.tipo = 'Despesa' AND NOT public.fn_eh_consumo_caixinha_neutro(le.caixinha_id, le.subtipo) THEN le.valor ELSE 0 END), 0),
    COALESCE(SUM(CASE WHEN le.tipo = 'Despesa' AND NOT public.fn_eh_consumo_caixinha_neutro(le.caixinha_id, le.subtipo) AND NOT le.eh_investimento THEN le.valor ELSE 0 END), 0),
    COALESCE(SUM(CASE WHEN le.eh_investimento THEN le.valor ELSE 0 END), 0)
  INTO v_tot_rec, v_tot_desp, v_tot_consumo, v_tot_inv
  FROM lancs_efetivos le
  WHERE le.data_efetiva BETWEEN v_d_ini AND v_d_fim;

  WITH lancs_efetivos AS (
    SELECT
      l.*,
      pt.posicao AS pote_posicao,
      (
        l.tipo = 'Despesa'
        AND NOT public.fn_eh_consumo_caixinha_neutro(l.caixinha_id, l.subtipo)
        AND (
          COALESCE(pt.posicao, 0) = 6
          OR LOWER(COALESCE(TRIM(l.subtipo), '')) IN ('investimento', 'aporte')
        )
      ) AS eh_investimento,
      CASE
        WHEN l.cartao_id IS NOT NULL THEN
          CASE
            WHEN COALESCE(f.status::TEXT, '') = 'paga' AND f.data_pagamento IS NOT NULL THEN
              f.data_pagamento
            WHEN l.status::TEXT = 'Pago' AND l.data_pagamento IS NOT NULL THEN
              l.data_pagamento
            ELSE
              COALESCE(
                f.data_vencimento,
                l.data_vencimento,
                CASE
                  WHEN COALESCE(c.dia_vencimento, 10) < COALESCE(c.dia_fechamento, 1) THEN
                    (date_trunc('month', l.data)::DATE + INTERVAL '1 month'
                     + (LEAST(
                          COALESCE(c.dia_vencimento, 10)::INT,
                          EXTRACT(DAY FROM (date_trunc('month', l.data) + INTERVAL '2 months - 1 day'))::INT
                        ) - 1) * INTERVAL '1 day')::DATE
                  ELSE
                    make_date(
                      EXTRACT(YEAR FROM l.data)::INT,
                      EXTRACT(MONTH FROM l.data)::INT,
                      LEAST(
                        COALESCE(c.dia_vencimento, 10)::INT,
                        EXTRACT(DAY FROM (date_trunc('month', l.data) + INTERVAL '1 month - 1 day'))::INT
                      )
                    )
                END
              )
          END
        ELSE l.data
      END AS data_efetiva
    FROM public.lancamentos l
    LEFT JOIN public.faturas f ON f.id = l.fatura_id
    LEFT JOIN public.cartoes c ON c.id = l.cartao_id
    LEFT JOIN public.potes pt  ON pt.id = l.pote_id
    WHERE l.user_id = v_user_id
      AND public.fn_membro_visivel(l.membro_id)
      AND NOT (l.tipo IN ('Transferência', 'Transferencia') AND COALESCE(l.subtipo, '') = 'Pagamento de Fatura')
  )
  SELECT JSON_BUILD_OBJECT(
    'receitas_mes',         v_tot_rec,
    'despesas_mes',         v_tot_desp,
    'despesas_consumo_mes', v_tot_consumo,
    'investimentos_mes',    v_tot_inv,
    'resultado_mes',        (v_tot_rec - v_tot_desp),
    'despesas_conta_mes',   COALESCE(SUM(CASE WHEN le.tipo = 'Despesa' AND le.cartao_id IS NULL AND NOT public.fn_eh_consumo_caixinha_neutro(le.caixinha_id, le.subtipo) THEN le.valor ELSE 0 END), 0),
    'despesas_cartao_mes',  COALESCE(SUM(CASE WHEN le.tipo = 'Despesa' AND le.cartao_id IS NOT NULL THEN le.valor ELSE 0 END), 0),
    'dias_com_saida',       COUNT(DISTINCT CASE WHEN le.tipo = 'Despesa' AND NOT public.fn_eh_consumo_caixinha_neutro(le.caixinha_id, le.subtipo) AND NOT le.eh_investimento AND le.valor > 0 THEN le.data_efetiva END),
    'dias_com_entrada',     COUNT(DISTINCT CASE WHEN le.tipo = 'Receita' AND le.valor > 0 THEN le.data_efetiva END),
    'dias_com_investimento',COUNT(DISTINCT CASE WHEN le.eh_investimento AND le.valor > 0 THEN le.data_efetiva END),
    'qtd_lancamentos_mes',  COUNT(le.id),
    'maior_saida_dia',      COALESCE((
      SELECT MAX(soma_d) FROM (
        SELECT SUM(le2.valor) AS soma_d
        FROM lancs_efetivos le2
        WHERE le2.data_efetiva BETWEEN v_d_ini AND v_d_fim
          AND le2.tipo = 'Despesa'
          AND NOT le2.eh_investimento
          AND NOT public.fn_eh_consumo_caixinha_neutro(le2.caixinha_id, le2.subtipo)
        GROUP BY le2.data_efetiva
      ) s
    ), 0)
  )
  INTO v_kpis
  FROM lancs_efetivos le
  WHERE le.data_efetiva BETWEEN v_d_ini AND v_d_fim;

  WITH lancs_efetivos AS (
    SELECT
      l.*,
      pt.posicao AS pote_posicao,
      pt.nome    AS pote_nome,
      (
        l.tipo = 'Despesa'
        AND NOT public.fn_eh_consumo_caixinha_neutro(l.caixinha_id, l.subtipo)
        AND (
          COALESCE(pt.posicao, 0) = 6
          OR LOWER(COALESCE(TRIM(l.subtipo), '')) IN ('investimento', 'aporte')
        )
      ) AS eh_investimento,
      f.data_pagamento AS fatura_data_pagamento,
      COALESCE(
        f.data_vencimento,
        l.data_vencimento,
        CASE
          WHEN COALESCE(c.dia_vencimento, 10) < COALESCE(c.dia_fechamento, 1) THEN
            (date_trunc('month', l.data)::DATE + INTERVAL '1 month'
             + (LEAST(
                  COALESCE(c.dia_vencimento, 10)::INT,
                  EXTRACT(DAY FROM (date_trunc('month', l.data) + INTERVAL '2 months - 1 day'))::INT
                ) - 1) * INTERVAL '1 day')::DATE
          ELSE
            make_date(
              EXTRACT(YEAR FROM l.data)::INT,
              EXTRACT(MONTH FROM l.data)::INT,
              LEAST(
                COALESCE(c.dia_vencimento, 10)::INT,
                EXTRACT(DAY FROM (date_trunc('month', l.data) + INTERVAL '1 month - 1 day'))::INT
              )
            )
        END
      ) AS data_vencimento_orig,
      CASE
        WHEN l.cartao_id IS NOT NULL THEN
          CASE
            WHEN COALESCE(f.status::TEXT, '') = 'paga' AND f.data_pagamento IS NOT NULL THEN
              f.data_pagamento
            WHEN l.status::TEXT = 'Pago' AND l.data_pagamento IS NOT NULL THEN
              l.data_pagamento
            ELSE
              COALESCE(
                f.data_vencimento,
                l.data_vencimento,
                CASE
                  WHEN COALESCE(c.dia_vencimento, 10) < COALESCE(c.dia_fechamento, 1) THEN
                    (date_trunc('month', l.data)::DATE + INTERVAL '1 month'
                     + (LEAST(
                          COALESCE(c.dia_vencimento, 10)::INT,
                          EXTRACT(DAY FROM (date_trunc('month', l.data) + INTERVAL '2 months - 1 day'))::INT
                        ) - 1) * INTERVAL '1 day')::DATE
                  ELSE
                    make_date(
                      EXTRACT(YEAR FROM l.data)::INT,
                      EXTRACT(MONTH FROM l.data)::INT,
                      LEAST(
                        COALESCE(c.dia_vencimento, 10)::INT,
                        EXTRACT(DAY FROM (date_trunc('month', l.data) + INTERVAL '1 month - 1 day'))::INT
                      )
                    )
                END
              )
          END
        ELSE l.data
      END AS data_efetiva,
      cat.nome  AS cat_nome,
      cat.cor   AS cat_cor,
      cat.icone AS cat_icone,
      sub.nome  AS sub_nome,
      cta.nome  AS cta_nome,
      crt.nome  AS crt_nome,
      crt.cor   AS crt_cor,
      cx.nome   AS caixinha_nome,
      cx.cor    AS caixinha_cor,
      cx.icone  AS caixinha_icone
    FROM public.lancamentos l
    LEFT JOIN public.faturas f          ON f.id = l.fatura_id
    LEFT JOIN public.cartoes c          ON c.id = l.cartao_id
    LEFT JOIN public.potes pt           ON pt.id = l.pote_id
    LEFT JOIN public.categorias cat     ON cat.id = l.categoria_id
    LEFT JOIN public.subcategorias sub  ON sub.id = l.subcategoria_id
    LEFT JOIN public.contas cta         ON cta.id = l.conta_id
    LEFT JOIN public.cartoes crt        ON crt.id = l.cartao_id
    LEFT JOIN public.caixinhas_teto cx  ON cx.id = l.caixinha_id
    WHERE l.user_id = v_user_id
      AND public.fn_membro_visivel(l.membro_id)
      AND NOT (l.tipo IN ('Transferência', 'Transferencia') AND COALESCE(l.subtipo, '') = 'Pagamento de Fatura')
  )
  SELECT COALESCE(JSON_AGG(row_dia ORDER BY row_dia.data), '[]'::JSON)
  INTO v_dias
  FROM (
    SELECT
      le.data_efetiva::TEXT AS data,
      EXTRACT(DAY FROM le.data_efetiva)::INT AS dia,
      EXTRACT(MONTH FROM le.data_efetiva)::INT AS mes,
      EXTRACT(YEAR FROM le.data_efetiva)::INT AS ano,
      (le.data_efetiva BETWEEN v_inicio_mes AND v_fim_mes) AS no_mes_atual,
      (le.data_efetiva BETWEEN v_d_ini AND v_d_fim) AS no_periodo_filtro,
      COALESCE(SUM(CASE WHEN le.tipo = 'Receita' THEN le.valor ELSE 0 END), 0) AS total_receitas,
      COALESCE(SUM(CASE WHEN le.tipo = 'Despesa' AND NOT public.fn_eh_consumo_caixinha_neutro(le.caixinha_id, le.subtipo) THEN le.valor ELSE 0 END), 0) AS total_despesas,
      COALESCE(SUM(CASE WHEN le.tipo = 'Despesa' AND NOT public.fn_eh_consumo_caixinha_neutro(le.caixinha_id, le.subtipo) AND NOT le.eh_investimento THEN le.valor ELSE 0 END), 0) AS total_despesas_consumo,
      COALESCE(SUM(CASE WHEN le.eh_investimento THEN le.valor ELSE 0 END), 0) AS total_investimentos,
      COALESCE(SUM(CASE WHEN le.eh_investimento AND le.competencia_mes IS NOT NULL AND NOT (le.competencia_mes BETWEEN v_d_ini AND v_d_fim) THEN le.valor ELSE 0 END), 0) AS total_investimentos_outra_comp,
      COALESCE(SUM(CASE WHEN le.tipo = 'Despesa' AND NOT public.fn_eh_consumo_caixinha_neutro(le.caixinha_id, le.subtipo) AND NOT le.eh_investimento AND (
          (le.competencia_mes IS NOT NULL AND NOT (le.competencia_mes BETWEEN v_d_ini AND v_d_fim))
          OR (le.cartao_id IS NOT NULL AND le.data_vencimento_orig IS NOT NULL AND NOT (le.data_vencimento_orig BETWEEN v_d_ini AND v_d_fim))
      ) THEN le.valor ELSE 0 END), 0) AS total_despesas_outra_comp,
      COALESCE(SUM(CASE WHEN le.tipo = 'Despesa' AND le.cartao_id IS NULL AND NOT public.fn_eh_consumo_caixinha_neutro(le.caixinha_id, le.subtipo) THEN le.valor ELSE 0 END), 0) AS despesas_conta,
      COALESCE(SUM(CASE WHEN le.tipo = 'Despesa' AND le.cartao_id IS NOT NULL THEN le.valor ELSE 0 END), 0) AS despesas_cartao,
      COUNT(le.id)::INT AS qtd_lancamentos,
      JSON_AGG(
        JSON_BUILD_OBJECT(
          'id', le.id,
          'data', le.data_efetiva::TEXT,
          'data_compra', le.data::TEXT,
          'data_vencimento', COALESCE(le.data_vencimento_orig, le.data_efetiva)::TEXT,
          'data_pagamento', COALESCE(le.fatura_data_pagamento, le.data_pagamento)::TEXT,
          'competencia_mes', le.competencia_mes::TEXT,
          'pote_id', le.pote_id,
          'pote_posicao', le.pote_posicao,
          'pote_nome', le.pote_nome,
          'eh_investimento', le.eh_investimento,
          'competencia_fora_periodo', (
            (le.competencia_mes IS NOT NULL AND NOT (le.competencia_mes BETWEEN v_d_ini AND v_d_fim))
            OR (le.cartao_id IS NOT NULL AND le.data_vencimento_orig IS NOT NULL AND NOT (le.data_vencimento_orig BETWEEN v_d_ini AND v_d_fim))
          ),
          'hora', le.hora,
          'tipo', le.tipo,
          'subtipo', le.subtipo,
          'valor', le.valor,
          'descricao', le.descricao,
          'status', le.status,
          'regra', le.regra,
          'forma_movimentacao', le.forma_movimentacao,
          'parcela_atual', le.parcela_atual,
          'total_parcelas', le.total_parcelas,
          'fatura', le.fatura,
          'fatura_id', le.fatura_id,
          'conta_id', le.conta_id,
          'cartao_id', le.cartao_id,
          'caixinha_id', le.caixinha_id,
          'caixinha_nome', le.caixinha_nome,
          'caixinha_cor', le.caixinha_cor,
          'caixinha_icone', le.caixinha_icone,
          'neutro_caixinha', public.fn_eh_consumo_caixinha_neutro(le.caixinha_id, le.subtipo),
          'categoria_id', le.categoria_id,
          'subcategoria_id', le.subcategoria_id,
          'categoria_nome', COALESCE(le.cat_nome, 'Sem Categoria'),
          'categoria_cor', COALESCE(le.cat_cor, '#64748B'),
          'categoria_icone', COALESCE(le.cat_icone, 'category'),
          'subcategoria_nome', le.sub_nome,
          'conta_nome', le.cta_nome,
          'cartao_nome', le.crt_nome,
          'cartao_cor', le.crt_cor
        ) ORDER BY le.hora DESC NULLS LAST, le.criado_em DESC
      ) AS lancamentos
    FROM lancs_efetivos le
    WHERE le.data_efetiva BETWEEN v_grid_inicio AND v_grid_fim
    GROUP BY le.data_efetiva
  ) row_dia;

  SELECT COALESCE(JSON_AGG(row_cart ORDER BY row_cart.data_vencimento, row_cart.cartao_nome), '[]'::JSON)
  INTO v_faturas
  FROM (
    SELECT
      c.id AS cartao_id,
      c.nome AS cartao_nome,
      c.bandeira,
      c.cor AS cartao_cor,
      c.icone AS cartao_icone,
      c.limite_total,
      c.limite_disponivel,
      c.dia_fechamento,
      c.dia_vencimento,
      f.id AS fatura_id,
      f.mes AS fatura_mes,
      f.ano AS fatura_ano,
      CASE
        WHEN COALESCE(f.status::TEXT, '') = 'paga' AND f.data_pagamento IS NOT NULL THEN
          f.data_pagamento::TEXT
        ELSE
          COALESCE(
            f.data_vencimento,
            make_date(
              p_ano::INT,
              p_mes::INT,
              LEAST(COALESCE(c.dia_vencimento, 10)::INT, EXTRACT(DAY FROM v_fim_mes)::INT)
            )
          )::TEXT
      END AS data_vencimento,
      COALESCE(
        f.data_vencimento,
        make_date(
          p_ano::INT,
          p_mes::INT,
          LEAST(COALESCE(c.dia_vencimento, 10)::INT, EXTRACT(DAY FROM v_fim_mes)::INT)
        )
      )::TEXT AS data_vencimento_original,
      f.data_pagamento::TEXT AS data_pagamento,
      EXTRACT(DAY FROM (
        CASE
          WHEN COALESCE(f.status::TEXT, '') = 'paga' AND f.data_pagamento IS NOT NULL THEN
            f.data_pagamento
          ELSE
            COALESCE(
              f.data_vencimento,
              make_date(
                p_ano::INT,
                p_mes::INT,
                LEAST(COALESCE(c.dia_vencimento, 10)::INT, EXTRACT(DAY FROM v_fim_mes)::INT)
              )
            )
        END
      ))::INT AS dia_vencimento_efetivo,
      EXTRACT(DAY FROM COALESCE(
        f.data_vencimento,
        make_date(
          p_ano::INT,
          p_mes::INT,
          LEAST(COALESCE(c.dia_vencimento, 10)::INT, EXTRACT(DAY FROM v_fim_mes)::INT)
        )
      ))::INT AS dia_vencimento_original,
      COALESCE(f.valor_total, 0) AS valor_total,
      COALESCE(f.valor_pago, 0) AS valor_pago,
      CASE
        WHEN COALESCE(f.valor_total, 0) <= 0.01 THEN 'paga'
        ELSE COALESCE(f.status::TEXT, 'aberta')
      END AS status
    FROM public.cartoes c
    LEFT JOIN public.faturas f
      ON f.cartao_id = c.id
     AND (
       (COALESCE(CASE WHEN f.status = 'paga' AND f.data_pagamento IS NOT NULL THEN f.data_pagamento ELSE f.data_vencimento END, f.data_vencimento) BETWEEN v_grid_inicio AND v_grid_fim)
       OR (f.data_vencimento BETWEEN v_grid_inicio AND v_grid_fim)
       OR (f.data_vencimento IS NULL AND f.mes = p_mes AND f.ano = p_ano)
     )
    WHERE c.user_id = v_user_id AND public.fn_membro_visivel(c.membro_id)
      AND c.ativo = TRUE
  ) row_cart;

  WITH lancs_efetivos AS (
    SELECT
      l.*,
      CASE
        WHEN l.cartao_id IS NOT NULL THEN
          CASE
            WHEN COALESCE(f.status::TEXT, '') = 'paga' AND f.data_pagamento IS NOT NULL THEN
              f.data_pagamento
            WHEN l.status::TEXT = 'Pago' AND l.data_pagamento IS NOT NULL THEN
              l.data_pagamento
            ELSE
              COALESCE(
                f.data_vencimento,
                l.data_vencimento,
                CASE
                  WHEN COALESCE(c.dia_vencimento, 10) < COALESCE(c.dia_fechamento, 1) THEN
                    (date_trunc('month', l.data)::DATE + INTERVAL '1 month'
                     + (LEAST(
                          COALESCE(c.dia_vencimento, 10)::INT,
                          EXTRACT(DAY FROM (date_trunc('month', l.data) + INTERVAL '2 months - 1 day'))::INT
                        ) - 1) * INTERVAL '1 day')::DATE
                  ELSE
                    make_date(
                      EXTRACT(YEAR FROM l.data)::INT,
                      EXTRACT(MONTH FROM l.data)::INT,
                      LEAST(
                        COALESCE(c.dia_vencimento, 10)::INT,
                        EXTRACT(DAY FROM (date_trunc('month', l.data) + INTERVAL '1 month - 1 day'))::INT
                      )
                    )
                END
              )
          END
        ELSE l.data
      END AS data_efetiva
    FROM public.lancamentos l
    LEFT JOIN public.faturas f ON f.id = l.fatura_id
    LEFT JOIN public.cartoes c ON c.id = l.cartao_id
    WHERE l.user_id = v_user_id
      AND public.fn_membro_visivel(l.membro_id)
      AND NOT (l.tipo IN ('Transferência', 'Transferencia') AND COALESCE(l.subtipo, '') = 'Pagamento de Fatura')
  )
  SELECT COALESCE(JSON_AGG(row_dc ORDER BY row_dc.total DESC), '[]'::JSON)
  INTO v_desp_cat
  FROM (
    SELECT
      cat.id AS categoria_id,
      COALESCE(cat.nome, 'Sem Categoria') AS categoria,
      COALESCE(cat.cor, '#94A3B8') AS cor,
      COALESCE(cat.icone, 'label') AS icone,
      SUM(le.valor) AS total,
      COUNT(le.id)::INT AS qtd,
      ROUND((SUM(le.valor) / NULLIF(v_tot_desp, 0)) * 100, 1) AS percentual
    FROM lancs_efetivos le
    LEFT JOIN public.categorias cat ON cat.id = le.categoria_id
    WHERE le.data_efetiva BETWEEN v_d_ini AND v_d_fim
      AND le.tipo = 'Despesa'
      AND NOT public.fn_eh_consumo_caixinha_neutro(le.caixinha_id, le.subtipo)
    GROUP BY cat.id, cat.nome, cat.cor, cat.icone
  ) row_dc;

  SELECT COALESCE(JSON_AGG(row_rc ORDER BY row_rc.total DESC), '[]'::JSON)
  INTO v_rec_cat
  FROM (
    SELECT
      cat.id AS categoria_id,
      COALESCE(cat.nome, 'Sem Categoria') AS categoria,
      COALESCE(cat.cor, '#10B981') AS cor,
      COALESCE(cat.icone, 'label') AS icone,
      SUM(l.valor) AS total,
      COUNT(l.id)::INT AS qtd,
      ROUND((SUM(l.valor) / NULLIF(v_tot_rec, 0)) * 100, 1) AS percentual
    FROM public.lancamentos l
    LEFT JOIN public.categorias cat ON cat.id = l.categoria_id
    WHERE l.user_id = v_user_id AND public.fn_membro_visivel(l.membro_id)
      AND l.data BETWEEN v_d_ini AND v_d_fim
      AND l.tipo = 'Receita'
    GROUP BY cat.id, cat.nome, cat.cor, cat.icone
  ) row_rc;

  RETURN JSON_BUILD_OBJECT(
    'mes', p_mes,
    'ano', p_ano,
    'inicio_mes', v_inicio_mes::TEXT,
    'fim_mes', v_fim_mes::TEXT,
    'filtro_inicio', v_d_ini::TEXT,
    'filtro_fim', v_d_fim::TEXT,
    'eh_periodo_parcial', (v_d_ini <> v_inicio_mes OR v_d_fim <> v_fim_mes),
    'grid_inicio', v_grid_inicio::TEXT,
    'grid_fim', v_grid_fim::TEXT,
    'kpis', v_kpis,
    'dias', v_dias,
    'cartoes_faturas', v_faturas,
    'despesas_por_categoria', v_desp_cat,
    'receitas_por_categoria', v_rec_cat
  );
END;
$function$;
