-- =============================================================================
-- DemBase v3 — 02_performance_indexes.sql
-- Script 100% IDEMPOTENTE de Índices de Performance (PostgreSQL 17 / Supabase)
--
-- ATENÇÃO:
--   - Aplicado e verificado em produção via Supabase MCP (23 índices ativos +
--     1 condicional para `ondas_config_mensal` da Migration 052 futura).
--   - Todos os índices abaixo foram validados contra `pg_indexes` ao vivo em
--     produção para garantir ZERO duplicidade.
--   - Nenhuma policy RLS (99 policies), função, trigger ou constraint é alterada.
--   - NÃO cria sobrecargas de `get_potes_resumo` e NÃO aplica migrations 052/055.
--
-- COMO APLICAR NO SUPABASE SQL EDITOR:
--   1. Execução padrão (rápida, em transação, recomendada com < 50k linhas):
--      Execute este arquivo inteiro no SQL Editor.
--   2. Execução online sem bloqueio de escrita (zero lock em tabelas grandes):
--      Copie cada `CREATE INDEX IF NOT EXISTS ...` substituindo por
--      `CREATE INDEX CONCURRENTLY IF NOT EXISTS ...` e execute UM POR VEZ fora
--      de bloco `BEGIN ... COMMIT` (o Postgres não permite CONCURRENTLY em TX).
-- =============================================================================

-- =============================================================================
-- 1. public.lancamentos (Tabela mais quente — 1.955+ linhas, 4,7 MB)
-- =============================================================================

-- 1.1 Expressão de dono da RLS legada (COALESCE(user_id, perfil_id) + data DESC).
-- EXPLAIN (ANALYZE, BUFFERS) em produção mostrou Seq Scan de 1.955 linhas (150 buffers)
-- quando o planejador avalia COALESCE(user_id, perfil_id) = auth.uid() sem filtro direto.
CREATE INDEX IF NOT EXISTS idx_lancamentos_owner_data_desc
    ON public.lancamentos (COALESCE(user_id, perfil_id), data DESC);

-- 1.2 Isolamento multi-usuário + filtro por membro (alternância Casa <-> Pessoal).
-- Hoje existe apenas ix_lancamentos_membro(membro_id) sem user_id líder.
CREATE INDEX IF NOT EXISTS idx_lancamentos_user_membro_data_desc
    ON public.lancamentos (user_id, membro_id, data DESC)
    WHERE membro_id IS NOT NULL;

-- 1.3 Lookup de lançamentos por fatura com user_id líder (listar_boxes_fatura,
-- reajustar_valor_fatura, faturas de cartão). idx_lancamentos_fatura teve 6.563 scans.
CREATE INDEX IF NOT EXISTS idx_lancamentos_user_fatura
    ON public.lancamentos (user_id, fatura_id)
    WHERE fatura_id IS NOT NULL;

-- 1.4 Lookup de lançamentos por DemBox/caixinha no período (listar_caixinhas,
-- obter_extrato_caixinha, recalcular_saldo_caixinha). idx_lancamentos_caixinha_id teve 2.260 scans.
CREATE INDEX IF NOT EXISTS idx_lancamentos_user_caixinha_data
    ON public.lancamentos (user_id, caixinha_id, data DESC)
    WHERE caixinha_id IS NOT NULL;

-- 1.5 Alertas de despesas pendentes, balanço mensal e filtros por tipo/status/data
-- (alertas_service._buscar_despesas_pendentes, obter_balanco_ultimos_meses, Relatórios).
CREATE INDEX IF NOT EXISTS idx_lancamentos_user_tipo_status_data
    ON public.lancamentos (user_id, tipo, status, data);

-- 1.6 Ordenação padrão de listar_lancamentos (ORDER BY data_vencimento DESC, data DESC).
CREATE INDEX IF NOT EXISTS idx_lancamentos_user_venc_data_desc
    ON public.lancamentos (user_id, data_vencimento DESC, data DESC);

