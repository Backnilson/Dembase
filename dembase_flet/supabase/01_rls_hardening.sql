-- =============================================================================
-- DemBase v3 — Hardening Completo de Segurança no Banco (RLS, Views, RPCs & Storage)
-- Arquivo: dembase_flet/supabase/01_rls_hardening.sql
-- =============================================================================
-- ATENÇÃO — SCRIPT PARA REVISÃO HUMANA ANTES DA EXECUÇÃO EM PRODUÇÃO!
-- Este script NÃO foi aplicado automaticamente no banco Supabase de produção.
--
-- ORIGEM DA AUDITORIA:
--   Auditoria realizada sobre 100% das 61 migrations (001 a 055), o schema
--   legado (schema_v2.sql), 100% do código-fonte Python em `dembase_flet/`
--   (services/, core/, views/) e pré-check READ-ONLY sobre o estado REAL do
--   banco Supabase de produção (`ieljnrkxxopqzpnlodfk`) em 2026-12-23
--   (27/28 tabelas ativas em `public`, 101 funções vivas, 0 funções de extensão
--   em `public`).
--
-- PRÉ-REQUISITOS & MIGRATIONS PENDENTES:
--   * Migrations 001..051, 053 e 054 aplicadas no projeto Supabase.
--   * Migrations `052` (`ondas_config_mensal` / `caixinhas_teto.origem_sistema`)
--     e `055` (`Ajuste de Saldo` nos 6 potes) ficaram pendentes para revisão
--     posterior: a Seção 5.28 usa guarda dinâmica `to_regclass(...)` e ativará
--     automaticamente ao re-executar este script após aplicar a Migration 052.
--   * PostgreSQL 15+ (padrão Supabase, necessário para `security_invoker = true`).
--
-- GARANTIAS DESTE SCRIPT:
--   1. 100% IDEMPOTENTE: pode ser re-executado quantas vezes forem necessárias
--      sem erros (`DO $$`, `DROP POLICY IF EXISTS`, `CREATE OR REPLACE`,
--      `ALTER TABLE/VIEW/FUNCTION`, patch cirúrgico idempotente em RPCs vivas).
--   2. ZERO COMANDOS DESTRUTIVOS DE DADOS OU SCHEMA: nenhum `DROP TABLE`,
--      `DELETE`, `TRUNCATE` ou `DROP FUNCTION` é executado.
--   3. PRESERVA 100% O COMPORTAMENTO REAL `Casa` vs. `Pessoal`:
--      No DemBase, `auth.users.id` (`auth.uid()`) é a fronteira de isolamento
--      entre contas/famílias (espelhada em `user_id`, em `perfis.id` e, nas
--      4 tabelas legadas, também em `perfil_id`). Dentro de UMA conta logada,
--      os perfis familiares `Casa` vs. `Pessoal` operam via `public.membros`,
--      `public.visao_ativa` e `public.fn_membro_visivel(membro_id)` — tudo
--      preservado integralmente!
--   4. RESPEITA A REGRA DE ASSINATURA CANÔNICA ÚNICA DE `get_potes_resumo`:
--      `public.get_potes_resumo(date, date, numeric DEFAULT 1150.00) RETURNS jsonb`
--      Nenhuma sobrecarga é criada (prevenindo HTTP 300 / PGRST203).
--
-- =============================================================================
-- PASSO A PASSO PARA EXECUTAR NO SQL EDITOR DO SUPABASE
-- =============================================================================
--   1. (Recomendado) No painel do Supabase, acesse:
--      Database -> Backups e confirme que há backup/PITR recente antes de rodar.
--   2. Acesse: SQL Editor -> New query.
--   3. Cole o conteúdo integral deste arquivo (`01_rls_hardening.sql`) e faça
--      uma revisão visual rápida dos blocos (Seções 1 a 9).
--   4. Clique em "Run". As Seções 1 a 8 executam atomicamente dentro de
--      `BEGIN; ... COMMIT;` (se qualquer erro ocorrer, NADA é parcialmente
--      alterado). Ao final, `NOTIFY pgrst, 'reload schema';` recarrega o cache
--      do PostgREST automaticamente.
--   5. Em seguida, confira os resultados da SEÇÃO 9 (Bloco de Verificação Final)
--      exibidos logo abaixo do COMMIT:
--        * Check 9.A (Tabelas em `public` com rowsecurity = false):  esperado 0 linhas
--        * Check 9.B (Tabelas em `public` sem policies / permissivas): esperado 0 linhas
--        * Check 9.C (Views em `public` sem security_invoker = true):  esperado 0 linhas
--        * Check 9.D (Functions SECURITY DEFINER sem search_path fixo): esperado 0 linhas
--        * Check 9.E (Functions em `public` executáveis por anon/PUBLIC): esperado 0 linhas
--        * Check 9.F (Sobrecargas / PGRST203 + padrão vulnerável residual):
--                    `get_potes_resumo` deve listar exatamente 1 assinatura;
--                    padrões vulneráveis residuais deve retornar 0 linhas.
--   6. Valide no app (smoke test):
--        * Login normal + Dashboard + 6 Potes + Calendário + Relatórios;
--        * Alternar visão `Casa` <-> `Pessoal` (membros familiares);
--        * Criar/editar/excluir lançamento, conta, cartão e movimentação DemBox;
--        * No painel Supabase, abrir Advisors -> Security Advisor e conferir
--          que os alertas de RLS / Search Path / Security Definer foram zerados.
-- =============================================================================

BEGIN;

-- =============================================================================
-- SEÇÃO 1 — ISOLAMENTO DE SCHEMAS INTERNOS & PRIVILÉGIO MÍNIMO PARA `anon`
-- =============================================================================
-- O DemBase NÃO possui dados públicos legíveis sem autenticação: toda a tela
-- de login comunica-se exclusivamente com GoTrue (`auth.*`), nunca com `public.*`.
-- Portanto, o papel `anon` não deve ter acesso a tabelas, sequências ou RPCs.

-- 1.1 Bloqueia completamente o schema interno de backup `bkp_faxina` (se existir)
DO $$
DECLARE
    v_tbl RECORD;
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.schemata WHERE schema_name = 'bkp_faxina'
    ) THEN
        REVOKE ALL ON SCHEMA bkp_faxina FROM PUBLIC, anon, authenticated;
        REVOKE ALL ON ALL TABLES IN SCHEMA bkp_faxina FROM PUBLIC, anon, authenticated;
        REVOKE ALL ON ALL SEQUENCES IN SCHEMA bkp_faxina FROM PUBLIC, anon, authenticated;
        REVOKE ALL ON ALL FUNCTIONS IN SCHEMA bkp_faxina FROM PUBLIC, anon, authenticated;

        FOR v_tbl IN
            SELECT tablename
              FROM pg_tables
             WHERE schemaname = 'bkp_faxina'
        LOOP
            EXECUTE format('ALTER TABLE bkp_faxina.%I ENABLE ROW LEVEL SECURITY;', v_tbl.tablename);
        END LOOP;
    END IF;
END $$;

-- 1.2 Revoga acesso direto de `anon` sobre todas as tabelas e sequências de `public`
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon;

-- Garante que futuras tabelas/funções criadas no schema `public` não nasçam expostas a `anon`
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM PUBLIC, anon;

-- 1.3 Mantém proteção contábil das tabelas gerenciadas exclusivamente por RPCs
--     atômicas (`salvar_potes`, `salvar_potes_mes`, `registrar_distribuicao_receita`):
--     o cliente `authenticated` tem somente SELECT direto (escrita apenas via RPC).
DO $$
DECLARE
    v_ro_tbl TEXT;
BEGIN
    FOREACH v_ro_tbl IN ARRAY ARRAY['potes', 'potes_mensais', 'distribuicoes_receita'] LOOP
        IF EXISTS (
            SELECT 1 FROM information_schema.tables
             WHERE table_schema = 'public'
               AND table_name = v_ro_tbl
               AND table_type = 'BASE TABLE'
        ) THEN
            EXECUTE format('REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.%I FROM PUBLIC, anon, authenticated;', v_ro_tbl);
            EXECUTE format('GRANT SELECT ON public.%I TO authenticated;', v_ro_tbl);
        END IF;
    END LOOP;
END $$;


-- =============================================================================
-- SEÇÃO 2 — FUNÇÕES AUXILIARES DE OWNERSHIP PARA RLS (ANTI-RECURSÃO 42P17)
-- =============================================================================
-- No PostgreSQL, uma policy em `public.lancamentos` não pode executar
-- `SELECT ... FROM public.lancamentos` diretamente dentro do `WITH CHECK` sem
-- disparar `ERROR 42P17: infinite recursion detected in policy for relation`.
-- As duas funções `STABLE SECURITY DEFINER SET search_path = public` abaixo
-- resolvem com segurança e zero vazamento (zero-knowledge) os auto-vínculos de
-- `lancamentos` (`lancamento_pai_id`, `provisao_origem_id`, `emprestimo_origem_id`),
-- o ciclo `faturas <-> lancamentos` e o array `visao_ativa.membro_ids`.

CREATE OR REPLACE FUNCTION public.fn_rls_dono_lancamento(p_lancamento_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT CASE
        WHEN p_lancamento_id IS NULL THEN TRUE
        WHEN auth.uid() IS NULL THEN FALSE
        ELSE EXISTS (
            SELECT 1
              FROM public.lancamentos l
             WHERE l.id = p_lancamento_id
               AND COALESCE(l.user_id, l.perfil_id) = auth.uid()
               AND (l.user_id IS NULL OR l.user_id = auth.uid())
               AND (l.perfil_id IS NULL OR l.perfil_id = auth.uid())
        )
    END;
$$;

COMMENT ON FUNCTION public.fn_rls_dono_lancamento(UUID) IS
    'Helper RLS zero-knowledge (anti-recursão 42P17): valida se um lancamento_id pertence estritamente a auth.uid().';

CREATE OR REPLACE FUNCTION public.fn_rls_membros_pertencem_usuario(p_membro_ids UUID[])
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT CASE
        WHEN auth.uid() IS NULL THEN FALSE
        WHEN p_membro_ids IS NULL OR cardinality(p_membro_ids) = 0 THEN TRUE
        ELSE NOT EXISTS (
            SELECT 1
              FROM unnest(p_membro_ids) AS mid
             WHERE mid IS NULL
                OR NOT EXISTS (
                    SELECT 1
                      FROM public.membros m
                     WHERE m.id = mid
                       AND m.user_id = auth.uid()
                )
        )
    END;
$$;

COMMENT ON FUNCTION public.fn_rls_membros_pertencem_usuario(UUID[]) IS
    'Helper RLS: valida que todos os UUIDs em visao_ativa.membro_ids pertencem a auth.uid() (NULL/vazio = modo Casa).';

REVOKE ALL ON FUNCTION public.fn_rls_dono_lancamento(UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.fn_rls_dono_lancamento(UUID) TO authenticated;

REVOKE ALL ON FUNCTION public.fn_rls_membros_pertencem_usuario(UUID[]) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.fn_rls_membros_pertencem_usuario(UUID[]) TO authenticated;


-- =============================================================================
-- SEÇÃO 3 — HABILITAÇÃO DE RLS (`ENABLE` + AVALIAÇÃO DE `FORCE ROW LEVEL SECURITY`)
-- =============================================================================
-- AVALIAÇÃO TÉCNICA SOBRE `FORCE ROW LEVEL SECURITY` NO SUPABASE:
--   * No Supabase, as tabelas em `public` pertencem à role `postgres`, e tanto
--     `postgres` quanto `service_role` possuem o atributo `BYPASSRLS`.
--   * Logo, `FORCE ROW LEVEL SECURITY` NÃO bloqueia triggers `SECURITY DEFINER`
--     pertencentes a `postgres` nem scripts administrativos com `service_role`,
--     mas adiciona uma camada real de defesa contra qualquer role dona de tabela
--     que NÃO tenha `BYPASSRLS`.
--   * Decisão de engenharia adotada neste script:
--       1. `ENABLE ROW LEVEL SECURITY` em 100% das 28 tabelas mapeadas (mais
--          rede de segurança automática para qualquer outra tabela em `public`).
--       2. `FORCE ROW LEVEL SECURITY` aplicado nas 22 tabelas financeiras e
--          operacionais que nunca são escritas por triggers de signup do GoTrue.
--       3. Nas 6 tabelas populadas por triggers `AFTER INSERT ON auth.users` /
--          `perfis` durante o cadastro (`perfis`, `contas`, `categorias`,
--          `destinos`, `potes`, `membros`), mantemos `ENABLE ROW LEVEL SECURITY`
--          (sem `FORCE`) como salvaguarda adicional caso um dia o owner da tabela
--          seja alterado para uma role sem `BYPASSRLS` (evitando quebrar o signup).

DO $$
DECLARE
    v_tbl TEXT;
    -- 6 tabelas com seed automático no fluxo de signup (`auth.users` -> `perfis` -> seed)
    v_tabelas_signup TEXT[] := ARRAY[
        'perfis',
        'contas',
        'categorias',
        'destinos',
        'potes',
        'membros'
    ];
    -- 22 tabelas financeiras/operacionais com ENABLE + FORCE ROW LEVEL SECURITY
    v_tabelas_force TEXT[] := ARRAY[
        'subcategorias',
        'lancamentos',
        'cartoes',
        'faturas',
        'transacoes_recorrentes',
        'objetivos',
        'potes_mensais',
        'distribuicoes_receita',
        'caixinhas_teto',
        'caixinhas_teto_movimentacoes',
        'dembox_fatura_movs',
        'config_caixa_livre_mensal',
        'cofres_investimento',
        'cofres_movimentacoes',
        'cofres_config',
        'visao_ativa',
        'lancamentos_inbox',
        'perfis_trabalho',
        'trabalho_fontes',
        'trabalho_fechamentos_diarios',
        'alertas_dispensados',
        'ondas_config_mensal'
    ];
    v_rec RECORD;
BEGIN
    FOREACH v_tbl IN ARRAY v_tabelas_signup LOOP
        IF EXISTS (
            SELECT 1 FROM information_schema.tables
             WHERE table_schema = 'public' AND table_name = v_tbl AND table_type = 'BASE TABLE'
        ) THEN
            EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', v_tbl);
            EXECUTE format('ALTER TABLE public.%I NO FORCE ROW LEVEL SECURITY;', v_tbl);
        END IF;
    END LOOP;

    FOREACH v_tbl IN ARRAY v_tabelas_force LOOP
        IF EXISTS (
            SELECT 1 FROM information_schema.tables
             WHERE table_schema = 'public' AND table_name = v_tbl AND table_type = 'BASE TABLE'
        ) THEN
            EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', v_tbl);
            EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY;', v_tbl);
        END IF;
    END LOOP;

    -- Rede de segurança: garante RLS habilitado em qualquer outra tabela ad-hoc de `public`
    FOR v_rec IN
        SELECT tablename
          FROM pg_tables
         WHERE schemaname = 'public'
           AND rowsecurity = FALSE
    LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', v_rec.tablename);
        RAISE NOTICE 'RLS habilitado preventivamente em tabela adicional: public.%', v_rec.tablename;
    END LOOP;
END $$;


-- =============================================================================
-- SEÇÃO 4 — LIMPEZA ATÔMICA E IDEMPOTENTE DE POLICIES LEGADAS / CONFLITUOSAS
-- =============================================================================
-- CRÍTICO NO POSTGRESQL: policies PERMISSIVE são combinadas com `OR`.
-- Se uma policy legada (ex.: "lancamentos_all", "cartoes_user_policy" ou
-- "Users can manage own transactions") permanecer ativa, ela anula as novas
-- checagens de ownership de chaves estrangeiras (anti-IDOR) no `WITH CHECK`.
-- Como estamos dentro de `BEGIN; ... COMMIT;`, a remoção e a recriação abaixo
-- ocorrem de forma 100% atômica (zero janela sem proteção).

DO $$
DECLARE
    v_pol RECORD;
    v_tabelas_gerenciadas TEXT[] := ARRAY[
        'perfis', 'membros', 'visao_ativa',
        'contas', 'categorias', 'subcategorias', 'destinos',
        'potes', 'potes_mensais', 'distribuicoes_receita', 'config_caixa_livre_mensal',
        'cartoes', 'faturas', 'objetivos',
        'caixinhas_teto', 'caixinhas_teto_movimentacoes', 'dembox_fatura_movs',
        'cofres_config', 'cofres_investimento', 'cofres_movimentacoes',
        'perfis_trabalho', 'trabalho_fontes', 'trabalho_fechamentos_diarios',
        'transacoes_recorrentes', 'lancamentos', 'lancamentos_inbox',
        'alertas_dispensados', 'ondas_config_mensal'
    ];
BEGIN
    FOR v_pol IN
        SELECT tablename, policyname
          FROM pg_policies
         WHERE schemaname = 'public'
           AND tablename = ANY (v_tabelas_gerenciadas)
    LOOP
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I;', v_pol.policyname, v_pol.tablename);
    END LOOP;
END $$;


-- =============================================================================
-- SEÇÃO 5 — POLICIES EXPLÍCITAS (SELECT / INSERT / UPDATE / DELETE) +
--           CHECAGEM DE OWNERSHIP REFERENCIAL EM TODAS AS 28 TABELAS
-- =============================================================================
-- Convenção adotada:
--   * Uso de `(SELECT auth.uid())` (initPlan) para máxima performance no planner.
--   * Restrição explícita `TO authenticated` (bloqueio total de `anon`).
--   * Policies separadas por comando (`SELECT`, `INSERT`, `UPDATE`, `DELETE`),
--     com `USING` + `WITH CHECK` explícitos em todos os `UPDATE`s.
--   * Nas 4 tabelas legadas com `user_id` e `perfil_id` (`contas`, `categorias`,
--     `destinos`, `lancamentos`), exigimos:
--       COALESCE(user_id, perfil_id) = (SELECT auth.uid())
--       AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
--       AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
--     Isso aceita os 3 formatos legítimos `(uid, uid)`, `(uid, NULL)`, `(NULL, uid)`
--     e bloqueia qualquer mistura maliciosa `(user_id=B, perfil_id=A)`.
--   * Em tabelas filhas, o `WITH CHECK` de `INSERT`/`UPDATE` valida que TODAS as
--     chaves estrangeiras não nulas pertencem ao mesmo `auth.uid()`, impedindo
--     injeção cross-tenant (ex.: Usuário B apontando `caixinha_id` ou `conta_id`
--     do Usuário A).

-- -----------------------------------------------------------------------------
-- 5.1 public.perfis (PK id = auth.users.id)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS perfis_select_own ON public.perfis;
CREATE POLICY perfis_select_own ON public.perfis
    FOR SELECT TO authenticated
    USING ((SELECT auth.uid()) = id);

DROP POLICY IF EXISTS perfis_insert_own ON public.perfis;
CREATE POLICY perfis_insert_own ON public.perfis
    FOR INSERT TO authenticated
    WITH CHECK ((SELECT auth.uid()) = id);

DROP POLICY IF EXISTS perfis_update_own ON public.perfis;
CREATE POLICY perfis_update_own ON public.perfis
    FOR UPDATE TO authenticated
    USING ((SELECT auth.uid()) = id)
    WITH CHECK ((SELECT auth.uid()) = id);

DROP POLICY IF EXISTS perfis_delete_own ON public.perfis;
CREATE POLICY perfis_delete_own ON public.perfis
    FOR DELETE TO authenticated
    USING ((SELECT auth.uid()) = id);

-- -----------------------------------------------------------------------------
-- 5.2 public.membros (perfis familiares Casa vs. Pessoal dentro da conta)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS membros_select_own ON public.membros;
CREATE POLICY membros_select_own ON public.membros
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS membros_insert_own ON public.membros;
CREATE POLICY membros_insert_own ON public.membros
    FOR INSERT TO authenticated
    WITH CHECK (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS membros_update_own ON public.membros;
CREATE POLICY membros_update_own ON public.membros
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS membros_delete_own ON public.membros;
CREATE POLICY membros_delete_own ON public.membros
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.3 public.visao_ativa (filtro ativo Casa [NULL] vs. Pessoal [membro_ids])
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS visao_ativa_select_own ON public.visao_ativa;
CREATE POLICY visao_ativa_select_own ON public.visao_ativa
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS visao_ativa_insert_own ON public.visao_ativa;
CREATE POLICY visao_ativa_insert_own ON public.visao_ativa
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND public.fn_rls_membros_pertencem_usuario(membro_ids)
    );

DROP POLICY IF EXISTS visao_ativa_update_own ON public.visao_ativa;
CREATE POLICY visao_ativa_update_own ON public.visao_ativa
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND public.fn_rls_membros_pertencem_usuario(membro_ids)
    );

DROP POLICY IF EXISTS visao_ativa_delete_own ON public.visao_ativa;
CREATE POLICY visao_ativa_delete_own ON public.visao_ativa
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.4 public.contas (legado user_id/perfil_id + FK membro_id)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS contas_select_own ON public.contas;
CREATE POLICY contas_select_own ON public.contas
    FOR SELECT TO authenticated
    USING (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    );

DROP POLICY IF EXISTS contas_insert_own ON public.contas;
CREATE POLICY contas_insert_own ON public.contas
    FOR INSERT TO authenticated
    WITH CHECK (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
        AND (
            membro_id IS NULL
            OR EXISTS (
                SELECT 1 FROM public.membros m
                 WHERE m.id = membro_id
                   AND m.user_id = (SELECT auth.uid())
            )
        )
    );

DROP POLICY IF EXISTS contas_update_own ON public.contas;
CREATE POLICY contas_update_own ON public.contas
    FOR UPDATE TO authenticated
    USING (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    )
    WITH CHECK (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
        AND (
            membro_id IS NULL
            OR EXISTS (
                SELECT 1 FROM public.membros m
                 WHERE m.id = membro_id
                   AND m.user_id = (SELECT auth.uid())
            )
        )
    );

DROP POLICY IF EXISTS contas_delete_own ON public.contas;
CREATE POLICY contas_delete_own ON public.contas
    FOR DELETE TO authenticated
    USING (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    );

-- -----------------------------------------------------------------------------
-- 5.5 public.categorias (legado user_id/perfil_id)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS categorias_select_own ON public.categorias;
CREATE POLICY categorias_select_own ON public.categorias
    FOR SELECT TO authenticated
    USING (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    );

DROP POLICY IF EXISTS categorias_insert_own ON public.categorias;
CREATE POLICY categorias_insert_own ON public.categorias
    FOR INSERT TO authenticated
    WITH CHECK (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    );

DROP POLICY IF EXISTS categorias_update_own ON public.categorias;
CREATE POLICY categorias_update_own ON public.categorias
    FOR UPDATE TO authenticated
    USING (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    )
    WITH CHECK (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    );

DROP POLICY IF EXISTS categorias_delete_own ON public.categorias;
CREATE POLICY categorias_delete_own ON public.categorias
    FOR DELETE TO authenticated
    USING (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    );

-- -----------------------------------------------------------------------------
-- 5.6 public.subcategorias (FK categoria_id -> categorias do mesmo usuário)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS subcategorias_select_own ON public.subcategorias;
CREATE POLICY subcategorias_select_own ON public.subcategorias
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS subcategorias_insert_own ON public.subcategorias;
CREATE POLICY subcategorias_insert_own ON public.subcategorias
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (
            SELECT 1 FROM public.categorias c
             WHERE c.id = categoria_id
               AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())
               AND (c.user_id IS NULL OR c.user_id = (SELECT auth.uid()))
               AND (c.perfil_id IS NULL OR c.perfil_id = (SELECT auth.uid()))
        )
    );

DROP POLICY IF EXISTS subcategorias_update_own ON public.subcategorias;
CREATE POLICY subcategorias_update_own ON public.subcategorias
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (
            SELECT 1 FROM public.categorias c
             WHERE c.id = categoria_id
               AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())
               AND (c.user_id IS NULL OR c.user_id = (SELECT auth.uid()))
               AND (c.perfil_id IS NULL OR c.perfil_id = (SELECT auth.uid()))
        )
    );

DROP POLICY IF EXISTS subcategorias_delete_own ON public.subcategorias;
CREATE POLICY subcategorias_delete_own ON public.subcategorias
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.7 public.destinos (legado user_id/perfil_id)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS destinos_select_own ON public.destinos;
CREATE POLICY destinos_select_own ON public.destinos
    FOR SELECT TO authenticated
    USING (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    );

DROP POLICY IF EXISTS destinos_insert_own ON public.destinos;
CREATE POLICY destinos_insert_own ON public.destinos
    FOR INSERT TO authenticated
    WITH CHECK (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    );

DROP POLICY IF EXISTS destinos_update_own ON public.destinos;
CREATE POLICY destinos_update_own ON public.destinos
    FOR UPDATE TO authenticated
    USING (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    )
    WITH CHECK (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    );

DROP POLICY IF EXISTS destinos_delete_own ON public.destinos;
CREATE POLICY destinos_delete_own ON public.destinos
    FOR DELETE TO authenticated
    USING (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    );

