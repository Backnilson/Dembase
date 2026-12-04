-- 044: Blindagem de vinculo DemBox em recorrencias + saneamento de orfaos + trava anti-orfao.
-- Causa raiz: transacoes_recorrentes nao guardava caixinha_id e gerar_lancamentos_recorrentes
-- nao o propagava, gerando "Caixinha orfa" nos meses futuros (dupla contagem com a Provisao).

-- 1) Vinculo real na serie recorrente
ALTER TABLE public.transacoes_recorrentes
    ADD COLUMN IF NOT EXISTS caixinha_id uuid REFERENCES public.caixinhas_teto(id) ON DELETE SET NULL;

-- 2) Gerador de recorrentes propaga o vinculo (e neutraliza conta/cartao em consumo de DemBox)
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
BEGIN
    FOR rec IN
        SELECT *
        FROM public.transacoes_recorrentes
        WHERE ativo = TRUE
          AND modo = 'fixa'
          AND (v_user_id IS NULL OR user_id = v_user_id)
    LOOP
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
                rec.valor, v_dt, rec.hora, COALESCE(rec.descricao, rec.tipo, 'LanÃ§amento'),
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

-- 3) criar_lancamento_com_recorrencia (modo fixa) grava caixinha_id na serie
DO $patch$
DECLARE
    v_def text;
    v_novo text;
BEGIN
    SELECT pg_get_functiondef(p.oid) INTO v_def
    FROM pg_proc p
    WHERE p.pronamespace = 'public'::regnamespace AND p.proname = 'criar_lancamento_com_recorrencia';

    IF v_def LIKE '%ativo, modo, status_padrao, hora, quantidade, caixinha_id%' THEN
        RETURN; -- idempotente
    END IF;

    v_novo := replace(v_def, 'ativo, modo, status_padrao, hora, quantidade', 'ativo, modo, status_padrao, hora, quantidade, caixinha_id');
    v_novo := replace(v_novo, 'TRUE, ''fixa'', ''Pendente'', v_hora, NULL', 'TRUE, ''fixa'', ''Pendente'', v_hora, NULL, v_caixinha_id');

    IF v_novo = v_def OR v_novo NOT LIKE '%v_hora, NULL, v_caixinha_id%' THEN
        RAISE EXCEPTION 'Patch de criar_lancamento_com_recorrencia nao aplicado';
    END IF;
    EXECUTE v_novo;
END
$patch$;

-- 4) atualizar_serie: suporta vincular / trocar / desvincular DemBox (aplicado a serie e ao modelo)
CREATE OR REPLACE FUNCTION public.fn_aplicar_vinculo_dembox_serie(
    p_serie_id uuid,
    p_caixinha_id uuid,
    p_a_partir_de date DEFAULT NULL,
    p_dados jsonb DEFAULT '{}'::jsonb
) RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
DECLARE
    v_afetados INT := 0;
    v_rec_id UUID;
    v_conta UUID := NULLIF(p_dados->>'conta_id', '')::uuid;
    v_cartao UUID := NULLIF(p_dados->>'cartao_id', '')::uuid;
    v_forma TEXT := NULLIF(trim(COALESCE(p_dados->>'forma_movimentacao', '')), '');
BEGIN
    IF p_caixinha_id IS NULL AND v_conta IS NULL AND v_cartao IS NULL THEN
        RAISE EXCEPTION 'Desvincular exige conta ou cartao de origem';
    END IF;

    IF p_caixinha_id IS NOT NULL THEN
        UPDATE public.lancamentos
        SET caixinha_id = p_caixinha_id, conta_id = NULL, cartao_id = NULL, fatura_id = NULL,
            subtipo = 'Consumo Caixinha', forma_movimentacao = 'Caixinha', atualizado_em = NOW()
        WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id)
          AND lower(COALESCE(subtipo, '')) <> 'provisionamento'
          AND (p_a_partir_de IS NULL OR data >= p_a_partir_de);
    ELSE
        UPDATE public.lancamentos
        SET caixinha_id = NULL, conta_id = v_conta, cartao_id = v_cartao,
            forma_movimentacao = COALESCE(v_forma, 'Pix'),
            subtipo = CASE WHEN subtipo = 'Consumo Caixinha' THEN tipo::text ELSE subtipo END,
            atualizado_em = NOW()
        WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id)
          AND lower(COALESCE(subtipo, '')) <> 'provisionamento'
          AND (p_a_partir_de IS NULL OR data >= p_a_partir_de);
    END IF;
    GET DIAGNOSTICS v_afetados = ROW_COUNT;

    -- Modelo da serie so muda quando o escopo e "este e futuros" (ou a serie inteira)
    SELECT recorrente_id INTO v_rec_id
    FROM public.lancamentos
    WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id) AND recorrente_id IS NOT NULL
    LIMIT 1;

    IF v_rec_id IS NOT NULL THEN
        IF p_caixinha_id IS NOT NULL THEN
            UPDATE public.transacoes_recorrentes
            SET caixinha_id = p_caixinha_id, conta_id = NULL, cartao_id = NULL,
                subtipo = 'Consumo Caixinha', forma_movimentacao = 'Caixinha'
            WHERE id = v_rec_id;
        ELSE
            UPDATE public.transacoes_recorrentes
            SET caixinha_id = NULL, conta_id = v_conta, cartao_id = v_cartao,
                forma_movimentacao = COALESCE(v_forma, 'Pix'),
                subtipo = CASE WHEN subtipo = 'Consumo Caixinha' THEN tipo ELSE subtipo END
            WHERE id = v_rec_id;
        END IF;
    END IF;

    RETURN jsonb_build_object('sucesso', true, 'afetados', v_afetados, 'recorrente_id', v_rec_id);
