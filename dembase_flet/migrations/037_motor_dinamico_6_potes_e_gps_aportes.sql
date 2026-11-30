-- =============================================================================
-- Migration 037: Motor Dinâmico dos 6 Potes + GPS de Aportes + Radar Renda Extra
--
-- Alterações 100% aditivas e compatíveis:
--   1. Estende `config_caixa_livre_mensal` com colunas opcionais para o novo motor:
--      - dia_a_dia_teto_manual (teto customizado para Pote 2 no mês)
--      - modos_potes (JSONB de overrides manuais opcionais por posição 1, 3, 5)
--      - pct_renda_extra (% padrão editável para sugestões de renda extra)
--      - dias_aporte_preferidos (dias preferidos de aporte quando sem receitas no mês)
--      - extras_dispensados (IDs de receitas extras dispensadas/já tratadas no mês)
--   2. Atualiza `obter_config_caixa_livre_mes` e cria `salvar_config_dinamica_potes_mes`.
--   3. Evolui `get_potes_resumo` (MANTENDO A ASSINATURA CANÔNICA ÚNICA DE 3 ARGS)
--      para calcular modos dinâmicos por pote, histórico do mês anterior, média 3m
--      de Dia a Dia, receitas do período e isolamento absoluto de Prazeres,
--      preservando meses passados fechados intactos.
-- =============================================================================

ALTER TABLE public.config_caixa_livre_mensal
    ADD COLUMN IF NOT EXISTS dia_a_dia_teto_manual NUMERIC(12, 2) DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS modos_potes JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS pct_renda_extra NUMERIC(5, 2) DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS dias_aporte_preferidos INT[] DEFAULT NULL,
    ADD COLUMN IF NOT EXISTS extras_dispensados TEXT[] NOT NULL DEFAULT '{}'::text[];