-- -----------------------------------------------------------------------------
-- 5.8 public.potes (SOMENTE LEITURA para authenticated; escrita via RPC atômica)
--     Sem policies de INSERT/UPDATE/DELETE -> negado por padrão pelo RLS + REVOKE.
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS potes_select_own ON public.potes;
CREATE POLICY potes_select_own ON public.potes
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.9 public.potes_mensais (SOMENTE LEITURA para authenticated; escrita via RPC)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS potes_mensais_select_own ON public.potes_mensais;
CREATE POLICY potes_mensais_select_own ON public.potes_mensais
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.10 public.distribuicoes_receita (SOMENTE LEITURA para authenticated; escrita via RPC)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS distribuicoes_receita_select_own ON public.distribuicoes_receita;
CREATE POLICY distribuicoes_receita_select_own ON public.distribuicoes_receita
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.11 public.config_caixa_livre_mensal
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS config_caixa_livre_mensal_select_own ON public.config_caixa_livre_mensal;
CREATE POLICY config_caixa_livre_mensal_select_own ON public.config_caixa_livre_mensal
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS config_caixa_livre_mensal_insert_own ON public.config_caixa_livre_mensal;
CREATE POLICY config_caixa_livre_mensal_insert_own ON public.config_caixa_livre_mensal
    FOR INSERT TO authenticated
    WITH CHECK (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS config_caixa_livre_mensal_update_own ON public.config_caixa_livre_mensal;
CREATE POLICY config_caixa_livre_mensal_update_own ON public.config_caixa_livre_mensal
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS config_caixa_livre_mensal_delete_own ON public.config_caixa_livre_mensal;
CREATE POLICY config_caixa_livre_mensal_delete_own ON public.config_caixa_livre_mensal
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.12 public.cartoes (FKs: conta_id, conta_debito_id, membro_id)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS cartoes_select_own ON public.cartoes;
CREATE POLICY cartoes_select_own ON public.cartoes
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS cartoes_insert_own ON public.cartoes;
CREATE POLICY cartoes_insert_own ON public.cartoes
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND (
            conta_id IS NULL
            OR EXISTS (
                SELECT 1 FROM public.contas c
                 WHERE c.id = conta_id
                   AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())
            )
        )
        AND (
            conta_debito_id IS NULL
            OR EXISTS (
                SELECT 1 FROM public.contas c
                 WHERE c.id = conta_debito_id
                   AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())
            )
        )
        AND (
            membro_id IS NULL
            OR EXISTS (
                SELECT 1 FROM public.membros m
                 WHERE m.id = membro_id
                   AND m.user_id = (SELECT auth.uid())
            )
        )
    );

DROP POLICY IF EXISTS cartoes_update_own ON public.cartoes;
CREATE POLICY cartoes_update_own ON public.cartoes
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND (
            conta_id IS NULL
            OR EXISTS (
                SELECT 1 FROM public.contas c
                 WHERE c.id = conta_id
                   AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())
            )
        )
        AND (
            conta_debito_id IS NULL
            OR EXISTS (
                SELECT 1 FROM public.contas c
                 WHERE c.id = conta_debito_id
                   AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())
            )
        )
        AND (
            membro_id IS NULL
            OR EXISTS (
                SELECT 1 FROM public.membros m
                 WHERE m.id = membro_id
                   AND m.user_id = (SELECT auth.uid())
            )
        )
    );

DROP POLICY IF EXISTS cartoes_delete_own ON public.cartoes;
CREATE POLICY cartoes_delete_own ON public.cartoes
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.13 public.faturas (FKs: cartao_id, conta_pagamento_id, pagamento_lancamento_id)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS faturas_select_own ON public.faturas;
CREATE POLICY faturas_select_own ON public.faturas
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS faturas_insert_own ON public.faturas;
CREATE POLICY faturas_insert_own ON public.faturas
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (
            SELECT 1 FROM public.cartoes ct
             WHERE ct.id = cartao_id
               AND ct.user_id = (SELECT auth.uid())
        )
        AND (
            conta_pagamento_id IS NULL
            OR EXISTS (
                SELECT 1 FROM public.contas c
                 WHERE c.id = conta_pagamento_id
                   AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())
            )
        )
        AND public.fn_rls_dono_lancamento(pagamento_lancamento_id)
    );

DROP POLICY IF EXISTS faturas_update_own ON public.faturas;
CREATE POLICY faturas_update_own ON public.faturas
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (
            SELECT 1 FROM public.cartoes ct
             WHERE ct.id = cartao_id
               AND ct.user_id = (SELECT auth.uid())
        )
        AND (
            conta_pagamento_id IS NULL
            OR EXISTS (
                SELECT 1 FROM public.contas c
                 WHERE c.id = conta_pagamento_id
                   AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())
            )
        )
        AND public.fn_rls_dono_lancamento(pagamento_lancamento_id)
    );

DROP POLICY IF EXISTS faturas_delete_own ON public.faturas;
CREATE POLICY faturas_delete_own ON public.faturas
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.14 public.objetivos (FK: conta_id)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS objetivos_select_own ON public.objetivos;
CREATE POLICY objetivos_select_own ON public.objetivos
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS objetivos_insert_own ON public.objetivos;
CREATE POLICY objetivos_insert_own ON public.objetivos
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND (
            conta_id IS NULL
            OR EXISTS (
                SELECT 1 FROM public.contas c
                 WHERE c.id = conta_id
                   AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())
            )
        )
    );

DROP POLICY IF EXISTS objetivos_update_own ON public.objetivos;
CREATE POLICY objetivos_update_own ON public.objetivos
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND (
            conta_id IS NULL
            OR EXISTS (
                SELECT 1 FROM public.contas c
                 WHERE c.id = conta_id
                   AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())
            )
        )
    );

DROP POLICY IF EXISTS objetivos_delete_own ON public.objetivos;
CREATE POLICY objetivos_delete_own ON public.objetivos
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.15 public.caixinhas_teto (DemBoxes — 7 FKs validadas!)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS caixinhas_teto_select_own ON public.caixinhas_teto;
CREATE POLICY caixinhas_teto_select_own ON public.caixinhas_teto
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS caixinhas_teto_insert_own ON public.caixinhas_teto;
CREATE POLICY caixinhas_teto_insert_own ON public.caixinhas_teto
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND (categoria_id IS NULL OR EXISTS (SELECT 1 FROM public.categorias c WHERE c.id = categoria_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND (subcategoria_id IS NULL OR EXISTS (SELECT 1 FROM public.subcategorias s WHERE s.id = subcategoria_id AND s.user_id = (SELECT auth.uid())))
        AND (pote_id IS NULL OR EXISTS (SELECT 1 FROM public.potes p WHERE p.id = pote_id AND p.user_id = (SELECT auth.uid())))
        AND (conta_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND (conta_destino_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_destino_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND (cartao_id IS NULL OR EXISTS (SELECT 1 FROM public.cartoes ct WHERE ct.id = cartao_id AND ct.user_id = (SELECT auth.uid())))
        AND (membro_id IS NULL OR EXISTS (SELECT 1 FROM public.membros m WHERE m.id = membro_id AND m.user_id = (SELECT auth.uid())))
    );

DROP POLICY IF EXISTS caixinhas_teto_update_own ON public.caixinhas_teto;
CREATE POLICY caixinhas_teto_update_own ON public.caixinhas_teto
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND (categoria_id IS NULL OR EXISTS (SELECT 1 FROM public.categorias c WHERE c.id = categoria_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND (subcategoria_id IS NULL OR EXISTS (SELECT 1 FROM public.subcategorias s WHERE s.id = subcategoria_id AND s.user_id = (SELECT auth.uid())))
        AND (pote_id IS NULL OR EXISTS (SELECT 1 FROM public.potes p WHERE p.id = pote_id AND p.user_id = (SELECT auth.uid())))
        AND (conta_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND (conta_destino_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_destino_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND (cartao_id IS NULL OR EXISTS (SELECT 1 FROM public.cartoes ct WHERE ct.id = cartao_id AND ct.user_id = (SELECT auth.uid())))
        AND (membro_id IS NULL OR EXISTS (SELECT 1 FROM public.membros m WHERE m.id = membro_id AND m.user_id = (SELECT auth.uid())))
    );

DROP POLICY IF EXISTS caixinhas_teto_delete_own ON public.caixinhas_teto;
CREATE POLICY caixinhas_teto_delete_own ON public.caixinhas_teto
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.16 public.caixinhas_teto_movimentacoes (CRÍTICO: valida caixinha_id + lancamento_id!)
--      Impede que Usuário B insira movimentação apontando para DemBox do Usuário A.
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS caixinhas_teto_movs_select_own ON public.caixinhas_teto_movimentacoes;
CREATE POLICY caixinhas_teto_movs_select_own ON public.caixinhas_teto_movimentacoes
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS caixinhas_teto_movs_insert_own ON public.caixinhas_teto_movimentacoes;
CREATE POLICY caixinhas_teto_movs_insert_own ON public.caixinhas_teto_movimentacoes
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (
            SELECT 1 FROM public.caixinhas_teto cx
             WHERE cx.id = caixinha_id
               AND cx.user_id = (SELECT auth.uid())
        )
        AND public.fn_rls_dono_lancamento(lancamento_id)
    );

DROP POLICY IF EXISTS caixinhas_teto_movs_update_own ON public.caixinhas_teto_movimentacoes;
CREATE POLICY caixinhas_teto_movs_update_own ON public.caixinhas_teto_movimentacoes
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (
            SELECT 1 FROM public.caixinhas_teto cx
             WHERE cx.id = caixinha_id
               AND cx.user_id = (SELECT auth.uid())
        )
        AND public.fn_rls_dono_lancamento(lancamento_id)
    );

DROP POLICY IF EXISTS caixinhas_teto_movs_delete_own ON public.caixinhas_teto_movimentacoes;
CREATE POLICY caixinhas_teto_movs_delete_own ON public.caixinhas_teto_movimentacoes
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.17 public.dembox_fatura_movs (CRÍTICO: valida caixinha_id, membro_id, fatura_id, conta_id, lancamento_id)
--      Impede contaminação do saldo calculado por `fn_dembox_fatura_saldo`.
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS dembox_fatura_movs_select_own ON public.dembox_fatura_movs;
CREATE POLICY dembox_fatura_movs_select_own ON public.dembox_fatura_movs
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS dembox_fatura_movs_insert_own ON public.dembox_fatura_movs;
CREATE POLICY dembox_fatura_movs_insert_own ON public.dembox_fatura_movs
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (SELECT 1 FROM public.caixinhas_teto cx WHERE cx.id = caixinha_id AND cx.user_id = (SELECT auth.uid()))
        AND (membro_id IS NULL OR EXISTS (SELECT 1 FROM public.membros m WHERE m.id = membro_id AND m.user_id = (SELECT auth.uid())))
        AND (fatura_id IS NULL OR EXISTS (SELECT 1 FROM public.faturas f WHERE f.id = fatura_id AND f.user_id = (SELECT auth.uid())))
        AND (conta_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND public.fn_rls_dono_lancamento(lancamento_id)
    );

DROP POLICY IF EXISTS dembox_fatura_movs_update_own ON public.dembox_fatura_movs;
CREATE POLICY dembox_fatura_movs_update_own ON public.dembox_fatura_movs
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (SELECT 1 FROM public.caixinhas_teto cx WHERE cx.id = caixinha_id AND cx.user_id = (SELECT auth.uid()))
        AND (membro_id IS NULL OR EXISTS (SELECT 1 FROM public.membros m WHERE m.id = membro_id AND m.user_id = (SELECT auth.uid())))
        AND (fatura_id IS NULL OR EXISTS (SELECT 1 FROM public.faturas f WHERE f.id = fatura_id AND f.user_id = (SELECT auth.uid())))
        AND (conta_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND public.fn_rls_dono_lancamento(lancamento_id)
    );

DROP POLICY IF EXISTS dembox_fatura_movs_delete_own ON public.dembox_fatura_movs;
CREATE POLICY dembox_fatura_movs_delete_own ON public.dembox_fatura_movs
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.18 public.cofres_config
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS cofres_config_select_own ON public.cofres_config;
CREATE POLICY cofres_config_select_own ON public.cofres_config
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS cofres_config_insert_own ON public.cofres_config;
CREATE POLICY cofres_config_insert_own ON public.cofres_config
    FOR INSERT TO authenticated
    WITH CHECK (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS cofres_config_update_own ON public.cofres_config;
CREATE POLICY cofres_config_update_own ON public.cofres_config
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS cofres_config_delete_own ON public.cofres_config;
CREATE POLICY cofres_config_delete_own ON public.cofres_config
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.19 public.cofres_investimento
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS cofres_investimento_select_own ON public.cofres_investimento;
CREATE POLICY cofres_investimento_select_own ON public.cofres_investimento
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS cofres_investimento_insert_own ON public.cofres_investimento;
CREATE POLICY cofres_investimento_insert_own ON public.cofres_investimento
    FOR INSERT TO authenticated
    WITH CHECK (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS cofres_investimento_update_own ON public.cofres_investimento;
CREATE POLICY cofres_investimento_update_own ON public.cofres_investimento
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS cofres_investimento_delete_own ON public.cofres_investimento;
CREATE POLICY cofres_investimento_delete_own ON public.cofres_investimento
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.20 public.cofres_movimentacoes (FKs: cofre_id, conta_origem_id, lancamento_id)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS cofres_movimentacoes_select_own ON public.cofres_movimentacoes;
CREATE POLICY cofres_movimentacoes_select_own ON public.cofres_movimentacoes
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS cofres_movimentacoes_insert_own ON public.cofres_movimentacoes;
CREATE POLICY cofres_movimentacoes_insert_own ON public.cofres_movimentacoes
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (SELECT 1 FROM public.cofres_investimento ci WHERE ci.id = cofre_id AND ci.user_id = (SELECT auth.uid()))
        AND (conta_origem_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_origem_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND public.fn_rls_dono_lancamento(lancamento_id)
    );

DROP POLICY IF EXISTS cofres_movimentacoes_update_own ON public.cofres_movimentacoes;
CREATE POLICY cofres_movimentacoes_update_own ON public.cofres_movimentacoes
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (SELECT 1 FROM public.cofres_investimento ci WHERE ci.id = cofre_id AND ci.user_id = (SELECT auth.uid()))
        AND (conta_origem_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_origem_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND public.fn_rls_dono_lancamento(lancamento_id)
    );

DROP POLICY IF EXISTS cofres_movimentacoes_delete_own ON public.cofres_movimentacoes;
CREATE POLICY cofres_movimentacoes_delete_own ON public.cofres_movimentacoes
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.21 public.perfis_trabalho (FKs: membro_id, categoria_ancora_id, subcategoria_ancora_id, conta_padrao_id)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS perfis_trabalho_select_own ON public.perfis_trabalho;
CREATE POLICY perfis_trabalho_select_own ON public.perfis_trabalho
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS perfis_trabalho_insert_own ON public.perfis_trabalho;
CREATE POLICY perfis_trabalho_insert_own ON public.perfis_trabalho
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (SELECT 1 FROM public.membros m WHERE m.id = membro_id AND m.user_id = (SELECT auth.uid()))
        AND EXISTS (SELECT 1 FROM public.categorias c WHERE c.id = categoria_ancora_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid()))
        AND (subcategoria_ancora_id IS NULL OR EXISTS (SELECT 1 FROM public.subcategorias s WHERE s.id = subcategoria_ancora_id AND s.user_id = (SELECT auth.uid())))
        AND (conta_padrao_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_padrao_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
    );

DROP POLICY IF EXISTS perfis_trabalho_update_own ON public.perfis_trabalho;
CREATE POLICY perfis_trabalho_update_own ON public.perfis_trabalho
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (SELECT 1 FROM public.membros m WHERE m.id = membro_id AND m.user_id = (SELECT auth.uid()))
        AND EXISTS (SELECT 1 FROM public.categorias c WHERE c.id = categoria_ancora_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid()))
        AND (subcategoria_ancora_id IS NULL OR EXISTS (SELECT 1 FROM public.subcategorias s WHERE s.id = subcategoria_ancora_id AND s.user_id = (SELECT auth.uid())))
        AND (conta_padrao_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_padrao_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
    );

DROP POLICY IF EXISTS perfis_trabalho_delete_own ON public.perfis_trabalho;
CREATE POLICY perfis_trabalho_delete_own ON public.perfis_trabalho
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.22 public.trabalho_fontes (FKs: perfil_trabalho_id, conta_padrao_id)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS trabalho_fontes_select_own ON public.trabalho_fontes;
CREATE POLICY trabalho_fontes_select_own ON public.trabalho_fontes
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS trabalho_fontes_insert_own ON public.trabalho_fontes;
CREATE POLICY trabalho_fontes_insert_own ON public.trabalho_fontes
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (SELECT 1 FROM public.perfis_trabalho pt WHERE pt.id = perfil_trabalho_id AND pt.user_id = (SELECT auth.uid()))
        AND (conta_padrao_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_padrao_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
    );

DROP POLICY IF EXISTS trabalho_fontes_update_own ON public.trabalho_fontes;
CREATE POLICY trabalho_fontes_update_own ON public.trabalho_fontes
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (SELECT 1 FROM public.perfis_trabalho pt WHERE pt.id = perfil_trabalho_id AND pt.user_id = (SELECT auth.uid()))
        AND (conta_padrao_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_padrao_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
    );

DROP POLICY IF EXISTS trabalho_fontes_delete_own ON public.trabalho_fontes;
CREATE POLICY trabalho_fontes_delete_own ON public.trabalho_fontes
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.23 public.trabalho_fechamentos_diarios (FKs: perfil_trabalho_id, membro_id)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS trabalho_fechamentos_select_own ON public.trabalho_fechamentos_diarios;
CREATE POLICY trabalho_fechamentos_select_own ON public.trabalho_fechamentos_diarios
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS trabalho_fechamentos_insert_own ON public.trabalho_fechamentos_diarios;
CREATE POLICY trabalho_fechamentos_insert_own ON public.trabalho_fechamentos_diarios
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (SELECT 1 FROM public.perfis_trabalho pt WHERE pt.id = perfil_trabalho_id AND pt.user_id = (SELECT auth.uid()))
        AND EXISTS (SELECT 1 FROM public.membros m WHERE m.id = membro_id AND m.user_id = (SELECT auth.uid()))
    );

DROP POLICY IF EXISTS trabalho_fechamentos_update_own ON public.trabalho_fechamentos_diarios;
CREATE POLICY trabalho_fechamentos_update_own ON public.trabalho_fechamentos_diarios
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND EXISTS (SELECT 1 FROM public.perfis_trabalho pt WHERE pt.id = perfil_trabalho_id AND pt.user_id = (SELECT auth.uid()))
        AND EXISTS (SELECT 1 FROM public.membros m WHERE m.id = membro_id AND m.user_id = (SELECT auth.uid()))
    );

DROP POLICY IF EXISTS trabalho_fechamentos_delete_own ON public.trabalho_fechamentos_diarios;
CREATE POLICY trabalho_fechamentos_delete_own ON public.trabalho_fechamentos_diarios
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.24 public.transacoes_recorrentes (6 FKs validadas!)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS transacoes_recorrentes_select_own ON public.transacoes_recorrentes;
CREATE POLICY transacoes_recorrentes_select_own ON public.transacoes_recorrentes
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS transacoes_recorrentes_insert_own ON public.transacoes_recorrentes;
CREATE POLICY transacoes_recorrentes_insert_own ON public.transacoes_recorrentes
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND (conta_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND (cartao_id IS NULL OR EXISTS (SELECT 1 FROM public.cartoes ct WHERE ct.id = cartao_id AND ct.user_id = (SELECT auth.uid())))
        AND (categoria_id IS NULL OR EXISTS (SELECT 1 FROM public.categorias cat WHERE cat.id = categoria_id AND COALESCE(cat.user_id, cat.perfil_id) = (SELECT auth.uid())))
        AND (subcategoria_id IS NULL OR EXISTS (SELECT 1 FROM public.subcategorias s WHERE s.id = subcategoria_id AND s.user_id = (SELECT auth.uid())))
        AND (pote_id IS NULL OR EXISTS (SELECT 1 FROM public.potes p WHERE p.id = pote_id AND p.user_id = (SELECT auth.uid())))
        AND (caixinha_id IS NULL OR EXISTS (SELECT 1 FROM public.caixinhas_teto cx WHERE cx.id = caixinha_id AND cx.user_id = (SELECT auth.uid())))
    );

DROP POLICY IF EXISTS transacoes_recorrentes_update_own ON public.transacoes_recorrentes;
CREATE POLICY transacoes_recorrentes_update_own ON public.transacoes_recorrentes
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND (conta_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND (cartao_id IS NULL OR EXISTS (SELECT 1 FROM public.cartoes ct WHERE ct.id = cartao_id AND ct.user_id = (SELECT auth.uid())))
        AND (categoria_id IS NULL OR EXISTS (SELECT 1 FROM public.categorias cat WHERE cat.id = categoria_id AND COALESCE(cat.user_id, cat.perfil_id) = (SELECT auth.uid())))
        AND (subcategoria_id IS NULL OR EXISTS (SELECT 1 FROM public.subcategorias s WHERE s.id = subcategoria_id AND s.user_id = (SELECT auth.uid())))
        AND (pote_id IS NULL OR EXISTS (SELECT 1 FROM public.potes p WHERE p.id = pote_id AND p.user_id = (SELECT auth.uid())))
        AND (caixinha_id IS NULL OR EXISTS (SELECT 1 FROM public.caixinhas_teto cx WHERE cx.id = caixinha_id AND cx.user_id = (SELECT auth.uid())))
    );

DROP POLICY IF EXISTS transacoes_recorrentes_delete_own ON public.transacoes_recorrentes;
CREATE POLICY transacoes_recorrentes_delete_own ON public.transacoes_recorrentes
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.25 public.lancamentos (TABELA CENTRAL — 15 FKs validadas contra IDOR!)
--      Nota: `destino_id` aceita tanto `public.contas` (Transferência v3) quanto
--      `public.destinos` (registros legados), sempre estritamente do mesmo dono.
--      Auto-FKs (`lancamento_pai_id`, `provisao_origem_id`, `emprestimo_origem_id`)
--      usam `public.fn_rls_dono_lancamento(...)` para evitar recursão 42P17.
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS lancamentos_select_own ON public.lancamentos;
CREATE POLICY lancamentos_select_own ON public.lancamentos
    FOR SELECT TO authenticated
    USING (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    );

DROP POLICY IF EXISTS lancamentos_insert_own ON public.lancamentos;
CREATE POLICY lancamentos_insert_own ON public.lancamentos
    FOR INSERT TO authenticated
    WITH CHECK (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
        AND (conta_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND (
            destino_id IS NULL
            OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = destino_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid()))
            OR EXISTS (SELECT 1 FROM public.destinos d WHERE d.id = destino_id AND COALESCE(d.user_id, d.perfil_id) = (SELECT auth.uid()))
        )
        AND (cartao_id IS NULL OR EXISTS (SELECT 1 FROM public.cartoes ct WHERE ct.id = cartao_id AND ct.user_id = (SELECT auth.uid())))
        AND (fatura_id IS NULL OR EXISTS (SELECT 1 FROM public.faturas f WHERE f.id = fatura_id AND f.user_id = (SELECT auth.uid())))
        AND (categoria_id IS NULL OR EXISTS (SELECT 1 FROM public.categorias cat WHERE cat.id = categoria_id AND COALESCE(cat.user_id, cat.perfil_id) = (SELECT auth.uid())))
        AND (subcategoria_id IS NULL OR EXISTS (SELECT 1 FROM public.subcategorias s WHERE s.id = subcategoria_id AND s.user_id = (SELECT auth.uid())))
        AND (pote_id IS NULL OR EXISTS (SELECT 1 FROM public.potes p WHERE p.id = pote_id AND p.user_id = (SELECT auth.uid())))
        AND (caixinha_id IS NULL OR EXISTS (SELECT 1 FROM public.caixinhas_teto cx WHERE cx.id = caixinha_id AND cx.user_id = (SELECT auth.uid())))
        AND (membro_id IS NULL OR EXISTS (SELECT 1 FROM public.membros m WHERE m.id = membro_id AND m.user_id = (SELECT auth.uid())))
        AND (recorrente_id IS NULL OR EXISTS (SELECT 1 FROM public.transacoes_recorrentes tr WHERE tr.id = recorrente_id AND tr.user_id = (SELECT auth.uid())))
        AND (perfil_trabalho_id IS NULL OR EXISTS (SELECT 1 FROM public.perfis_trabalho pt WHERE pt.id = perfil_trabalho_id AND pt.user_id = (SELECT auth.uid())))
        AND (fonte_trabalho_id IS NULL OR EXISTS (SELECT 1 FROM public.trabalho_fontes tf WHERE tf.id = fonte_trabalho_id AND tf.user_id = (SELECT auth.uid())))
        AND public.fn_rls_dono_lancamento(lancamento_pai_id)
        AND public.fn_rls_dono_lancamento(provisao_origem_id)
        AND public.fn_rls_dono_lancamento(emprestimo_origem_id)
    );

DROP POLICY IF EXISTS lancamentos_update_own ON public.lancamentos;
CREATE POLICY lancamentos_update_own ON public.lancamentos
    FOR UPDATE TO authenticated
    USING (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    )
    WITH CHECK (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
        AND (conta_id IS NULL OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = conta_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid())))
        AND (
            destino_id IS NULL
            OR EXISTS (SELECT 1 FROM public.contas c WHERE c.id = destino_id AND COALESCE(c.user_id, c.perfil_id) = (SELECT auth.uid()))
            OR EXISTS (SELECT 1 FROM public.destinos d WHERE d.id = destino_id AND COALESCE(d.user_id, d.perfil_id) = (SELECT auth.uid()))
        )
        AND (cartao_id IS NULL OR EXISTS (SELECT 1 FROM public.cartoes ct WHERE ct.id = cartao_id AND ct.user_id = (SELECT auth.uid())))
        AND (fatura_id IS NULL OR EXISTS (SELECT 1 FROM public.faturas f WHERE f.id = fatura_id AND f.user_id = (SELECT auth.uid())))
        AND (categoria_id IS NULL OR EXISTS (SELECT 1 FROM public.categorias cat WHERE cat.id = categoria_id AND COALESCE(cat.user_id, cat.perfil_id) = (SELECT auth.uid())))
        AND (subcategoria_id IS NULL OR EXISTS (SELECT 1 FROM public.subcategorias s WHERE s.id = subcategoria_id AND s.user_id = (SELECT auth.uid())))
        AND (pote_id IS NULL OR EXISTS (SELECT 1 FROM public.potes p WHERE p.id = pote_id AND p.user_id = (SELECT auth.uid())))
        AND (caixinha_id IS NULL OR EXISTS (SELECT 1 FROM public.caixinhas_teto cx WHERE cx.id = caixinha_id AND cx.user_id = (SELECT auth.uid())))
        AND (membro_id IS NULL OR EXISTS (SELECT 1 FROM public.membros m WHERE m.id = membro_id AND m.user_id = (SELECT auth.uid())))
        AND (recorrente_id IS NULL OR EXISTS (SELECT 1 FROM public.transacoes_recorrentes tr WHERE tr.id = recorrente_id AND tr.user_id = (SELECT auth.uid())))
        AND (perfil_trabalho_id IS NULL OR EXISTS (SELECT 1 FROM public.perfis_trabalho pt WHERE pt.id = perfil_trabalho_id AND pt.user_id = (SELECT auth.uid())))
        AND (fonte_trabalho_id IS NULL OR EXISTS (SELECT 1 FROM public.trabalho_fontes tf WHERE tf.id = fonte_trabalho_id AND tf.user_id = (SELECT auth.uid())))
        AND public.fn_rls_dono_lancamento(lancamento_pai_id)
        AND public.fn_rls_dono_lancamento(provisao_origem_id)
        AND public.fn_rls_dono_lancamento(emprestimo_origem_id)
    );

