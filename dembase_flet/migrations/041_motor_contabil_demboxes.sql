-- =============================================================================
-- DemBase v3 — Migration 041: Motor Contábil de DemBoxes (Envelopes)
-- =============================================================================
-- Correções e evoluções:
--   1. Bug 1: fn_trg_membro_padrao() deixa de forçar status = 'Pago' em Consumo Caixinha.
--   2. Bug 2: caixinhas_teto ganha coluna valor_previsto; fn_recalcular_saldo_caixinha()
--      separa valor_consumido (Pago) de valor_previsto (Pendente) e permite saldo negativo.
--   3. Zero Dupla Contagem em get_potes_resumo() (assinatura única preservada).
--   4. Bug 4: get_relatorio_lancamentos() inclui consumos de DemBox no subtotal diário
--      (por_dia.despesas e por_dia.total) sem contaminar o orçamento dos 6 Potes.
--   5. Novas RPCs:
--      - transferir_entre_demboxes(...)
--      - transferir_saldo_mes_dembox(...)
--      - get_resumo_demboxes_periodo(...)
--   6. Recálculo seguro de todas as caixinhas_teto existentes (sem alterar contas).
-- =============================================================================

-- 1. Coluna aditiva segura em caixinhas_teto
ALTER TABLE public.caixinhas_teto
ADD COLUMN IF NOT EXISTS valor_previsto NUMERIC(14,2) NOT NULL DEFAULT 0.00;

-- 2. Trigger BEFORE INSERT OR UPDATE em lancamentos (Bug 1 + Bug 3)
CREATE OR REPLACE FUNCTION public.fn_trg_membro_padrao()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid           UUID;
    v_m             UUID;
    v_cx_id         UUID;
    v_cx_pote_id    UUID;
    v_cx_conta_id   UUID;
    v_cx_cat_id     UUID;
    v_cx_subcat_id  UUID;
    v_cx_membro_id  UUID;
BEGIN
    IF TG_TABLE_NAME = 'lancamentos' THEN
        IF NEW.caixinha_id IS NOT NULL THEN
            SELECT id, pote_id, conta_id, categoria_id, subcategoria_id, membro_id
            INTO v_cx_id, v_cx_pote_id, v_cx_conta_id, v_cx_cat_id, v_cx_subcat_id, v_cx_membro_id
            FROM public.caixinhas_teto
            WHERE id = NEW.caixinha_id;

            IF LOWER(COALESCE(TRIM(NEW.subtipo), '')) = 'provisionamento' THEN
                -- Etapa A: Aporte / Provisionamento no DemBox
                NEW.subtipo := 'Provisionamento';
                IF NEW.pote_id IS NULL AND v_cx_id IS NOT NULL THEN
                    NEW.pote_id := v_cx_pote_id;
                END IF;
                IF NEW.conta_id IS NULL AND v_cx_id IS NOT NULL THEN
                    NEW.conta_id := v_cx_conta_id;
                END IF;
                IF NEW.categoria_id IS NULL AND v_cx_id IS NOT NULL THEN
                    NEW.categoria_id := v_cx_cat_id;
                END IF;
                IF NEW.subcategoria_id IS NULL AND v_cx_id IS NOT NULL THEN
                    NEW.subcategoria_id := v_cx_subcat_id;
                END IF;
            ELSE
                -- Etapa B: Consumo usando saldo do DemBox (Neutro no Banco e no Pote)
                NEW.conta_id := NULL;
                NEW.cartao_id := NULL;
                NEW.fatura_id := NULL;
                NEW.subtipo := 'Consumo Caixinha';
                NEW.forma_movimentacao := 'Caixinha';
                -- Preserva o status informado (Pendente ou Pago); só infere se NULL
                IF NEW.status IS NULL THEN
                    IF COALESCE(NEW.data_vencimento, NEW.data, CURRENT_DATE) > CURRENT_DATE THEN
                        NEW.status := 'Pendente';
                    ELSE
                        NEW.status := 'Pago';
                    END IF;
                END IF;
                IF NEW.pote_id IS NULL AND v_cx_id IS NOT NULL THEN
                    NEW.pote_id := v_cx_pote_id;
                END IF;
                IF NEW.categoria_id IS NULL AND v_cx_id IS NOT NULL THEN
                    NEW.categoria_id := v_cx_cat_id;
                END IF;
                IF NEW.subcategoria_id IS NULL AND v_cx_id IS NOT NULL THEN
                    NEW.subcategoria_id := v_cx_subcat_id;
                END IF;
            END IF;
        END IF;
    END IF;

    IF NEW.membro_id IS NOT NULL THEN
        RETURN NEW;
    END IF;
    v_uid := COALESCE(NEW.user_id, auth.uid());
    IF TG_TABLE_NAME = 'lancamentos' THEN
        IF NEW.caixinha_id IS NOT NULL AND v_cx_id IS NOT NULL THEN
            v_m := v_cx_membro_id;
        END IF;
        IF v_m IS NULL AND NEW.cartao_id IS NOT NULL THEN
            SELECT membro_id INTO v_m FROM public.cartoes WHERE id = NEW.cartao_id;
        END IF;
        IF v_m IS NULL AND NEW.conta_id IS NOT NULL THEN
            SELECT membro_id INTO v_m FROM public.contas WHERE id = NEW.conta_id;
        END IF;
    ELSIF TG_TABLE_NAME = 'caixinhas_teto' THEN
        IF NEW.conta_id IS NOT NULL THEN
            SELECT membro_id INTO v_m FROM public.contas WHERE id = NEW.conta_id;
        END IF;
    END IF;
    IF v_m IS NULL THEN
        v_m := public.fn_garantir_membro_principal(v_uid);
    END IF;
    NEW.membro_id := v_m;
    RETURN NEW;
