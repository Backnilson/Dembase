-- =============================================================================
-- Migration 039:
--   1. Calendário Financeiro: no Movimento Puro, apenas lançamentos com
--      `competencia_mes` explícito fora do período (ex: aporte Pote 6 de Nov/26
--      pago em 02/12) são isolados do saldo acumulado puro; faturas pagas no dia
--      (ex: R$ 25,96 em 02/12) continuam refletindo o fluxo real do dia.
--   2. Relatórios (`get_relatorio_lancamentos` e `get_balanco_ultimos_6_meses`):
--      filtram, agrupam e ordenam despesas pela competência unificada
--      `fn_data_competencia_orcamento(data_vencimento, competencia_mes)` e
--      expõem `competencia_mes` + `pote_posicao` na listagem.
-- =============================================================================

-- 1. Atualização de get_calendario_financeiro_mes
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
          le.competencia_mes IS NOT NULL AND NOT (le.competencia_mes BETWEEN v_d_ini AND v_d_fim)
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
            le.competencia_mes IS NOT NULL AND NOT (le.competencia_mes BETWEEN v_d_ini AND v_d_fim)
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

-- 2. Atualização de get_relatorio_lancamentos (competência unificada para despesas)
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
        (SELECT COALESCE(JSONB_AGG(row ORDER BY row.data), '[]'::jsonb) FROM (
            SELECT b._data_comp AS data, TO_CHAR(b._data_comp, 'DD/MM') AS label,
                   SUM(CASE WHEN b.tipo = 'Receita' THEN b.valor ELSE 0 END) AS receitas,
                   SUM(CASE WHEN b.tipo = 'Despesa' AND public.fn_eh_despesa_orcamento_ativa(b.caixinha_id, b.subtipo, b.status::text) THEN b.valor ELSE 0 END) AS despesas,
                   SUM(CASE WHEN b.tipo <> 'Despesa' OR public.fn_eh_despesa_orcamento_ativa(b.caixinha_id, b.subtipo, b.status::text) THEN b.valor ELSE 0 END) AS total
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

-- 3. Atualização de get_balanco_ultimos_6_meses (competência unificada)
CREATE OR REPLACE FUNCTION public.get_balanco_ultimos_6_meses()
RETURNS json
LANGUAGE plpgsql
SECURITY DEFINER
AS $function$
DECLARE
  v_user_id UUID := auth.uid();
  v_result  JSON;
BEGIN
  SELECT JSON_AGG(row ORDER BY row.ano, row.mes)
  INTO v_result
  FROM (
    SELECT
      EXTRACT(YEAR  FROM dt_comp)::INT AS ano,
      EXTRACT(MONTH FROM dt_comp)::INT AS mes,
      TO_CHAR(dt_comp, 'Mon/YY')       AS label,
      SUM(CASE WHEN tipo = 'Receita' THEN valor ELSE 0 END) AS receitas,
      SUM(CASE WHEN tipo = 'Despesa' AND NOT public.fn_eh_consumo_caixinha_neutro(caixinha_id, subtipo) THEN valor ELSE 0 END) AS despesas,
      SUM(CASE WHEN tipo = 'Receita' THEN valor ELSE 0 END)
        - SUM(CASE WHEN tipo = 'Despesa' AND NOT public.fn_eh_consumo_caixinha_neutro(caixinha_id, subtipo) THEN valor ELSE 0 END) AS saldo
    FROM (
      SELECT
        tipo, valor, caixinha_id, subtipo,
        CASE WHEN tipo = 'Despesa'
          THEN public.fn_data_competencia_orcamento(data_vencimento, competencia_mes)
          ELSE data_vencimento
        END AS dt_comp
      FROM public.lancamentos
      WHERE (user_id = v_user_id OR perfil_id = v_user_id)
        AND public.fn_membro_visivel(membro_id)
        AND status = 'Pago'
    ) sub_b
    WHERE dt_comp >= DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '5 months'
    GROUP BY EXTRACT(YEAR FROM dt_comp), EXTRACT(MONTH FROM dt_comp), TO_CHAR(dt_comp, 'Mon/YY')
  ) row;

  RETURN COALESCE(v_result, '[]'::JSON);
END;
$function$;