DROP POLICY IF EXISTS lancamentos_delete_own ON public.lancamentos;
CREATE POLICY lancamentos_delete_own ON public.lancamentos
    FOR DELETE TO authenticated
    USING (
        COALESCE(user_id, perfil_id) = (SELECT auth.uid())
        AND (user_id IS NULL OR user_id = (SELECT auth.uid()))
        AND (perfil_id IS NULL OR perfil_id = (SELECT auth.uid()))
    );

-- -----------------------------------------------------------------------------
-- 5.26 public.lancamentos_inbox (FK: lancamento_id)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS lancamentos_inbox_select_own ON public.lancamentos_inbox;
CREATE POLICY lancamentos_inbox_select_own ON public.lancamentos_inbox
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS lancamentos_inbox_insert_own ON public.lancamentos_inbox;
CREATE POLICY lancamentos_inbox_insert_own ON public.lancamentos_inbox
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND public.fn_rls_dono_lancamento(lancamento_id)
    );

DROP POLICY IF EXISTS lancamentos_inbox_update_own ON public.lancamentos_inbox;
CREATE POLICY lancamentos_inbox_update_own ON public.lancamentos_inbox
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND public.fn_rls_dono_lancamento(lancamento_id)
    );

DROP POLICY IF EXISTS lancamentos_inbox_delete_own ON public.lancamentos_inbox;
CREATE POLICY lancamentos_inbox_delete_own ON public.lancamentos_inbox
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.27 public.alertas_dispensados (criada na Migration 050 — após a 048!)
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS alertas_dispensados_select_own ON public.alertas_dispensados;
CREATE POLICY alertas_dispensados_select_own ON public.alertas_dispensados
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS alertas_dispensados_insert_own ON public.alertas_dispensados;
CREATE POLICY alertas_dispensados_insert_own ON public.alertas_dispensados
    FOR INSERT TO authenticated
    WITH CHECK (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS alertas_dispensados_update_own ON public.alertas_dispensados;
CREATE POLICY alertas_dispensados_update_own ON public.alertas_dispensados
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS alertas_dispensados_delete_own ON public.alertas_dispensados;
CREATE POLICY alertas_dispensados_delete_own ON public.alertas_dispensados
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- -----------------------------------------------------------------------------
-- 5.28 public.ondas_config_mensal (criada na Migration 052 — pendente em prod)
--      Nota: Migrations `052` e `055` ficaram pendentes para revisão posterior.
--      Esta seção verifica `to_regclass('public.ondas_config_mensal')`: se a
--      tabela ainda não existir em produção, o bloco é ignorado sem abortar a
--      transação e será ativado automaticamente ao re-executar este script após
--      a aplicação da Migration 052.
-- -----------------------------------------------------------------------------
DO $ondas_rls$
BEGIN
    IF to_regclass('public.ondas_config_mensal') IS NOT NULL THEN
        EXECUTE $p$DROP POLICY IF EXISTS ondas_config_mensal_select_own ON public.ondas_config_mensal;$p$;
        EXECUTE $p$
            CREATE POLICY ondas_config_mensal_select_own ON public.ondas_config_mensal
                FOR SELECT TO authenticated
                USING (user_id = (SELECT auth.uid()));
        $p$;

        EXECUTE $p$DROP POLICY IF EXISTS ondas_config_mensal_insert_own ON public.ondas_config_mensal;$p$;
        EXECUTE $p$
            CREATE POLICY ondas_config_mensal_insert_own ON public.ondas_config_mensal
                FOR INSERT TO authenticated
                WITH CHECK (user_id = (SELECT auth.uid()));
        $p$;

        EXECUTE $p$DROP POLICY IF EXISTS ondas_config_mensal_update_own ON public.ondas_config_mensal;$p$;
        EXECUTE $p$
            CREATE POLICY ondas_config_mensal_update_own ON public.ondas_config_mensal
                FOR UPDATE TO authenticated
                USING (user_id = (SELECT auth.uid()))
                WITH CHECK (user_id = (SELECT auth.uid()));
        $p$;

        EXECUTE $p$DROP POLICY IF EXISTS ondas_config_mensal_delete_own ON public.ondas_config_mensal;$p$;
        EXECUTE $p$
            CREATE POLICY ondas_config_mensal_delete_own ON public.ondas_config_mensal
                FOR DELETE TO authenticated
                USING (user_id = (SELECT auth.uid()));
        $p$;
    ELSE
        RAISE NOTICE 'Tabela public.ondas_config_mensal (Migration 052) ainda nao existe — Secao 5.28 ignorada; sera ativada automaticamente ao re-executar este script apos aplicar a Migration 052.';
    END IF;
END $ondas_rls$;


-- =============================================================================
-- SEÇÃO 6 — AUDITORIA E HARDENING DE VIEWS (`security_invoker = true`)
-- =============================================================================
-- Mapeamento no código e nas 61 migrations (001..055):
--   Nenhuma View ou Materialized View foi criada nas migrations do DemBase.
--   Como medida preventiva contra eventuais views ad-hoc criadas manualmente no
--   painel do Supabase, o bloco abaixo força `security_invoker = true` (PG 15+)
--   em TODA view encontrada em `public` e revoga acesso de `anon`.

DO $$
DECLARE
    v_view RECORD;
BEGIN
    FOR v_view IN
        SELECT c.relname, c.relkind
          FROM pg_class c
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public'
           AND c.relkind IN ('v', 'm')
    LOOP
        IF v_view.relkind = 'v' THEN
            EXECUTE format('ALTER VIEW public.%I SET (security_invoker = true);', v_view.relname);
            EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC, anon;', v_view.relname);
            RAISE NOTICE 'View endurecida com security_invoker=true: public.%', v_view.relname;
        ELSIF v_view.relkind = 'm' THEN
            EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC, anon;', v_view.relname);
            RAISE NOTICE 'Materialized view isolada de anon: public.%', v_view.relname;
        END IF;
    END LOOP;
END $$;


-- =============================================================================
-- SEÇÃO 7 — HARDENING DE RPCs E FUNCTIONS (ANTI-IDOR, SEARCH_PATH & LEAST PRIVILEGE)
-- =============================================================================
-- Regras críticas respeitadas nesta seção:
--   * Assinatura canônica ÚNICA de `public.get_potes_resumo(date, date, numeric DEFAULT 1150.00)`
--     preservada sem criar sobrecargas (evita HTTP 300 / PGRST203).
--   * Nenhum `DROP FUNCTION` destrutivo é executado.
--   * Todo `SECURITY DEFINER` exposto a `authenticated` valida estritamente
--     `auth.uid()` e ownership de todos os IDs recebidos por parâmetro.
--   * Triggers internos (quando `auth.uid() IS NULL` rodando como owner/postgres)
--     continuam operando normalmente nas funções de recálculo.

-- -----------------------------------------------------------------------------
-- 7.1 `SET search_path = public` em TODAS as functions do schema `public`
--     Corrige as 8 RPCs SECURITY DEFINER sem search_path (migrations 003/029/034/039:
--     get_balanco_ultimos_6_meses, get_dashboard_overview, get_despesas_por_categoria,
--     get_frequencia_gastos_mes, get_lancamentos_calendario, get_receitas_por_categoria,
--     get_resumo_contas, etc.) e todas as funções auxiliares/triggers sem search_path.
-- -----------------------------------------------------------------------------
DO $$
DECLARE
    v_fn RECORD;
BEGIN
    FOR v_fn IN
        SELECT p.oid,
               p.proname,
               pg_get_function_identity_arguments(p.oid) AS ident_args
          FROM pg_proc p
          JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'public'
           AND p.prokind = 'f'
           AND NOT EXISTS (
               SELECT 1
                 FROM unnest(COALESCE(p.proconfig, ARRAY[]::TEXT[])) cfg
                WHERE cfg LIKE 'search_path=%'
           )
    LOOP
        EXECUTE format(
            'ALTER FUNCTION public.%I(%s) SET search_path = public;',
            v_fn.proname,
            v_fn.ident_args
        );
    END LOOP;
END $$;

-- -----------------------------------------------------------------------------
-- 7.2 Anti-IDOR em `public.fn_trg_membro_padrao()` (trigger SECURITY DEFINER)
--     Garante que a herança de `membro_id` / metadados de caixinha, cartão ou
--     conta NUNCA leia registros pertencentes a outro usuário.
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.fn_trg_membro_padrao()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid           UUID := COALESCE(NEW.user_id, auth.uid());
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
             WHERE id = NEW.caixinha_id
               AND (v_uid IS NULL OR user_id = v_uid);

            IF LOWER(COALESCE(TRIM(NEW.subtipo), '')) = 'provisionamento' THEN
                NEW.subtipo := 'Provisionamento';
                IF NEW.pote_id IS NULL AND v_cx_id IS NOT NULL THEN NEW.pote_id := v_cx_pote_id; END IF;
                IF NEW.conta_id IS NULL AND v_cx_id IS NOT NULL THEN NEW.conta_id := v_cx_conta_id; END IF;
                IF NEW.categoria_id IS NULL AND v_cx_id IS NOT NULL THEN NEW.categoria_id := v_cx_cat_id; END IF;
                IF NEW.subcategoria_id IS NULL AND v_cx_id IS NOT NULL THEN NEW.subcategoria_id := v_cx_subcat_id; END IF;
            ELSE
                NEW.conta_id := NULL;
                NEW.cartao_id := NULL;
                NEW.fatura_id := NULL;
                NEW.subtipo := 'Consumo Caixinha';
                NEW.forma_movimentacao := 'Caixinha';
                IF NEW.status IS NULL THEN
                    IF COALESCE(NEW.data_vencimento, NEW.data, CURRENT_DATE) > CURRENT_DATE THEN
                        NEW.status := 'Pendente';
                    ELSE
                        NEW.status := 'Pago';
                    END IF;
                END IF;
                IF NEW.pote_id IS NULL AND v_cx_id IS NOT NULL THEN NEW.pote_id := v_cx_pote_id; END IF;
                IF NEW.categoria_id IS NULL AND v_cx_id IS NOT NULL THEN NEW.categoria_id := v_cx_cat_id; END IF;
                IF NEW.subcategoria_id IS NULL AND v_cx_id IS NOT NULL THEN NEW.subcategoria_id := v_cx_subcat_id; END IF;
            END IF;
        END IF;
    END IF;

    IF NEW.membro_id IS NOT NULL THEN
        RETURN NEW;
    END IF;

    IF TG_TABLE_NAME = 'lancamentos' THEN
        IF NEW.caixinha_id IS NOT NULL AND v_cx_id IS NOT NULL THEN
            v_m := v_cx_membro_id;
        END IF;
        IF v_m IS NULL AND NEW.cartao_id IS NOT NULL THEN
            SELECT membro_id INTO v_m FROM public.cartoes
             WHERE id = NEW.cartao_id AND (v_uid IS NULL OR user_id = v_uid);
        END IF;
        IF v_m IS NULL AND NEW.conta_id IS NOT NULL THEN
            SELECT membro_id INTO v_m FROM public.contas
             WHERE id = NEW.conta_id AND (v_uid IS NULL OR COALESCE(user_id, perfil_id) = v_uid);
        END IF;
    ELSIF TG_TABLE_NAME = 'caixinhas_teto' THEN
        IF NEW.conta_id IS NOT NULL THEN
            SELECT membro_id INTO v_m FROM public.contas
             WHERE id = NEW.conta_id AND (v_uid IS NULL OR COALESCE(user_id, perfil_id) = v_uid);
        END IF;
    END IF;

    IF v_m IS NULL THEN
        v_m := public.fn_garantir_membro_principal(v_uid);
    END IF;
    NEW.membro_id := v_m;
    RETURN NEW;
END;
$$;

-- -----------------------------------------------------------------------------
-- 7.3 Anti-IDOR nas RPCs `SECURITY DEFINER` de mutação / recálculo / séries
-- -----------------------------------------------------------------------------

-- 7.3.1 fn_garantir_membro_principal(p_user UUID)
--       Antes: aceitava qualquer p_user sem checar auth.uid().
CREATE OR REPLACE FUNCTION public.fn_garantir_membro_principal(p_user UUID)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_auth_uid UUID := auth.uid();
    v_uid      UUID;
    v_id       UUID;
    v_nome     TEXT;
BEGIN
    IF v_auth_uid IS NOT NULL AND p_user IS NOT NULL AND p_user IS DISTINCT FROM v_auth_uid THEN
        RAISE EXCEPTION 'Acesso negado: operacao nao permitida para outro usuario.'
            USING ERRCODE = '42501';
    END IF;

    v_uid := COALESCE(v_auth_uid, p_user);
    IF v_uid IS NULL THEN
        RETURN NULL;
    END IF;

    SELECT id INTO v_id FROM public.membros WHERE user_id = v_uid AND principal;
    IF v_id IS NOT NULL THEN
        RETURN v_id;
    END IF;

    SELECT NULLIF(btrim(split_part(nome, ' ', 1)), '') INTO v_nome
      FROM public.perfis WHERE id = v_uid;

    INSERT INTO public.membros (user_id, nome, cor, icone, principal, ordem)
    VALUES (v_uid, COALESCE(v_nome, 'Eu'), '#6366F1', 'person', TRUE, 0)
    ON CONFLICT DO NOTHING;

    SELECT id INTO v_id FROM public.membros WHERE user_id = v_uid AND principal;
    RETURN v_id;
END $$;

-- 7.3.2 fn_sanear_caixinhas_orfas(p_user_id uuid DEFAULT NULL)
--       Antes: `p_user_id = NULL` saneava registros de TODOS os usuários da base!
CREATE OR REPLACE FUNCTION public.fn_sanear_caixinhas_orfas(p_user_id uuid DEFAULT NULL)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_auth_uid   UUID := auth.uid();
    v_uid        UUID;
    v_inicio     DATE := date_trunc('month', CURRENT_DATE)::date;
    v_series     INT := 0;
    v_serie_lanc INT := 0;
    v_irmaos     INT := 0;
    v_restantes  INT := 0;
    v_cid        UUID;
BEGIN
    IF v_auth_uid IS NOT NULL AND p_user_id IS NOT NULL AND p_user_id IS DISTINCT FROM v_auth_uid THEN
        RAISE EXCEPTION 'Acesso negado: operacao nao permitida para outro usuario.'
            USING ERRCODE = '42501';
    END IF;

    v_uid := COALESCE(v_auth_uid, p_user_id);
    IF v_uid IS NULL AND current_setting('role', true) IN ('authenticated', 'anon') THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;

    -- A) Modelo recorrente herda o DemBox da ocorrência vinculada mais recente (escopado por v_uid)
    WITH ref AS (
        SELECT DISTINCT ON (l.recorrente_id) l.recorrente_id, l.caixinha_id
        FROM public.lancamentos l
        WHERE l.recorrente_id IS NOT NULL AND l.caixinha_id IS NOT NULL
          AND lower(COALESCE(l.subtipo, '')) <> 'provisionamento'
          AND (v_uid IS NULL OR l.user_id = v_uid)
        ORDER BY l.recorrente_id, l.data DESC
    )
    UPDATE public.transacoes_recorrentes t
    SET caixinha_id = ref.caixinha_id
    FROM ref
    WHERE t.id = ref.recorrente_id AND t.caixinha_id IS NULL
      AND (v_uid IS NULL OR t.user_id = v_uid);
    GET DIAGNOSTICS v_series = ROW_COUNT;

    -- B) Ocorrências órfãs da série recebem o vínculo do modelo (mesmo dono)
    UPDATE public.lancamentos l
    SET caixinha_id = t.caixinha_id, conta_id = NULL, cartao_id = NULL, fatura_id = NULL,
        subtipo = 'Consumo Caixinha', forma_movimentacao = 'Caixinha', atualizado_em = NOW()
    FROM public.transacoes_recorrentes t
    WHERE l.recorrente_id = t.id AND t.caixinha_id IS NOT NULL
      AND l.user_id = t.user_id
      AND l.caixinha_id IS NULL AND lower(COALESCE(l.forma_movimentacao, '')) LIKE '%caixinha%'
      AND l.data >= v_inicio
      AND (v_uid IS NULL OR l.user_id = v_uid);
    GET DIAGNOSTICS v_serie_lanc = ROW_COUNT;

    -- C) Sem série: infere pelo irmão (mesmo usuário/descrição/categoria) com DemBox ÚNICO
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
          AND o.data >= v_inicio AND (v_uid IS NULL OR o.user_id = v_uid)
        GROUP BY o.id
        HAVING count(DISTINCT r.caixinha_id) = 1
    ) s
    WHERE l.id = s.lid;
    GET DIAGNOSTICS v_irmaos = ROW_COUNT;

    SELECT count(*) INTO v_restantes
    FROM public.lancamentos
    WHERE caixinha_id IS NULL AND lower(COALESCE(forma_movimentacao, '')) LIKE '%caixinha%'
      AND data >= v_inicio AND (v_uid IS NULL OR user_id = v_uid);

    FOR v_cid IN
        SELECT DISTINCT caixinha_id FROM public.lancamentos
        WHERE caixinha_id IS NOT NULL
          AND atualizado_em >= NOW() - interval '1 minute'
          AND (v_uid IS NULL OR user_id = v_uid)
    LOOP
        BEGIN
            PERFORM public.fn_recalcular_saldo_caixinha(v_cid);
        EXCEPTION WHEN OTHERS THEN
            NULL;
        END;
    END LOOP;

    RETURN jsonb_build_object(
        'sucesso', true,
        'series_corrigidas', v_series,
        'lancamentos_serie', v_serie_lanc,
        'lancamentos_inferidos', v_irmaos,
        'orfaos_restantes', v_restantes
    );
END;
$function$;

-- 7.3.3 fn_obter_ou_criar_fatura_mes_ano(p_cartao_id, p_user_id, p_mes, p_ano)
--       Antes: não validava auth.uid() nem que o cartão pertencia ao usuário.
CREATE OR REPLACE FUNCTION public.fn_obter_ou_criar_fatura_mes_ano(
    p_cartao_id uuid,
    p_user_id uuid,
    p_mes integer,
    p_ano integer
)
RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_auth_uid       UUID := auth.uid();
    v_uid            UUID;
    v_cartao_uid     UUID;
    v_fatura_id      UUID;
    v_dia_fechamento SMALLINT;
    v_dia_vencimento SMALLINT;
    v_dt_fechamento  DATE;
    v_dt_vencimento  DATE;
    v_base_venc      DATE;
    v_base_fech      DATE;
    v_dias_venc      INT;
    v_dias_fech      INT;
BEGIN
    IF p_cartao_id IS NULL OR p_mes IS NULL OR p_ano IS NULL THEN
        RETURN NULL;
    END IF;

    IF v_auth_uid IS NOT NULL AND p_user_id IS NOT NULL AND p_user_id IS DISTINCT FROM v_auth_uid THEN
        RAISE EXCEPTION 'Acesso negado: operacao nao permitida para outro usuario.'
            USING ERRCODE = '42501';
    END IF;

    SELECT user_id, COALESCE(dia_fechamento, 1), COALESCE(dia_vencimento, 10)
      INTO v_cartao_uid, v_dia_fechamento, v_dia_vencimento
      FROM public.cartoes
     WHERE id = p_cartao_id;

    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    v_uid := COALESCE(v_auth_uid, p_user_id, v_cartao_uid);
    IF v_cartao_uid IS DISTINCT FROM v_uid THEN
        RAISE EXCEPTION 'Acesso negado: cartao nao pertence ao usuario.'
            USING ERRCODE = '42501';
    END IF;

    SELECT id INTO v_fatura_id
      FROM public.faturas
     WHERE cartao_id = p_cartao_id AND mes = p_mes AND ano = p_ano AND user_id = v_uid;

    IF v_fatura_id IS NOT NULL THEN
        RETURN v_fatura_id;
    END IF;

    v_base_venc := (p_ano || '-' || LPAD(p_mes::text, 2, '0') || '-01')::DATE;
    v_dias_venc := EXTRACT(DAY FROM (v_base_venc + interval '1 month' - interval '1 day'))::int;
    v_dt_vencimento := (p_ano || '-' || LPAD(p_mes::text, 2, '0') || '-' || LPAD(LEAST(v_dia_vencimento, v_dias_venc)::text, 2, '0'))::DATE;

    IF v_dia_vencimento < v_dia_fechamento THEN
        v_base_fech := (v_base_venc - interval '1 month')::DATE;
    ELSE
        v_base_fech := v_base_venc;
    END IF;

    v_dias_fech := EXTRACT(DAY FROM (v_base_fech + interval '1 month' - interval '1 day'))::int;
    v_dt_fechamento := (EXTRACT(YEAR FROM v_base_fech)::int || '-' || LPAD(EXTRACT(MONTH FROM v_base_fech)::text, 2, '0') || '-' || LPAD(LEAST(v_dia_fechamento, v_dias_fech)::text, 2, '0'))::DATE;

    INSERT INTO public.faturas (
        cartao_id, user_id, mes, ano, valor_total, valor_pago,
        data_fechamento, data_vencimento, status
    ) VALUES (
        p_cartao_id, v_uid, p_mes, p_ano, 0.00, 0.00,
        v_dt_fechamento, v_dt_vencimento, 'aberta'
    )
    ON CONFLICT (cartao_id, mes, ano) DO UPDATE SET atualizado_em = NOW()
    RETURNING id INTO v_fatura_id;

    RETURN v_fatura_id;
END;
$function$;

-- 7.3.4 fn_obter_ou_criar_fatura_para_compra(p_cartao_id, p_user_id, p_data_compra)
--       Antes: não validava auth.uid() nem ownership do cartão.
CREATE OR REPLACE FUNCTION public.fn_obter_ou_criar_fatura_para_compra(
    p_cartao_id uuid,
    p_user_id uuid,
    p_data_compra date
)
RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_auth_uid       UUID := auth.uid();
    v_uid            UUID;
    v_cartao_uid     UUID;
    v_dia_fechamento SMALLINT;
    v_dia_vencimento SMALLINT;
    v_mes_target     INT;
    v_ano_target     INT;
    v_base_fech      DATE;
    v_base_venc      DATE;
    v_fatura_id      UUID;
    v_dt_fechamento  DATE;
    v_dt_vencimento  DATE;
    v_last_day_fech  INT;
    v_last_day_venc  INT;
BEGIN
    IF p_cartao_id IS NULL THEN
        RETURN NULL;
    END IF;

    IF v_auth_uid IS NOT NULL AND p_user_id IS NOT NULL AND p_user_id IS DISTINCT FROM v_auth_uid THEN
        RAISE EXCEPTION 'Acesso negado: operacao nao permitida para outro usuario.'
            USING ERRCODE = '42501';
    END IF;

    SELECT user_id, dia_fechamento, dia_vencimento
      INTO v_cartao_uid, v_dia_fechamento, v_dia_vencimento
      FROM public.cartoes
     WHERE id = p_cartao_id;

    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    v_uid := COALESCE(v_auth_uid, p_user_id, v_cartao_uid);
    IF v_cartao_uid IS DISTINCT FROM v_uid THEN
        RAISE EXCEPTION 'Acesso negado: cartao nao pertence ao usuario.'
            USING ERRCODE = '42501';
    END IF;

    v_dia_fechamento := COALESCE(v_dia_fechamento, 1);
    v_dia_vencimento := COALESCE(v_dia_vencimento, 10);

    IF EXTRACT(DAY FROM p_data_compra) >= v_dia_fechamento THEN
        v_base_fech := (date_trunc('month', p_data_compra) + interval '1 month')::DATE;
    ELSE
        v_base_fech := p_data_compra;
    END IF;

    v_last_day_fech := EXTRACT(DAY FROM (date_trunc('month', v_base_fech) + interval '1 month' - interval '1 day'))::int;
    v_dt_fechamento := (date_trunc('month', v_base_fech) + ((LEAST(v_dia_fechamento, v_last_day_fech) - 1) || ' days')::interval)::DATE;

    IF v_dia_vencimento < v_dia_fechamento THEN
        v_base_venc := (date_trunc('month', v_dt_fechamento) + interval '1 month')::DATE;
    ELSE
        v_base_venc := v_dt_fechamento;
    END IF;

    v_last_day_venc := EXTRACT(DAY FROM (date_trunc('month', v_base_venc) + interval '1 month' - interval '1 day'))::int;
    v_dt_vencimento := (date_trunc('month', v_base_venc) + ((LEAST(v_dia_vencimento, v_last_day_venc) - 1) || ' days')::interval)::DATE;

    v_mes_target := EXTRACT(MONTH FROM v_dt_vencimento)::int;
    v_ano_target := EXTRACT(YEAR FROM v_dt_vencimento)::int;

    SELECT id INTO v_fatura_id
      FROM public.faturas
     WHERE cartao_id = p_cartao_id AND mes = v_mes_target AND ano = v_ano_target AND user_id = v_uid;

    IF v_fatura_id IS NOT NULL THEN
        RETURN v_fatura_id;
    END IF;

    INSERT INTO public.faturas (
        cartao_id, user_id, mes, ano, valor_total, valor_pago,
        data_fechamento, data_vencimento, status
    ) VALUES (
        p_cartao_id, v_uid, v_mes_target, v_ano_target, 0.00, 0.00,
        v_dt_fechamento, v_dt_vencimento, 'aberta'
    )
    ON CONFLICT (cartao_id, mes, ano) DO UPDATE SET atualizado_em = NOW()
    RETURNING id INTO v_fatura_id;

    RETURN v_fatura_id;
END;
$function$;