END;
$$;

-- 3. Recálculo de saldo do DemBox (Bug 2: separa Pago vs Pendente e permite saldo negativo)
CREATE OR REPLACE FUNCTION public.fn_recalcular_saldo_caixinha(p_caixinha_id UUID)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_meta              NUMERIC := 0;
    v_total_injecoes    NUMERIC := 0;
    v_valor_consumido   NUMERIC := 0;
    v_valor_previsto    NUMERIC := 0;
    v_deducoes_avulsas  NUMERIC := 0;
    v_base_provisionada NUMERIC := 0;
    v_novo_saldo        NUMERIC := 0;
    v_cobertura         NUMERIC := 0;
    v_falta_provisionar NUMERIC := 0;
    v_tem_provisao_lanc BOOLEAN := FALSE;
BEGIN
    IF p_caixinha_id IS NULL THEN
        RETURN jsonb_build_object('sucesso', false, 'motivo', 'id_nulo');
    END IF;

    SELECT COALESCE(valor_meta, 0)
    INTO v_meta
    FROM public.caixinhas_teto
    WHERE id = p_caixinha_id;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('sucesso', false, 'motivo', 'nao_encontrada');
    END IF;

    -- Despesas efetivamente CONSUMIDAS (status = 'Pago')
    SELECT COALESCE(SUM(valor), 0)
    INTO v_valor_consumido
    FROM public.lancamentos
    WHERE caixinha_id = p_caixinha_id
      AND lower(tipo) LIKE 'despesa%'
      AND LOWER(COALESCE(TRIM(subtipo), '')) <> 'provisionamento'
      AND status = 'Pago';

    -- Despesas PREVISTAS / AGENDADAS (status = 'Pendente')
    SELECT COALESCE(SUM(valor), 0)
    INTO v_valor_previsto
    FROM public.lancamentos
    WHERE caixinha_id = p_caixinha_id
      AND lower(tipo) LIKE 'despesa%'
      AND LOWER(COALESCE(TRIM(subtipo), '')) <> 'provisionamento'
      AND status = 'Pendente';

    -- Deduções avulsas sem lançamento vinculado entram em consumido
    SELECT COALESCE(SUM(valor), 0)
    INTO v_deducoes_avulsas
    FROM public.caixinhas_teto_movimentacoes
    WHERE caixinha_id = p_caixinha_id
      AND tipo = 'deducao'
      AND lancamento_id IS NULL;

    v_valor_consumido := ROUND(v_valor_consumido + v_deducoes_avulsas, 2);
    v_valor_previsto  := ROUND(v_valor_previsto, 2);

    -- Base provisionada: injeções + ajustes (transferências entre DemBoxes / resgates / viradas)
    SELECT COALESCE(SUM(valor), 0)
    INTO v_total_injecoes
    FROM public.caixinhas_teto_movimentacoes
    WHERE caixinha_id = p_caixinha_id
      AND tipo IN ('injecao', 'ajuste');

    IF EXISTS (
        SELECT 1 FROM public.caixinhas_teto_movimentacoes
        WHERE caixinha_id = p_caixinha_id AND tipo IN ('injecao', 'ajuste')
    ) THEN
        v_base_provisionada := ROUND(v_total_injecoes, 2);
    ELSE
        SELECT EXISTS(
            SELECT 1 FROM public.lancamentos
            WHERE caixinha_id = p_caixinha_id
              AND LOWER(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
        ) INTO v_tem_provisao_lanc;

        IF v_tem_provisao_lanc THEN
            SELECT COALESCE(SUM(valor), 0)
            INTO v_base_provisionada
            FROM public.lancamentos
            WHERE caixinha_id = p_caixinha_id
              AND LOWER(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
              AND status = 'Pago';
            v_base_provisionada := ROUND(v_base_provisionada, 2);
        ELSE
            v_base_provisionada := 0;
        END IF;
    END IF;

    -- Saldo disponível REAL (permite saldo negativo quando consumo > provisionado)
    v_novo_saldo := ROUND(v_base_provisionada - v_valor_consumido, 2);
    v_cobertura  := ROUND(v_novo_saldo - v_valor_previsto, 2);
    v_falta_provisionar := ROUND(
        GREATEST(0, v_valor_previsto - GREATEST(0, v_novo_saldo)) + ABS(LEAST(0, v_novo_saldo)),
        2
    );

    UPDATE public.caixinhas_teto
    SET saldo_atual    = v_novo_saldo,
        valor_abatido  = v_valor_consumido,
        valor_previsto = v_valor_previsto,
        atualizado_em  = NOW()
    WHERE id = p_caixinha_id;

    RETURN jsonb_build_object(
        'sucesso',           true,
        'caixinha_id',       p_caixinha_id,
        'valor_meta',        v_meta,
        'base_provisionada', v_base_provisionada,
        'total_gasto',       v_valor_consumido,
        'valor_consumido',   v_valor_consumido,
        'valor_abatido',     v_valor_consumido,
        'valor_previsto',    v_valor_previsto,
        'saldo_atual',       v_novo_saldo,
        'saldo_disponivel',  v_novo_saldo,
        'cobertura',         v_cobertura,
        'falta_provisionar', v_falta_provisionar
    );
END;
$$;

-- 4. RPC get_potes_resumo (ASSINATURA ÚNICA — Zero Dupla Contagem com DemBoxes)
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

    -- Gasto total no período: despesas normais + provisões pagas (zero dupla contagem com consumo de DemBox)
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

-- 5. RPC get_relatorio_lancamentos (Bug 4: subtotal diário inclui consumos de DemBox)
CREATE OR REPLACE FUNCTION public.get_relatorio_lancamentos(
    p_data_inicio date,
    p_data_fim date,
    p_filtros jsonb DEFAULT '{}'::jsonb,
    p_limite integer DEFAULT 50,
    p_offset integer DEFAULT 0
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_user_id        UUID := COALESCE(NULLIF(p_filtros->>'user_id', '')::uuid, auth.uid());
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
              OR COALESCE(cat.nome, '') ILIKE '%' || v_busca || '%'
          )
    )
    SELECT
        COALESCE(SUM(CASE WHEN tipo = 'Receita' THEN valor ELSE 0 END), 0),
        COALESCE(SUM(CASE WHEN tipo = 'Despesa' AND public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text) THEN valor ELSE 0 END), 0),
        COALESCE(SUM(CASE WHEN tipo IN ('Transferência', 'Transferencia') THEN valor ELSE 0 END), 0),
        COALESCE(SUM(CASE WHEN status = 'Pago' AND (tipo <> 'Despesa' OR public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)) THEN valor ELSE 0 END), 0),
        COALESCE(SUM(CASE WHEN status = 'Pendente' AND (tipo <> 'Despesa' OR public.fn_eh_despesa_orcamento_ativa(caixinha_id, subtipo, status::text)) THEN valor ELSE 0 END), 0),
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
              OR COALESCE(cat.nome, '') ILIKE '%' || v_busca || '%'
          )
    )
    SELECT
        (SELECT COALESCE(JSONB_AGG(row ORDER BY row.total DESC), '[]'::jsonb) FROM (
            SELECT cat.id AS categoria_id, COALESCE(cat.nome, 'Sem Categoria') AS nome, COALESCE(cat.cor, '#94A3B8') AS cor, COALESCE(cat.icone, 'category') AS icone,
                   SUM(b.valor) AS total, COUNT(*)::INT AS qtd, COALESCE(ROUND(SUM(b.valor) / NULLIF(v_base_total, 0) * 100, 1), 0) AS percentual
            FROM base b LEFT JOIN public.categorias cat ON cat.id = b.categoria_id
            WHERE (b.tipo <> 'Despesa' OR public.fn_eh_despesa_orcamento_ativa(b.caixinha_id, b.subtipo, b.status::text))
            GROUP BY cat.id, cat.nome, cat.cor, cat.icone
        ) row),
        (SELECT COALESCE(JSONB_AGG(row ORDER BY row.total DESC), '[]'::jsonb) FROM (
            SELECT sub.id AS subcategoria_id, COALESCE(sub.nome, 'Geral (Sem subcategoria)') AS nome,
                   SUM(b.valor) AS total, COUNT(*)::INT AS qtd, COALESCE(ROUND(SUM(b.valor) / NULLIF(v_base_total, 0) * 100, 1), 0) AS percentual
            FROM base b LEFT JOIN public.subcategorias sub ON sub.id = b.subcategoria_id
            WHERE (b.tipo <> 'Despesa' OR public.fn_eh_despesa_orcamento_ativa(b.caixinha_id, b.subtipo, b.status::text))
            GROUP BY sub.id, sub.nome
        ) row),
        (SELECT COALESCE(JSONB_AGG(row ORDER BY row.posicao), '[]'::jsonb) FROM (
            SELECT pot.id AS pote_id, COALESCE(pot.posicao, 99) AS posicao, COALESCE(pot.nome, 'Sem Pote') AS nome, COALESCE(pot.cor, '#94A3B8') AS cor,
                   SUM(b.valor) AS total, COUNT(*)::INT AS qtd, COALESCE(ROUND(SUM(b.valor) / NULLIF(v_despesas, 0) * 100, 1), 0) AS percentual
            FROM base b LEFT JOIN public.potes pot ON pot.id = b.pote_id
            WHERE b.tipo = 'Despesa'
              AND (v_tipo IS NULL OR v_tipo = 'Despesa')
              AND public.fn_eh_despesa_orcamento_ativa(b.caixinha_id, b.subtipo, b.status::text)
            GROUP BY pot.id, pot.posicao, pot.nome, pot.cor
        ) row),
        -- Bug 4: por_dia inclui consumos de DemBox em despesas e total para evitar subtotal R$ 0,00
        (SELECT COALESCE(JSONB_AGG(row ORDER BY row.data), '[]'::jsonb) FROM (
            SELECT b._data_comp AS data, TO_CHAR(b._data_comp, 'DD/MM') AS label,
                   SUM(CASE WHEN b.tipo = 'Receita' THEN b.valor ELSE 0 END) AS receitas,
                   SUM(CASE WHEN b.tipo = 'Despesa' THEN b.valor ELSE 0 END) AS despesas,
                   SUM(CASE WHEN b.tipo = 'Despesa' AND public.fn_eh_despesa_orcamento_ativa(b.caixinha_id, b.subtipo, b.status::text) THEN b.valor ELSE 0 END) AS despesas_orcamento,
                   SUM(CASE WHEN b.tipo = 'Despesa' AND public.fn_eh_consumo_caixinha_neutro(b.caixinha_id, b.subtipo) THEN b.valor ELSE 0 END) AS consumo_caixinha,
                   SUM(b.valor) AS total
            FROM base b GROUP BY b._data_comp
        ) row),
        (SELECT COALESCE(JSONB_AGG(row ORDER BY row.total DESC), '[]'::jsonb) FROM (
            SELECT COALESCE(b.forma_movimentacao, 'Outros') AS forma, SUM(b.valor) AS total, COUNT(*)::INT AS qtd,
                   COALESCE(ROUND(SUM(b.valor) / NULLIF(v_base_total, 0) * 100, 1), 0) AS percentual
            FROM base b
            WHERE (b.tipo <> 'Despesa' OR public.fn_eh_despesa_orcamento_ativa(b.caixinha_id, b.subtipo, b.status::text))
            GROUP BY b.forma_movimentacao
        ) row),
        (SELECT COALESCE(JSONB_AGG(row), '[]'::jsonb) FROM (
            SELECT
                b.id, b.tipo, b.subtipo, b.forma_movimentacao, b.valor,
                b.data, b.data_vencimento, b.data_pagamento, b.competencia_mes, b.hora, b.descricao,
                b.status::text AS status, b.regra::text AS regra,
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

-- 6. Nova RPC: Transferência entre DemBoxes (100% neutra em contas e 6 Potes)
CREATE OR REPLACE FUNCTION public.transferir_entre_demboxes(
    p_origem_id uuid,
    p_destino_id uuid,
    p_valor numeric,
    p_data date DEFAULT CURRENT_DATE,
    p_descricao text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid          UUID := auth.uid();
    v_orig_nome    TEXT;
    v_orig_saldo   NUMERIC;
    v_orig_uid     UUID;
    v_dest_nome    TEXT;
    v_dest_saldo   NUMERIC;
    v_dest_uid     UUID;
    v_data_ref     DATE := COALESCE(p_data, CURRENT_DATE);
    v_desc_orig    TEXT;
    v_desc_dest    TEXT;
    v_res_orig     JSONB;
    v_res_dest     JSONB;
BEGIN
    IF p_origem_id IS NULL OR p_destino_id IS NULL THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'DemBox de origem e destino são obrigatórios.');
    END IF;
    IF p_origem_id = p_destino_id THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'Origem e destino devem ser DemBoxes diferentes.');
    END IF;
    IF COALESCE(p_valor, 0) <= 0 THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'O valor da transferência deve ser maior que zero.');
    END IF;

    SELECT nome, COALESCE(saldo_atual, 0), user_id
      INTO v_orig_nome, v_orig_saldo, v_orig_uid
      FROM public.caixinhas_teto
     WHERE id = p_origem_id;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'DemBox de origem não encontrado.');
    END IF;

    SELECT nome, COALESCE(saldo_atual, 0), user_id
      INTO v_dest_nome, v_dest_saldo, v_dest_uid
      FROM public.caixinhas_teto
     WHERE id = p_destino_id;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'DemBox de destino não encontrado.');
    END IF;

    IF v_uid IS NOT NULL AND (v_orig_uid <> v_uid OR v_dest_uid <> v_uid) THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'Sem permissão para transferir entre estes DemBoxes.');
    END IF;

    v_desc_orig := COALESCE(NULLIF(TRIM(p_descricao), ''), 'Transferência para DemBox ' || v_dest_nome);
    v_desc_dest := COALESCE(NULLIF(TRIM(p_descricao), ''), 'Transferência de DemBox ' || v_orig_nome);

    INSERT INTO public.caixinhas_teto_movimentacoes (
        caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, data
    ) VALUES (
        p_origem_id, v_orig_uid, 'ajuste', -ROUND(p_valor, 2), v_orig_saldo, ROUND(v_orig_saldo - p_valor, 2), v_desc_orig, v_data_ref
    );

    INSERT INTO public.caixinhas_teto_movimentacoes (
        caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, data
    ) VALUES (
        p_destino_id, v_dest_uid, 'ajuste', ROUND(p_valor, 2), v_dest_saldo, ROUND(v_dest_saldo + p_valor, 2), v_desc_dest, v_data_ref
    );

    v_res_orig := public.fn_recalcular_saldo_caixinha(p_origem_id);
    v_res_dest := public.fn_recalcular_saldo_caixinha(p_destino_id);

    RETURN jsonb_build_object(
        'sucesso', true,
        'valor',   ROUND(p_valor, 2),
        'origem',  v_res_orig,
        'destino', v_res_dest
    );
