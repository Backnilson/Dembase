-- 045: atualizar_serie passa a suportar vincular / trocar / desvincular DemBox com escopo
-- ("somente este" = nao chama a serie; "este e futuros" = p_a_partir_de) e propaga ao modelo recorrente.
CREATE OR REPLACE FUNCTION public.atualizar_serie(p_serie_id uuid, p_dados jsonb, p_a_partir_de date DEFAULT NULL::date)
 RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'public'
AS $function$
DECLARE
    v_afetados INT := 0;
    v_rec_id UUID;
    v_tem_cx BOOLEAN := p_dados ? 'caixinha_id';
    v_cx UUID := NULLIF(trim(COALESCE(p_dados->>'caixinha_id', '')), '')::uuid;
    v_forma TEXT := NULLIF(trim(COALESCE(p_dados->>'forma_movimentacao', '')), '');
    v_cartao UUID := NULLIF(trim(COALESCE(p_dados->>'cartao_id', '')), '')::uuid;
    v_ids UUID[];
BEGIN
    IF v_forma IS NOT NULL AND lower(v_forma) LIKE '%caixinha%' AND v_cx IS NULL THEN
        RAISE EXCEPTION 'Forma Caixinha exige um DemBox vinculado (caixinha_id)' USING ERRCODE = 'check_violation';
    END IF;

    SELECT array_agg(id) INTO v_ids FROM public.lancamentos
    WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id) AND (p_a_partir_de IS NULL OR data >= p_a_partir_de);

    UPDATE public.lancamentos
    SET
        descricao = COALESCE(NULLIF(trim(p_dados->>'descricao'), ''), descricao),
        categoria_id = CASE WHEN p_dados ? 'categoria_id' THEN NULLIF(p_dados->>'categoria_id', '')::uuid ELSE categoria_id END,
        subcategoria_id = CASE WHEN p_dados ? 'subcategoria_id' THEN NULLIF(p_dados->>'subcategoria_id', '')::uuid ELSE subcategoria_id END,
        conta_id = CASE WHEN v_tem_cx AND v_cx IS NOT NULL THEN NULL WHEN p_dados ? 'conta_id' THEN NULLIF(p_dados->>'conta_id', '')::uuid ELSE conta_id END,
        cartao_id = CASE WHEN v_tem_cx AND v_cx IS NOT NULL THEN NULL WHEN p_dados ? 'cartao_id' THEN NULLIF(p_dados->>'cartao_id', '')::uuid ELSE cartao_id END,
        fatura_id = CASE
            WHEN v_tem_cx AND v_cx IS NOT NULL THEN NULL
            WHEN v_tem_cx AND v_cx IS NULL AND caixinha_id IS NOT NULL AND v_cartao IS NOT NULL THEN fn_obter_ou_criar_fatura_para_compra(v_cartao, user_id, data)
            WHEN v_tem_cx AND v_cx IS NULL AND caixinha_id IS NOT NULL AND p_dados ? 'conta_id' THEN NULL
            ELSE fatura_id END,
        caixinha_id = CASE WHEN v_tem_cx AND lower(COALESCE(subtipo, '')) <> 'provisionamento' THEN v_cx ELSE caixinha_id END,
        pote_id = CASE WHEN p_dados ? 'pote_id' THEN NULLIF(p_dados->>'pote_id', '')::uuid ELSE pote_id END,
        forma_movimentacao = CASE WHEN v_tem_cx AND v_cx IS NOT NULL AND lower(COALESCE(subtipo, '')) <> 'provisionamento' THEN 'Caixinha' ELSE COALESCE(v_forma, forma_movimentacao) END,
        subtipo = CASE WHEN v_tem_cx AND v_cx IS NOT NULL AND lower(COALESCE(subtipo, '')) <> 'provisionamento' THEN 'Consumo Caixinha' ELSE COALESCE(NULLIF(trim(p_dados->>'subtipo'), ''), subtipo) END,
        regra = CASE
            WHEN p_dados ? 'regra' AND p_dados->>'regra' IN ('Essencial', 'Estilo de Vida', 'Investimento')
            THEN (p_dados->>'regra')::regra_financeira ELSE regra END,
        valor = CASE WHEN p_dados ? 'valor' AND NULLIF(p_dados->>'valor', '') IS NOT NULL THEN (p_dados->>'valor')::numeric ELSE valor END,
        atualizado_em = NOW()
    WHERE id = ANY(COALESCE(v_ids, ARRAY[]::uuid[]));

    GET DIAGNOSTICS v_afetados = ROW_COUNT;

    SELECT DISTINCT recorrente_id INTO v_rec_id
    FROM public.lancamentos
    WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id) AND recorrente_id IS NOT NULL
    LIMIT 1;

    IF v_rec_id IS NOT NULL THEN
        UPDATE public.transacoes_recorrentes
        SET
            descricao = COALESCE(NULLIF(trim(p_dados->>'descricao'), ''), descricao),
            categoria_id = CASE WHEN p_dados ? 'categoria_id' THEN NULLIF(p_dados->>'categoria_id', '')::uuid ELSE categoria_id END,
            subcategoria_id = CASE WHEN p_dados ? 'subcategoria_id' THEN NULLIF(p_dados->>'subcategoria_id', '')::uuid ELSE subcategoria_id END,
            conta_id = CASE WHEN v_tem_cx AND v_cx IS NOT NULL THEN NULL WHEN p_dados ? 'conta_id' THEN NULLIF(p_dados->>'conta_id', '')::uuid ELSE conta_id END,
            cartao_id = CASE WHEN v_tem_cx AND v_cx IS NOT NULL THEN NULL WHEN p_dados ? 'cartao_id' THEN NULLIF(p_dados->>'cartao_id', '')::uuid ELSE cartao_id END,
            caixinha_id = CASE WHEN v_tem_cx THEN v_cx ELSE caixinha_id END,
            pote_id = CASE WHEN p_dados ? 'pote_id' THEN NULLIF(p_dados->>'pote_id', '')::uuid ELSE pote_id END,
            forma_movimentacao = CASE WHEN v_tem_cx AND v_cx IS NOT NULL THEN 'Caixinha' ELSE COALESCE(v_forma, forma_movimentacao) END,
            subtipo = CASE WHEN v_tem_cx AND v_cx IS NOT NULL THEN 'Consumo Caixinha' ELSE COALESCE(NULLIF(trim(p_dados->>'subtipo'), ''), subtipo) END,
            regra = CASE
                WHEN p_dados ? 'regra' AND p_dados->>'regra' IN ('Essencial', 'Estilo de Vida', 'Investimento')
                THEN p_dados->>'regra' ELSE regra END,
            valor = CASE WHEN p_dados ? 'valor' AND NULLIF(p_dados->>'valor', '') IS NOT NULL THEN (p_dados->>'valor')::numeric ELSE valor END
        WHERE id = v_rec_id;
    END IF;

    RETURN jsonb_build_object('sucesso', true, 'afetados', v_afetados);
END;
$function$;

-- Corrige trigger de recalculo da caixinha para disparar tambem ao desvincular (NEW.caixinha_id IS NULL)
CREATE OR REPLACE FUNCTION public.fn_trg_recalcular_caixinha()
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
        IF OLD.caixinha_id IS NOT NULL THEN
            PERFORM public.fn_recalcular_saldo_caixinha(OLD.caixinha_id);
        END IF;
        RETURN OLD;
    ELSE
        IF NEW.caixinha_id IS NOT NULL THEN
            PERFORM public.fn_recalcular_saldo_caixinha(NEW.caixinha_id);
        END IF;
        IF TG_OP = 'UPDATE' AND OLD.caixinha_id IS NOT NULL AND OLD.caixinha_id IS DISTINCT FROM NEW.caixinha_id THEN
            PERFORM public.fn_recalcular_saldo_caixinha(OLD.caixinha_id);
        END IF;
        RETURN NEW;
    END IF;
END;
$function$;