-- 7.3.5 fn_recalcular_totais_faturas(p_faturas_ids UUID[])
--       Antes: recalculava qualquer fatura_id sem verificar ownership.
CREATE OR REPLACE FUNCTION public.fn_recalcular_totais_faturas(p_faturas_ids UUID[])
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_auth_uid UUID := auth.uid();
    f_id       UUID;
    v_soma     NUMERIC(14,2);
BEGIN
    IF p_faturas_ids IS NULL OR array_length(p_faturas_ids, 1) IS NULL THEN
        RETURN;
    END IF;

    IF v_auth_uid IS NOT NULL AND EXISTS (
        SELECT 1 FROM public.faturas
         WHERE id = ANY(p_faturas_ids)
           AND user_id IS DISTINCT FROM v_auth_uid
    ) THEN
        RAISE EXCEPTION 'Acesso negado: fatura pertence a outro usuario.'
            USING ERRCODE = '42501';
    END IF;

    FOREACH f_id IN ARRAY p_faturas_ids LOOP
        IF f_id IS NOT NULL THEN
            SELECT COALESCE(SUM(valor), 0.00)
              INTO v_soma
              FROM public.lancamentos
             WHERE fatura_id = f_id
               AND tipo = 'Despesa'
               AND (v_auth_uid IS NULL OR user_id = v_auth_uid OR perfil_id = v_auth_uid);

            UPDATE public.faturas
               SET valor_total = v_soma,
                   atualizado_em = NOW()
             WHERE id = f_id
               AND (v_auth_uid IS NULL OR user_id = v_auth_uid);
        END IF;
    END LOOP;
END;
$$;

-- 7.3.6 fn_recalcular_saldo_caixinha(p_caixinha_id UUID)
--       Antes: aceitava qualquer caixinha_id sem validar auth.uid(), retornando saldos de terceiros.
CREATE OR REPLACE FUNCTION public.fn_recalcular_saldo_caixinha(p_caixinha_id UUID)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_auth_uid          UUID := auth.uid();
    v_cx_uid            UUID;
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

    SELECT COALESCE(valor_meta, 0), user_id
      INTO v_meta, v_cx_uid
      FROM public.caixinhas_teto
     WHERE id = p_caixinha_id;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('sucesso', false, 'motivo', 'nao_encontrada');
    END IF;

    IF v_auth_uid IS NOT NULL AND v_cx_uid IS DISTINCT FROM v_auth_uid THEN
        RAISE EXCEPTION 'Acesso negado: DemBox pertence a outro usuario.'
            USING ERRCODE = '42501';
    END IF;

    SELECT COALESCE(SUM(valor), 0)
      INTO v_valor_consumido
      FROM public.lancamentos
     WHERE caixinha_id = p_caixinha_id
       AND user_id = v_cx_uid
       AND lower(tipo) LIKE 'despesa%'
       AND LOWER(COALESCE(TRIM(subtipo), '')) <> 'provisionamento'
       AND status = 'Pago';

    SELECT COALESCE(SUM(valor), 0)
      INTO v_valor_previsto
      FROM public.lancamentos
     WHERE caixinha_id = p_caixinha_id
       AND user_id = v_cx_uid
       AND lower(tipo) LIKE 'despesa%'
       AND LOWER(COALESCE(TRIM(subtipo), '')) <> 'provisionamento'
       AND status = 'Pendente';

    SELECT COALESCE(SUM(valor), 0)
      INTO v_deducoes_avulsas
      FROM public.caixinhas_teto_movimentacoes
     WHERE caixinha_id = p_caixinha_id
       AND user_id = v_cx_uid
       AND tipo = 'deducao'
       AND lancamento_id IS NULL;

    v_valor_consumido := ROUND(v_valor_consumido + v_deducoes_avulsas, 2);
    v_valor_previsto  := ROUND(v_valor_previsto, 2);

    SELECT COALESCE(SUM(valor), 0)
      INTO v_total_injecoes
      FROM public.caixinhas_teto_movimentacoes
     WHERE caixinha_id = p_caixinha_id
       AND user_id = v_cx_uid
       AND tipo IN ('injecao', 'ajuste');

    IF EXISTS (
        SELECT 1 FROM public.caixinhas_teto_movimentacoes
         WHERE caixinha_id = p_caixinha_id AND user_id = v_cx_uid AND tipo IN ('injecao', 'ajuste')
    ) THEN
        v_base_provisionada := ROUND(v_total_injecoes, 2);
    ELSE
        SELECT EXISTS(
            SELECT 1 FROM public.lancamentos
             WHERE caixinha_id = p_caixinha_id
               AND user_id = v_cx_uid
               AND LOWER(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
        ) INTO v_tem_provisao_lanc;

        IF v_tem_provisao_lanc THEN
            SELECT COALESCE(SUM(valor), 0)
              INTO v_base_provisionada
              FROM public.lancamentos
             WHERE caixinha_id = p_caixinha_id
               AND user_id = v_cx_uid
               AND LOWER(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
               AND status = 'Pago';
            v_base_provisionada := ROUND(v_base_provisionada, 2);
        ELSE
            v_base_provisionada := 0;
        END IF;
    END IF;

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
     WHERE id = p_caixinha_id
       AND user_id = v_cx_uid;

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

-- 7.3.7 fn_sincronizar_provisoes_caixinha(p_caixinha_id UUID, p_meses INT DEFAULT 12)
--       Antes: aceitava qualquer p_caixinha_id sem validar auth.uid().
--       Preserva 100% da lógica viva de produção (avanço/pulo de datas passadas
--       em provisões recorrentes + prefixo 'Provisão DemBox · ') + teto <= 60 meses.
CREATE OR REPLACE FUNCTION public.fn_sincronizar_provisoes_caixinha(
    p_caixinha_id UUID,
    p_meses INT DEFAULT 12
)
RETURNS INT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_auth_uid UUID := auth.uid();
    v_cx       RECORD;
    v_inicio   DATE;
    v_dt       DATE;
    v_ano      INT;
    v_mes      INT;
    v_dia      INT;
    v_ult_dia  INT;
    v_criados  INT := 0;
    v_max_iter INT;
    i          INT;
BEGIN
    SELECT * INTO v_cx FROM public.caixinhas_teto WHERE id = p_caixinha_id;
    IF NOT FOUND THEN
        RETURN 0;
    END IF;

    IF v_auth_uid IS NOT NULL AND v_cx.user_id IS DISTINCT FROM v_auth_uid THEN
        RAISE EXCEPTION 'Acesso negado: DemBox pertence a outro usuario.'
            USING ERRCODE = '42501';
    END IF;

    IF v_cx.ativo = FALSE OR v_cx.conta_id IS NULL THEN
        DELETE FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_cx.user_id
           AND status = 'Pendente'
           AND LOWER(COALESCE(subtipo, '')) = 'provisionamento';
        RETURN 0;
    END IF;

    v_dia := COALESCE(v_cx.dia_recorrencia, EXTRACT(DAY FROM COALESCE(v_cx.data_provisao, CURRENT_DATE))::INT, 5);
    v_inicio := COALESCE(v_cx.data_provisao, CURRENT_DATE);

    IF v_cx.recorrente = TRUE AND v_inicio < CURRENT_DATE THEN
        IF EXTRACT(DAY FROM CURRENT_DATE) > v_dia THEN
            v_inicio := (DATE_TRUNC('month', CURRENT_DATE) + INTERVAL '1 month')::DATE;
        ELSE
            v_inicio := DATE_TRUNC('month', CURRENT_DATE)::DATE;
        END IF;
    END IF;

    IF v_cx.recorrente = TRUE THEN
        v_max_iter := LEAST(60, GREATEST(1, COALESCE(p_meses, 12)));
    ELSE
        v_max_iter := 1;
        DELETE FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_cx.user_id
           AND status = 'Pendente'
           AND data > v_inicio
           AND LOWER(COALESCE(subtipo, '')) = 'provisionamento';
    END IF;

    FOR i IN 0..(v_max_iter - 1) LOOP
        v_ano := EXTRACT(YEAR FROM (v_inicio + (i || ' month')::interval))::INT;
        v_mes := EXTRACT(MONTH FROM (v_inicio + (i || ' month')::interval))::INT;
        v_ult_dia := EXTRACT(DAY FROM (DATE(v_ano || '-' || LPAD(v_mes::TEXT, 2, '0') || '-01') + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
        v_dt := DATE(v_ano || '-' || LPAD(v_mes::TEXT, 2, '0') || '-' || LPAD(LEAST(v_dia, v_ult_dia)::TEXT, 2, '0'));

        IF v_cx.recorrente = TRUE AND v_dt < CURRENT_DATE THEN
            CONTINUE;
        END IF;

        IF NOT EXISTS (
            SELECT 1 FROM public.lancamentos
             WHERE caixinha_id = p_caixinha_id
               AND user_id = v_cx.user_id
               AND EXTRACT(YEAR FROM data) = v_ano
               AND EXTRACT(MONTH FROM data) = v_mes
               AND LOWER(COALESCE(subtipo, '')) = 'provisionamento'
        ) THEN
            INSERT INTO public.lancamentos (
                user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                conta_id, categoria_id, subcategoria_id, pote_id,
                valor, data, descricao, status, caixinha_id, tipo_recorrencia
            ) VALUES (
                v_cx.user_id, v_cx.user_id, 'Despesa', 'Provisionamento', 'Débito',
                v_cx.conta_id, v_cx.categoria_id, v_cx.subcategoria_id, v_cx.pote_id,
                v_cx.valor_meta, v_dt, 'Provisão DemBox · ' || v_cx.nome, 'Pendente',
                p_caixinha_id, CASE WHEN v_cx.recorrente THEN 'fixa' ELSE 'unica' END
            );
            v_criados := v_criados + 1;
        ELSE
            UPDATE public.lancamentos
               SET valor = v_cx.valor_meta,
                   conta_id = v_cx.conta_id,
                   categoria_id = v_cx.categoria_id,
                   subcategoria_id = v_cx.subcategoria_id,
                   pote_id = v_cx.pote_id,
                   descricao = 'Provisão DemBox · ' || v_cx.nome,
                   data = v_dt,
                   tipo_recorrencia = CASE WHEN v_cx.recorrente THEN 'fixa' ELSE 'unica' END
             WHERE caixinha_id = p_caixinha_id
               AND user_id = v_cx.user_id
               AND EXTRACT(YEAR FROM data) = v_ano
               AND EXTRACT(MONTH FROM data) = v_mes
               AND status = 'Pendente'
               AND LOWER(COALESCE(subtipo, '')) = 'provisionamento';
        END IF;
    END LOOP;

    RETURN v_criados;
END;
$$;

-- 7.3.8 fn_recalcular_provisoes_divida(p_caixinha_id UUID)
--       Antes: aceitava qualquer p_caixinha_id sem validar auth.uid().
CREATE OR REPLACE FUNCTION public.fn_recalcular_provisoes_divida(p_caixinha_id UUID)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_auth_uid          UUID := auth.uid();
    v_cx                RECORD;
    v_total_guardado    NUMERIC := 0;
    v_falta             NUMERIC := 0;
    v_soma_custom       NUMERIC := 0;
    v_restante          NUMERIC := 0;
    v_rec_serie         RECORD;
    v_tem_serie         BOOLEAN := FALSE;
    v_valor_base        NUMERIC := 0;
    v_pend              RECORD;
    v_novo_valor        NUMERIC := 0;
    v_atualizados       INT := 0;
    v_cancelados        INT := 0;
    v_inseridos         INT := 0;
    v_ultima_data       DATE;
    v_dia_alvo          INT := 10;
    v_dt_prox           DATE;
    v_ult_dia           INT;
    v_ano               INT;
    v_mes               INT;
    v_ym_str            TEXT;
    v_passo             INT := 0;
    v_iter              INT := 0;
    v_total_finais      INT := 0;
    v_idx               INT := 0;
    v_lid               UUID;
    v_conta_alvo        UUID;
    v_pote_alvo         UUID;
    v_abater_alvo       BOOLEAN := FALSE;
    v_pulados           TEXT[] := ARRAY[]::TEXT[];
    v_ocupados          TEXT[] := ARRAY[]::TEXT[];
BEGIN
    IF p_caixinha_id IS NULL THEN
        RETURN jsonb_build_object('sucesso', false, 'motivo', 'id_nulo');
    END IF;

    IF COALESCE(current_setting('dembase.recalculando_divida', true), '') = 'on' THEN
        RETURN jsonb_build_object('sucesso', true, 'ignorado', 'reentrada');
    END IF;

    SELECT * INTO v_cx FROM public.caixinhas_teto WHERE id = p_caixinha_id;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('sucesso', false, 'motivo', 'nao_encontrada');
    END IF;

    IF v_auth_uid IS NOT NULL AND v_cx.user_id IS DISTINCT FROM v_auth_uid THEN
        RAISE EXCEPTION 'Acesso negado: DemBox pertence a outro usuario.'
            USING ERRCODE = '42501';
    END IF;

    IF lower(COALESCE(v_cx.modalidade, 'provisao_mensal')) NOT IN ('divida', 'quitacao') THEN
        RETURN jsonb_build_object('sucesso', true, 'ignorado', 'nao_eh_divida');
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'on', true);

    IF COALESCE(v_cx.ativo, TRUE) = FALSE THEN
        DELETE FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_cx.user_id
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento';
        GET DIAGNOSTICS v_cancelados = ROW_COUNT;

        UPDATE public.transacoes_recorrentes
           SET ativo = FALSE
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_cx.user_id
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND ativo = TRUE;

        PERFORM set_config('dembase.recalculando_divida', 'off', true);
        RETURN jsonb_build_object('sucesso', true, 'cancelados', v_cancelados, 'serie_encerrada', true);
    END IF;

    SELECT COALESCE(array_agg(DISTINCT LEFT(TRIM(elem), 7)), ARRAY[]::TEXT[])
      INTO v_pulados
      FROM jsonb_array_elements_text(COALESCE(v_cx.meses_pulados, '[]'::jsonb)) elem
     WHERE LENGTH(TRIM(elem)) >= 7;

    IF EXISTS (
        SELECT 1 FROM public.caixinhas_teto_movimentacoes
         WHERE caixinha_id = p_caixinha_id AND user_id = v_cx.user_id AND tipo IN ('injecao', 'ajuste')
    ) THEN
        SELECT COALESCE(SUM(valor), 0)
          INTO v_total_guardado
          FROM public.caixinhas_teto_movimentacoes
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_cx.user_id
           AND tipo IN ('injecao', 'ajuste');
    ELSE
        SELECT COALESCE(SUM(valor), 0)
          INTO v_total_guardado
          FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_cx.user_id
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND status = 'Pago';
    END IF;

    v_total_guardado := GREATEST(0, ROUND(COALESCE(v_total_guardado, 0), 2));
    v_falta := GREATEST(0, ROUND(COALESCE(v_cx.valor_meta, 0) - v_total_guardado, 2));

    SELECT *
      INTO v_rec_serie
      FROM public.transacoes_recorrentes
     WHERE caixinha_id = p_caixinha_id
       AND user_id = v_cx.user_id
       AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
       AND ativo = TRUE
     ORDER BY criado_em DESC
     LIMIT 1;

    IF FOUND THEN
        v_tem_serie   := TRUE;
        v_valor_base  := ROUND(COALESCE(v_rec_serie.valor, 0), 2);
        v_conta_alvo  := COALESCE(v_rec_serie.conta_id, v_cx.conta_id);
        v_pote_alvo   := COALESCE(v_rec_serie.pote_id, v_cx.pote_id);
        v_abater_alvo := COALESCE(v_rec_serie.abater_ao_confirmar, FALSE);
        v_dia_alvo    := EXTRACT(DAY FROM COALESCE(v_rec_serie.data_inicio, CURRENT_DATE))::INT;
    ELSE
        v_conta_alvo  := v_cx.conta_id;
        v_pote_alvo   := v_cx.pote_id;
    END IF;

    IF v_falta <= 0 THEN
        DELETE FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_cx.user_id
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento';
        GET DIAGNOSTICS v_cancelados = ROW_COUNT;

        IF v_tem_serie THEN
            UPDATE public.transacoes_recorrentes
               SET ativo = FALSE
             WHERE id = v_rec_serie.id AND user_id = v_cx.user_id;
        END IF;

        PERFORM set_config('dembase.recalculando_divida', 'off', true);
        RETURN jsonb_build_object(
            'sucesso', true, 'falta_guardar', 0, 'atualizados', 0,
            'cancelados', v_cancelados, 'inseridos', 0, 'serie_encerrada', true
        );
    END IF;

    IF v_valor_base <= 0 THEN
        SELECT COALESCE(MAX(valor), 0)
          INTO v_valor_base
          FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_cx.user_id
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND COALESCE(valor_personalizado, FALSE) = FALSE;
    END IF;

    SELECT COALESCE(SUM(valor), 0)
      INTO v_soma_custom
      FROM public.lancamentos
     WHERE caixinha_id = p_caixinha_id
       AND user_id = v_cx.user_id
       AND status = 'Pendente'
       AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
       AND COALESCE(valor_personalizado, FALSE) = TRUE;

    v_soma_custom := ROUND(COALESCE(v_soma_custom, 0), 2);

    IF v_soma_custom > v_falta THEN
        DELETE FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_cx.user_id
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND COALESCE(valor_personalizado, FALSE) = FALSE;
        GET DIAGNOSTICS v_cancelados = ROW_COUNT;

        v_restante := v_falta;
        FOR v_pend IN
            SELECT id, valor
              FROM public.lancamentos
             WHERE caixinha_id = p_caixinha_id
               AND user_id = v_cx.user_id
               AND status = 'Pendente'
               AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
               AND COALESCE(valor_personalizado, FALSE) = TRUE
             ORDER BY COALESCE(data_vencimento, data) ASC, criado_em ASC, id ASC
        LOOP
            IF v_restante <= 0 THEN
                DELETE FROM public.lancamentos WHERE id = v_pend.id AND user_id = v_cx.user_id;
                v_cancelados := v_cancelados + 1;
                CONTINUE;
            END IF;
            v_novo_valor := LEAST(ROUND(COALESCE(v_pend.valor, 0), 2), v_restante);
            v_restante := ROUND(v_restante - v_novo_valor, 2);
            IF ABS(v_novo_valor - ROUND(COALESCE(v_pend.valor, 0), 2)) >= 0.01 THEN
                UPDATE public.lancamentos
                   SET valor = v_novo_valor, atualizado_em = NOW()
                 WHERE id = v_pend.id AND user_id = v_cx.user_id;
                v_atualizados := v_atualizados + 1;
            END IF;
        END LOOP;
    ELSE
        v_restante := ROUND(v_falta - v_soma_custom, 2);

        FOR v_pend IN
            SELECT id, valor, COALESCE(data_vencimento, data) AS dt_ref
              FROM public.lancamentos
             WHERE caixinha_id = p_caixinha_id
               AND user_id = v_cx.user_id
               AND status = 'Pendente'
               AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
               AND COALESCE(valor_personalizado, FALSE) = FALSE
             ORDER BY COALESCE(data_vencimento, data) ASC, criado_em ASC, id ASC
        LOOP
            IF v_restante <= 0 THEN
                DELETE FROM public.lancamentos WHERE id = v_pend.id AND user_id = v_cx.user_id;
                v_cancelados := v_cancelados + 1;
                CONTINUE;
            END IF;

            v_novo_valor := CASE
                WHEN v_valor_base > 0 THEN LEAST(v_valor_base, v_restante)
                ELSE LEAST(ROUND(COALESCE(v_pend.valor, 0), 2), v_restante)
            END;
            v_restante := ROUND(v_restante - v_novo_valor, 2);

            IF ABS(v_novo_valor - ROUND(COALESCE(v_pend.valor, 0), 2)) >= 0.01 THEN
                UPDATE public.lancamentos
                   SET valor = v_novo_valor, atualizado_em = NOW()
                 WHERE id = v_pend.id AND user_id = v_cx.user_id;
                v_atualizados := v_atualizados + 1;
            END IF;
        END LOOP;

        IF v_restante > 0 AND v_tem_serie AND v_valor_base > 0 AND v_conta_alvo IS NOT NULL THEN
            SELECT COALESCE(array_agg(DISTINCT to_char(COALESCE(data_vencimento, data), 'YYYY-MM')), ARRAY[]::TEXT[]),
                   MAX(COALESCE(data_vencimento, data))
              INTO v_ocupados, v_ultima_data
              FROM public.lancamentos
             WHERE caixinha_id = p_caixinha_id
               AND user_id = v_cx.user_id
               AND status = 'Pendente'
               AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento';

            IF v_ultima_data IS NULL THEN
                v_ultima_data := COALESCE(v_rec_serie.ultimo_lancamento, v_rec_serie.data_inicio, CURRENT_DATE);
            END IF;

            v_passo := 0;
            v_iter := 0;
            WHILE v_restante > 0 AND v_iter < 120 LOOP
                v_passo := v_passo + 1;
                v_dt_prox := (date_trunc('month', v_ultima_data) + (v_passo || ' month')::interval)::DATE;
                v_ano := EXTRACT(YEAR FROM v_dt_prox)::INT;
                v_mes := EXTRACT(MONTH FROM v_dt_prox)::INT;
                v_ym_str := LPAD(v_ano::TEXT, 4, '0') || '-' || LPAD(v_mes::TEXT, 2, '0');

                IF v_ym_str = ANY(v_ocupados) OR v_ym_str = ANY(v_pulados) THEN
                    IF v_passo > 240 THEN EXIT; END IF;
                    CONTINUE;
                END IF;

                v_iter := v_iter + 1;
                v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
                v_dt_prox := make_date(v_ano, v_mes, LEAST(COALESCE(v_dia_alvo, 10), v_ult_dia));

                v_novo_valor := LEAST(v_valor_base, v_restante);
                v_restante := ROUND(v_restante - v_novo_valor, 2);
                v_ocupados := array_append(v_ocupados, v_ym_str);

                INSERT INTO public.lancamentos (
                    user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                    conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
                    valor, data, data_vencimento, descricao, status,
                    recorrente_id, serie_id, tipo_recorrencia,
                    abater_ao_confirmar, valor_personalizado
                ) VALUES (
                    v_cx.user_id, v_cx.user_id, 'Despesa', 'Provisionamento', 'Débito',
                    v_conta_alvo, v_cx.categoria_id, v_cx.subcategoria_id, v_pote_alvo, p_caixinha_id,
                    v_novo_valor, v_dt_prox, v_dt_prox,
                    COALESCE(v_rec_serie.descricao, 'Provisão Dívida · ' || v_cx.nome),
                    'Pendente',
                    v_rec_serie.id, v_rec_serie.id, 'fixa',
                    v_abater_alvo, FALSE
                )
                ON CONFLICT (recorrente_id, data) WHERE (recorrente_id IS NOT NULL) DO NOTHING;

                IF FOUND THEN
                    v_inseridos := v_inseridos + 1;
                END IF;
            END LOOP;
        END IF;
    END IF;

    SELECT COUNT(*)::INT
      INTO v_total_finais
      FROM public.lancamentos
     WHERE caixinha_id = p_caixinha_id
       AND user_id = v_cx.user_id
       AND status = 'Pendente'
       AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento';

    IF v_total_finais > 0 THEN
        v_idx := 0;
        FOR v_lid IN
            SELECT id
              FROM public.lancamentos
             WHERE caixinha_id = p_caixinha_id
               AND user_id = v_cx.user_id
               AND status = 'Pendente'
               AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
             ORDER BY COALESCE(data_vencimento, data) ASC, criado_em ASC, id ASC
        LOOP
            v_idx := v_idx + 1;
            UPDATE public.lancamentos
               SET parcela_atual = v_idx,
                   total_parcelas = v_total_finais
             WHERE id = v_lid
               AND user_id = v_cx.user_id
               AND (parcela_atual IS DISTINCT FROM v_idx OR total_parcelas IS DISTINCT FROM v_total_finais);
        END LOOP;

        IF v_tem_serie THEN
            SELECT MAX(COALESCE(data_vencimento, data))
              INTO v_ultima_data
              FROM public.lancamentos
             WHERE recorrente_id = v_rec_serie.id
               AND user_id = v_cx.user_id
               AND status = 'Pendente';

            UPDATE public.transacoes_recorrentes
               SET data_fim = COALESCE(v_ultima_data, data_fim),
                   ultimo_lancamento = COALESCE(v_ultima_data, ultimo_lancamento),
                   quantidade = v_total_finais
             WHERE id = v_rec_serie.id AND user_id = v_cx.user_id;
        END IF;
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'off', true);

    RETURN jsonb_build_object(
        'sucesso', true,
        'falta_guardar', v_falta,
        'atualizados', v_atualizados,
        'cancelados', v_cancelados,
        'inseridos', v_inseridos,
        'total_pendentes', v_total_finais,
        'serie_encerrada', (v_falta <= 0)
    );
END;
$$;

-- 7.3.9 injetar_saldo_caixinha & deduzir_saldo_caixinha
--       Antes: `WHERE id = p_caixinha_id AND (v_user_id IS NULL OR user_id = v_user_id)`!
CREATE OR REPLACE FUNCTION public.injetar_saldo_caixinha(
    p_caixinha_id UUID,
    p_valor NUMERIC,
    p_descricao TEXT DEFAULT ''
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_user_id   UUID := auth.uid();
    v_anterior  NUMERIC;
    v_posterior NUMERIC;
    v_caixinha  RECORD;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;
    IF p_valor IS NULL OR p_valor <= 0 THEN
        RAISE EXCEPTION 'O valor a injetar deve ser maior que zero.';
    END IF;

    SELECT * INTO v_caixinha
      FROM public.caixinhas_teto
     WHERE id = p_caixinha_id AND user_id = v_user_id
     FOR UPDATE;

    IF NOT FOUND THEN
        RETURN JSONB_BUILD_OBJECT('erro', 'Caixinha não encontrada');
    END IF;

    v_anterior := COALESCE(v_caixinha.saldo_atual, 0);
    v_posterior := v_anterior + p_valor;

    UPDATE public.caixinhas_teto
       SET saldo_atual = v_posterior
     WHERE id = p_caixinha_id AND user_id = v_user_id;

    INSERT INTO public.caixinhas_teto_movimentacoes (
        caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao
    ) VALUES (
        p_caixinha_id, v_user_id, 'injecao', p_valor, v_anterior, v_posterior, COALESCE(p_descricao, 'Aporte de saldo')
    );

    RETURN JSONB_BUILD_OBJECT(
        'sucesso', true,
        'caixinha_id', p_caixinha_id,
        'saldo_anterior', v_anterior,
        'saldo_atual', v_posterior,
        'valor_injetado', p_valor
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.deduzir_saldo_caixinha(
    p_caixinha_id UUID,
    p_valor NUMERIC,
    p_descricao TEXT DEFAULT ''
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_user_id   UUID := auth.uid();
    v_anterior  NUMERIC;
    v_posterior NUMERIC;
    v_caixinha  RECORD;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;
    IF p_valor IS NULL OR p_valor <= 0 THEN
        RAISE EXCEPTION 'O valor a deduzir deve ser maior que zero.';
    END IF;

    SELECT * INTO v_caixinha
      FROM public.caixinhas_teto
     WHERE id = p_caixinha_id AND user_id = v_user_id
     FOR UPDATE;

    IF NOT FOUND THEN
        RETURN JSONB_BUILD_OBJECT('erro', 'Caixinha não encontrada');
    END IF;

    v_anterior := COALESCE(v_caixinha.saldo_atual, 0);
    v_posterior := GREATEST(0.00, v_anterior - p_valor);

    UPDATE public.caixinhas_teto
       SET saldo_atual = v_posterior
     WHERE id = p_caixinha_id AND user_id = v_user_id;

    INSERT INTO public.caixinhas_teto_movimentacoes (
        caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao
    ) VALUES (
        p_caixinha_id, v_user_id, 'deducao', p_valor, v_anterior, v_posterior, COALESCE(p_descricao, 'Gasto registrado')
    );

    RETURN JSONB_BUILD_OBJECT(
        'sucesso', true,
        'caixinha_id', p_caixinha_id,
        'saldo_anterior', v_anterior,
        'saldo_atual', v_posterior,
        'valor_deduzido', p_valor
    );
END;
$$;

-- 7.3.10 transferir_entre_demboxes & transferir_saldo_mes_dembox
--        Antes: `IF v_uid IS NOT NULL AND ...` permitia execução sem sessão.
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
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;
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
     WHERE id = p_origem_id AND user_id = v_uid
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'DemBox de origem não encontrado.');
    END IF;

    SELECT nome, COALESCE(saldo_atual, 0), user_id
      INTO v_dest_nome, v_dest_saldo, v_dest_uid
      FROM public.caixinhas_teto
     WHERE id = p_destino_id AND user_id = v_uid
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'DemBox de destino não encontrado.');
    END IF;

    v_desc_orig := COALESCE(NULLIF(TRIM(p_descricao), ''), 'Transferência para DemBox ' || v_dest_nome);
    v_desc_dest := COALESCE(NULLIF(TRIM(p_descricao), ''), 'Transferência de DemBox ' || v_orig_nome);

    INSERT INTO public.caixinhas_teto_movimentacoes (
        caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, data
    ) VALUES (
        p_origem_id, v_uid, 'ajuste', -ROUND(p_valor, 2), v_orig_saldo, ROUND(v_orig_saldo - p_valor, 2), v_desc_orig, v_data_ref
    );

    INSERT INTO public.caixinhas_teto_movimentacoes (
        caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, data
    ) VALUES (
        p_destino_id, v_uid, 'ajuste', ROUND(p_valor, 2), v_dest_saldo, ROUND(v_dest_saldo + p_valor, 2), v_desc_dest, v_data_ref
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
    v_cx_saldo    NUMERIC;
    v_data_orig   DATE;
    v_data_dest   DATE;
    v_desc_orig   TEXT;
    v_desc_dest   TEXT;
    v_res         JSONB;
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;
    IF p_caixinha_id IS NULL THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'DemBox obrigatório.');
    END IF;
    IF COALESCE(p_valor, 0) <= 0 THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'Valor deve ser maior que zero.');
    END IF;

    SELECT COALESCE(saldo_atual, 0)
      INTO v_cx_saldo
      FROM public.caixinhas_teto
     WHERE id = p_caixinha_id AND user_id = v_uid
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'DemBox não encontrado.');
    END IF;

    v_data_orig := CASE
        WHEN length(trim(p_mes_origem)) = 7 THEN (trim(p_mes_origem) || '-01')::DATE
        ELSE trim(p_mes_origem)::DATE
    END;
    v_data_dest := CASE
        WHEN length(trim(p_mes_destino)) = 7 THEN (trim(p_mes_destino) || '-01')::DATE
        ELSE trim(p_mes_destino)::DATE
    END;

    IF date_trunc('month', v_data_orig) < date_trunc('month', v_data_dest) THEN
        v_data_orig := (date_trunc('month', v_data_orig) + INTERVAL '1 month' - INTERVAL '1 day')::DATE;
        v_data_dest := date_trunc('month', v_data_dest)::DATE;
    END IF;

    v_desc_orig := COALESCE(NULLIF(TRIM(p_descricao), ''), 'Virada de saldo (' || to_char(v_data_orig, 'MM/YYYY') || ' → ' || to_char(v_data_dest, 'MM/YYYY') || ')');
    v_desc_dest := COALESCE(NULLIF(TRIM(p_descricao), ''), 'Saldo recebido de ' || to_char(v_data_orig, 'MM/YYYY'));

    INSERT INTO public.caixinhas_teto_movimentacoes (
        caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, data
    ) VALUES (
        p_caixinha_id, v_uid, 'ajuste', -ROUND(p_valor, 2), v_cx_saldo, ROUND(v_cx_saldo - p_valor, 2), v_desc_orig, v_data_orig
    );

    INSERT INTO public.caixinhas_teto_movimentacoes (
        caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, data
    ) VALUES (
        p_caixinha_id, v_uid, 'ajuste', ROUND(p_valor, 2), ROUND(v_cx_saldo - p_valor, 2), v_cx_saldo, v_desc_dest, v_data_dest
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

-- 7.3.11 agendar_provisao_divida (10 args)
--        Antes: lia caixinhas_teto sem WHERE user_id = auth.uid() e não validava conta_id/pote_id!
CREATE OR REPLACE FUNCTION public.agendar_provisao_divida(
    p_caixinha_id UUID,
    p_valor NUMERIC,
    p_data_inicio DATE,
    p_conta_id UUID,
    p_pote_id UUID DEFAULT NULL,
    p_recorrente BOOLEAN DEFAULT FALSE,
    p_dia_vencimento INT DEFAULT NULL,
    p_abater_ao_confirmar BOOLEAN DEFAULT FALSE,
    p_substituir_pendentes BOOLEAN DEFAULT FALSE,
    p_descricao TEXT DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid               UUID := auth.uid();
    v_cx                RECORD;
    v_pote_alvo         UUID;
    v_total_guardado    NUMERIC := 0;
    v_falta             NUMERIC := 0;
    v_restante          NUMERIC := 0;
    v_valor_parcela     NUMERIC := ROUND(COALESCE(p_valor, 0), 2);
    v_desc              TEXT;
    v_dia_alvo          INT;
    v_dt_base           DATE;
    v_dt_parcela        DATE;
    v_ano               INT;
    v_mes               INT;
    v_ult_dia           INT;
    v_rec_id            UUID := NULL;
    v_qtd_parcelas      INT := 0;
    v_idx               INT := 0;
    v_val_atual         NUMERIC := 0;
    v_ids_criados       UUID[] := ARRAY[]::UUID[];
    v_novo_id           UUID;
    v_ultima_dt         DATE;
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;
    IF p_caixinha_id IS NULL THEN
        RAISE EXCEPTION 'Provisão de dívida exige um DemBox vinculado (caixinha_id)' USING ERRCODE = 'check_violation';
    END IF;
    IF p_conta_id IS NULL THEN
        RAISE EXCEPTION 'Provisão de dívida exige uma conta bancária de origem (conta_id)' USING ERRCODE = 'check_violation';
    END IF;
    IF v_valor_parcela <= 0 THEN
        RAISE EXCEPTION 'Valor da provisão deve ser maior que zero';
    END IF;

    SELECT * INTO v_cx FROM public.caixinhas_teto
     WHERE id = p_caixinha_id AND user_id = v_uid
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'DemBox de dívida não encontrado' USING ERRCODE = '42501';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM public.contas c
         WHERE c.id = p_conta_id AND COALESCE(c.user_id, c.perfil_id) = v_uid
    ) THEN
        RAISE EXCEPTION 'Conta bancária de origem não encontrada.' USING ERRCODE = '42501';
    END IF;

    v_pote_alvo := COALESCE(p_pote_id, v_cx.pote_id);
    IF v_pote_alvo IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.potes p WHERE p.id = v_pote_alvo AND p.user_id = v_uid
    ) THEN
        RAISE EXCEPTION 'Pote financeiro inválido.' USING ERRCODE = '42501';
    END IF;

    v_desc := COALESCE(NULLIF(TRIM(p_descricao), ''), 'Provisão Dívida · ' || v_cx.nome);
    v_dt_base := COALESCE(p_data_inicio, CURRENT_DATE);
    v_dia_alvo := LEAST(31, GREATEST(1, COALESCE(p_dia_vencimento, EXTRACT(DAY FROM v_dt_base)::INT)));

    IF EXISTS (
        SELECT 1 FROM public.caixinhas_teto_movimentacoes
         WHERE caixinha_id = p_caixinha_id AND user_id = v_uid AND tipo IN ('injecao', 'ajuste')
    ) THEN
        SELECT COALESCE(SUM(valor), 0)
          INTO v_total_guardado
          FROM public.caixinhas_teto_movimentacoes
         WHERE caixinha_id = p_caixinha_id AND user_id = v_uid AND tipo IN ('injecao', 'ajuste');
    ELSE
        SELECT COALESCE(SUM(valor), 0)
          INTO v_total_guardado
          FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_uid
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND status = 'Pago';
    END IF;

    v_total_guardado := GREATEST(0, ROUND(COALESCE(v_total_guardado, 0), 2));
    v_falta := GREATEST(0, ROUND(COALESCE(v_cx.valor_meta, 0) - v_total_guardado, 2));

    IF COALESCE(v_cx.valor_meta, 0) > 0 AND v_falta <= 0 THEN
        RETURN jsonb_build_object(
            'sucesso', true, 'qtd_criadas', 0, 'falta_guardar', 0,
            'mensagem', 'Dívida já atingiu 100% do valor total.'
        );
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'on', true);

    IF p_substituir_pendentes THEN
        DELETE FROM public.lancamentos
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_uid
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento';

        UPDATE public.transacoes_recorrentes
           SET ativo = FALSE
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_uid
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND ativo = TRUE;
    END IF;

    UPDATE public.caixinhas_teto
       SET conta_id = COALESCE(p_conta_id, conta_id),
           pote_id  = COALESCE(v_pote_alvo, pote_id),
           atualizado_em = NOW()
     WHERE id = p_caixinha_id AND user_id = v_uid;

    IF NOT COALESCE(p_recorrente, FALSE) THEN
        v_val_atual := CASE
            WHEN COALESCE(v_cx.valor_meta, 0) > 0 THEN LEAST(v_valor_parcela, v_falta)
            ELSE v_valor_parcela
        END;

        v_ano := EXTRACT(YEAR FROM v_dt_base)::INT;
        v_mes := EXTRACT(MONTH FROM v_dt_base)::INT;
        v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
        v_dt_parcela := make_date(v_ano, v_mes, LEAST(v_dia_alvo, v_ult_dia));

        INSERT INTO public.lancamentos (
            user_id, perfil_id, tipo, subtipo, forma_movimentacao,
            conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
            valor, data, data_vencimento, descricao, status,
            tipo_recorrencia, abater_ao_confirmar, parcela_atual, total_parcelas
        ) VALUES (
            v_uid, v_uid, 'Despesa', 'Provisionamento', 'Débito',
            p_conta_id, v_cx.categoria_id, v_cx.subcategoria_id, v_pote_alvo, p_caixinha_id,
            v_val_atual, v_dt_parcela, v_dt_parcela, v_desc, 'Pendente',
            'unica', COALESCE(p_abater_ao_confirmar, FALSE), 1, 1
        )
        RETURNING id INTO v_novo_id;

        v_ids_criados := array_append(v_ids_criados, v_novo_id);
        PERFORM set_config('dembase.recalculando_divida', 'off', true);

        RETURN jsonb_build_object(
            'sucesso', true, 'recorrente', false, 'qtd_criadas', 1,
            'lancamento_ids', to_jsonb(v_ids_criados),
            'valor_total_agendado', v_val_atual, 'falta_guardar', v_falta
        );
    END IF;

    IF COALESCE(v_cx.valor_meta, 0) <= 0 THEN
        PERFORM set_config('dembase.recalculando_divida', 'off', true);
        RAISE EXCEPTION 'Defina o Valor Total da Dívida para agendar provisão recorrente';
    END IF;

    v_qtd_parcelas := LEAST(120, CEIL(v_falta / v_valor_parcela)::INT);

    v_ano := EXTRACT(YEAR FROM v_dt_base)::INT;
    v_mes := EXTRACT(MONTH FROM v_dt_base)::INT;
    v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
    v_dt_parcela := make_date(v_ano, v_mes, LEAST(v_dia_alvo, v_ult_dia));

    INSERT INTO public.transacoes_recorrentes (
        user_id, tipo, subtipo, forma_movimentacao,
        conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
        valor, descricao, frequencia, data_inicio, ativo, modo,
        status_padrao, quantidade, abater_ao_confirmar
    ) VALUES (
        v_uid, 'Despesa', 'Provisionamento', 'Débito',
        p_conta_id, v_cx.categoria_id, v_cx.subcategoria_id, v_pote_alvo, p_caixinha_id,
        v_valor_parcela, v_desc, 'mensal', v_dt_parcela, TRUE, 'fixa',
        'Pendente', v_qtd_parcelas, COALESCE(p_abater_ao_confirmar, FALSE)
    )
    RETURNING id INTO v_rec_id;

    v_restante := v_falta;
    v_ultima_dt := v_dt_parcela;

    FOR v_idx IN 0..(v_qtd_parcelas - 1) LOOP
        EXIT WHEN v_restante <= 0;

        v_dt_parcela := (make_date(EXTRACT(YEAR FROM v_dt_base)::INT, EXTRACT(MONTH FROM v_dt_base)::INT, 1) + (v_idx || ' month')::interval)::DATE;
        v_ano := EXTRACT(YEAR FROM v_dt_parcela)::INT;
        v_mes := EXTRACT(MONTH FROM v_dt_parcela)::INT;
        v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
        v_dt_parcela := make_date(v_ano, v_mes, LEAST(v_dia_alvo, v_ult_dia));

        v_val_atual := LEAST(v_valor_parcela, v_restante);
        v_restante := ROUND(v_restante - v_val_atual, 2);
        v_ultima_dt := v_dt_parcela;

        INSERT INTO public.lancamentos (
            user_id, perfil_id, tipo, subtipo, forma_movimentacao,
            conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
            valor, data, data_vencimento, descricao, status,
            recorrente_id, serie_id, tipo_recorrencia, abater_ao_confirmar,
            parcela_atual, total_parcelas
        ) VALUES (
            v_uid, v_uid, 'Despesa', 'Provisionamento', 'Débito',
            p_conta_id, v_cx.categoria_id, v_cx.subcategoria_id, v_pote_alvo, p_caixinha_id,
            v_val_atual, v_dt_parcela, v_dt_parcela, v_desc, 'Pendente',
            v_rec_id, v_rec_id, 'fixa', COALESCE(p_abater_ao_confirmar, FALSE),
            v_idx + 1, v_qtd_parcelas
        )
        RETURNING id INTO v_novo_id;

        v_ids_criados := array_append(v_ids_criados, v_novo_id);
    END LOOP;

    UPDATE public.transacoes_recorrentes
       SET data_fim = v_ultima_dt,
           ultimo_lancamento = v_ultima_dt,
           quantidade = array_length(v_ids_criados, 1)
     WHERE id = v_rec_id AND user_id = v_uid;

    PERFORM set_config('dembase.recalculando_divida', 'off', true);

    RETURN jsonb_build_object(
        'sucesso', true, 'recorrente', true, 'recorrente_id', v_rec_id,
        'qtd_criadas', COALESCE(array_length(v_ids_criados, 1), 0),
        'lancamento_ids', to_jsonb(v_ids_criados),
        'data_fim', v_ultima_dt::TEXT,
        'valor_total_agendado', v_falta, 'falta_guardar', v_falta
    );