END;
$$;

-- 7. Nova RPC: Virada bidirecional de saldo entre meses do mesmo DemBox (100% neutra)
CREATE OR REPLACE FUNCTION public.transferir_saldo_mes_dembox(
    p_caixinha_id uuid,
    p_mes_origem text,
    p_mes_destino text,
    p_valor numeric,
    p_descricao text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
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

    -- Aceita 'YYYY-MM' ou 'YYYY-MM-DD'
    v_data_orig := CASE
        WHEN length(trim(p_mes_origem)) = 7 THEN (trim(p_mes_origem) || '-01')::DATE
        ELSE trim(p_mes_origem)::DATE
    END;
    v_data_dest := CASE
        WHEN length(trim(p_mes_destino)) = 7 THEN (trim(p_mes_destino) || '-01')::DATE
        ELSE trim(p_mes_destino)::DATE
    END;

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
$$;

-- 8. Nova RPC: Resumo completo de DemBoxes no período (4 métricas + resumo executivo)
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
            -- Aportes/ajustes no período
            ROUND(COALESCE((
                SELECT SUM(m.valor) FROM public.caixinhas_teto_movimentacoes m
                 WHERE m.caixinha_id = cx.id AND m.tipo IN ('injecao', 'ajuste') AND m.data BETWEEN v_ini AND v_fim
            ), 0), 2) AS aportes_periodo,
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
            'total_compromissos',   COALESCE(SUM(c.valor_consumido_periodo + c.valor_previsto_periodo), 0),
            'total_guardado',       COALESCE(SUM(GREATEST(0, c.saldo_disponivel)), 0),
            'total_saldo_liquido',  COALESCE(SUM(c.saldo_disponivel), 0),
            'total_falta_guardar',  COALESCE(SUM(c.falta_provisionar), 0),
            'total_consumido',      COALESCE(SUM(c.valor_consumido_periodo), 0),
            'total_previsto',       COALESCE(SUM(c.valor_previsto_periodo), 0),
            'total_cobertura',      COALESCE(SUM(c.cobertura), 0),
            'qtd_demboxes',         COUNT(*)::INT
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

-- 9. Recálculo seguro de todas as caixinhas_teto existentes (não altera contas)
DO $$
DECLARE
    r RECORD;
BEGIN
    FOR r IN SELECT id FROM public.caixinhas_teto LOOP
        PERFORM public.fn_recalcular_saldo_caixinha(r.id);
    END LOOP;
END;
$$;

NOTIFY pgrst, 'reload schema';
