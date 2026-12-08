-- =============================================================================
-- DemBase v3 — Migração 054
-- Tela Unificada "Contas & Cartões":
--   1. Colunas opcionais de personalização visual e conta vinculada em `cartoes`
--   2. Backfill seguro de `conta_id` a partir de `conta_debito_id` (quando existir)
--   3. Atualização da RPC `get_resumo_cartoes` preservando assinatura e multi-perfil
-- Idempotente: segura para reexecução (ADD COLUMN IF NOT EXISTS / CREATE OR REPLACE)
-- =============================================================================

-- 1. Colunas aditivas na tabela public.cartoes
ALTER TABLE public.cartoes
  ADD COLUMN IF NOT EXISTS conta_id        UUID REFERENCES public.contas(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS ultimos_digitos VARCHAR(4),
  ADD COLUMN IF NOT EXISTS bandeira        VARCHAR(30),
  ADD COLUMN IF NOT EXISTS cor_primaria    VARCHAR(16),
  ADD COLUMN IF NOT EXISTS cor_secundaria  VARCHAR(16),
  ADD COLUMN IF NOT EXISTS cor_terciaria   VARCHAR(16);

-- Índice para contagem/filtro rápido de cartões vinculados por conta
CREATE INDEX IF NOT EXISTS idx_cartoes_conta_id
  ON public.cartoes(conta_id);

-- 2. Backfill suave: se algum cartão legado já possui conta_debito_id, espelha em conta_id
UPDATE public.cartoes
   SET conta_id = conta_debito_id
 WHERE conta_id IS NULL
   AND conta_debito_id IS NOT NULL;

-- 3. Atualiza public.get_resumo_cartoes mantendo assinatura canônica e filtro multi-perfil
CREATE OR REPLACE FUNCTION public.get_resumo_cartoes(
  p_mes smallint DEFAULT NULL::smallint,
  p_ano smallint DEFAULT NULL::smallint
)
RETURNS json
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $function$
DECLARE
  v_user_id UUID := COALESCE(auth.uid(), (SELECT user_id FROM public.cartoes LIMIT 1));
  v_mes     SMALLINT := COALESCE(p_mes, EXTRACT(MONTH FROM CURRENT_DATE)::SMALLINT);
  v_ano     SMALLINT := COALESCE(p_ano, EXTRACT(YEAR  FROM CURRENT_DATE)::SMALLINT);
  v_result  JSON;
BEGIN
  SELECT JSON_BUILD_OBJECT(
    'total_limite',      COALESCE(SUM(c.limite_total), 0),
    'total_disponivel',  COALESCE(SUM(c.limite_disponivel), 0),
    'total_faturas',     COALESCE(SUM(f.valor_total - f.valor_pago), 0),
    'cartoes', (
      SELECT JSON_AGG(row ORDER BY row.nome)
      FROM (
        SELECT
          c.id,
          c.nome,
          c.bandeira,
          c.cor,
          c.icone,
          c.limite_total,
          c.limite_disponivel,
          c.dia_vencimento,
          c.dia_fechamento,
          COALESCE(c.conta_id, c.conta_debito_id) AS conta_id,
          c.conta_debito_id,
          c.ultimos_digitos,
          c.cor_primaria,
          c.cor_secundaria,
          c.cor_terciaria,
          f.id            AS fatura_id,
          f.valor_total   AS fatura_valor,
          f.valor_pago    AS fatura_pago,
          f.data_vencimento,
          f.status        AS fatura_status,
          ROUND(
            (c.limite_total - c.limite_disponivel) / NULLIF(c.limite_total, 0) * 100, 1
          ) AS percentual_uso
        FROM public.cartoes c
        LEFT JOIN public.faturas f
          ON f.cartao_id = c.id AND f.mes = v_mes AND f.ano = v_ano
        WHERE (v_user_id IS NULL OR (c.user_id = v_user_id AND public.fn_membro_visivel(c.membro_id)))
          AND c.ativo = TRUE
      ) row
    )
  ) INTO v_result
  FROM public.cartoes c
  LEFT JOIN public.faturas f
    ON f.cartao_id = c.id AND f.mes = v_mes AND f.ano = v_ano
  WHERE (v_user_id IS NULL OR (c.user_id = v_user_id AND public.fn_membro_visivel(c.membro_id)))
    AND c.ativo = TRUE;

  RETURN v_result;
END;
$function$;