END;
$$;

-- 7.3.12 deslocar_parcela_divida_mes / rebalancear_parcela_divida / redistribuir_parcelas_divida_padrao
--        Antes: ZERO checagem de auth.uid() — IDOR total sobre cronogramas de dívidas de terceiros!
CREATE OR REPLACE FUNCTION public.deslocar_parcela_divida_mes(
    p_lancamento_id UUID,
    p_nova_data DATE,
    p_modo TEXT DEFAULT 'cascata'
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid           UUID := auth.uid();
    v_lanc          RECORD;
    v_cx            RECORD;
    v_dt_orig       DATE;
    v_ym_orig       TEXT;
    v_ym_dest       TEXT;
    v_delta_meses   INT;
    v_pulados       TEXT[] := ARRAY[]::TEXT[];
    v_item          RECORD;
    v_dt_novo       DATE;
    v_ano           INT;
    v_mes           INT;
    v_ult_dia       INT;
    v_dest_id       UUID;
    v_dest_val      NUMERIC;
    v_res_recalc    JSONB;
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;

    SELECT * INTO v_lanc FROM public.lancamentos
     WHERE id = p_lancamento_id AND (user_id = v_uid OR perfil_id = v_uid);
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Lançamento de provisão não encontrado' USING ERRCODE = '42501';
    END IF;
    IF v_lanc.status = 'Pago' THEN
        RAISE EXCEPTION 'Parcela já Paga não pode ser deslocada em cascata';
    END IF;
    IF v_lanc.caixinha_id IS NULL THEN
        RAISE EXCEPTION 'Provisão sem DemBox vinculado';
    END IF;

    SELECT * INTO v_cx FROM public.caixinhas_teto
     WHERE id = v_lanc.caixinha_id AND user_id = v_uid;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'DemBox de dívida não encontrado' USING ERRCODE = '42501';
    END IF;

    v_dt_orig := COALESCE(v_lanc.data_vencimento, v_lanc.data);
    v_ym_orig := to_char(v_dt_orig, 'YYYY-MM');
    v_ym_dest := to_char(p_nova_data, 'YYYY-MM');

    IF v_ym_orig = v_ym_dest THEN
        UPDATE public.lancamentos
           SET data = p_nova_data, data_vencimento = p_nova_data, atualizado_em = NOW()
         WHERE id = p_lancamento_id AND (user_id = v_uid OR perfil_id = v_uid);
        RETURN jsonb_build_object('sucesso', true, 'acao', 'apenas_dia', 'nova_data', p_nova_data::TEXT);
    END IF;

    v_delta_meses := (EXTRACT(YEAR FROM p_nova_data)::INT - EXTRACT(YEAR FROM v_dt_orig)::INT) * 12
                   + (EXTRACT(MONTH FROM p_nova_data)::INT - EXTRACT(MONTH FROM v_dt_orig)::INT);

    SELECT COALESCE(array_agg(DISTINCT LEFT(TRIM(elem), 7)), ARRAY[]::TEXT[])
      INTO v_pulados
      FROM jsonb_array_elements_text(COALESCE(v_cx.meses_pulados, '[]'::jsonb)) elem
     WHERE LENGTH(TRIM(elem)) >= 7;

    IF NOT (v_ym_orig = ANY(v_pulados)) THEN
        v_pulados := array_append(v_pulados, v_ym_orig);
    END IF;
    v_pulados := array_remove(v_pulados, v_ym_dest);

    PERFORM set_config('dembase.recalculando_divida', 'on', true);

    UPDATE public.caixinhas_teto
       SET meses_pulados = to_jsonb(ARRAY(SELECT DISTINCT unnest(v_pulados) ORDER BY 1)),
           atualizado_em = NOW()
     WHERE id = v_lanc.caixinha_id AND user_id = v_uid;

    IF lower(COALESCE(p_modo, 'cascata')) = 'cascata' THEN
        IF v_delta_meses >= 0 THEN
            FOR v_item IN
                SELECT id, COALESCE(data_vencimento, data) AS dt_ref
                  FROM public.lancamentos
                 WHERE caixinha_id = v_lanc.caixinha_id
                   AND user_id = v_uid
                   AND status = 'Pendente'
                   AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
                   AND COALESCE(data_vencimento, data) >= v_dt_orig
                 ORDER BY COALESCE(data_vencimento, data) DESC, id DESC
            LOOP
                IF v_item.id = p_lancamento_id THEN
                    v_dt_novo := p_nova_data;
                ELSE
                    v_dt_novo := (date_trunc('month', v_item.dt_ref) + (v_delta_meses || ' month')::interval)::DATE;
                    v_ano := EXTRACT(YEAR FROM v_dt_novo)::INT;
                    v_mes := EXTRACT(MONTH FROM v_dt_novo)::INT;
                    v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
                    v_dt_novo := make_date(v_ano, v_mes, LEAST(EXTRACT(DAY FROM v_item.dt_ref)::INT, v_ult_dia));
                END IF;
                UPDATE public.lancamentos
                   SET data = v_dt_novo, data_vencimento = v_dt_novo, atualizado_em = NOW()
                 WHERE id = v_item.id AND user_id = v_uid;
            END LOOP;
        ELSE
            FOR v_item IN
                SELECT id, COALESCE(data_vencimento, data) AS dt_ref
                  FROM public.lancamentos
                 WHERE caixinha_id = v_lanc.caixinha_id
                   AND user_id = v_uid
                   AND status = 'Pendente'
                   AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
                   AND COALESCE(data_vencimento, data) >= v_dt_orig
                 ORDER BY COALESCE(data_vencimento, data) ASC, id ASC
            LOOP
                IF v_item.id = p_lancamento_id THEN
                    v_dt_novo := p_nova_data;
                ELSE
                    v_dt_novo := (date_trunc('month', v_item.dt_ref) + (v_delta_meses || ' month')::interval)::DATE;
                    v_ano := EXTRACT(YEAR FROM v_dt_novo)::INT;
                    v_mes := EXTRACT(MONTH FROM v_dt_novo)::INT;
                    v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
                    v_dt_novo := make_date(v_ano, v_mes, LEAST(EXTRACT(DAY FROM v_item.dt_ref)::INT, v_ult_dia));
                END IF;
                UPDATE public.lancamentos
                   SET data = v_dt_novo, data_vencimento = v_dt_novo, atualizado_em = NOW()
                 WHERE id = v_item.id AND user_id = v_uid;
            END LOOP;
        END IF;
    ELSE
        SELECT id, valor
          INTO v_dest_id, v_dest_val
          FROM public.lancamentos
         WHERE caixinha_id = v_lanc.caixinha_id
           AND user_id = v_uid
           AND status = 'Pendente'
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND id <> p_lancamento_id
           AND to_char(COALESCE(data_vencimento, data), 'YYYY-MM') = v_ym_dest
         ORDER BY COALESCE(data_vencimento, data) ASC
         LIMIT 1;

        IF v_dest_id IS NOT NULL THEN
            UPDATE public.lancamentos
               SET valor = ROUND(COALESCE(v_dest_val, 0) + COALESCE(v_lanc.valor, 0), 2),
                   valor_personalizado = TRUE,
                   atualizado_em = NOW()
             WHERE id = v_dest_id AND user_id = v_uid;
            DELETE FROM public.lancamentos WHERE id = p_lancamento_id AND user_id = v_uid;
        ELSE
            UPDATE public.lancamentos
               SET data = p_nova_data, data_vencimento = p_nova_data, atualizado_em = NOW()
             WHERE id = p_lancamento_id AND user_id = v_uid;
        END IF;
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'off', true);
    v_res_recalc := public.fn_recalcular_provisoes_divida(v_lanc.caixinha_id);

    RETURN jsonb_build_object(
        'sucesso', true,
        'acao', lower(COALESCE(p_modo, 'cascata')),
        'delta_meses', v_delta_meses,
        'mes_pulado', v_ym_orig,
        'recalculo', v_res_recalc
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.rebalancear_parcela_divida(
    p_caixinha_id UUID,
    p_lancamento_id UUID DEFAULT NULL,
    p_novo_valor NUMERIC DEFAULT 0,
    p_mes_referencia TEXT DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid           UUID := auth.uid();
    v_cx            RECORD;
    v_lanc          RECORD;
    v_rec           RECORD;
    v_val           NUMERIC := ROUND(COALESCE(p_novo_valor, 0), 2);
    v_ym            TEXT;
    v_pulados       TEXT[] := ARRAY[]::TEXT[];
    v_ano           INT;
    v_mes           INT;
    v_dia_alvo      INT := 10;
    v_ult_dia       INT;
    v_dt_nova       DATE;
    v_res_recalc    JSONB;
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;

    SELECT * INTO v_cx FROM public.caixinhas_teto
     WHERE id = p_caixinha_id AND user_id = v_uid;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'DemBox de dívida não encontrado' USING ERRCODE = '42501';
    END IF;

    SELECT COALESCE(array_agg(DISTINCT LEFT(TRIM(elem), 7)), ARRAY[]::TEXT[])
      INTO v_pulados
      FROM jsonb_array_elements_text(COALESCE(v_cx.meses_pulados, '[]'::jsonb)) elem
     WHERE LENGTH(TRIM(elem)) >= 7;

    IF p_lancamento_id IS NOT NULL THEN
        SELECT * INTO v_lanc FROM public.lancamentos
         WHERE id = p_lancamento_id AND caixinha_id = p_caixinha_id AND user_id = v_uid;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Parcela pendente não encontrada nesta dívida';
        END IF;
        IF v_lanc.status = 'Pago' THEN
            RAISE EXCEPTION 'Parcelas já Pagas são imutáveis e não podem ser alteradas pelo rebalanceamento';
        END IF;
        v_ym := to_char(COALESCE(v_lanc.data_vencimento, v_lanc.data), 'YYYY-MM');
    ELSE
        v_ym := LEFT(TRIM(COALESCE(p_mes_referencia, '')), 7);
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'on', true);

    IF v_val <= 0 THEN
        IF p_lancamento_id IS NOT NULL THEN
            DELETE FROM public.lancamentos WHERE id = p_lancamento_id AND user_id = v_uid;
        END IF;
        IF v_ym IS NOT NULL AND LENGTH(v_ym) = 7 AND NOT (v_ym = ANY(v_pulados)) THEN
            v_pulados := array_append(v_pulados, v_ym);
        END IF;
        UPDATE public.caixinhas_teto
           SET meses_pulados = to_jsonb(ARRAY(SELECT DISTINCT unnest(v_pulados) ORDER BY 1)),
               atualizado_em = NOW()
         WHERE id = p_caixinha_id AND user_id = v_uid;
    ELSE
        IF v_ym IS NOT NULL AND LENGTH(v_ym) = 7 THEN
            v_pulados := array_remove(v_pulados, v_ym);
            UPDATE public.caixinhas_teto
               SET meses_pulados = to_jsonb(ARRAY(SELECT DISTINCT unnest(v_pulados) ORDER BY 1)),
                   atualizado_em = NOW()
             WHERE id = p_caixinha_id AND user_id = v_uid;
        END IF;

        IF p_lancamento_id IS NOT NULL THEN
            UPDATE public.lancamentos
               SET valor = v_val, valor_personalizado = TRUE, atualizado_em = NOW()
             WHERE id = p_lancamento_id AND user_id = v_uid;
        ELSIF v_ym IS NOT NULL AND LENGTH(v_ym) = 7 THEN
            SELECT *
              INTO v_rec
              FROM public.transacoes_recorrentes
             WHERE caixinha_id = p_caixinha_id
               AND user_id = v_uid
               AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
             ORDER BY ativo DESC, criado_em DESC
             LIMIT 1;

            v_ano := SUBSTRING(v_ym FROM 1 FOR 4)::INT;
            v_mes := SUBSTRING(v_ym FROM 6 FOR 2)::INT;
            v_dia_alvo := COALESCE(EXTRACT(DAY FROM v_rec.data_inicio)::INT, 10);
            v_ult_dia := EXTRACT(DAY FROM (make_date(v_ano, v_mes, 1) + INTERVAL '1 month' - INTERVAL '1 day'))::INT;
            v_dt_nova := make_date(v_ano, v_mes, LEAST(v_dia_alvo, v_ult_dia));

            INSERT INTO public.lancamentos (
                user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                conta_id, categoria_id, subcategoria_id, pote_id, caixinha_id,
                valor, data, data_vencimento, descricao, status,
                recorrente_id, serie_id, tipo_recorrencia,
                abater_ao_confirmar, valor_personalizado
            ) VALUES (
                v_uid, v_uid, 'Despesa', 'Provisionamento', 'Débito',
                COALESCE(v_rec.conta_id, v_cx.conta_id), v_cx.categoria_id, v_cx.subcategoria_id,
                COALESCE(v_rec.pote_id, v_cx.pote_id), p_caixinha_id,
                v_val, v_dt_nova, v_dt_nova,
                COALESCE(v_rec.descricao, 'Provisão Dívida · ' || v_cx.nome),
                'Pendente',
                v_rec.id, v_rec.id, CASE WHEN v_rec.id IS NOT NULL THEN 'fixa' ELSE 'unica' END,
                COALESCE(v_rec.abater_ao_confirmar, FALSE), TRUE
            );
        END IF;
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'off', true);
    v_res_recalc := public.fn_recalcular_provisoes_divida(p_caixinha_id);

    RETURN jsonb_build_object(
        'sucesso', true, 'caixinha_id', p_caixinha_id,
        'mes_ref', v_ym, 'novo_valor', v_val, 'recalculo', v_res_recalc
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.redistribuir_parcelas_divida_padrao(
    p_caixinha_id UUID,
    p_valor_base NUMERIC DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid UUID := auth.uid();
    v_res JSONB;
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM public.caixinhas_teto WHERE id = p_caixinha_id AND user_id = v_uid
    ) THEN
        RAISE EXCEPTION 'DemBox de dívida não encontrado' USING ERRCODE = '42501';
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'on', true);

    UPDATE public.caixinhas_teto
       SET meses_pulados = '[]'::jsonb, atualizado_em = NOW()
     WHERE id = p_caixinha_id AND user_id = v_uid;

    UPDATE public.lancamentos
       SET valor_personalizado = FALSE, atualizado_em = NOW()
     WHERE caixinha_id = p_caixinha_id
       AND user_id = v_uid
       AND status = 'Pendente'
       AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento';

    IF p_valor_base IS NOT NULL AND p_valor_base > 0 THEN
        UPDATE public.transacoes_recorrentes
           SET valor = ROUND(p_valor_base, 2)
         WHERE caixinha_id = p_caixinha_id
           AND user_id = v_uid
           AND lower(COALESCE(TRIM(subtipo), '')) = 'provisionamento'
           AND ativo = TRUE;
    END IF;

    PERFORM set_config('dembase.recalculando_divida', 'off', true);
    v_res := public.fn_recalcular_provisoes_divida(p_caixinha_id);
    RETURN jsonb_build_object('sucesso', true, 'caixinha_id', p_caixinha_id, 'recalculo', v_res);