-- 1.7 Edição/exclusão de séries parceladas com user_id líder.
CREATE INDEX IF NOT EXISTS idx_lancamentos_user_serie
    ON public.lancamentos (user_id, serie_id, parcela_atual, data)
    WHERE serie_id IS NOT NULL;

-- 1.8 FK subcategoria_id (hoje sem nenhum índice em public.lancamentos).
CREATE INDEX IF NOT EXISTS idx_lancamentos_user_subcat
    ON public.lancamentos (user_id, subcategoria_id)
    WHERE subcategoria_id IS NOT NULL;

-- =============================================================================
-- 2. public.faturas (8,0 MB total — 7,1 MB de índices; queries com Sort em produção)
-- =============================================================================

-- 2.1 Elimina Sort em listar_faturas (WHERE user_id = ... ORDER BY data_vencimento DESC).
CREATE INDEX IF NOT EXISTS idx_faturas_user_venc_desc
    ON public.faturas (user_id, data_vencimento DESC);

-- 2.2 Acelera alertas de faturas abertas/fechadas e abas de Contas & Cartões
-- (EXPLAIN mostrou Index Scan em idx_faturas_user + Filter status + Sort).
CREATE INDEX IF NOT EXISTS idx_faturas_user_status_venc
    ON public.faturas (user_id, status, data_vencimento DESC);

-- 2.3 Acelera obter_fatura_atual, listar_boxes_fatura e filtros (cartao_id, ano, mes).
CREATE INDEX IF NOT EXISTS idx_faturas_user_cartao_ano_mes
    ON public.faturas (user_id, cartao_id, ano DESC, mes DESC);

-- =============================================================================
-- 3. public.subcategorias (EXPLAIN mostrou Seq Scan — 0 índices com user_id!)
-- =============================================================================

-- 3.1 Cobre listar_subcategorias(), filtro por categoria e RLS SELECT/UPDATE.
CREATE INDEX IF NOT EXISTS idx_subcategorias_user_ativo_cat
    ON public.subcategorias (user_id, ativo, categoria_id, nome);

-- =============================================================================
-- 4. public.caixinhas_teto & public.caixinhas_teto_movimentacoes
-- =============================================================================

-- 4.1 Cobre listar_boxes_fatura (user_id, tipo_box='fatura', ativo=true ORDER BY criado_em).
CREATE INDEX IF NOT EXISTS idx_caixinhas_teto_user_tipo_ativo
    ON public.caixinhas_teto (user_id, tipo_box, ativo, criado_em);

-- 4.2 caixinhas_teto_movimentacoes teve 2.210 seq_scan e 0 idx_scan em produção.
-- Cobre listar_caixinhas (.in_(caixinha_id)), obter_extrato_caixinha e recalcular_saldo_caixinha.
CREATE INDEX IF NOT EXISTS idx_caixinhas_mov_user_caixinha_data
    ON public.caixinhas_teto_movimentacoes (user_id, caixinha_id, data DESC);

-- 4.3 Exclusão/reconciliação de movimentação por lancamento_id.
CREATE INDEX IF NOT EXISTS idx_caixinhas_mov_user_lancamento
    ON public.caixinhas_teto_movimentacoes (user_id, lancamento_id)
    WHERE lancamento_id IS NOT NULL;

-- =============================================================================
-- 5. public.dembox_fatura_movs (92 seq_scan, 0 idx_scan em produção)
-- =============================================================================

-- 5.1 Cobre listar_boxes_fatura (user_id, caixinha_id IN (...), status <> 'cancelado' ORDER BY data_prevista).
CREATE INDEX IF NOT EXISTS idx_dfm_user_caixinha_status_data
    ON public.dembox_fatura_movs (user_id, caixinha_id, data_prevista)
    WHERE status <> 'cancelado';