-- ── 1. obter_config_caixa_livre_mes (assinatura preservada) ──────────────────
CREATE OR REPLACE FUNCTION public.obter_config_caixa_livre_mes(
    p_mes SMALLINT DEFAULT NULL::SMALLINT,
    p_ano SMALLINT DEFAULT NULL::SMALLINT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_uid               UUID := COALESCE(auth.uid(), (SELECT id FROM public.perfis LIMIT 1));
    v_mes               SMALLINT := COALESCE(p_mes, EXTRACT(MONTH FROM CURRENT_DATE)::SMALLINT);
    v_ano               SMALLINT := COALESCE(p_ano, EXTRACT(YEAR FROM CURRENT_DATE)::SMALLINT);
    v_pct               NUMERIC;
    v_proprio           BOOLEAN := FALSE;
    v_orig_mes          SMALLINT := v_mes;
    v_orig_ano          SMALLINT := v_ano;
    v_dia_manual        NUMERIC := NULL;
    v_modos_potes       JSONB := '{}'::jsonb;
    v_pct_extra         NUMERIC := NULL;
    v_dias_pref         INT[] := NULL;
    v_extras_disp       TEXT[] := '{}'::text[];
BEGIN
    IF v_uid IS NULL THEN
        RETURN jsonb_build_object(
            'mes',                    v_mes,
            'ano',                    v_ano,
            'pct_investimento',       50.0,
            'personalizado_no_mes',   FALSE,
            'dia_a_dia_teto_manual',  NULL,
            'modos_potes',            '{}'::jsonb,
            'pct_renda_extra',        NULL,
            'dias_aporte_preferidos', ARRAY[5, 20, 30],
            'extras_dispensados',     '[]'::jsonb
        );
    END IF;

    SELECT
        c.pct_investimento,
        c.dia_a_dia_teto_manual,
        COALESCE(c.modos_potes, '{}'::jsonb),
        c.pct_renda_extra,
        c.dias_aporte_preferidos,
        COALESCE(c.extras_dispensados, '{}'::text[])
      INTO
        v_pct,
        v_dia_manual,
        v_modos_potes,
        v_pct_extra,
        v_dias_pref,
        v_extras_disp
      FROM public.config_caixa_livre_mensal c
     WHERE c.user_id = v_uid AND c.ano = v_ano AND c.mes = v_mes
     LIMIT 1;

    IF FOUND THEN
        v_proprio := TRUE;
    ELSE
        SELECT c.pct_investimento, c.mes, c.ano
          INTO v_pct, v_orig_mes, v_orig_ano
          FROM public.config_caixa_livre_mensal c
         WHERE c.user_id = v_uid
           AND (c.ano < v_ano OR (c.ano = v_ano AND c.mes < v_mes))
         ORDER BY c.ano DESC, c.mes DESC
         LIMIT 1;

        IF NOT FOUND THEN
            v_pct := 50.0;
        END IF;
    END IF;

    -- Herança leve de preferências gerais (pct_renda_extra e dias_aporte_preferidos)
    IF v_pct_extra IS NULL THEN
        SELECT c.pct_renda_extra
          INTO v_pct_extra
          FROM public.config_caixa_livre_mensal c
         WHERE c.user_id = v_uid AND c.pct_renda_extra IS NOT NULL
         ORDER BY c.ano DESC, c.mes DESC
         LIMIT 1;
    END IF;

    IF v_dias_pref IS NULL THEN
        SELECT c.dias_aporte_preferidos
          INTO v_dias_pref
          FROM public.config_caixa_livre_mensal c
         WHERE c.user_id = v_uid AND c.dias_aporte_preferidos IS NOT NULL
         ORDER BY c.ano DESC, c.mes DESC
         LIMIT 1;
    END IF;

    RETURN jsonb_build_object(
        'mes',                    v_mes,
        'ano',                    v_ano,
        'pct_investimento',       ROUND(COALESCE(v_pct, 50.0), 1),
        'personalizado_no_mes',   v_proprio,
        'mes_origem',             v_orig_mes,
        'ano_origem',             v_orig_ano,
        'dia_a_dia_teto_manual',  v_dia_manual,
        'modos_potes',            COALESCE(v_modos_potes, '{}'::jsonb),
        'pct_renda_extra',        v_pct_extra,
        'dias_aporte_preferidos', COALESCE(v_dias_pref, ARRAY[5, 20, 30]),
        'extras_dispensados',     COALESCE(to_jsonb(v_extras_disp), '[]'::jsonb)
    );
END;
$function$;


-- ── 2. salvar_config_dinamica_potes_mes (RPC dedicada, zero sobrecarga) ──────
CREATE OR REPLACE FUNCTION public.salvar_config_dinamica_potes_mes(
    p_mes SMALLINT,
    p_ano SMALLINT,
    p_pct_investimento NUMERIC DEFAULT NULL,
    p_dia_a_dia_teto_manual NUMERIC DEFAULT NULL,
    p_limpar_dia_a_dia_manual BOOLEAN DEFAULT FALSE,
    p_modos_potes JSONB DEFAULT NULL,
    p_pct_renda_extra NUMERIC DEFAULT NULL,
    p_dias_aporte_preferidos INT[] DEFAULT NULL,
    p_extras_dispensados TEXT[] DEFAULT NULL
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_uid          UUID := COALESCE(auth.uid(), (SELECT id FROM public.perfis LIMIT 1));
    v_mes          SMALLINT := COALESCE(p_mes, EXTRACT(MONTH FROM CURRENT_DATE)::SMALLINT);
    v_ano          SMALLINT := COALESCE(p_ano, EXTRACT(YEAR FROM CURRENT_DATE)::SMALLINT);
    v_atual        RECORD;
    v_pct_final    NUMERIC;
    v_dia_final    NUMERIC;
    v_modos_final  JSONB;
    v_extra_final  NUMERIC;
    v_dias_final   INT[];
    v_disp_final   TEXT[];
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Não autenticado.' USING ERRCODE = '28000';
    END IF;

    SELECT *
      INTO v_atual
      FROM public.config_caixa_livre_mensal c
     WHERE c.user_id = v_uid AND c.ano = v_ano AND c.mes = v_mes
     LIMIT 1;

    IF FOUND THEN
        v_pct_final := COALESCE(
            CASE WHEN p_pct_investimento IS NOT NULL THEN GREATEST(0, LEAST(100, ROUND(p_pct_investimento, 1))) ELSE NULL END,
            v_atual.pct_investimento,
            50.0
        );
        IF p_limpar_dia_a_dia_manual THEN
            v_dia_final := NULL;
        ELSIF p_dia_a_dia_teto_manual IS NOT NULL THEN
            v_dia_final := GREATEST(0, ROUND(p_dia_a_dia_teto_manual, 2));
        ELSE
            v_dia_final := v_atual.dia_a_dia_teto_manual;
        END IF;
        v_modos_final := COALESCE(p_modos_potes, v_atual.modos_potes, '{}'::jsonb);
        v_extra_final := COALESCE(
            CASE WHEN p_pct_renda_extra IS NOT NULL THEN GREATEST(0, LEAST(100, ROUND(p_pct_renda_extra, 1))) ELSE NULL END,
            v_atual.pct_renda_extra
        );
        v_dias_final := COALESCE(p_dias_aporte_preferidos, v_atual.dias_aporte_preferidos);
        v_disp_final := COALESCE(p_extras_dispensados, v_atual.extras_dispensados, '{}'::text[]);
    ELSE
        v_pct_final := GREATEST(0, LEAST(100, ROUND(COALESCE(
            p_pct_investimento,
            (SELECT c2.pct_investimento FROM public.config_caixa_livre_mensal c2
              WHERE c2.user_id = v_uid AND (c2.ano < v_ano OR (c2.ano = v_ano AND c2.mes < v_mes))
              ORDER BY c2.ano DESC, c2.mes DESC LIMIT 1),
            50.0
        ), 1)));
        v_dia_final := CASE WHEN p_limpar_dia_a_dia_manual THEN NULL
                            WHEN p_dia_a_dia_teto_manual IS NOT NULL THEN GREATEST(0, ROUND(p_dia_a_dia_teto_manual, 2))
                            ELSE NULL END;
        v_modos_final := COALESCE(p_modos_potes, '{}'::jsonb);
        v_extra_final := CASE WHEN p_pct_renda_extra IS NOT NULL THEN GREATEST(0, LEAST(100, ROUND(p_pct_renda_extra, 1))) ELSE NULL END;
        v_dias_final := p_dias_aporte_preferidos;
        v_disp_final := COALESCE(p_extras_dispensados, '{}'::text[]);
    END IF;

    INSERT INTO public.config_caixa_livre_mensal (
        user_id, ano, mes, pct_investimento,
        dia_a_dia_teto_manual, modos_potes, pct_renda_extra,
        dias_aporte_preferidos, extras_dispensados, atualizado_em
    )
    VALUES (
        v_uid, v_ano, v_mes, v_pct_final,
        v_dia_final, v_modos_final, v_extra_final,
        v_dias_final, v_disp_final, NOW()
    )
    ON CONFLICT (user_id, ano, mes)
    DO UPDATE SET
        pct_investimento       = EXCLUDED.pct_investimento,
        dia_a_dia_teto_manual  = EXCLUDED.dia_a_dia_teto_manual,
        modos_potes            = EXCLUDED.modos_potes,
        pct_renda_extra        = EXCLUDED.pct_renda_extra,
        dias_aporte_preferidos = EXCLUDED.dias_aporte_preferidos,
        extras_dispensados     = EXCLUDED.extras_dispensados,
        atualizado_em          = NOW();

    RETURN public.obter_config_caixa_livre_mes(v_mes, v_ano);
END;
$function$;


-- ── 3. get_potes_resumo (ASSINATURA CANÔNICA ÚNICA DE 3 ARGS PRESERVADA!) ────
CREATE OR REPLACE FUNCTION public.get_potes_resumo(
    p_data_inicio DATE,
    p_data_fim DATE,
    p_piso_fixos NUMERIC DEFAULT 1150.00
)
RETURNS JSONB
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

    -- Variáveis dos 6 potes
    v_p1_id UUID; v_p1_nome TEXT; v_p1_cor TEXT; v_p1_gasto NUMERIC := 0; v_p1_qtd INT := 0; v_p1_prev NUMERIC := 0; v_p1_pct NUMERIC := 0; v_p1_pct_cfg NUMERIC := 0; v_p1_ant NUMERIC := 0; v_p1_modo TEXT := 'auto';
    v_p2_id UUID; v_p2_nome TEXT; v_p2_cor TEXT; v_p2_gasto NUMERIC := 0; v_p2_qtd INT := 0; v_p2_prev NUMERIC := 0; v_p2_pct NUMERIC := 0; v_p2_pct_cfg NUMERIC := 0; v_p2_ant NUMERIC := 0; v_p2_modo TEXT := 'base_anterior'; v_p2_media3m NUMERIC := 0;
    v_p3_id UUID; v_p3_nome TEXT; v_p3_cor TEXT; v_p3_gasto NUMERIC := 0; v_p3_qtd INT := 0; v_p3_prev NUMERIC := 0; v_p3_pct NUMERIC := 0; v_p3_pct_cfg NUMERIC := 0; v_p3_ant NUMERIC := 0; v_p3_modo TEXT := 'auto';
    v_p4_id UUID; v_p4_nome TEXT; v_p4_cor TEXT; v_p4_gasto NUMERIC := 0; v_p4_qtd INT := 0; v_p4_prev NUMERIC := 0; v_p4_pct NUMERIC := 0; v_p4_pct_cfg NUMERIC := 0; v_p4_ant NUMERIC := 0; v_p4_modo TEXT := 'sobra';
    v_p5_id UUID; v_p5_nome TEXT; v_p5_cor TEXT; v_p5_gasto NUMERIC := 0; v_p5_qtd INT := 0; v_p5_prev NUMERIC := 0; v_p5_pct NUMERIC := 0; v_p5_pct_cfg NUMERIC := 0; v_p5_ant NUMERIC := 0; v_p5_modo TEXT := 'auto';
    v_p6_id UUID; v_p6_nome TEXT; v_p6_cor TEXT; v_p6_gasto NUMERIC := 0; v_p6_qtd INT := 0; v_p6_prev NUMERIC := 0; v_p6_pct NUMERIC := 0; v_p6_pct_cfg NUMERIC := 0; v_p6_ant NUMERIC := 0; v_p6_modo TEXT := 'sobra';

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

    -- Carrega potes do mês com herança inteligente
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

    -- Carrega configuração dinâmica e slider do Caixa Livre do mês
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

    -- Meses passados fechados preservam o histórico salvo (sem quebrar retroativamente)
    v_eh_mes_fechado := (v_mes_ref_ini < date_trunc('month', CURRENT_DATE)::DATE)
                        AND v_personaliz
                        AND NOT COALESCE((v_modos_potes->>'forcar_dinamico')::BOOLEAN, FALSE);

    -- 1. Receitas do período + lista leve para GPS de Aportes e Radar de Renda Extra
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

    -- 2. Despesas do período (sem dupla contagem de consumo interno de caixinha)
    SELECT COALESCE(SUM(valor), 0) INTO v_gasto_total
      FROM public.lancamentos
     WHERE (user_id = v_uid OR perfil_id = v_uid)
       AND public.fn_membro_visivel(membro_id)
       AND (lower(tipo) LIKE 'despesa%' OR lower(tipo) = 'despesa')
       AND data_vencimento BETWEEN p_data_inicio AND p_data_fim
       AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text);

    -- Descompacta os 6 potes do mês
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

    -- 3. Gastos reais do período atual + mês anterior em UMA passagem agregada leve
    SELECT
        COALESCE(SUM(CASE WHEN pote_id = v_p1_id AND data_vencimento BETWEEN p_data_inicio AND p_data_fim THEN valor ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p1_id AND data_vencimento BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p1_id AND data_vencimento BETWEEN v_ant_ini AND v_ant_fim THEN valor ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p2_id AND data_vencimento BETWEEN p_data_inicio AND p_data_fim THEN valor ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p2_id AND data_vencimento BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p2_id AND data_vencimento BETWEEN v_ant_ini AND v_ant_fim THEN valor ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p3_id AND data_vencimento BETWEEN p_data_inicio AND p_data_fim THEN valor ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p3_id AND data_vencimento BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p3_id AND data_vencimento BETWEEN v_ant_ini AND v_ant_fim THEN valor ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p4_id AND data_vencimento BETWEEN p_data_inicio AND p_data_fim THEN valor ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p4_id AND data_vencimento BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p4_id AND data_vencimento BETWEEN v_ant_ini AND v_ant_fim THEN valor ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p5_id AND data_vencimento BETWEEN p_data_inicio AND p_data_fim THEN valor ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p5_id AND data_vencimento BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p5_id AND data_vencimento BETWEEN v_ant_ini AND v_ant_fim THEN valor ELSE 0 END), 0),

        COALESCE(SUM(CASE WHEN pote_id = v_p6_id AND data_vencimento BETWEEN p_data_inicio AND p_data_fim THEN valor ELSE 0 END), 0),
        COUNT(CASE WHEN pote_id = v_p6_id AND data_vencimento BETWEEN p_data_inicio AND p_data_fim THEN 1 END)::INT,
        COALESCE(SUM(CASE WHEN pote_id = v_p6_id AND data_vencimento BETWEEN v_ant_ini AND v_ant_fim THEN valor ELSE 0 END), 0)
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
       AND data_vencimento BETWEEN LEAST(p_data_inicio, v_ant_ini) AND GREATEST(p_data_fim, v_ant_fim)
       AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text);

    -- Fallback média 3 meses anteriores para Dia a Dia (só consultado quando mês anterior == 0)
    IF v_p2_ant <= 0 AND v_p2_id IS NOT NULL THEN
        SELECT COALESCE(ROUND(AVG(mes_tot), 2), 0)
          INTO v_p2_media3m
          FROM (
              SELECT date_trunc('month', data_vencimento) AS m, SUM(valor) AS mes_tot
                FROM public.lancamentos
               WHERE (user_id = v_uid OR perfil_id = v_uid)
                 AND public.fn_membro_visivel(membro_id)
                 AND lower(tipo) LIKE 'despesa%'
                 AND pote_id = v_p2_id
                 AND data_vencimento BETWEEN v_3m_ini AND v_ant_fim
                 AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)
               GROUP BY 1
          ) sub_m
         WHERE mes_tot > 0;
    END IF;

    -- Despesas sem pote
    SELECT jsonb_build_object('qtd', COUNT(*)::int, 'total', COALESCE(SUM(valor), 0)) INTO v_sem
      FROM public.lancamentos
     WHERE (user_id = v_uid OR perfil_id = v_uid)
       AND public.fn_membro_visivel(membro_id)
       AND lower(tipo) LIKE 'despesa%'
       AND pote_id IS NULL
       AND data_vencimento BETWEEN p_data_inicio AND p_data_fim
       AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text);

    -- 4. Cálculo dos limites: Histórico Fechado vs Novo Motor Dinâmico
    IF v_eh_mes_fechado THEN
        v_p1_modo := 'historico'; v_p2_modo := 'historico'; v_p3_modo := 'historico';
        v_p4_modo := 'historico'; v_p5_modo := 'historico'; v_p6_modo := 'historico';
        v_p1_pct := v_p1_pct_cfg; v_p2_pct := v_p2_pct_cfg; v_p3_pct := v_p3_pct_cfg;
        v_p4_pct := v_p4_pct_cfg; v_p5_pct := v_p5_pct_cfg; v_p6_pct := v_p6_pct_cfg;
        IF v_renda > 0 THEN
            v_p1_prev := ROUND(v_renda * v_p1_pct / 100.0, 2);
            v_p2_prev := ROUND(v_renda * v_p2_pct / 100.0, 2);
            v_p3_prev := ROUND(v_renda * v_p3_pct / 100.0, 2);
            v_p4_prev := ROUND(v_renda * v_p4_pct / 100.0, 2);
            v_p5_prev := ROUND(v_renda * v_p5_pct / 100.0, 2);
            v_p6_prev := ROUND(v_renda * v_p6_pct / 100.0, 2);
            v_retido_total := GREATEST(0, v_p1_prev - v_p1_gasto)
                            + GREATEST(0, v_p2_prev - v_p2_gasto)
                            + GREATEST(0, v_p3_prev - v_p3_gasto)
                            + GREATEST(0, v_p5_prev - v_p5_gasto);
            v_sobra_mes := ROUND(v_p4_prev + v_p6_prev, 2);
            v_teto_caixa_livre := v_sobra_mes;
            v_pct_caixa_livre := ROUND(v_p4_pct + v_p6_pct, 2);
            v_sobra_livre_real := GREATEST(0, v_p4_prev - v_p4_gasto) + GREATEST(0, v_p6_prev - v_p6_gasto);
        END IF;
    ELSE
        -- NOVO MOTOR DINÂMICO DOS 6 POTES:
        -- Pote 1 (Contas Fixas): Auto-Ajustável (Zero Retenção) ou Manual opcional
        v_m_item := v_modos_potes->'1';
        IF v_m_item IS NOT NULL AND (v_m_item->>'modo') = 'manual' AND (v_m_item->>'valor') IS NOT NULL THEN
            v_p1_modo := 'manual';
            v_p1_prev := GREATEST(0, ROUND((v_m_item->>'valor')::NUMERIC, 2));
        ELSE
            v_p1_modo := 'auto';
            v_p1_prev := ROUND(v_p1_gasto, 2);
        END IF;

        -- Pote 2 (Dia a Dia): Base Mês Anterior (com colchão retido) ou Manual editado
        IF v_dia_manual IS NOT NULL THEN
            v_p2_modo := 'manual';
            v_p2_prev := GREATEST(0, ROUND(v_dia_manual, 2));
        ELSIF v_p2_ant > 0 THEN
            v_p2_modo := 'base_anterior';
            v_p2_prev := ROUND(v_p2_ant, 2);
        ELSIF v_p2_media3m > 0 THEN
            v_p2_modo := 'media_3m';
            v_p2_prev := ROUND(v_p2_media3m, 2);
        ELSIF v_renda > 0 THEN
            v_p2_modo := 'percentual';
            v_p2_prev := ROUND(v_renda * v_p2_pct_cfg / 100.0, 2);
        ELSE
            v_p2_modo := 'base_anterior';
            v_p2_prev := 0;
        END IF;

        -- Pote 3 (Metas): Auto-Ajustável (Zero Retenção) ou Manual opcional
        v_m_item := v_modos_potes->'3';
        IF v_m_item IS NOT NULL AND (v_m_item->>'modo') = 'manual' AND (v_m_item->>'valor') IS NOT NULL THEN
            v_p3_modo := 'manual';
            v_p3_prev := GREATEST(0, ROUND((v_m_item->>'valor')::NUMERIC, 2));
        ELSE
            v_p3_modo := 'auto';
            v_p3_prev := ROUND(v_p3_gasto, 2);
        END IF;

        -- Pote 5 (Evolução): Auto-Ajustável (Zero Retenção) ou Manual opcional
        v_m_item := v_modos_potes->'5';
        IF v_m_item IS NOT NULL AND (v_m_item->>'modo') = 'manual' AND (v_m_item->>'valor') IS NOT NULL THEN
            v_p5_modo := 'manual';
            v_p5_prev := GREATEST(0, ROUND((v_m_item->>'valor')::NUMERIC, 2));
        ELSE
            v_p5_modo := 'auto';
            v_p5_prev := ROUND(v_p5_gasto, 2);
        END IF;

        -- Sobra do Mês (Caixa Livre Total) — Prazeres NUNCA entra aqui (Regra de Isolamento Absoluto)
        v_comprometido := GREATEST(v_p1_prev, v_p1_gasto)
                        + GREATEST(v_p2_prev, v_p2_gasto)
                        + GREATEST(v_p3_prev, v_p3_gasto)
                        + GREATEST(v_p5_prev, v_p5_gasto);
        v_sobra_mes := GREATEST(0, ROUND(v_renda - v_comprometido, 2));

        -- Divisão Dinâmica da Sobra: Liberdade (X%) & Prazeres (100 - X)%
        v_p6_modo := 'sobra';
        v_p4_modo := 'sobra';
        v_p6_prev := ROUND(v_sobra_mes * (v_slider_inv / 100.0), 2);
        v_p4_prev := ROUND(GREATEST(0, v_sobra_mes - v_p6_prev), 2);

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
    END IF;

    -- Montagem do JSON dos 6 potes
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
            'tipo_comportamento', 'base_mes_anterior'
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

NOTIFY pgrst, 'reload schema';