END;
$$;

-- 7.3.13 atualizar_serie / excluir_serie / fn_aplicar_vinculo_dembox_serie
--        Antes: ZERO validação de auth.uid() — IDOR crítico (edição/exclusão de séries alheias)!
CREATE OR REPLACE FUNCTION public.atualizar_serie(
    p_serie_id uuid,
    p_dados jsonb,
    p_a_partir_de date DEFAULT NULL::date
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_uid      UUID := auth.uid();
    v_afetados INT := 0;
    v_rec_id   UUID;
    v_tem_cx   BOOLEAN := p_dados ? 'caixinha_id';
    v_cx       UUID := NULLIF(trim(COALESCE(p_dados->>'caixinha_id', '')), '')::uuid;
    v_forma    TEXT := NULLIF(trim(COALESCE(p_dados->>'forma_movimentacao', '')), '');
    v_cartao   UUID := NULLIF(trim(COALESCE(p_dados->>'cartao_id', '')), '')::uuid;
    v_conta    UUID := NULLIF(trim(COALESCE(p_dados->>'conta_id', '')), '')::uuid;
    v_cat      UUID := NULLIF(trim(COALESCE(p_dados->>'categoria_id', '')), '')::uuid;
    v_subcat   UUID := NULLIF(trim(COALESCE(p_dados->>'subcategoria_id', '')), '')::uuid;
    v_pote     UUID := NULLIF(trim(COALESCE(p_dados->>'pote_id', '')), '')::uuid;
    v_ids      UUID[];
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;

    IF v_forma IS NOT NULL AND lower(v_forma) LIKE '%caixinha%' AND v_cx IS NULL THEN
        RAISE EXCEPTION 'Forma Caixinha exige um DemBox vinculado (caixinha_id)' USING ERRCODE = 'check_violation';
    END IF;

    -- Validação anti-IDOR de todas as FKs eventualmente fornecidas no JSON
    IF v_cx IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.caixinhas_teto WHERE id = v_cx AND user_id = v_uid) THEN
        RAISE EXCEPTION 'DemBox inválido.' USING ERRCODE = '42501';
    END IF;
    IF v_cartao IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.cartoes WHERE id = v_cartao AND user_id = v_uid) THEN
        RAISE EXCEPTION 'Cartão inválido.' USING ERRCODE = '42501';
    END IF;
    IF v_conta IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.contas WHERE id = v_conta AND COALESCE(user_id, perfil_id) = v_uid) THEN
        RAISE EXCEPTION 'Conta inválida.' USING ERRCODE = '42501';
    END IF;
    IF v_cat IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.categorias WHERE id = v_cat AND COALESCE(user_id, perfil_id) = v_uid) THEN
        RAISE EXCEPTION 'Categoria inválida.' USING ERRCODE = '42501';
    END IF;
    IF v_subcat IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.subcategorias WHERE id = v_subcat AND user_id = v_uid) THEN
        RAISE EXCEPTION 'Subcategoria inválida.' USING ERRCODE = '42501';
    END IF;
    IF v_pote IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.potes WHERE id = v_pote AND user_id = v_uid) THEN
        RAISE EXCEPTION 'Pote inválido.' USING ERRCODE = '42501';
    END IF;

    SELECT array_agg(id) INTO v_ids
      FROM public.lancamentos
     WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id)
       AND (user_id = v_uid OR perfil_id = v_uid)
       AND (p_a_partir_de IS NULL OR data >= p_a_partir_de);

    UPDATE public.lancamentos
    SET
        descricao = COALESCE(NULLIF(trim(p_dados->>'descricao'), ''), descricao),
        categoria_id = CASE WHEN p_dados ? 'categoria_id' THEN v_cat ELSE categoria_id END,
        subcategoria_id = CASE WHEN p_dados ? 'subcategoria_id' THEN v_subcat ELSE subcategoria_id END,
        conta_id = CASE WHEN v_tem_cx AND v_cx IS NOT NULL THEN NULL WHEN p_dados ? 'conta_id' THEN v_conta ELSE conta_id END,
        cartao_id = CASE WHEN v_tem_cx AND v_cx IS NOT NULL THEN NULL WHEN p_dados ? 'cartao_id' THEN v_cartao ELSE cartao_id END,
        fatura_id = CASE
            WHEN v_tem_cx AND v_cx IS NOT NULL THEN NULL
            WHEN v_tem_cx AND v_cx IS NULL AND caixinha_id IS NOT NULL AND v_cartao IS NOT NULL THEN fn_obter_ou_criar_fatura_para_compra(v_cartao, v_uid, data)
            WHEN v_tem_cx AND v_cx IS NULL AND caixinha_id IS NOT NULL AND p_dados ? 'conta_id' THEN NULL
            ELSE fatura_id END,
        caixinha_id = CASE WHEN v_tem_cx AND lower(COALESCE(subtipo, '')) <> 'provisionamento' THEN v_cx ELSE caixinha_id END,
        pote_id = CASE WHEN p_dados ? 'pote_id' THEN v_pote ELSE pote_id END,
        forma_movimentacao = CASE WHEN v_tem_cx AND v_cx IS NOT NULL AND lower(COALESCE(subtipo, '')) <> 'provisionamento' THEN 'Caixinha' ELSE COALESCE(v_forma, forma_movimentacao) END,
        subtipo = CASE WHEN v_tem_cx AND v_cx IS NOT NULL AND lower(COALESCE(subtipo, '')) <> 'provisionamento' THEN 'Consumo Caixinha' ELSE COALESCE(NULLIF(trim(p_dados->>'subtipo'), ''), subtipo) END,
        regra = CASE
            WHEN p_dados ? 'regra' AND p_dados->>'regra' IN ('Essencial', 'Estilo de Vida', 'Investimento')
            THEN (p_dados->>'regra')::regra_financeira ELSE regra END,
        valor = CASE WHEN p_dados ? 'valor' AND NULLIF(p_dados->>'valor', '') IS NOT NULL THEN (p_dados->>'valor')::numeric ELSE valor END,
        atualizado_em = NOW()
    WHERE id = ANY(COALESCE(v_ids, ARRAY[]::uuid[]))
      AND (user_id = v_uid OR perfil_id = v_uid);

    GET DIAGNOSTICS v_afetados = ROW_COUNT;

    SELECT DISTINCT recorrente_id INTO v_rec_id
      FROM public.lancamentos
     WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id)
       AND (user_id = v_uid OR perfil_id = v_uid)
       AND recorrente_id IS NOT NULL
     LIMIT 1;

    IF v_rec_id IS NOT NULL THEN
        UPDATE public.transacoes_recorrentes
        SET
            descricao = COALESCE(NULLIF(trim(p_dados->>'descricao'), ''), descricao),
            categoria_id = CASE WHEN p_dados ? 'categoria_id' THEN v_cat ELSE categoria_id END,
            subcategoria_id = CASE WHEN p_dados ? 'subcategoria_id' THEN v_subcat ELSE subcategoria_id END,
            conta_id = CASE WHEN v_tem_cx AND v_cx IS NOT NULL THEN NULL WHEN p_dados ? 'conta_id' THEN v_conta ELSE conta_id END,
            cartao_id = CASE WHEN v_tem_cx AND v_cx IS NOT NULL THEN NULL WHEN p_dados ? 'cartao_id' THEN v_cartao ELSE cartao_id END,
            caixinha_id = CASE WHEN v_tem_cx THEN v_cx ELSE caixinha_id END,
            pote_id = CASE WHEN p_dados ? 'pote_id' THEN v_pote ELSE pote_id END,
            forma_movimentacao = CASE WHEN v_tem_cx AND v_cx IS NOT NULL THEN 'Caixinha' ELSE COALESCE(v_forma, forma_movimentacao) END,
            subtipo = CASE WHEN v_tem_cx AND v_cx IS NOT NULL THEN 'Consumo Caixinha' ELSE COALESCE(NULLIF(trim(p_dados->>'subtipo'), ''), subtipo) END,
            regra = CASE
                WHEN p_dados ? 'regra' AND p_dados->>'regra' IN ('Essencial', 'Estilo de Vida', 'Investimento')
                THEN p_dados->>'regra' ELSE regra END,
            valor = CASE WHEN p_dados ? 'valor' AND NULLIF(p_dados->>'valor', '') IS NOT NULL THEN (p_dados->>'valor')::numeric ELSE valor END
        WHERE id = v_rec_id AND user_id = v_uid;
    END IF;

    RETURN jsonb_build_object('sucesso', true, 'afetados', v_afetados);
END;
$function$;

CREATE OR REPLACE FUNCTION public.excluir_serie(
    p_serie_id UUID,
    p_a_partir_de DATE DEFAULT NULL
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid      UUID := auth.uid();
    v_afetados INT := 0;
    v_rec_id   UUID;
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;

    SELECT DISTINCT recorrente_id INTO v_rec_id
      FROM public.lancamentos
     WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id)
       AND (user_id = v_uid OR perfil_id = v_uid)
       AND recorrente_id IS NOT NULL
     LIMIT 1;

    IF p_a_partir_de IS NULL THEN
        DELETE FROM public.lancamentos
         WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id)
           AND (user_id = v_uid OR perfil_id = v_uid);
    ELSE
        DELETE FROM public.lancamentos
         WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id)
           AND (user_id = v_uid OR perfil_id = v_uid)
           AND data >= p_a_partir_de;
    END IF;

    GET DIAGNOSTICS v_afetados = ROW_COUNT;

    IF v_rec_id IS NOT NULL AND (p_a_partir_de IS NULL OR p_a_partir_de <= CURRENT_DATE) THEN
        UPDATE public.transacoes_recorrentes
           SET ativo = FALSE
         WHERE id = v_rec_id AND user_id = v_uid;
    END IF;

    RETURN jsonb_build_object('sucesso', true, 'afetados', v_afetados);
END;
$$;

CREATE OR REPLACE FUNCTION public.fn_aplicar_vinculo_dembox_serie(
    p_serie_id uuid,
    p_caixinha_id uuid,
    p_a_partir_de date DEFAULT NULL,
    p_dados jsonb DEFAULT '{}'::jsonb
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_uid      UUID := auth.uid();
    v_afetados INT := 0;
    v_rec_id   UUID;
    v_conta    UUID := NULLIF(p_dados->>'conta_id', '')::uuid;
    v_cartao   UUID := NULLIF(p_dados->>'cartao_id', '')::uuid;
    v_forma    TEXT := NULLIF(trim(COALESCE(p_dados->>'forma_movimentacao', '')), '');
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;

    IF p_caixinha_id IS NULL AND v_conta IS NULL AND v_cartao IS NULL THEN
        RAISE EXCEPTION 'Desvincular exige conta ou cartao de origem';
    END IF;

    IF p_caixinha_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.caixinhas_teto WHERE id = p_caixinha_id AND user_id = v_uid
    ) THEN
        RAISE EXCEPTION 'DemBox inválido.' USING ERRCODE = '42501';
    END IF;
    IF v_conta IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.contas WHERE id = v_conta AND COALESCE(user_id, perfil_id) = v_uid
    ) THEN
        RAISE EXCEPTION 'Conta inválida.' USING ERRCODE = '42501';
    END IF;
    IF v_cartao IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.cartoes WHERE id = v_cartao AND user_id = v_uid
    ) THEN
        RAISE EXCEPTION 'Cartão inválido.' USING ERRCODE = '42501';
    END IF;

    IF p_caixinha_id IS NOT NULL THEN
        UPDATE public.lancamentos
           SET caixinha_id = p_caixinha_id, conta_id = NULL, cartao_id = NULL, fatura_id = NULL,
               subtipo = 'Consumo Caixinha', forma_movimentacao = 'Caixinha', atualizado_em = NOW()
         WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id)
           AND (user_id = v_uid OR perfil_id = v_uid)
           AND lower(COALESCE(subtipo, '')) <> 'provisionamento'
           AND (p_a_partir_de IS NULL OR data >= p_a_partir_de);
    ELSE
        UPDATE public.lancamentos
           SET caixinha_id = NULL, conta_id = v_conta, cartao_id = v_cartao,
               forma_movimentacao = COALESCE(v_forma, 'Pix'),
               subtipo = CASE WHEN subtipo = 'Consumo Caixinha' THEN tipo::text ELSE subtipo END,
               atualizado_em = NOW()
         WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id)
           AND (user_id = v_uid OR perfil_id = v_uid)
           AND lower(COALESCE(subtipo, '')) <> 'provisionamento'
           AND (p_a_partir_de IS NULL OR data >= p_a_partir_de);
    END IF;
    GET DIAGNOSTICS v_afetados = ROW_COUNT;

    SELECT recorrente_id INTO v_rec_id
      FROM public.lancamentos
     WHERE (serie_id = p_serie_id OR recorrente_id = p_serie_id)
       AND (user_id = v_uid OR perfil_id = v_uid)
       AND recorrente_id IS NOT NULL
     LIMIT 1;

    IF v_rec_id IS NOT NULL THEN
        IF p_caixinha_id IS NOT NULL THEN
            UPDATE public.transacoes_recorrentes
               SET caixinha_id = p_caixinha_id, conta_id = NULL, cartao_id = NULL,
                   subtipo = 'Consumo Caixinha', forma_movimentacao = 'Caixinha'
             WHERE id = v_rec_id AND user_id = v_uid;
        ELSE
            UPDATE public.transacoes_recorrentes
               SET caixinha_id = NULL, conta_id = v_conta, cartao_id = v_cartao,
                   forma_movimentacao = COALESCE(v_forma, 'Pix'),
                   subtipo = CASE WHEN subtipo = 'Consumo Caixinha' THEN tipo ELSE subtipo END
             WHERE id = v_rec_id AND user_id = v_uid;
        END IF;
    END IF;

    RETURN jsonb_build_object('sucesso', true, 'afetados', v_afetados, 'recorrente_id', v_rec_id);
END;
$function$;