-- 5.2 FK fatura_id com user_id líder.
CREATE INDEX IF NOT EXISTS idx_dfm_user_fatura
    ON public.dembox_fatura_movs (user_id, fatura_id)
    WHERE fatura_id IS NOT NULL;

-- =============================================================================
-- 6. public.cofres_movimentacoes (Investimentos)
-- =============================================================================

-- 6.1 Cobre obter_movimentacoes_cofres e excluir_movimentacao_cofre sem Sort.
CREATE INDEX IF NOT EXISTS idx_cofres_mov_user_cofre_data
    ON public.cofres_movimentacoes (user_id, cofre_id, data DESC, criado_em DESC);

-- =============================================================================
-- 7. public.trabalho_fechamentos_diarios & public.trabalho_fontes
--    (Ambas hoje sem nenhum índice com user_id líder!)
-- =============================================================================

-- 7.1 trabalho_fechamentos_diarios teve 49 seq_scan e 0 idx_scan em produção.
-- Cobre _buscar_manutencao_km, registrar_fechamento_dia e RLS.
CREATE INDEX IF NOT EXISTS idx_trab_fech_user_perfil_data
    ON public.trabalho_fechamentos_diarios (user_id, perfil_trabalho_id, data_trabalho DESC);

-- 7.2 Cobre listar_fontes_trabalho e listar_fontes_trabalho_lote (.in_(perfil_trabalho_id)).
CREATE INDEX IF NOT EXISTS idx_trab_fontes_user_perfil_ativo
    ON public.trabalho_fontes (user_id, perfil_trabalho_id, ativo, ordem);

-- =============================================================================
-- 8. Tabelas Legadas (COALESCE(user_id, perfil_id)) & Auxiliares
-- =============================================================================

-- 8.1 public.contas — cobre RLS e listar_contas (ativo = true ORDER BY nome).
CREATE INDEX IF NOT EXISTS idx_contas_owner_ativo_nome
    ON public.contas (COALESCE(user_id, perfil_id), ativo, nome);

-- 8.2 public.categorias (1.225 seq_scan em produção) — cobre RLS e listar_categorias.
CREATE INDEX IF NOT EXISTS idx_categorias_owner_ativo_nome
    ON public.categorias (COALESCE(user_id, perfil_id), ativo, nome);

-- 8.3 public.transacoes_recorrentes — lookup de provisões por DemBox (obter_cronograma_divida).
CREATE INDEX IF NOT EXISTS idx_recorrentes_user_caixinha
    ON public.transacoes_recorrentes (user_id, caixinha_id, ativo)
    WHERE caixinha_id IS NOT NULL;

-- =============================================================================
-- 9. Guarda Condicional para public.ondas_config_mensal (Migration 052 futura)
-- =============================================================================
DO $$
BEGIN
    IF to_regclass('public.ondas_config_mensal') IS NOT NULL THEN
        EXECUTE '
            CREATE INDEX IF NOT EXISTS idx_ondas_config_user_ano_mes
                ON public.ondas_config_mensal (user_id, ano DESC, mes DESC)
        ';
    END IF;
END $$;