END;
$function$;

-- 5) Saneamento idempotente de orfaos (mes atual em diante)
CREATE OR REPLACE FUNCTION public.fn_sanear_caixinhas_orfas(p_user_id uuid DEFAULT NULL)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public'
AS $function$
DECLARE
    v_inicio DATE := date_trunc('month', CURRENT_DATE)::date;
    v_series INT := 0;
    v_serie_lanc INT := 0;
    v_irmaos INT := 0;
    v_restantes INT := 0;
    v_cid UUID;
BEGIN
    -- A) Modelo recorrente herda o DemBox da ocorrencia vinculada mais recente
    WITH ref AS (
        SELECT DISTINCT ON (l.recorrente_id) l.recorrente_id, l.caixinha_id
        FROM public.lancamentos l
        WHERE l.recorrente_id IS NOT NULL AND l.caixinha_id IS NOT NULL
          AND lower(COALESCE(l.subtipo, '')) <> 'provisionamento'
        ORDER BY l.recorrente_id, l.data DESC
    )
    UPDATE public.transacoes_recorrentes t
    SET caixinha_id = ref.caixinha_id
    FROM ref
    WHERE t.id = ref.recorrente_id AND t.caixinha_id IS NULL
      AND (p_user_id IS NULL OR t.user_id = p_user_id);
    GET DIAGNOSTICS v_series = ROW_COUNT;

    -- B) Ocorrencias orfas da serie recebem o vinculo do modelo
    UPDATE public.lancamentos l
    SET caixinha_id = t.caixinha_id, conta_id = NULL, cartao_id = NULL, fatura_id = NULL,
        subtipo = 'Consumo Caixinha', forma_movimentacao = 'Caixinha', atualizado_em = NOW()
    FROM public.transacoes_recorrentes t
    WHERE l.recorrente_id = t.id AND t.caixinha_id IS NOT NULL
      AND l.caixinha_id IS NULL AND lower(COALESCE(l.forma_movimentacao, '')) LIKE '%caixinha%'
      AND l.data >= v_inicio
      AND (p_user_id IS NULL OR l.user_id = p_user_id);
    GET DIAGNOSTICS v_serie_lanc = ROW_COUNT;

    -- C) Sem serie: infere pelo irmao (mesmo usuario/descricao/categoria) com DemBox UNICO
    UPDATE public.lancamentos l
    SET caixinha_id = s.cid, conta_id = NULL, cartao_id = NULL, fatura_id = NULL,
        subtipo = 'Consumo Caixinha', forma_movimentacao = 'Caixinha', atualizado_em = NOW()
    FROM (
        SELECT o.id AS lid, (array_agg(DISTINCT r.caixinha_id))[1] AS cid
        FROM public.lancamentos o
        JOIN public.lancamentos r
          ON r.user_id = o.user_id AND r.caixinha_id IS NOT NULL
         AND lower(trim(r.descricao)) = lower(trim(o.descricao))
         AND r.categoria_id IS NOT DISTINCT FROM o.categoria_id
         AND lower(COALESCE(r.subtipo, '')) <> 'provisionamento'
        WHERE o.caixinha_id IS NULL AND lower(COALESCE(o.forma_movimentacao, '')) LIKE '%caixinha%'
          AND o.data >= v_inicio AND (p_user_id IS NULL OR o.user_id = p_user_id)
        GROUP BY o.id
        HAVING count(DISTINCT r.caixinha_id) = 1
    ) s
    WHERE l.id = s.lid;
    GET DIAGNOSTICS v_irmaos = ROW_COUNT;

    SELECT count(*) INTO v_restantes
    FROM public.lancamentos
    WHERE caixinha_id IS NULL AND lower(COALESCE(forma_movimentacao, '')) LIKE '%caixinha%'
      AND data >= v_inicio AND (p_user_id IS NULL OR user_id = p_user_id);

    -- Recalcula saldo dos DemBoxes tocados
    FOR v_cid IN
        SELECT DISTINCT caixinha_id FROM public.lancamentos
        WHERE caixinha_id IS NOT NULL AND atualizado_em >= NOW() - interval '1 minute'
    LOOP
        BEGIN
            PERFORM public.fn_recalcular_saldo_caixinha(v_cid);
        EXCEPTION WHEN OTHERS THEN
            NULL;
        END;
    END LOOP;

    RETURN jsonb_build_object('sucesso', true, 'series_corrigidas', v_series,
        'lancamentos_serie', v_serie_lanc, 'lancamentos_inferidos', v_irmaos,
        'orfaos_restantes', v_restantes);
END;
$function$;

-- 6) Trava anti-orfao (INSERT, ou UPDATE que crie/mantenha orfandade nova)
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
        RAISE EXCEPTION 'LanÃ§amento na forma Caixinha exige um DemBox vinculado (caixinha_id)'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$function$;

CREATE OR REPLACE TRIGGER trg_bloquear_caixinha_orfa
    BEFORE INSERT OR UPDATE ON public.lancamentos
    FOR EACH ROW EXECUTE FUNCTION public.fn_bloquear_caixinha_orfa();

-- 7) Executa o saneamento uma vez
SELECT public.fn_sanear_caixinhas_orfas(NULL);