-- 7.3.14 fn_deslocar_faturas_parcelamento & fn_redimensionar_parcelamento
--        Antes: ZERO checagem de auth.uid() + SQL dinâmico em fn_redimensionar_parcelamento!
CREATE OR REPLACE FUNCTION public.fn_deslocar_faturas_parcelamento(
    p_lancamento_id UUID,
    p_nova_fatura_id UUID,
    p_aplicar_cascata BOOLEAN DEFAULT TRUE
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid              UUID := auth.uid();
    v_lanc             RECORD;
    v_fat_orig         RECORD;
    v_fat_nova         RECORD;
    v_delta            INT;
    v_afetados         INT := 0;
    v_item             RECORD;
    v_target_fat_id    UUID;
    v_novo_mes         INT;
    v_novo_ano         INT;
    v_total_meses      INT;
    v_faturas_afetadas UUID[] := ARRAY[]::UUID[];
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;

    SELECT * INTO v_lanc FROM public.lancamentos
     WHERE id = p_lancamento_id AND (user_id = v_uid OR perfil_id = v_uid);
    IF NOT FOUND THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'Lançamento não encontrado');
    END IF;

    IF p_nova_fatura_id IS NULL OR v_lanc.fatura_id = p_nova_fatura_id THEN
        RETURN jsonb_build_object('sucesso', true, 'afetados', 0, 'delta', 0);
    END IF;

    SELECT id, mes, ano, cartao_id INTO v_fat_orig
      FROM public.faturas WHERE id = v_lanc.fatura_id AND user_id = v_uid;
    SELECT id, mes, ano, cartao_id INTO v_fat_nova
      FROM public.faturas WHERE id = p_nova_fatura_id AND user_id = v_uid;

    IF v_fat_nova IS NULL THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'Fatura de destino não encontrada');
    END IF;

    IF v_fat_orig IS NULL THEN
        v_delta := 0;
    ELSE
        v_delta := (v_fat_nova.ano * 12 + v_fat_nova.mes) - (v_fat_orig.ano * 12 + v_fat_orig.mes);
    END IF;

    IF v_fat_orig IS NOT NULL THEN
        v_faturas_afetadas := array_append(v_faturas_afetadas, v_fat_orig.id);
    END IF;
    v_faturas_afetadas := array_append(v_faturas_afetadas, v_fat_nova.id);

    IF v_lanc.recorrente_id IS NOT NULL
       OR v_lanc.tipo_recorrencia = 'fixa'
       OR COALESCE(v_lanc.total_parcelas, 1) <= 1 THEN

        UPDATE public.lancamentos
           SET fatura_id = p_nova_fatura_id, atualizado_em = NOW()
         WHERE id = p_lancamento_id AND (user_id = v_uid OR perfil_id = v_uid);

        PERFORM public.fn_recalcular_totais_faturas(v_faturas_afetadas);

        RETURN jsonb_build_object(
            'sucesso', true, 'afetados', 1, 'delta', 0,
            'nova_fatura_mes', v_fat_nova.mes, 'nova_fatura_ano', v_fat_nova.ano
        );
    END IF;

    UPDATE public.lancamentos
       SET fatura_id = p_nova_fatura_id,
           data = CASE WHEN (p_aplicar_cascata AND v_delta != 0) THEN (data + (v_delta || ' months')::interval)::date ELSE data END,
           atualizado_em = NOW()
     WHERE id = p_lancamento_id AND (user_id = v_uid OR perfil_id = v_uid);
    v_afetados := 1;

    IF p_aplicar_cascata AND v_lanc.serie_id IS NOT NULL AND v_delta != 0 THEN
        FOR v_item IN
            SELECT l.id, l.fatura_id, l.data, l.parcela_atual, f.mes, f.ano
              FROM public.lancamentos l
              LEFT JOIN public.faturas f ON f.id = l.fatura_id AND f.user_id = v_uid
             WHERE l.serie_id = v_lanc.serie_id
               AND (l.user_id = v_uid OR l.perfil_id = v_uid)
               AND l.id != v_lanc.id
               AND COALESCE(l.parcela_atual, 0) > COALESCE(v_lanc.parcela_atual, 0)
             ORDER BY l.parcela_atual ASC
        LOOP
            IF v_item.mes IS NOT NULL AND v_item.ano IS NOT NULL THEN
                v_total_meses := (v_item.ano * 12 + v_item.mes - 1) + v_delta;
                v_novo_ano := floor(v_total_meses / 12)::int;
                v_novo_mes := (v_total_meses % 12) + 1;

                v_target_fat_id := public.fn_obter_ou_criar_fatura_mes_ano(
                    COALESCE(v_fat_nova.cartao_id, v_lanc.cartao_id),
                    v_uid,
                    v_novo_mes,
                    v_novo_ano
                );

                UPDATE public.lancamentos
                   SET fatura_id = v_target_fat_id,
                       data = (data + (v_delta || ' months')::interval)::date,
                       atualizado_em = NOW()
                 WHERE id = v_item.id AND (user_id = v_uid OR perfil_id = v_uid);

                v_afetados := v_afetados + 1;
                IF v_item.fatura_id IS NOT NULL THEN
                    v_faturas_afetadas := array_append(v_faturas_afetadas, v_item.fatura_id);
                END IF;
                IF v_target_fat_id IS NOT NULL THEN
                    v_faturas_afetadas := array_append(v_faturas_afetadas, v_target_fat_id);
                END IF;
            END IF;
        END LOOP;
    END IF;

    PERFORM public.fn_recalcular_totais_faturas(v_faturas_afetadas);

    RETURN jsonb_build_object(
        'sucesso', true, 'afetados', v_afetados, 'delta', v_delta,
        'nova_fatura_mes', v_fat_nova.mes, 'nova_fatura_ano', v_fat_nova.ano
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.fn_redimensionar_parcelamento(
    p_serie_id UUID,
    p_novo_total INT,
    p_novo_valor_parcela NUMERIC DEFAULT NULL
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid              UUID := auth.uid();
    v_qtd_atual        INT;
    v_pagas_qtd        INT;
    v_max_parcela      INT;
    v_ultima           RECORD;
    v_nova_data        DATE;
    v_nova_fatura      UUID;
    v_novo_mes         INT;
    v_novo_ano         INT;
    v_total_meses      INT;
    v_fat_ult          RECORD;
    v_faturas_afetadas UUID[] := ARRAY[]::UUID[];
    i                  INT;
    v_inseridos        INT := 0;
    v_removidos        INT := 0;
    v_base_desc        TEXT;
    v_desc_item        TEXT;
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;

    IF p_serie_id IS NULL OR p_novo_total < 1 OR p_novo_total > 240 THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'Parâmetros inválidos');
    END IF;

    SELECT COUNT(*), COALESCE(MAX(parcela_atual), 0)
      INTO v_qtd_atual, v_max_parcela
      FROM public.lancamentos
     WHERE serie_id = p_serie_id AND (user_id = v_uid OR perfil_id = v_uid);

    IF v_qtd_atual = 0 THEN
        RETURN jsonb_build_object('sucesso', false, 'erro', 'Compra parcelada não encontrada');
    END IF;

    SELECT COUNT(*) INTO v_pagas_qtd
      FROM public.lancamentos
     WHERE serie_id = p_serie_id
       AND (user_id = v_uid OR perfil_id = v_uid)
       AND status = 'Pago';

    IF p_novo_total < v_pagas_qtd THEN
        RETURN jsonb_build_object(
            'sucesso', false,
            'erro', 'Não é possível reduzir para ' || p_novo_total || 'x pois já existem ' || v_pagas_qtd || ' parcelas pagas no histórico.'
        );
    END IF;

    IF p_novo_total < v_max_parcela THEN
        SELECT array_agg(DISTINCT fatura_id) INTO v_faturas_afetadas
          FROM public.lancamentos
         WHERE serie_id = p_serie_id
           AND (user_id = v_uid OR perfil_id = v_uid)
           AND parcela_atual > p_novo_total;

        DELETE FROM public.lancamentos
         WHERE serie_id = p_serie_id
           AND (user_id = v_uid OR perfil_id = v_uid)
           AND parcela_atual > p_novo_total
           AND status <> 'Pago';
        GET DIAGNOSTICS v_removidos = ROW_COUNT;

        UPDATE public.lancamentos
           SET total_parcelas = p_novo_total,
               valor = COALESCE(p_novo_valor_parcela, valor),
               descricao = CASE
                   WHEN descricao ~ '\s*\(\d+/\d+\)$'
                   THEN regexp_replace(descricao, '\s*\(\d+/\d+\)$', '') || ' (' || parcela_atual || '/' || p_novo_total || ')'
                   ELSE descricao
               END,
               atualizado_em = NOW()
         WHERE serie_id = p_serie_id AND (user_id = v_uid OR perfil_id = v_uid);

        PERFORM public.fn_recalcular_totais_faturas(v_faturas_afetadas);

        RETURN jsonb_build_object('sucesso', true, 'removidos', v_removidos, 'novo_total', p_novo_total);

    ELSIF p_novo_total > v_max_parcela THEN
        SELECT * INTO v_ultima
          FROM public.lancamentos
         WHERE serie_id = p_serie_id AND (user_id = v_uid OR perfil_id = v_uid)
         ORDER BY parcela_atual DESC
         LIMIT 1;

        SELECT id, mes, ano INTO v_fat_ult
          FROM public.faturas WHERE id = v_ultima.fatura_id AND user_id = v_uid;

        v_base_desc := regexp_replace(v_ultima.descricao, '\s*\(\d+/\d+\)$', '');

        UPDATE public.lancamentos
           SET total_parcelas = p_novo_total,
               valor = COALESCE(p_novo_valor_parcela, valor),
               descricao = CASE
                   WHEN descricao ~ '\s*\(\d+/\d+\)$'
                   THEN regexp_replace(descricao, '\s*\(\d+/\d+\)$', '') || ' (' || parcela_atual || '/' || p_novo_total || ')'
                   ELSE descricao
               END,
               atualizado_em = NOW()
         WHERE serie_id = p_serie_id AND (user_id = v_uid OR perfil_id = v_uid);

        FOR i IN (v_max_parcela + 1)..p_novo_total LOOP
            v_nova_data := (v_ultima.data + ((i - v_max_parcela) || ' months')::interval)::date;

            v_nova_fatura := NULL;
            IF v_ultima.cartao_id IS NOT NULL AND v_fat_ult IS NOT NULL THEN
                v_total_meses := (v_fat_ult.ano * 12 + v_fat_ult.mes - 1) + (i - v_max_parcela);
                v_novo_ano := floor(v_total_meses / 12)::int;
                v_novo_mes := (v_total_meses % 12) + 1;

                v_nova_fatura := public.fn_obter_ou_criar_fatura_mes_ano(
                    v_ultima.cartao_id, v_uid, v_novo_mes, v_novo_ano
                );
                v_faturas_afetadas := array_append(v_faturas_afetadas, v_nova_fatura);
            END IF;

            v_desc_item := CASE
                WHEN v_ultima.descricao ~ '\s*\(\d+/\d+\)$'
                THEN v_base_desc || ' (' || i || '/' || p_novo_total || ')'
                ELSE v_ultima.descricao
            END;

            INSERT INTO public.lancamentos (
                user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                conta_id, cartao_id, categoria_id, subcategoria_id, destino_id, pote_id,
                valor, data, hora, descricao, status, regra,
                fatura_id, parcela_atual, total_parcelas, serie_id, tipo_recorrencia
            ) VALUES (
                v_uid, v_uid, v_ultima.tipo, v_ultima.subtipo, v_ultima.forma_movimentacao,
                v_ultima.conta_id, v_ultima.cartao_id, v_ultima.categoria_id, v_ultima.subcategoria_id, v_ultima.destino_id, v_ultima.pote_id,
                COALESCE(p_novo_valor_parcela, v_ultima.valor), v_nova_data, v_ultima.hora, v_desc_item, 'Pendente', v_ultima.regra,
                v_nova_fatura, i, p_novo_total, p_serie_id, 'parcelada'
            );
            v_inseridos := v_inseridos + 1;
        END LOOP;

        PERFORM public.fn_recalcular_totais_faturas(v_faturas_afetadas);

        RETURN jsonb_build_object('sucesso', true, 'inseridos', v_inseridos, 'novo_total', p_novo_total);
    ELSE
        IF p_novo_valor_parcela IS NOT NULL THEN
            UPDATE public.lancamentos
               SET valor = p_novo_valor_parcela, atualizado_em = NOW()
             WHERE serie_id = p_serie_id AND (user_id = v_uid OR perfil_id = v_uid);
        END IF;

        RETURN jsonb_build_object('sucesso', true, 'alterados', 0, 'novo_total', p_novo_total);
    END IF;
END;
$$;

-- 7.3.15 confirmar_repasse_trabalho(p_lancamento_id, p_data_recebimento, p_conta_id)
--        Antes: não validava que p_conta_id pertencia a auth.uid().
CREATE OR REPLACE FUNCTION public.confirmar_repasse_trabalho(
    p_lancamento_id UUID,
    p_data_recebimento DATE DEFAULT CURRENT_DATE,
    p_conta_id UUID DEFAULT NULL
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid       UUID := auth.uid();
    v_lanc      RECORD;
    v_dt_rec    DATE := COALESCE(p_data_recebimento, CURRENT_DATE);
BEGIN
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;

    IF p_conta_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.contas c
         WHERE c.id = p_conta_id AND COALESCE(c.user_id, c.perfil_id) = v_uid
    ) THEN
        RAISE EXCEPTION 'Conta bancária de destino não encontrada.' USING ERRCODE = '42501';
    END IF;

    SELECT *
      INTO v_lanc
      FROM public.lancamentos
     WHERE id = p_lancamento_id
       AND (user_id = v_uid OR perfil_id = v_uid)
     LIMIT 1;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Lançamento de repasse não encontrado.';
    END IF;

    IF lower(COALESCE(v_lanc.tipo, '')) NOT LIKE 'receita%' THEN
        RAISE EXCEPTION 'Apenas receitas podem ser confirmadas como repasse.';
    END IF;

    UPDATE public.lancamentos
       SET status         = 'Pago',
           data_pagamento = v_dt_rec,
           data           = v_dt_rec,
           conta_id       = COALESCE(p_conta_id, conta_id),
           atualizado_em  = now()
     WHERE id = p_lancamento_id
       AND (user_id = v_uid OR perfil_id = v_uid);

    PERFORM public.fn_recalcular_saldos_usuario(v_uid);

    RETURN jsonb_build_object(
        'sucesso',        TRUE,
        'lancamento_id',  p_lancamento_id,
        'status',         'Pago',
        'data_pagamento', v_dt_rec::TEXT,
        'conta_id',       COALESCE(p_conta_id, v_lanc.conta_id)
    );
END;
$$;

-- 7.3.16 gerar_lancamentos_recorrentes(p_ate date)
--        Bloqueia execução sem `auth.uid()` quando chamado por sessões PostgREST,
--        preservando execução administrativa via postgres/service_role (cron).
CREATE OR REPLACE FUNCTION public.gerar_lancamentos_recorrentes(
    p_ate date DEFAULT ((CURRENT_DATE + '1 year'::interval))::date
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_user_id        UUID := auth.uid();
    rec              RECORD;
    v_dt             DATE;
    v_max_dt         DATE;
    v_fatura_id      UUID;
    v_inseridos      INT := 0;
    v_passo          INT;
    v_consumo        BOOLEAN;
    v_eh_prov_divida BOOLEAN;
    v_ate_seguro     DATE := LEAST(COALESCE(p_ate, (CURRENT_DATE + '1 year'::interval)::date), (CURRENT_DATE + '2 years'::interval)::date);
BEGIN
    IF v_user_id IS NULL AND current_setting('role', true) IN ('authenticated', 'anon') THEN
        RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000';
    END IF;

    FOR rec IN
        SELECT *
          FROM public.transacoes_recorrentes
         WHERE ativo = TRUE
           AND modo = 'fixa'
           AND (v_user_id IS NULL OR user_id = v_user_id)
    LOOP
        v_eh_prov_divida := FALSE;
        IF rec.caixinha_id IS NOT NULL AND lower(COALESCE(rec.subtipo, '')) = 'provisionamento' THEN
            SELECT (lower(COALESCE(modalidade, 'provisao_mensal')) IN ('divida', 'quitacao'))
              INTO v_eh_prov_divida
              FROM public.caixinhas_teto
             WHERE id = rec.caixinha_id AND user_id = rec.user_id;
        END IF;
        IF COALESCE(v_eh_prov_divida, FALSE) THEN
            CONTINUE;
        END IF;

        v_consumo := rec.caixinha_id IS NOT NULL
                     AND lower(COALESCE(rec.subtipo, '')) <> 'provisionamento';
        v_dt := COALESCE(rec.ultimo_lancamento, rec.data_inicio);
        v_max_dt := v_dt;
        v_passo := 1;

        LOOP
            v_dt := public.fn_calcular_proxima_data(COALESCE(rec.ultimo_lancamento, rec.data_inicio), rec.frequencia, v_passo);
            EXIT WHEN v_dt > v_ate_seguro OR (rec.data_fim IS NOT NULL AND v_dt > rec.data_fim);

            v_fatura_id := NULL;
            IF rec.cartao_id IS NOT NULL AND NOT v_consumo THEN
                v_fatura_id := public.fn_obter_ou_criar_fatura_para_compra(rec.cartao_id, rec.user_id, v_dt);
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
                rec.valor, v_dt, rec.hora, COALESCE(rec.descricao, rec.tipo, 'Lançamento'),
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
             WHERE id = rec.id AND user_id = rec.user_id;
        END IF;
    END LOOP;

    RETURN jsonb_build_object('sucesso', true, 'total_gerados', v_inseridos);
END;
$function$;

-- 7.3.24 criar_lancamento_com_recorrencia(p_dados jsonb, p_modo text, p_frequencia text, p_quantidade integer, p_valor_modo text)
--        Antes: aceitava fallback `p_dados->>'user_id'` e `p_dados->>'perfil_id'`,
--        não validava ownership das FKs do JSON (contornando RLS por ser SECURITY
--        DEFINER / BYPASSRLS), e fazia upsert em `public.destinos` e leitura em
--        `public.faturas` sem filtrar `user_id = v_user_id`.
--        Baseado 100% no `pg_get_functiondef` vivo de produção (2026-12-23).
CREATE OR REPLACE FUNCTION public.criar_lancamento_com_recorrencia(
    p_dados jsonb,
    p_modo text DEFAULT 'unica'::text,
    p_frequencia text DEFAULT 'mensal'::text,
    p_quantidade integer DEFAULT 1,
    p_valor_modo text DEFAULT 'parcelado'::text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
    v_user_id          UUID;
    v_perfil_id        UUID;
    v_tipo             TEXT;
    v_subtipo          TEXT;
    v_forma            TEXT;
    v_conta_id         UUID;
    v_cartao_id        UUID;
    v_categoria_id     UUID;
    v_subcategoria_id  UUID;
    v_destino_id       UUID;
    v_pote_id          UUID;
    v_caixinha_id      UUID;
    v_membro_id        UUID;
    v_fatura_informada UUID;
    v_descricao        TEXT;
    v_regra            TEXT;
    v_hora             INT;
    v_status_inicial   TEXT;
    v_data_inicio      DATE;
    v_valor_total      NUMERIC(14,2);
    v_freq             TEXT := lower(COALESCE(NULLIF(trim(p_frequencia), ''), 'mensal'));
    v_serie_id         UUID := gen_random_uuid();
    v_recorrente_id    UUID;
    v_lancamento_id    UUID;
    v_qtd              INT := GREATEST(COALESCE(p_quantidade, 1), 1);
    v_centavos_total   BIGINT;
    v_centavos_parcela BIGINT;
    v_resto            BIGINT;
    v_valor_item       NUMERIC(14,2);
    v_dt               DATE;
    v_status_item      TEXT;
    v_fatura_id        UUID;
    v_criados          INT := 0;
    v_limite_horizonte DATE;
    i                  INT;
BEGIN
    v_user_id := auth.uid();
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Usuário não autenticado' USING ERRCODE = '28000';
    END IF;

    v_perfil_id := v_user_id;
    v_tipo := COALESCE(NULLIF(trim(p_dados->>'tipo'), ''), 'Despesa');
    v_subtipo := COALESCE(NULLIF(trim(p_dados->>'subtipo'), ''), v_tipo, 'Geral');
    v_forma := COALESCE(NULLIF(trim(p_dados->>'forma_movimentacao'), ''), 'Pix');
    v_conta_id := NULLIF(trim(COALESCE(p_dados->>'conta_id', '')), '')::uuid;
    v_cartao_id := NULLIF(trim(COALESCE(p_dados->>'cartao_id', '')), '')::uuid;
    v_categoria_id := NULLIF(trim(COALESCE(p_dados->>'categoria_id', '')), '')::uuid;
    v_subcategoria_id := NULLIF(trim(COALESCE(p_dados->>'subcategoria_id', '')), '')::uuid;
    v_destino_id := NULLIF(trim(COALESCE(p_dados->>'destino_id', '')), '')::uuid;
    v_pote_id := NULLIF(trim(COALESCE(p_dados->>'pote_id', '')), '')::uuid;
    v_caixinha_id := NULLIF(trim(COALESCE(p_dados->>'caixinha_id', '')), '')::uuid;
    v_membro_id := NULLIF(trim(COALESCE(p_dados->>'membro_id', '')), '')::uuid;
    v_fatura_informada := NULLIF(trim(COALESCE(p_dados->>'fatura_id', '')), '')::uuid;
    v_descricao := COALESCE(NULLIF(trim(p_dados->>'descricao'), ''), v_subtipo, v_tipo, 'Lançamento');
    v_regra := NULLIF(trim(COALESCE(p_dados->>'regra', '')), '');
    IF v_regra NOT IN ('Essencial', 'Estilo de Vida', 'Investimento') THEN
        v_regra := NULL;
    END IF;
    v_hora := COALESCE(NULLIF(trim(p_dados->>'hora'), '')::int, 12);
    v_status_inicial := COALESCE(NULLIF(trim(p_dados->>'status'), ''), 'Pago');
    v_data_inicio := COALESCE(NULLIF(trim(p_dados->>'data'), '')::date, CURRENT_DATE);
    v_valor_total := (p_dados->>'valor')::numeric;

    -- Validação anti-IDOR explícita de TODAS as FKs informadas no payload JSON
    -- (obrigatória porque SECURITY DEFINER com owner `postgres` ignora RLS)
    IF v_conta_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.contas c
         WHERE c.id = v_conta_id AND COALESCE(c.user_id, c.perfil_id) = v_user_id
    ) THEN
        RAISE EXCEPTION 'Conta bancária inválida.' USING ERRCODE = '42501';
    END IF;

    IF v_cartao_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.cartoes c
         WHERE c.id = v_cartao_id AND c.user_id = v_user_id
    ) THEN
        RAISE EXCEPTION 'Cartão de crédito inválido.' USING ERRCODE = '42501';
    END IF;

    IF v_categoria_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.categorias c
         WHERE c.id = v_categoria_id AND COALESCE(c.user_id, c.perfil_id) = v_user_id
    ) THEN
        RAISE EXCEPTION 'Categoria inválida.' USING ERRCODE = '42501';
    END IF;

    IF v_subcategoria_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.subcategorias s
         WHERE s.id = v_subcategoria_id AND s.user_id = v_user_id
    ) THEN
        RAISE EXCEPTION 'Subcategoria inválida.' USING ERRCODE = '42501';
    END IF;

    IF v_destino_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.destinos d
         WHERE d.id = v_destino_id AND COALESCE(d.user_id, d.perfil_id) = v_user_id
        UNION ALL
        SELECT 1 FROM public.contas c
         WHERE c.id = v_destino_id AND COALESCE(c.user_id, c.perfil_id) = v_user_id
    ) THEN
        RAISE EXCEPTION 'Destino inválido.' USING ERRCODE = '42501';
    END IF;

    IF v_pote_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.potes p
         WHERE p.id = v_pote_id AND p.user_id = v_user_id
    ) THEN
        RAISE EXCEPTION 'Pote financeiro inválido.' USING ERRCODE = '42501';
    END IF;

    IF v_caixinha_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.caixinhas_teto cx
         WHERE cx.id = v_caixinha_id AND cx.user_id = v_user_id
    ) THEN
        RAISE EXCEPTION 'DemBox inválido.' USING ERRCODE = '42501';
    END IF;

    IF v_membro_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.membros m
         WHERE m.id = v_membro_id AND m.user_id = v_user_id
    ) THEN
        RAISE EXCEPTION 'Membro inválido.' USING ERRCODE = '42501';
    END IF;

    IF v_fatura_informada IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.faturas f
         WHERE f.id = v_fatura_informada
           AND f.user_id = v_user_id
           AND (v_cartao_id IS NULL OR f.cartao_id = v_cartao_id)
    ) THEN
        RAISE EXCEPTION 'Fatura inválida.' USING ERRCODE = '42501';
    END IF;

    -- Se for Consumo de Caixinha (Etapa B), garante neutralidade bancária e de cartão
    IF v_caixinha_id IS NOT NULL AND LOWER(COALESCE(TRIM(v_subtipo), '')) <> 'provisionamento' THEN
        v_conta_id := NULL;
        v_cartao_id := NULL;
        v_subtipo := 'Consumo Caixinha';
        v_forma := 'Caixinha';
        v_status_inicial := 'Pago';
    END IF;

    IF v_freq NOT IN ('diaria', 'semanal', 'quinzenal', 'mensal', 'bimestral', 'trimestral', 'semestral', 'anual') THEN
        v_freq := 'mensal';
    END IF;

    IF v_destino_id IS NOT NULL THEN
        INSERT INTO public.destinos (id, perfil_id, user_id, nome, ativo)
        SELECT c.id, v_perfil_id, v_user_id, c.nome, TRUE
          FROM public.contas c
         WHERE c.id = v_destino_id
           AND COALESCE(c.user_id, c.perfil_id) = v_user_id
        ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome;
    END IF;

    IF p_modo = 'unica' OR (v_qtd <= 1 AND p_modo != 'fixa') THEN
        IF v_forma IN ('Credito', 'Crédito') AND v_cartao_id IS NOT NULL THEN
            v_fatura_id := COALESCE(
                v_fatura_informada,
                public.fn_obter_ou_criar_fatura_para_compra(v_cartao_id, v_user_id, v_data_inicio)
            );
        END IF;

        INSERT INTO public.lancamentos (
            user_id, perfil_id, tipo, subtipo, forma_movimentacao,
            conta_id, cartao_id, categoria_id, subcategoria_id, destino_id, pote_id, caixinha_id, membro_id,
            valor, data, hora, descricao, status, regra,
            fatura_id, parcela_atual, total_parcelas, serie_id, tipo_recorrencia
        ) VALUES (
            v_user_id, v_perfil_id, v_tipo, v_subtipo, v_forma,
            v_conta_id, v_cartao_id, v_categoria_id, v_subcategoria_id, v_destino_id, v_pote_id, v_caixinha_id, v_membro_id,
            v_valor_total, v_data_inicio, v_hora, v_descricao, v_status_inicial::status_lancamento,
            CASE WHEN v_regra IS NOT NULL THEN v_regra::regra_financeira ELSE NULL END,
            v_fatura_id, 1, 1, v_serie_id, 'unica'
        )
        RETURNING id INTO v_lancamento_id;

        RETURN jsonb_build_object(
            'sucesso', true,
            'id', v_lancamento_id,
            'lancamento_id', v_lancamento_id,
            'caixinha_id', v_caixinha_id,
            'serie_id', v_serie_id,
            'total_criados', 1
        );

    ELSIF p_modo = 'parcelada' THEN
        v_centavos_total := round(v_valor_total * 100)::bigint;
        v_centavos_parcela := v_centavos_total / v_qtd;
        v_resto := v_centavos_total - (v_centavos_parcela * v_qtd);

        FOR i IN 1..v_qtd LOOP
            IF i = v_qtd THEN
                v_valor_item := (v_centavos_parcela + v_resto) / 100.0;
            ELSE
                v_valor_item := v_centavos_parcela / 100.0;
            END IF;

            v_dt := public.fn_calcular_proxima_data(v_data_inicio, v_freq, i - 1);
            v_status_item := CASE
                WHEN v_caixinha_id IS NOT NULL AND LOWER(COALESCE(TRIM(v_subtipo), '')) <> 'provisionamento' THEN 'Pago'
                WHEN i = 1 THEN v_status_inicial
                ELSE 'Pendente'
            END;

            v_fatura_id := NULL;
            IF v_cartao_id IS NOT NULL THEN
                IF v_fatura_informada IS NOT NULL THEN
                    IF i = 1 THEN
                        v_fatura_id := v_fatura_informada;
                    ELSE
                        SELECT public.fn_obter_ou_criar_fatura_mes_ano(
                                   v_cartao_id,
                                   v_user_id,
                                   (((f.ano * 12 + f.mes - 1) + (i - 1)) % 12) + 1,
                                   (((f.ano * 12 + f.mes - 1) + (i - 1)) / 12)::int
                               )
                          INTO v_fatura_id
                          FROM public.faturas f
                         WHERE f.id = v_fatura_informada
                           AND f.user_id = v_user_id;
                    END IF;
                END IF;
                IF v_fatura_id IS NULL THEN
                    v_fatura_id := public.fn_obter_ou_criar_fatura_para_compra(v_cartao_id, v_user_id, v_dt);
                END IF;
            END IF;

            INSERT INTO public.lancamentos (
                user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                conta_id, cartao_id, categoria_id, subcategoria_id, destino_id, pote_id, caixinha_id, membro_id,
                valor, data, hora, descricao, status, regra,
                fatura_id, parcela_atual, total_parcelas, serie_id, tipo_recorrencia
            ) VALUES (
                v_user_id, v_perfil_id, v_tipo, v_subtipo, v_forma,
                v_conta_id, v_cartao_id, v_categoria_id, v_subcategoria_id, v_destino_id, v_pote_id, v_caixinha_id, v_membro_id,
                v_valor_item, v_dt, v_hora, v_descricao, v_status_item::status_lancamento,
                CASE WHEN v_regra IS NOT NULL THEN v_regra::regra_financeira ELSE NULL END,
                v_fatura_id, i, v_qtd, v_serie_id, 'parcelada'
            )
            RETURNING id INTO v_lancamento_id;
            v_criados := v_criados + 1;
        END LOOP;

        RETURN jsonb_build_object(
            'sucesso', true,
            'id', v_lancamento_id,
            'lancamento_id', v_lancamento_id,
            'caixinha_id', v_caixinha_id,
            'serie_id', v_serie_id,
            'total_criados', v_criados
        );

    ELSIF p_modo = 'repetida' THEN
        v_valor_item := v_valor_total;

        FOR i IN 1..v_qtd LOOP
            v_dt := public.fn_calcular_proxima_data(v_data_inicio, v_freq, i - 1);
            v_status_item := CASE
                WHEN v_caixinha_id IS NOT NULL AND LOWER(COALESCE(TRIM(v_subtipo), '')) <> 'provisionamento' THEN 'Pago'
                WHEN i = 1 THEN v_status_inicial
                ELSE 'Pendente'
            END;

            v_fatura_id := NULL;
            IF v_cartao_id IS NOT NULL THEN
                v_fatura_id := public.fn_obter_ou_criar_fatura_para_compra(v_cartao_id, v_user_id, v_dt);
            END IF;

            INSERT INTO public.lancamentos (
                user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                conta_id, cartao_id, categoria_id, subcategoria_id, destino_id, pote_id, caixinha_id, membro_id,
                valor, data, hora, descricao, status, regra,
                fatura_id, parcela_atual, total_parcelas, serie_id, tipo_recorrencia
            ) VALUES (
                v_user_id, v_perfil_id, v_tipo, v_subtipo, v_forma,
                v_conta_id, v_cartao_id, v_categoria_id, v_subcategoria_id, v_destino_id, v_pote_id, v_caixinha_id, v_membro_id,
                v_valor_item, v_dt, v_hora, v_descricao, v_status_item::status_lancamento,
                CASE WHEN v_regra IS NOT NULL THEN v_regra::regra_financeira ELSE NULL END,
                v_fatura_id, i, v_qtd, v_serie_id, 'repetida'
            )
            RETURNING id INTO v_lancamento_id;
            v_criados := v_criados + 1;
        END LOOP;

        RETURN jsonb_build_object(
            'sucesso', true,
            'id', v_lancamento_id,
            'lancamento_id', v_lancamento_id,
            'caixinha_id', v_caixinha_id,
            'serie_id', v_serie_id,
            'total_criados', v_criados
        );

    ELSIF p_modo = 'fixa' THEN
        INSERT INTO public.transacoes_recorrentes (
            user_id, conta_id, cartao_id, categoria_id, subcategoria_id, pote_id,
            tipo, subtipo, forma_movimentacao, valor, descricao, regra,
            frequencia, dia_vencimento, data_inicio, data_fim, ultimo_lancamento,
            ativo, modo, status_padrao, hora, quantidade, caixinha_id
        ) VALUES (
            v_user_id, v_conta_id, v_cartao_id, v_categoria_id, v_subcategoria_id, v_pote_id,
            CASE WHEN v_tipo IN ('Receita', 'Despesa') THEN v_tipo ELSE 'Despesa' END,
            v_subtipo, v_forma, v_valor_total, v_descricao, v_regra,
            v_freq, extract(day FROM v_data_inicio)::smallint,
            v_data_inicio, NULL, v_data_inicio,
            TRUE, 'fixa', 'Pendente', v_hora, NULL, v_caixinha_id
        ) RETURNING id INTO v_recorrente_id;

        v_limite_horizonte := (v_data_inicio + interval '12 months')::DATE;
        i := 0;
        LOOP
            v_dt := public.fn_calcular_proxima_data(v_data_inicio, v_freq, i);
            EXIT WHEN v_dt > v_limite_horizonte;

            v_status_item := CASE WHEN i = 0 THEN v_status_inicial ELSE 'Pendente' END;

            v_fatura_id := NULL;
            IF v_cartao_id IS NOT NULL THEN
                v_fatura_id := public.fn_obter_ou_criar_fatura_para_compra(v_cartao_id, v_user_id, v_dt);
            END IF;

            INSERT INTO public.lancamentos (
                user_id, perfil_id, tipo, subtipo, forma_movimentacao,
                conta_id, cartao_id, categoria_id, subcategoria_id, destino_id, pote_id, caixinha_id, membro_id,
                valor, data, hora, descricao, status, regra,
                fatura_id, serie_id, recorrente_id, tipo_recorrencia
            ) VALUES (
                v_user_id, v_perfil_id, v_tipo, v_subtipo, v_forma,
                v_conta_id, v_cartao_id, v_categoria_id, v_subcategoria_id, v_destino_id, v_pote_id, v_caixinha_id, v_membro_id,
                v_valor_total, v_dt, v_hora, v_descricao, v_status_item::status_lancamento,
                CASE WHEN v_regra IS NOT NULL THEN v_regra::regra_financeira ELSE NULL END,
                v_fatura_id, v_serie_id, v_recorrente_id, 'fixa'
            )
            ON CONFLICT (recorrente_id, data) WHERE (recorrente_id IS NOT NULL) DO NOTHING
            RETURNING id INTO v_lancamento_id;

            v_criados := v_criados + 1;
            i := i + 1;
        END LOOP;

        UPDATE public.transacoes_recorrentes
           SET ultimo_lancamento = public.fn_calcular_proxima_data(v_data_inicio, v_freq, GREATEST(i - 1, 0))
         WHERE id = v_recorrente_id
           AND user_id = v_user_id;

        RETURN jsonb_build_object(
            'sucesso', true,
            'id', v_lancamento_id,
            'lancamento_id', v_lancamento_id,
            'caixinha_id', v_caixinha_id,
            'serie_id', v_serie_id,
            'recorrente_id', v_recorrente_id,
            'total_criados', v_criados
        );
    END IF;

    RETURN jsonb_build_object('sucesso', false, 'erro', 'Modo não reconhecido');