-- =============================================================================
-- 10. [SOMENTE REVISÃO HUMANA — ZERO DROP AUTOMÁTICO]
--     Índices Redundantes / Duplicados Detectados em Produção via MCP Read-Only
-- =============================================================================
-- A inspeção de `pg_indexes` + `pg_stat_user_indexes` em produção identificou
-- índices redundantes (duplicatas exatas ou prefixos já cobertos por índices
-- compostos/únicos maiores) que consomem espaço e tornam INSERT/UPDATE mais lentos.
--
-- Revise com calma antes de remover manualmente (fora de transação com CONCURRENTLY):
--
-- 1) public.alertas_dispensados: duplicata exata de uq_alertas_dispensados_user_chave (user_id, chave_ciclo)
-- -- DROP INDEX CONCURRENTLY IF EXISTS public.idx_alertas_dispensados_user;
--
-- 2) public.config_caixa_livre_mensal: redundante com uq_caixa_livre_user_periodo (user_id, ano, mes)
-- -- DROP INDEX CONCURRENTLY IF EXISTS public.idx_config_caixa_livre_lookup;
--
-- 3) public.lancamentos: sobreposição entre unique_user_external_id (240 kB) e
--    idx_lancamentos_external_id (216 kB, parcial WHERE external_id IS NOT NULL)
--    ATENÇÃO: manter `unique_user_external_id` pois `ON CONFLICT (user_id, external_id)`
--    do upsert CSV precisa do índice único não-parcial; avaliar remoção apenas do parcial:
-- -- DROP INDEX CONCURRENTLY IF EXISTS public.idx_lancamentos_external_id;
--
-- 4) public.lancamentos: sobreposição entre idx_lancamentos_rec_data_unq (recorrente_id, data)
--    e idx_lancamentos_rec_data (parcial WHERE recorrente_id IS NOT NULL).
--    ATENÇÃO: manter `idx_lancamentos_rec_data` (exigido por ON CONFLICT (recorrente_id, data)
--    WHERE (recorrente_id IS NOT NULL) em criar_lancamento_com_recorrencia,
--    gerar_lancamentos_recorrentes e fn_recalcular_provisoes_divida) e remover apenas o não-parcial:
-- -- DROP INDEX CONCURRENTLY IF EXISTS public.idx_lancamentos_rec_data_unq;
--
-- 5) public.lancamentos: prefixo coberto por idx_lancamentos_user_data (user_id, data DESC)
-- -- DROP INDEX CONCURRENTLY IF EXISTS public.idx_lancamentos_user_id;
--
-- 6) public.lancamentos: prefixo coberto por idx_lancamentos_dashboard (perfil_id, tipo, data)
-- -- DROP INDEX CONCURRENTLY IF EXISTS public.idx_lancamentos_perfil_id;
--
-- 7) public.faturas: prefixo coberto por faturas_cartao_id_mes_ano_key (cartao_id, mes, ano)
-- -- DROP INDEX CONCURRENTLY IF EXISTS public.idx_faturas_cartao;
--
-- 8) public.cartoes: prefixo coberto por idx_cartoes_ativo (user_id, ativo)
-- -- DROP INDEX CONCURRENTLY IF EXISTS public.idx_cartoes_user_id;
--
-- 9) public.potes: prefixo coberto por uq_potes_user_posicao (user_id, posicao)
-- -- DROP INDEX CONCURRENTLY IF EXISTS public.idx_potes_user;
--
-- 10) public.potes_mensais: redundante com uq_potes_mensais_user_periodo_pos (user_id, ano, mes, posicao)
-- -- DROP INDEX CONCURRENTLY IF EXISTS public.idx_potes_mensais_lookup;
--
-- 11) public.transacoes_recorrentes: prefixo coberto por idx_recorrentes_ativo (user_id, ativo)
-- -- DROP INDEX CONCURRENTLY IF EXISTS public.idx_recorrentes_user;
--
-- 12) public.trabalho_fechamentos_diarios: redundante com UNIQUE (perfil_trabalho_id, data_trabalho)
-- -- DROP INDEX CONCURRENTLY IF EXISTS public.ix_trabalho_fechamentos_perfil_data;
--
-- 13) [MANUTENÇÃO DE BLOAT] public.faturas tem apenas ~86 linhas vivas, porém
--     ocupa 8.056 kB (7.152 kB só de índices — ~83 kB por linha!) devido a
--     recálculos repetidos por trigger. Recomenda-se rodar fora de transação:
-- -- REINDEX TABLE CONCURRENTLY public.faturas;
-- -- VACUUM (ANALYZE) public.faturas;
-- -- ANALYZE public.lancamentos;