END;
$function$;

-- -----------------------------------------------------------------------------
-- 7.4 Patch cirúrgico e idempotente nas RPCs VIVAS de Leitura, Relatórios e Potes
--     (preserva 100% da lógica de negócio viva em produção e mantém a assinatura
--      canônica ÚNICA de `get_potes_resumo(date, date, numeric)`!)
--
--     Elimina definitivamente 5 anti-padrões CRÍTICOS/ALTOS encontrados na auditoria:
--       (A) `COALESCE(NULLIF(p_filtros->>'user_id', '')::uuid, auth.uid())` — IDOR direto!
--           Qualquer usuário autenticado podia ler extrato/fatura/lançamentos de
--           outro usuário passando `p_filtros: {"user_id": "<vitima>"}`.
--       (B) `COALESCE(auth.uid(), (SELECT id FROM public.perfis LIMIT 1))` /
--           `(SELECT user_id FROM public.lancamentos/cartoes LIMIT 1)` — fallback
--           perigoso para o 1º usuário do banco quando `auth.uid()` é NULL.
--       (C) `WHERE (v_user_id IS NULL OR c.user_id = v_user_id ...)` — bypass total
--           quando `v_user_id IS NULL`.
--       (D) `IF v_user_id IS NULL THEN v_user_id := v_fatura.user_id;` em
--           `liquidar_pagamento_fatura` e `estornar_pagamento_fatura`.
--       (E) Em `get_relatorio_cartao`: reforço anti-IDOR nas leituras de
--           `public.faturas` (`v_fat_selec` via `p_filtros->>'fatura_id'` e listagem
--           de faturas) exigindo `cartao_id = p_cartao_id AND user_id = v_cartao.user_id`.
--     (Nota: `criar_lancamento_com_recorrencia` foi promovida à Seção 7.3.24 via
--      `CREATE OR REPLACE FUNCTION` com validação explícita de todas as 9 FKs.)
-- -----------------------------------------------------------------------------
DO $rpc_patch$
DECLARE
    r     RECORD;
    v_def TEXT;
    v_new TEXT;
BEGIN
    FOR r IN
        SELECT p.oid, p.proname, pg_get_function_identity_arguments(p.oid) AS args
          FROM pg_proc p
          JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'public'
           AND p.prokind = 'f'
           AND p.proname IN (
               'get_potes_resumo',
               'get_calendario_financeiro_mes',
               'get_resumo_cartoes',
               'get_resumo_demboxes_periodo',
               'get_painel_trabalho_periodo',
               'get_resumo_trabalho_dashboard',
               'get_relatorio_conta',
               'get_relatorio_cartao',
               'get_relatorio_lancamentos',
               'listar_potes_mes',
               'obter_config_caixa_livre_mes',
               'salvar_config_caixa_livre_mes',
               'salvar_config_dinamica_potes_mes',
               'salvar_potes_mes',
               'liquidar_pagamento_fatura',
               'estornar_pagamento_fatura'
           )
    LOOP
        v_def := pg_get_functiondef(r.oid);
        v_new := v_def;

        -- (A) Remove prioridade/fallback de `p_filtros->>'user_id'` (IDOR CRÍTICO)
        v_new := regexp_replace(
            v_new,
            $re$COALESCE\s*\(\s*NULLIF\s*\(\s*p_filtros->>'user_id'\s*,\s*''\s*\)::uuid\s*,\s*auth\.uid\(\)\s*\)$re$,
            'auth.uid()',
            'gi'
        );
        v_new := regexp_replace(
            v_new,
            $re$COALESCE\s*\(\s*auth\.uid\(\)\s*,\s*NULLIF\s*\(\s*p_filtros->>'user_id'\s*,\s*''\s*\)::uuid\s*\)$re$,
            'auth.uid()',
            'gi'
        );

        -- (B) Remove fallback para `SELECT ... LIMIT 1` em 11 RPCs SECURITY DEFINER
        v_new := regexp_replace(
            v_new,
            $re$COALESCE\s*\(\s*auth\.uid\(\)\s*,\s*\(\s*SELECT\s+[a-zA-Z0-9_]+\s+FROM\s+(?:public\.)?[a-zA-Z0-9_]+\s+LIMIT\s+1\s*\)\s*\)$re$,
            'auth.uid()',
            'gi'
        );

        -- (C) Remove bypass `v_user_id IS NULL OR ...` em `get_relatorio_conta`,
        --     `get_relatorio_cartao` e `get_resumo_cartoes`
        v_new := regexp_replace(
            v_new,
            $re$\(\s*v_user_id\s+IS\s+NULL\s+OR\s+c\.user_id\s*=\s*v_user_id\s*\)$re$,
            '(v_user_id IS NOT NULL AND c.user_id = v_user_id)',
            'gi'
        );
        v_new := regexp_replace(
            v_new,
            $re$\(\s*v_user_id\s+IS\s+NULL\s+OR\s+\(\s*c\.user_id\s*=\s*v_user_id\s+AND\s+public\.fn_membro_visivel\(c\.membro_id\)\s*\)\s*\)$re$,
            '(v_user_id IS NOT NULL AND c.user_id = v_user_id AND public.fn_membro_visivel(c.membro_id))',
            'gi'
        );

        -- (D) Remove fallback `IF v_user_id IS NULL THEN v_user_id := v_fatura.user_id; END IF;`
        --     em `liquidar_pagamento_fatura` e `estornar_pagamento_fatura`
        v_new := regexp_replace(
            v_new,
            $re$IF\s+v_user_id\s+IS\s+NULL\s+THEN\s+v_user_id\s*:=\s*v_fatura\.user_id\s*;\s*END\s+IF\s*;$re$,
            $$IF v_user_id IS NULL THEN RAISE EXCEPTION 'Sessão inválida.' USING ERRCODE = '28000'; END IF;$$,
            'gi'
        );

        -- (E) Em `get_relatorio_cartao`: fecha brecha IDOR em `v_fat_selec` (leitura por
        --     `p_filtros->>'fatura_id'` sem checar `cartao_id`/`user_id`) e reforça
        --     ownership em todas as consultas diretas de `public.faturas` (100% idempotente)
        IF r.proname = 'get_relatorio_cartao' THEN
            v_new := regexp_replace(
                v_new,
                $re$SELECT\s+\*\s+INTO\s+v_fat_selec\s+FROM\s+public\.faturas\s+WHERE\s+id\s*=\s*v_fatura_id\s*;$re$,
                $$SELECT * INTO v_fat_selec FROM public.faturas WHERE id = v_fatura_id AND cartao_id = p_cartao_id AND user_id = v_cartao.user_id;$$,
                'gi'
            );
            v_new := regexp_replace(
                v_new,
                $re$SELECT\s+\*\s+INTO\s+v_fat_selec\s+FROM\s+public\.faturas\s+WHERE\s+cartao_id\s*=\s*p_cartao_id\s+AND\s+mes\s*=\s*v_mes\s+AND\s+ano\s*=\s*v_ano\s+LIMIT\s+1\s*;$re$,
                $$SELECT * INTO v_fat_selec FROM public.faturas WHERE cartao_id = p_cartao_id AND user_id = v_cartao.user_id AND mes = v_mes AND ano = v_ano LIMIT 1;$$,
                'gi'
            );
            v_new := regexp_replace(
                v_new,
                $re$FROM\s+public\.faturas\s+f\s+LEFT\s+JOIN\s+public\.contas\s+c_pag\s+ON\s+c_pag\.id\s*=\s*f\.conta_pagamento_id\s+WHERE\s+f\.cartao_id\s*=\s*p_cartao_id\s+ORDER\s+BY$re$,
                $$FROM public.faturas f LEFT JOIN public.contas c_pag ON c_pag.id = f.conta_pagamento_id AND COALESCE(c_pag.user_id, c_pag.perfil_id) = v_cartao.user_id WHERE f.cartao_id = p_cartao_id AND f.user_id = v_cartao.user_id ORDER BY$$,
                'gi'
            );
        END IF;

        IF v_new IS DISTINCT FROM v_def THEN
            EXECUTE v_new;
            RAISE NOTICE 'RPC endurecida (anti-IDOR / auth.uid estrito): public.%(%)', r.proname, r.args;
        END IF;
    END LOOP;
END $rpc_patch$;

-- -----------------------------------------------------------------------------
-- 7.5 Privilégio Mínimo (REVOKE / GRANT) em TODAS as functions do schema `public`
--     * Revoga EXECUTE de `PUBLIC` e `anon` em 100% das funções em `public`.
--     * Revoga EXECUTE também de `authenticated` em:
--         - TODAS as trigger functions (não precisam ser chamáveis via RPC);
--         - 4 funções SECURITY DEFINER perigosas / sem `auth.uid()` (0 usos no app):
--             1. `public.atualizar_serie_legada(uuid, date, jsonb)` (IDOR escrita)
--             2. `public.fn_diagnostico_potes_detalhe(uuid, integer, integer)` (IDOR leitura)
--             3. `public.fn_diagnostico_potes_funil(uuid)` (IDOR leitura + PII)
--             4. `public.fn_cleanup_potes_resumo_overload()` (DDL/DoS sem auth)
--         - 3 funções legadas / temporárias / teste sem uso em Python nem SQL (0 usos):
--             5. `public.garantir_potes_padrao(uuid)`
--             6. `public.fn_temp_check()`
--             7. `public.teste_foo()`
--         - 1 sobrecarga legada viva sem uso no app (0 chamadores):
--             8. `public.get_financial_totals()` (mantida `get_financial_totals(date, date)`)
--       (Nota: `get_calendario_financeiro_mes(smallint, smallint)` NÃO foi revogada
--        de `authenticated` porque `supabase_client.py` ainda possui fallback chamando
--        `(p_mes, p_ano)` e ela apenas delega à versão endurecida de 4 args + recebe
--        `SET search_path = public` na Seção 7.1. Já `criar_lancamento_com_recorrencia(jsonb, jsonb)`
--        não existe em produção.)
--     * ZERO `DROP FUNCTION` — apenas `REVOKE EXECUTE` (100% reversível e idempotente).
-- -----------------------------------------------------------------------------
DO $$
DECLARE
    v_fn           RECORD;
    v_oids_revogar OID[] := ARRAY_REMOVE(ARRAY[
        to_regprocedure('public.atualizar_serie_legada(uuid, date, jsonb)'),
        to_regprocedure('public.fn_diagnostico_potes_detalhe(uuid, integer, integer)'),
        to_regprocedure('public.fn_diagnostico_potes_funil(uuid)'),
        to_regprocedure('public.fn_cleanup_potes_resumo_overload()'),
        to_regprocedure('public.garantir_potes_padrao(uuid)'),
        to_regprocedure('public.fn_temp_check()'),
        to_regprocedure('public.teste_foo()'),
        to_regprocedure('public.get_financial_totals()')
    ]::OID[], NULL);
BEGIN
    FOR v_fn IN
        SELECT p.oid,
               p.proname,
               pg_get_function_identity_arguments(p.oid) AS ident_args,
               (p.prorettype = 'pg_catalog.trigger'::regtype) AS eh_trigger
          FROM pg_proc p
          JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'public'
           AND p.prokind = 'f'
    LOOP
        EXECUTE format(
            'REVOKE ALL ON FUNCTION public.%I(%s) FROM PUBLIC, anon;',
            v_fn.proname,
            v_fn.ident_args
        );

        IF v_fn.eh_trigger OR v_fn.oid = ANY (v_oids_revogar) THEN
            EXECUTE format(
                'REVOKE EXECUTE ON FUNCTION public.%I(%s) FROM authenticated;',
                v_fn.proname,
                v_fn.ident_args
            );
        ELSE
            EXECUTE format(
                'GRANT EXECUTE ON FUNCTION public.%I(%s) TO authenticated;',
                v_fn.proname,
                v_fn.ident_args
            );
        END IF;
    END LOOP;
END $$;

-- -----------------------------------------------------------------------------
-- 7.6 NOTA PARA REVISÃO HUMANA — LIMPEZA MANUAL OPCIONAL (COMENTADA)
--     Conforme a regra de zero comandos `DROP` destrutivos neste script, as
--     funções legadas/temporárias abaixo tiveram `EXECUTE` revogado de `PUBLIC`,
--     `anon` e `authenticated` na Seção 7.5 (exceto `get_calendario_financeiro_mes(smallint, smallint)`
--     que ainda é chamada em fallback no cliente Python). Caso deseje removê-las
--     permanentemente no futuro, revise e execute manualmente fora deste script:
--
--     -- 1) Sobrecarga legada de 0 args (0 chamadores no app; já revogada na 7.5):
--     --    DROP FUNCTION IF EXISTS public.get_financial_totals();
--     -- 2) Sobrecarga legada de 2 args (remover somente após retirar fallback no cliente Python):
--     --    DROP FUNCTION IF EXISTS public.get_calendario_financeiro_mes(smallint, smallint);
--     -- 3) Funções legadas / diagnóstico / teste (já revogadas na 7.5):
--     --    DROP FUNCTION IF EXISTS public.atualizar_serie_legada(uuid, date, jsonb);
--     --    DROP FUNCTION IF EXISTS public.fn_diagnostico_potes_detalhe(uuid, integer, integer);
--     --    DROP FUNCTION IF EXISTS public.fn_diagnostico_potes_funil(uuid);
--     --    DROP FUNCTION IF EXISTS public.fn_cleanup_potes_resumo_overload();
--     --    DROP FUNCTION IF EXISTS public.garantir_potes_padrao(uuid);
--     --    DROP FUNCTION IF EXISTS public.fn_temp_check();
--     --    DROP FUNCTION IF EXISTS public.teste_foo();
--     -- 4) NUNCA recrie get_potes_resumo(date, date); a assinatura canônica única é:
--     --    public.get_potes_resumo(date, date, numeric DEFAULT 1150.00) RETURNS jsonb.
-- -----------------------------------------------------------------------------


-- =============================================================================
-- SEÇÃO 8 — AUDITORIA DE SUPABASE STORAGE (BUCKETS & OBJECTS)
-- =============================================================================
-- Resultado da varredura completa em 100% do repositório (`dembase_flet/` e 61
-- migrations):
--   * NENHUM bucket do Supabase Storage (`storage.buckets` / `storage.objects` /
--     `supabase.storage.from_(...)`) é criado ou referenciado pelo DemBase.
--   * O módulo `dembase_flet/core/storage.py` refere-se exclusivamente a
--     SharedPreferences do navegador/dispositivo e arquivo local desktop,
--     NÃO ao Supabase Storage.
--   * O módulo de voz (`services/voice_ai/`) processa áudio em memória/temp
--     e envia direto para Gemini/Groq sem persistir arquivos em Storage.
--
-- Recomendação preventiva: caso futuramente seja criado algum bucket privado
-- (ex.: comprovantes/avatares), aplicar policies em `storage.objects` restritas
-- a `bucket_id = '<nome>' AND (storage.foldername(name))[1] = (SELECT auth.uid())::text`.
-- O Check 9.G abaixo verifica ao vivo se existe algum bucket criado no painel
-- Supabase (e alerta se algum estiver com `public = true`).

COMMIT;

-- Recarrega o schema cache do PostgREST após aplicar todas as policies e RPCs
NOTIFY pgrst, 'reload schema';


-- =============================================================================
-- SEÇÃO 9 — BLOCO DE VERIFICAÇÃO FINAL (100% READ-ONLY)
-- =============================================================================
-- Execute / inspecione os resultados abaixo logo após o COMMIT.
-- Critério de aprovação (GREEN):
--   * 9.A = 0 linhas (nenhuma tabela em `public` com RLS desabilitado)
--   * 9.B = 0 linhas (nenhuma tabela em `public` sem policy ou com policy permissiva `true`)
--   * 9.C = 0 linhas (nenhuma view em `public` sem `security_invoker = true`)
--   * 9.D = 0 linhas (nenhuma function SECURITY DEFINER sem `search_path` fixo)
--   * 9.E = 0 linhas (nenhuma function em `public` executável por `anon` ou `PUBLIC`)
--   * 9.F = `get_potes_resumo` com EXATAMENTE 1 assinatura; 0 funções com fallback vulnerável
--   * 9.G = Conferência ao vivo de eventuais buckets no Supabase Storage
-- =============================================================================

-- [9.A] Tabelas em `public` com RLS desabilitado (ESPERADO: 0 linhas)
SELECT
    '9.A_TABELA_SEM_RLS' AS check_id,
    schemaname,
    tablename,
    rowsecurity
FROM pg_tables
WHERE schemaname = 'public'
  AND rowsecurity = FALSE
ORDER BY tablename;

-- [9.B] Tabelas em `public` sem nenhuma policy OU com policy permissiva `(true)` (ESPERADO: 0 linhas)
SELECT
    '9.B_TABELA_SEM_POLICY' AS check_id,
    t.tablename,
    NULL::TEXT AS policyname,
    'Sem nenhuma policy RLS criada' AS detalhe
FROM pg_tables t
WHERE t.schemaname = 'public'
  AND NOT EXISTS (
      SELECT 1 FROM pg_policies p
       WHERE p.schemaname = t.schemaname AND p.tablename = t.tablename
  )
UNION ALL
SELECT
    '9.B_POLICY_PERMISSIVA_TRUE' AS check_id,
    p.tablename,
    p.policyname,
    'Qual/WithCheck permissivo: ' || COALESCE(p.qual, '') || ' | ' || COALESCE(p.with_check, '') AS detalhe
FROM pg_policies p
WHERE p.schemaname = 'public'
  AND (
      trim(lower(COALESCE(p.qual, ''))) = 'true'
      OR trim(lower(COALESCE(p.with_check, ''))) = 'true'
  )
ORDER BY tablename, policyname;

-- [9.C] Views em `public` sem `security_invoker = true` (ESPERADO: 0 linhas)
SELECT
    '9.C_VIEW_SEM_SECURITY_INVOKER' AS check_id,
    n.nspname AS schema_name,
    c.relname AS view_name,
    c.reloptions
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relkind = 'v'
  AND NOT ('security_invoker=true' = ANY (COALESCE(c.reloptions, ARRAY[]::TEXT[])))
ORDER BY c.relname;

-- [9.D] Functions `SECURITY DEFINER` em `public` sem `search_path` fixo (ESPERADO: 0 linhas)
SELECT
    '9.D_DEFINER_SEM_SEARCH_PATH' AS check_id,
    p.proname AS function_name,
    pg_get_function_identity_arguments(p.oid) AS arguments,
    p.proconfig
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.prokind = 'f'
  AND p.prosecdef = TRUE
  AND NOT EXISTS (
      SELECT 1
        FROM unnest(COALESCE(p.proconfig, ARRAY[]::TEXT[])) cfg
       WHERE cfg LIKE 'search_path=%'
  )
ORDER BY p.proname;

-- [9.E] Functions em `public` ainda executáveis por `anon` ou `PUBLIC` OU funções
--       perigosas/legadas ainda executáveis por `authenticated` (ESPERADO: 0 linhas)
SELECT
    '9.E_FUNCTION_EXPOSTA_ANON' AS check_id,
    p.proname AS function_name,
    pg_get_function_identity_arguments(p.oid) AS arguments,
    'anon_can_execute=true' AS detalhe
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.prokind = 'f'
  AND has_function_privilege('anon', p.oid, 'EXECUTE') = TRUE
UNION ALL
SELECT
    '9.E_FUNCTION_REVOGADA_EXPOSTA_AUTH' AS check_id,
    p.proname AS function_name,
    pg_get_function_identity_arguments(p.oid) AS arguments,
    'authenticated_can_execute=true' AS detalhe
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.prokind = 'f'
  AND p.oid = ANY (ARRAY_REMOVE(ARRAY[
      to_regprocedure('public.atualizar_serie_legada(uuid, date, jsonb)'),
      to_regprocedure('public.fn_diagnostico_potes_detalhe(uuid, integer, integer)'),
      to_regprocedure('public.fn_diagnostico_potes_funil(uuid)'),
      to_regprocedure('public.fn_cleanup_potes_resumo_overload()'),
      to_regprocedure('public.garantir_potes_padrao(uuid)'),
      to_regprocedure('public.fn_temp_check()'),
      to_regprocedure('public.teste_foo()'),
      to_regprocedure('public.get_financial_totals()')
  ]::OID[], NULL))
  AND has_function_privilege('authenticated', p.oid, 'EXECUTE') = TRUE
ORDER BY check_id, function_name;

-- [9.F] Auditoria de assinaturas (sobrecargas PGRST203) + padrões vulneráveis residuais em RPCs
--       1) `get_potes_resumo` DEVE aparecer com qtd_assinaturas = 1.
SELECT
    '9.F_SOBRECARGAS_RPCS' AS check_id,
    p.proname AS function_name,
    COUNT(*) AS qtd_assinaturas,
    array_agg(pg_get_function_identity_arguments(p.oid) ORDER BY p.pronargs) AS assinaturas
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.prokind = 'f'
  AND (p.proname = 'get_potes_resumo' OR p.proname IN (
      SELECT p2.proname
        FROM pg_proc p2
        JOIN pg_namespace n2 ON n2.oid = p2.pronamespace
       WHERE n2.nspname = 'public' AND p2.prokind = 'f'
       GROUP BY p2.proname
      HAVING COUNT(*) > 1
  ))
GROUP BY p.proname
ORDER BY p.proname;

--       2) Verifica se restou qualquer fallback vulnerável em funções SECURITY DEFINER (ESPERADO: 0 linhas)
SELECT
    '9.F_PADRAO_VULNERAVEL_RESIDUAL' AS check_id,
    p.proname AS function_name,
    pg_get_function_identity_arguments(p.oid) AS arguments
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.prokind = 'f'
  AND p.prosecdef = TRUE
  AND (
      pg_get_functiondef(p.oid) ~* 'p_filtros->>''user_id'''
      OR pg_get_functiondef(p.oid) ~* 'COALESCE\s*\(\s*auth\.uid\(\)\s*,\s*\(\s*SELECT'
      OR pg_get_functiondef(p.oid) ~* 'v_user_id\s+IS\s+NULL\s+OR\s+c\.user_id'
  )
ORDER BY p.proname;

-- [9.G] Auditoria ao vivo de buckets no Supabase Storage (informativo — alerta se public = true)
SELECT
    '9.G_STORAGE_BUCKETS' AS check_id,
    id AS bucket_id,
    name,
    public AS eh_publico,
    created_at
FROM storage.buckets
ORDER BY name;

-- [9.H] Resumo geral de cobertura RLS nas tabelas de `public` (auditoria visual final)
SELECT
    t.tablename,
    t.rowsecurity AS rls_enabled,
    c.relforcerowsecurity AS rls_forced,
    COUNT(p.policyname) AS total_policies,
    array_agg(p.cmd ORDER BY p.cmd, p.policyname) AS comandos_cobertos
FROM pg_tables t
JOIN pg_class c
  ON c.relname = t.tablename
 AND c.relnamespace = 'public'::regnamespace
LEFT JOIN pg_policies p
  ON p.schemaname = t.schemaname
 AND p.tablename = t.tablename
WHERE t.schemaname = 'public'
GROUP BY t.tablename, t.rowsecurity, c.relforcerowsecurity
ORDER BY t.tablename;
