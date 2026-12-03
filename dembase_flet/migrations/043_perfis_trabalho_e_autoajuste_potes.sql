-- =============================================================================
-- DemBase v3 — Migration 043: Perfis de Trabalho + Auto-Ajuste dos 6 Potes
-- =============================================================================
-- 100% aditiva e idempotente (somente criações/alterações seguras):
--   1. Tabelas novas com RLS por auth.uid():
--      - public.perfis_trabalho (vinculado a user_id + membro_id + âncora exclusiva)
--      - public.trabalho_fontes (apps/carteiras de ganho por perfil)
--      - public.trabalho_fechamentos_diarios (métricas extras diárias com histórico preservado)
--   2. Colunas aditivas em public.lancamentos:
--      - perfil_trabalho_id, fonte_trabalho_id, data_trabalho
--      - Trigger trg_b_vincular_perfil_trabalho (auto-vincula lançamentos na âncora)
--   3. Auto-Ajuste dos 6 Potes em get_potes_resumo (MANTENDO ASSINATURA ÚNICA DE 3 ARGS):
--      - 4 potes prioritários (P1 Contas Fixas, P2 Dia a Dia, P3 Metas, P5 Evolução)
--        nunca ficam negativos (restante >= 0).
--      - Déficit de cobertura é absorvido exclusivamente por Prazeres (P4).
--      - Sobra positiva é distribuída entre Prazeres (P4) e Liberdade (P6).
--   4. Novas RPCs de Trabalho:
--      - get_painel_trabalho_periodo(uuid, date, date)
--      - get_resumo_trabalho_dashboard(date, date)
--      - confirmar_repasse_trabalho(uuid, date, uuid)
--   5. Evolução leve em get_calendario_financeiro_mes (sinalização eh_repasse_pendente).
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. TABELA: public.perfis_trabalho
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.perfis_trabalho (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id                 UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    membro_id               UUID NOT NULL REFERENCES public.membros(id) ON DELETE RESTRICT,
    nome                    TEXT NOT NULL CHECK (char_length(btrim(nome)) BETWEEN 1 AND 60),
    tipo                    TEXT NOT NULL CHECK (tipo IN ('veiculo_app', 'servicos')),
    cor                     TEXT NOT NULL DEFAULT '#38BDF8',
    icone                   TEXT NOT NULL DEFAULT 'two_wheeler',
    categoria_ancora_id     UUID NOT NULL REFERENCES public.categorias(id) ON DELETE RESTRICT,
    subcategoria_ancora_id  UUID NULL REFERENCES public.subcategorias(id) ON DELETE RESTRICT,
    conta_padrao_id         UUID NULL REFERENCES public.contas(id) ON DELETE SET NULL,
    campos_extras_config    JSONB NOT NULL DEFAULT '{}'::jsonb,
    ativo                   BOOLEAN NOT NULL DEFAULT TRUE,
    ordem                   INTEGER NOT NULL DEFAULT 0,
    criado_em               TIMESTAMPTZ NOT NULL DEFAULT now(),
    atualizado_em           TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_perfis_trabalho_user_membro
    ON public.perfis_trabalho (user_id, membro_id)
    WHERE ativo;

-- Exclusividade da categoria/subcategoria âncora entre perfis ativos do mesmo usuário
CREATE UNIQUE INDEX IF NOT EXISTS ux_perfis_trabalho_ancora_cat
    ON public.perfis_trabalho (user_id, categoria_ancora_id)
    WHERE ativo AND subcategoria_ancora_id IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS ux_perfis_trabalho_ancora_subcat
    ON public.perfis_trabalho (user_id, categoria_ancora_id, subcategoria_ancora_id)
    WHERE ativo AND subcategoria_ancora_id IS NOT NULL;

ALTER TABLE public.perfis_trabalho ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public'
           AND tablename = 'perfis_trabalho'
           AND policyname = 'perfis_trabalho_dono'
    ) THEN
        CREATE POLICY perfis_trabalho_dono ON public.perfis_trabalho
            FOR ALL
            USING (user_id = (SELECT auth.uid()))
            WITH CHECK (user_id = (SELECT auth.uid()));
    END IF;
END $$;

-- Guarda de exclusividade: impede sobreposição (categoria inteira vs subcategoria da mesma categoria)
CREATE OR REPLACE FUNCTION public.fn_trg_perfis_trabalho_guarda()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
BEGIN
    NEW.atualizado_em := now();
    IF NEW.membro_id IS NULL THEN
        NEW.membro_id := public.fn_garantir_membro_principal(COALESCE(NEW.user_id, auth.uid()));
    END IF;

    IF COALESCE(NEW.ativo, TRUE) THEN
        IF NEW.subcategoria_ancora_id IS NULL THEN
            IF EXISTS (
                SELECT 1
                  FROM public.perfis_trabalho pt
                 WHERE pt.user_id = NEW.user_id
                   AND pt.ativo = TRUE
                   AND pt.id IS DISTINCT FROM NEW.id
                   AND pt.categoria_ancora_id = NEW.categoria_ancora_id
            ) THEN
                RAISE EXCEPTION 'ANCORA_CONFLITO: Esta categoria já está vinculada a outro Perfil de Trabalho ativo.';
            END IF;
        ELSE
            IF EXISTS (
                SELECT 1
                  FROM public.perfis_trabalho pt
                 WHERE pt.user_id = NEW.user_id
                   AND pt.ativo = TRUE
                   AND pt.id IS DISTINCT FROM NEW.id
                   AND pt.categoria_ancora_id = NEW.categoria_ancora_id
                   AND (pt.subcategoria_ancora_id IS NULL OR pt.subcategoria_ancora_id = NEW.subcategoria_ancora_id)
            ) THEN
                RAISE EXCEPTION 'ANCORA_CONFLITO: Esta categoria/subcategoria já está vinculada a outro Perfil de Trabalho ativo.';
            END IF;
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE OR REPLACE TRIGGER trg_perfis_trabalho_guarda
    BEFORE INSERT OR UPDATE ON public.perfis_trabalho
    FOR EACH ROW EXECUTE FUNCTION public.fn_trg_perfis_trabalho_guarda();


-- -----------------------------------------------------------------------------
-- 2. TABELA: public.trabalho_fontes (Apps / Carteiras de ganho)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.trabalho_fontes (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    perfil_trabalho_id  UUID NOT NULL REFERENCES public.perfis_trabalho(id) ON DELETE CASCADE,
    nome                TEXT NOT NULL CHECK (char_length(btrim(nome)) BETWEEN 1 AND 50),
    cor                 TEXT NOT NULL DEFAULT '#10B981',
    prazo_repasse_dias  INTEGER NOT NULL DEFAULT 0 CHECK (prazo_repasse_dias BETWEEN 0 AND 90),
    conta_padrao_id     UUID NULL REFERENCES public.contas(id) ON DELETE SET NULL,
    ativo               BOOLEAN NOT NULL DEFAULT TRUE,
    ordem               INTEGER NOT NULL DEFAULT 0,
    criado_em           TIMESTAMPTZ NOT NULL DEFAULT now(),
    atualizado_em       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_trabalho_fontes_nome
    ON public.trabalho_fontes (perfil_trabalho_id, lower(btrim(nome)));

CREATE INDEX IF NOT EXISTS ix_trabalho_fontes_perfil
    ON public.trabalho_fontes (perfil_trabalho_id)
    WHERE ativo;

ALTER TABLE public.trabalho_fontes ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public'
           AND tablename = 'trabalho_fontes'
           AND policyname = 'trabalho_fontes_dono'
    ) THEN
        CREATE POLICY trabalho_fontes_dono ON public.trabalho_fontes
            FOR ALL
            USING (user_id = (SELECT auth.uid()))
            WITH CHECK (user_id = (SELECT auth.uid()));
    END IF;
END $$;


-- -----------------------------------------------------------------------------
-- 3. TABELA: public.trabalho_fechamentos_diarios (Métricas extras por dia)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.trabalho_fechamentos_diarios (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    perfil_trabalho_id  UUID NOT NULL REFERENCES public.perfis_trabalho(id) ON DELETE CASCADE,
    membro_id           UUID NOT NULL REFERENCES public.membros(id) ON DELETE RESTRICT,
    data_trabalho       DATE NOT NULL,
    km_rodados          NUMERIC(10, 2) NULL CHECK (km_rodados IS NULL OR km_rodados >= 0),
    horas_trabalhadas   NUMERIC(8, 2)  NULL CHECK (horas_trabalhadas IS NULL OR horas_trabalhadas >= 0),
    qtd_corridas        INTEGER        NULL CHECK (qtd_corridas IS NULL OR qtd_corridas >= 0),
    combustivel_litros  NUMERIC(8, 2)  NULL CHECK (combustivel_litros IS NULL OR combustivel_litros >= 0),
    observacao          TEXT           NULL,
    criado_em           TIMESTAMPTZ    NOT NULL DEFAULT now(),
    atualizado_em       TIMESTAMPTZ    NOT NULL DEFAULT now(),
    UNIQUE (perfil_trabalho_id, data_trabalho)
);

CREATE INDEX IF NOT EXISTS ix_trabalho_fechamentos_perfil_data
    ON public.trabalho_fechamentos_diarios (perfil_trabalho_id, data_trabalho DESC);

ALTER TABLE public.trabalho_fechamentos_diarios ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname = 'public'
           AND tablename = 'trabalho_fechamentos_diarios'
           AND policyname = 'trabalho_fechamentos_dono'
    ) THEN
        CREATE POLICY trabalho_fechamentos_dono ON public.trabalho_fechamentos_diarios
            FOR ALL
            USING (user_id = (SELECT auth.uid()))
            WITH CHECK (user_id = (SELECT auth.uid()));
    END IF;
END $$;


-- -----------------------------------------------------------------------------
-- 4. COLUNAS ADITIVAS EM public.lancamentos + AUTO-VÍNCULO PELA ÂNCORA
-- -----------------------------------------------------------------------------
ALTER TABLE public.lancamentos
    ADD COLUMN IF NOT EXISTS perfil_trabalho_id UUID NULL REFERENCES public.perfis_trabalho(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS fonte_trabalho_id  UUID NULL REFERENCES public.trabalho_fontes(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS data_trabalho      DATE NULL;

CREATE INDEX IF NOT EXISTS ix_lancamentos_perfil_trabalho_data
    ON public.lancamentos (perfil_trabalho_id, COALESCE(data_trabalho, data))
    WHERE perfil_trabalho_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_lancamentos_repasse_pendente
    ON public.lancamentos (user_id, data)
    WHERE tipo = 'Receita' AND status = 'Pendente' AND perfil_trabalho_id IS NOT NULL;

COMMENT ON COLUMN public.lancamentos.perfil_trabalho_id IS
    'Vínculo opcional com Perfil de Trabalho (preenchido manualmente no fechamento ou automaticamente pela categoria/subcategoria âncora).';
COMMENT ON COLUMN public.lancamentos.fonte_trabalho_id IS
    'Fonte/carteira de ganho (ex: iFood, Uber, 99, Particular) associada a uma receita de Perfil de Trabalho.';
COMMENT ON COLUMN public.lancamentos.data_trabalho IS
    'Data de competência trabalhada no Painel de Trabalho; NULL = usa coluna data. Para repasse Pendente, data = data prevista de pagamento.';

-- Trigger BEFORE INSERT OR UPDATE: auto-vincula lançamentos cuja categoria/subcategoria bate com uma âncora ativa
CREATE OR REPLACE FUNCTION public.fn_trg_vincular_perfil_trabalho()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid    UUID := COALESCE(NEW.user_id, NEW.perfil_id, auth.uid());
    v_pt_id  UUID;
BEGIN
    IF NEW.perfil_trabalho_id IS NULL AND NEW.categoria_id IS NOT NULL AND v_uid IS NOT NULL THEN
        SELECT pt.id
          INTO v_pt_id
          FROM public.perfis_trabalho pt
         WHERE pt.user_id = v_uid
           AND pt.ativo = TRUE
           AND pt.categoria_ancora_id = NEW.categoria_id
           AND (
               (pt.subcategoria_ancora_id IS NOT NULL AND pt.subcategoria_ancora_id = NEW.subcategoria_id)
               OR pt.subcategoria_ancora_id IS NULL
           )
         ORDER BY
           CASE WHEN pt.subcategoria_ancora_id IS NOT NULL THEN 0 ELSE 1 END,
           CASE WHEN pt.membro_id = NEW.membro_id THEN 0 ELSE 1 END,
           pt.ordem ASC
         LIMIT 1;

        IF v_pt_id IS NOT NULL THEN
            NEW.perfil_trabalho_id := v_pt_id;
        END IF;
    END IF;

    IF NEW.perfil_trabalho_id IS NOT NULL AND NEW.data_trabalho IS NULL THEN
        NEW.data_trabalho := NEW.data;
    END IF;

    RETURN NEW;
END;
$$;

CREATE OR REPLACE TRIGGER trg_b_vincular_perfil_trabalho
    BEFORE INSERT OR UPDATE ON public.lancamentos
    FOR EACH ROW EXECUTE FUNCTION public.fn_trg_vincular_perfil_trabalho();


-- -----------------------------------------------------------------------------
-- 5. AUTO-AJUSTE DOS 6 POTES EM get_potes_resumo (ASSINATURA CANÔNICA ÚNICA!)
-- -----------------------------------------------------------------------------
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
       AND data_vencimento BETWEEN p_data_inicio AND p_data_fim;

    -- Gasto total no período: despesas normais + provisões (zero dupla contagem com consumo de DemBox)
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
        v_deficit_prio := GREATEST(0, ROUND((v_comprometido + v_p6_prev) - v_renda, 2));
        v_p4_prev := GREATEST(0, ROUND(v_renda - (v_comprometido + v_p6_prev), 2));
    ELSE
        -- 4 Potes Prioritários: Contas Fixas (1), Dia a Dia (2), Metas (3), Evolução (5)
        -- Regra Contábil Inviolável: nenhum dos 4 fica negativo (previsto >= gasto).
        v_m_item := v_modos_potes->'1';
        IF v_m_item IS NOT NULL AND (v_m_item->>'modo') = 'manual' AND (v_m_item->>'valor') IS NOT NULL THEN
            v_p1_modo := 'manual';
            v_p1_teto_base := GREATEST(0, ROUND((v_m_item->>'valor')::NUMERIC, 2));
            v_p1_prev := GREATEST(v_p1_teto_base, ROUND(v_p1_gasto, 2));
            v_exc_p1 := GREATEST(0, ROUND(v_p1_gasto - v_p1_teto_base, 2));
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
        v_exc_p2 := GREATEST(0, ROUND(v_p2_gasto - v_p2_teto_base, 2));

        v_m_item := v_modos_potes->'3';
        IF v_m_item IS NOT NULL AND (v_m_item->>'modo') = 'manual' AND (v_m_item->>'valor') IS NOT NULL THEN
            v_p3_modo := 'manual';
            v_p3_teto_base := GREATEST(0, ROUND((v_m_item->>'valor')::NUMERIC, 2));
            v_p3_prev := GREATEST(v_p3_teto_base, ROUND(v_p3_gasto, 2));
            v_exc_p3 := GREATEST(0, ROUND(v_p3_gasto - v_p3_teto_base, 2));
        ELSE
            v_p3_modo := 'auto';
            v_p3_prev := ROUND(v_p3_gasto, 2);
        END IF;

        v_m_item := v_modos_potes->'5';
        IF v_m_item IS NOT NULL AND (v_m_item->>'modo') = 'manual' AND (v_m_item->>'valor') IS NOT NULL THEN
            v_p5_modo := 'manual';
            v_p5_teto_base := GREATEST(0, ROUND((v_m_item->>'valor')::NUMERIC, 2));
            v_p5_prev := GREATEST(v_p5_teto_base, ROUND(v_p5_gasto, 2));
            v_exc_p5 := GREATEST(0, ROUND(v_p5_gasto - v_p5_teto_base, 2));
        ELSE
            v_p5_modo := 'auto';
            v_p5_prev := ROUND(v_p5_gasto, 2);
        END IF;

        v_excedente_prio := ROUND(v_exc_p1 + v_exc_p2 + v_exc_p3 + v_exc_p5, 2);
        v_comprometido := v_p1_prev + v_p2_prev + v_p3_prev + v_p5_prev;
        v_sobra_mes := GREATEST(0, ROUND(v_renda - v_comprometido, 2));

        v_p6_modo := 'sobra';
        v_p4_modo := 'sobra';
        v_meta_slider_lib := ROUND(v_sobra_mes * (v_slider_inv / 100.0), 2);
        v_p6_prev := GREATEST(v_meta_slider_lib, ROUND(v_p6_gasto, 2));

        -- Quando prioritários (+ já investido em P6) superam a receita, Prazeres (P4) absorve o déficit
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
        jsonb_build_object(
            'id', v_p1_id, 'posicao', 1, 'nome', v_p1_nome, 'cor', v_p1_cor,
            'percentual', v_p1_pct, 'percentual_configurado', v_p1_pct_cfg,
            'previsto', v_p1_prev, 'gasto', v_p1_gasto, 'gasto_mes_anterior', v_p1_ant,
            'qtd_transacoes', v_p1_qtd, 'restante', ROUND(v_p1_prev - v_p1_gasto, 2),
            'disponivel_retido', GREATEST(0, ROUND(v_p1_prev - v_p1_gasto, 2)),
            'excedente_coberto', v_exc_p1,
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
            'excedente_coberto', v_exc_p2,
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
            'excedente_coberto', v_exc_p3,
            'percentual_usado', CASE WHEN v_p3_prev > 0 THEN ROUND(v_p3_gasto / v_p3_prev * 100, 2) ELSE 0 END,
            'modo_pote', v_p3_modo,
            'tipo_comportamento', CASE WHEN v_p3_modo = 'auto' THEN 'auto_ajustavel' ELSE 'retido_intocavel' END
        ),
        jsonb_build_object(
            'id', v_p4_id, 'posicao', 4, 'nome', v_p4_nome, 'cor', v_p4_cor,
            'percentual', v_p4_pct, 'percentual_configurado', v_p4_pct_cfg,
            'previsto', v_p4_prev, 'gasto', v_p4_gasto, 'gasto_mes_anterior', v_p4_ant,
            'qtd_transacoes', v_p4_qtd, 'restante', v_p4_restante,
            'excedido_valor', v_p4_excedido,
            'excedido', (v_p4_excedido > 0.005),
            'deficit_coberto_por_prazeres', v_deficit_prio,
            'excedente_prioritarios', v_excedente_prio,
            'auto_ajuste_ativo', v_auto_ajuste,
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
            'excedente_coberto', v_exc_p5,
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
        'renda',                        v_renda,
        'base_utilizada',               v_renda,
        'total_gasto',                  v_gasto_total,
        'saldo',                        ROUND(v_renda - v_gasto_total, 2),
        'percentual_renda_usado',       CASE WHEN v_renda > 0 THEN ROUND(v_gasto_total / v_renda * 100, 2) ELSE 0 END,
        'mes_ref',                      v_mes_ref,
        'ano_ref',                      v_ano_ref,
        'mes_referencia',               v_mes_ref,
        'ano_referencia',               v_ano_ref,
        'personalizado_no_mes',         v_personaliz,
        'eh_mes_fechado',               v_eh_mes_fechado,
        'pct_investimento',             v_slider_inv,
        'piso_custos_fixos',            v_piso_fix,
        'deficit_coberto_por_prazeres', v_deficit_prio,
        'excedente_prioritarios',       v_excedente_prio,
        'auto_ajuste_ativo',            v_auto_ajuste,
        'potes',                        v_potes,
        'sem_pote',                     v_sem,
        'gastos_mes_anterior',          jsonb_build_object(
            '1', v_p1_ant, '2', v_p2_ant, '3', v_p3_ant,
            '4', v_p4_ant, '5', v_p5_ant, '6', v_p6_ant
        ),
        'media_3m_dia_a_dia',           v_p2_media3m,
        'receitas_periodo',             COALESCE(v_receitas_lista, '[]'::jsonb),
        'config_dinamica',              COALESCE(v_cfg_caixa, '{}'::jsonb),
        'caixa_livre',                  jsonb_build_object(
            'teto_orcamento',               v_teto_caixa_livre,
            'sobra_mes',                    v_sobra_mes,
            'pct_orcamento',                v_pct_caixa_livre,
            'pct_slider_investimento',      v_slider_inv,
            'pct_slider_livre',             100.0 - v_slider_inv,
            'retido_outros_potes',          v_retido_total,
            'sobra_livre_disponivel',       v_sobra_livre_real,
            'prazeres_teto',                v_p4_prev,
            'prazeres_gasto',               v_p4_gasto,
            'prazeres_restante',            v_p4_restante,
            'prazeres_excedido',            v_p4_excedido,
            'prazeres_gasto_mes_anterior',  v_p4_ant,
            'deficit_coberto_por_prazeres', v_deficit_prio,
            'excedente_prioritarios',       v_excedente_prio,
            'auto_ajuste_ativo',            v_auto_ajuste,
            'liberdade_teto',               v_p6_prev,
            'investimento_teto',            v_p6_prev,
            'liberdade_gasto',              v_p6_gasto,
            'dia_a_dia_base_anterior',      v_p2_ant
        )
    );
END;
$function$;


-- -----------------------------------------------------------------------------
-- 6. RPC: public.get_painel_trabalho_periodo
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.get_painel_trabalho_periodo(
    p_perfil_trabalho_id UUID,
    p_data_inicio DATE,
    p_data_fim DATE
)
RETURNS JSONB
LANGUAGE plpgsql
STABLE SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid              UUID := COALESCE(auth.uid(), (SELECT id FROM public.perfis LIMIT 1));
    v_ini              DATE := COALESCE(p_data_inicio, date_trunc('month', CURRENT_DATE)::DATE);
    v_fim              DATE := COALESCE(p_data_fim, (date_trunc('month', CURRENT_DATE) + INTERVAL '1 month' - INTERVAL '1 day')::DATE);
    v_perfil           JSONB;
    v_rec_bruta        NUMERIC := 0;
    v_rec_recebida     NUMERIC := 0;
    v_rec_pendente     NUMERIC := 0;
    v_desp_total       NUMERIC := 0;
    v_km_total         NUMERIC := 0;
    v_horas_total      NUMERIC := 0;
    v_corridas_total   INT := 0;
    v_litros_total     NUMERIC := 0;
    v_dias_trab        INT := 0;
    v_por_fonte        JSONB := '[]'::jsonb;
    v_por_subcat       JSONB := '[]'::jsonb;
    v_dias             JSONB := '[]'::jsonb;
    v_repasses         JSONB := '[]'::jsonb;
BEGIN
    IF v_fim < v_ini THEN
        v_fim := v_ini;
    END IF;

    SELECT jsonb_build_object(
        'id',                     pt.id,
        'membro_id',              pt.membro_id,
        'membro_nome',            m.nome,
        'nome',                   pt.nome,
        'tipo',                   pt.tipo,
        'cor',                    pt.cor,
        'icone',                  pt.icone,
        'categoria_ancora_id',    pt.categoria_ancora_id,
        'categoria_ancora_nome',  cat.nome,
        'subcategoria_ancora_id', pt.subcategoria_ancora_id,
        'subcategoria_ancora_nome', sub.nome,
        'conta_padrao_id',        pt.conta_padrao_id,
        'campos_extras_config',   COALESCE(pt.campos_extras_config, '{}'::jsonb),
        'ativo',                  pt.ativo
    )
      INTO v_perfil
      FROM public.perfis_trabalho pt
      LEFT JOIN public.membros m        ON m.id = pt.membro_id
      LEFT JOIN public.categorias cat   ON cat.id = pt.categoria_ancora_id
      LEFT JOIN public.subcategorias sub ON sub.id = pt.subcategoria_ancora_id
     WHERE pt.id = p_perfil_trabalho_id
       AND pt.user_id = v_uid
     LIMIT 1;

    IF v_perfil IS NULL THEN
        RETURN jsonb_build_object('erro', 'perfil_trabalho_nao_encontrado');
    END IF;

    -- KPIs financeiros (competência = COALESCE(data_trabalho, data))
    -- Despesas operacionais: exclui Provisionamento de DemBox para evitar dupla contagem
    SELECT
        COALESCE(SUM(CASE WHEN l.tipo = 'Receita' THEN l.valor ELSE 0 END), 0),
        COALESCE(SUM(CASE WHEN l.tipo = 'Receita' AND l.status = 'Pago' THEN l.valor ELSE 0 END), 0),
        COALESCE(SUM(CASE WHEN l.tipo = 'Receita' AND l.status = 'Pendente' THEN l.valor ELSE 0 END), 0),
        COALESCE(SUM(CASE WHEN l.tipo = 'Despesa' AND LOWER(COALESCE(TRIM(l.subtipo), '')) <> 'provisionamento' THEN l.valor ELSE 0 END), 0)
      INTO v_rec_bruta, v_rec_recebida, v_rec_pendente, v_desp_total
      FROM public.lancamentos l
     WHERE l.user_id = v_uid
       AND l.perfil_trabalho_id = p_perfil_trabalho_id
       AND COALESCE(l.data_trabalho, l.data) BETWEEN v_ini AND v_fim;

    -- Métricas extras do período
    SELECT
        COALESCE(SUM(f.km_rodados), 0),
        COALESCE(SUM(f.horas_trabalhadas), 0),
        COALESCE(SUM(f.qtd_corridas), 0)::INT,
        COALESCE(SUM(f.combustivel_litros), 0)
      INTO v_km_total, v_horas_total, v_corridas_total, v_litros_total
      FROM public.trabalho_fechamentos_diarios f
     WHERE f.user_id = v_uid
       AND f.perfil_trabalho_id = p_perfil_trabalho_id
       AND f.data_trabalho BETWEEN v_ini AND v_fim;

    -- Dias trabalhados distintos (qualquer receita, despesa operacional ou fechamento diário)
    SELECT COUNT(DISTINCT d)::INT
      INTO v_dias_trab
      FROM (
          SELECT COALESCE(l.data_trabalho, l.data) AS d
            FROM public.lancamentos l
           WHERE l.user_id = v_uid
             AND l.perfil_trabalho_id = p_perfil_trabalho_id
             AND COALESCE(l.data_trabalho, l.data) BETWEEN v_ini AND v_fim
             AND (l.tipo = 'Receita' OR (l.tipo = 'Despesa' AND LOWER(COALESCE(TRIM(l.subtipo), '')) <> 'provisionamento'))
          UNION
          SELECT f.data_trabalho AS d
            FROM public.trabalho_fechamentos_diarios f
           WHERE f.user_id = v_uid
             AND f.perfil_trabalho_id = p_perfil_trabalho_id
             AND f.data_trabalho BETWEEN v_ini AND v_fim
      ) dias_u;

    -- Breakdown por App / Fonte de ganho
    SELECT COALESCE(jsonb_agg(row_f ORDER BY row_f.total DESC), '[]'::jsonb)
      INTO v_por_fonte
      FROM (
          SELECT
              tf.id AS fonte_id,
              COALESCE(tf.nome, 'Geral / Sem fonte') AS nome,
              COALESCE(tf.cor, '#10B981') AS cor,
              ROUND(COALESCE(SUM(l.valor), 0), 2) AS total,
              ROUND(COALESCE(SUM(CASE WHEN l.status = 'Pago' THEN l.valor ELSE 0 END), 0), 2) AS recebido,
              ROUND(COALESCE(SUM(CASE WHEN l.status = 'Pendente' THEN l.valor ELSE 0 END), 0), 2) AS pendente,
              COUNT(*)::INT AS qtd
            FROM public.lancamentos l
            LEFT JOIN public.trabalho_fontes tf ON tf.id = l.fonte_trabalho_id
           WHERE l.user_id = v_uid
             AND l.perfil_trabalho_id = p_perfil_trabalho_id
             AND l.tipo = 'Receita'
             AND COALESCE(l.data_trabalho, l.data) BETWEEN v_ini AND v_fim
           GROUP BY tf.id, tf.nome, tf.cor
      ) row_f;

    -- Breakdown de Despesas Operacionais por Subcategoria
    SELECT COALESCE(jsonb_agg(row_s ORDER BY row_s.total DESC), '[]'::jsonb)
      INTO v_por_subcat
      FROM (
          SELECT
              sub.id AS subcategoria_id,
              COALESCE(sub.nome, cat.nome, 'Sem Subcategoria') AS nome,
              COALESCE(sub.cor, cat.cor, '#EF4444') AS cor,
              ROUND(COALESCE(SUM(l.valor), 0), 2) AS total,
              COUNT(*)::INT AS qtd
            FROM public.lancamentos l
            LEFT JOIN public.subcategorias sub ON sub.id = l.subcategoria_id
            LEFT JOIN public.categorias cat    ON cat.id = l.categoria_id
           WHERE l.user_id = v_uid
             AND l.perfil_trabalho_id = p_perfil_trabalho_id
             AND l.tipo = 'Despesa'
             AND LOWER(COALESCE(TRIM(l.subtipo), '')) <> 'provisionamento'
             AND COALESCE(l.data_trabalho, l.data) BETWEEN v_ini AND v_fim
           GROUP BY sub.id, sub.nome, sub.cor, cat.nome, cat.cor
      ) row_s;

    -- Série diária consolidada (para Calendário Exclusivo do Trabalhador e detalhe por dia)
    WITH datas_base AS (
        SELECT DISTINCT COALESCE(l.data_trabalho, l.data) AS d
          FROM public.lancamentos l
         WHERE l.user_id = v_uid
           AND l.perfil_trabalho_id = p_perfil_trabalho_id
           AND COALESCE(l.data_trabalho, l.data) BETWEEN v_ini AND v_fim
        UNION
        SELECT DISTINCT f.data_trabalho AS d
          FROM public.trabalho_fechamentos_diarios f
         WHERE f.user_id = v_uid
           AND f.perfil_trabalho_id = p_perfil_trabalho_id
           AND f.data_trabalho BETWEEN v_ini AND v_fim
    ),
    lancs_dia AS (
        SELECT
            COALESCE(l.data_trabalho, l.data) AS d,
            ROUND(COALESCE(SUM(CASE WHEN l.tipo = 'Receita' THEN l.valor ELSE 0 END), 0), 2) AS rec_bruta,
            ROUND(COALESCE(SUM(CASE WHEN l.tipo = 'Receita' AND l.status = 'Pago' THEN l.valor ELSE 0 END), 0), 2) AS rec_recebida,
            ROUND(COALESCE(SUM(CASE WHEN l.tipo = 'Receita' AND l.status = 'Pendente' THEN l.valor ELSE 0 END), 0), 2) AS rec_pendente,
            ROUND(COALESCE(SUM(CASE WHEN l.tipo = 'Despesa' AND LOWER(COALESCE(TRIM(l.subtipo), '')) <> 'provisionamento' THEN l.valor ELSE 0 END), 0), 2) AS desp_op,
            COUNT(*) FILTER (WHERE l.tipo = 'Receita' AND l.status = 'Pendente')::INT AS qtd_pendentes,
            COALESCE(jsonb_agg(
                jsonb_build_object(
                    'id',                 l.id,
                    'tipo',               l.tipo,
                    'valor',              l.valor,
                    'status',             l.status::TEXT,
                    'data',               l.data::TEXT,
                    'data_trabalho',      COALESCE(l.data_trabalho, l.data)::TEXT,
                    'data_pagamento',     l.data_pagamento::TEXT,
                    'descricao',          l.descricao,
                    'forma_movimentacao', l.forma_movimentacao,
                    'fonte_trabalho_id',  l.fonte_trabalho_id,
                    'fonte_nome',         tf.nome,
                    'subcategoria_id',    l.subcategoria_id,
                    'subcategoria_nome',  sub.nome,
                    'conta_id',           l.conta_id,
                    'conta_nome',         cta.nome
                ) ORDER BY l.tipo DESC, l.criado_em ASC
            ), '[]'::jsonb) AS itens
          FROM public.lancamentos l
          LEFT JOIN public.trabalho_fontes tf ON tf.id = l.fonte_trabalho_id
          LEFT JOIN public.subcategorias sub  ON sub.id = l.subcategoria_id
          LEFT JOIN public.contas cta         ON cta.id = l.conta_id
         WHERE l.user_id = v_uid
           AND l.perfil_trabalho_id = p_perfil_trabalho_id
           AND COALESCE(l.data_trabalho, l.data) BETWEEN v_ini AND v_fim
           AND (l.tipo = 'Receita' OR (l.tipo = 'Despesa' AND LOWER(COALESCE(TRIM(l.subtipo), '')) <> 'provisionamento'))
         GROUP BY COALESCE(l.data_trabalho, l.data)
    )
    SELECT COALESCE(jsonb_agg(
        jsonb_build_object(
            'data',               db.d::TEXT,
            'receita_bruta',      COALESCE(ld.rec_bruta, 0),
            'receita_recebida',   COALESCE(ld.rec_recebida, 0),
            'receita_pendente',   COALESCE(ld.rec_pendente, 0),
            'despesas',           COALESCE(ld.desp_op, 0),
            'lucro',              ROUND(COALESCE(ld.rec_bruta, 0) - COALESCE(ld.desp_op, 0), 2),
            'tem_pendente',       (COALESCE(ld.qtd_pendentes, 0) > 0),
            'km_rodados',         fd.km_rodados,
            'horas_trabalhadas',  fd.horas_trabalhadas,
            'qtd_corridas',       fd.qtd_corridas,
            'combustivel_litros', fd.combustivel_litros,
            'observacao',         fd.observacao,
            'lancamentos',        COALESCE(ld.itens, '[]'::jsonb)
        ) ORDER BY db.d ASC
    ), '[]'::jsonb)
      INTO v_dias
      FROM datas_base db
      LEFT JOIN lancs_dia ld ON ld.d = db.d
      LEFT JOIN public.trabalho_fechamentos_diarios fd
        ON fd.perfil_trabalho_id = p_perfil_trabalho_id
       AND fd.data_trabalho = db.d;

    -- Lista de repasses pendentes (para confirmação em 1 clique)
    SELECT COALESCE(jsonb_agg(
        jsonb_build_object(
            'id',                    l.id,
            'valor',                 l.valor,
            'data_trabalho',         COALESCE(l.data_trabalho, l.data)::TEXT,
            'data_repasse_prevista', l.data::TEXT,
            'descricao',             l.descricao,
            'fonte_trabalho_id',     l.fonte_trabalho_id,
            'fonte_nome',            tf.nome,
            'conta_id',              l.conta_id,
            'conta_nome',            cta.nome
        ) ORDER BY l.data ASC, COALESCE(l.data_trabalho, l.data) ASC
    ), '[]'::jsonb)
      INTO v_repasses
      FROM public.lancamentos l
      LEFT JOIN public.trabalho_fontes tf ON tf.id = l.fonte_trabalho_id
      LEFT JOIN public.contas cta         ON cta.id = l.conta_id
     WHERE l.user_id = v_uid
       AND l.perfil_trabalho_id = p_perfil_trabalho_id
       AND l.tipo = 'Receita'
       AND l.status = 'Pendente';

    RETURN jsonb_build_object(
        'perfil',      v_perfil,
        'data_inicio', v_ini::TEXT,
        'data_fim',    v_fim::TEXT,
        'kpis',        jsonb_build_object(
            'receita_bruta',            ROUND(v_rec_bruta, 2),
            'receita_recebida',         ROUND(v_rec_recebida, 2),
            'receita_pendente',         ROUND(v_rec_pendente, 2),
            'despesas_operacionais',    ROUND(v_desp_total, 2),
            'lucro_liquido',            ROUND(v_rec_bruta - v_desp_total, 2),
            'dias_trabalhados',         v_dias_trab,
            'km_total',                 ROUND(v_km_total, 2),
            'horas_total',              ROUND(v_horas_total, 2),
            'corridas_total',           v_corridas_total,
            'combustivel_litros_total', ROUND(v_litros_total, 2)
        ),
        'por_fonte',          v_por_fonte,
        'por_subcategoria',   v_por_subcat,
        'dias',               v_dias,
        'repasses_pendentes', v_repasses
    );
END;
$$;


-- -----------------------------------------------------------------------------
-- 7. RPC: public.get_resumo_trabalho_dashboard (Card Discreto + Isolamento CLT)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.get_resumo_trabalho_dashboard(
    p_data_inicio DATE,
    p_data_fim DATE
)
RETURNS JSONB
LANGUAGE plpgsql
STABLE SECURITY DEFINER
SET search_path TO 'public'
AS $$
DECLARE
    v_uid      UUID := COALESCE(auth.uid(), (SELECT id FROM public.perfis LIMIT 1));
    v_ini      DATE := COALESCE(p_data_inicio, date_trunc('month', CURRENT_DATE)::DATE);
    v_fim      DATE := COALESCE(p_data_fim, (date_trunc('month', CURRENT_DATE) + INTERVAL '1 month' - INTERVAL '1 day')::DATE);
    v_perfis   JSONB := '[]'::jsonb;
    v_qtd      INT := 0;
    v_rec      NUMERIC := 0;
    v_pend     NUMERIC := 0;
    v_desp     NUMERIC := 0;
BEGIN
    IF v_fim < v_ini THEN
        v_fim := v_ini;
    END IF;

    WITH agg AS (
        SELECT
            pt.id,
            pt.nome,
            pt.tipo,
            pt.cor,
            pt.icone,
            pt.membro_id,
            m.nome AS membro_nome,
            ROUND(COALESCE(SUM(CASE WHEN l.tipo = 'Receita' THEN l.valor ELSE 0 END), 0), 2) AS receita_bruta,
            ROUND(COALESCE(SUM(CASE WHEN l.tipo = 'Receita' AND l.status = 'Pendente' THEN l.valor ELSE 0 END), 0), 2) AS receita_pendente,
            ROUND(COALESCE(SUM(CASE WHEN l.tipo = 'Despesa' AND LOWER(COALESCE(TRIM(l.subtipo), '')) <> 'provisionamento' THEN l.valor ELSE 0 END), 0), 2) AS despesas_operacionais
          FROM public.perfis_trabalho pt
          LEFT JOIN public.membros m ON m.id = pt.membro_id
          LEFT JOIN public.lancamentos l
            ON l.perfil_trabalho_id = pt.id
           AND l.user_id = v_uid
           AND COALESCE(l.data_trabalho, l.data) BETWEEN v_ini AND v_fim
         WHERE pt.user_id = v_uid
           AND pt.ativo = TRUE
           AND public.fn_membro_visivel(pt.membro_id)
         GROUP BY pt.id, pt.nome, pt.tipo, pt.cor, pt.icone, pt.membro_id, m.nome, pt.ordem
         ORDER BY pt.ordem ASC, pt.nome ASC
    )
    SELECT
        COUNT(*)::INT,
        COALESCE(SUM(receita_bruta), 0),
        COALESCE(SUM(receita_pendente), 0),
        COALESCE(SUM(despesas_operacionais), 0),
        COALESCE(jsonb_agg(
            jsonb_build_object(
                'id',                    id,
                'nome',                  nome,
                'tipo',                  tipo,
                'cor',                   cor,
                'icone',                 icone,
                'membro_id',             membro_id,
                'membro_nome',           membro_nome,
                'receita_bruta',         receita_bruta,
                'receita_pendente',      receita_pendente,
                'despesas_operacionais', despesas_operacionais,
                'lucro_liquido',         ROUND(receita_bruta - despesas_operacionais, 2)
            )
        ), '[]'::jsonb)
      INTO v_qtd, v_rec, v_pend, v_desp, v_perfis
      FROM agg;

    RETURN jsonb_build_object(
        'data_inicio',           v_ini::TEXT,
        'data_fim',              v_fim::TEXT,
        'qtd_perfis',            v_qtd,
        'receita_bruta',         ROUND(v_rec, 2),
        'receita_pendente',      ROUND(v_pend, 2),
        'despesas_operacionais', ROUND(v_desp, 2),
        'lucro_liquido',         ROUND(v_rec - v_desp, 2),
        'perfis',                v_perfis
    );
END;
$$;


-- -----------------------------------------------------------------------------
-- 8. RPC: public.confirmar_repasse_trabalho (Pendente -> Pago)
-- -----------------------------------------------------------------------------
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
        RAISE EXCEPTION 'Sessão inválida.';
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
     WHERE id = p_lancamento_id;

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


-- -----------------------------------------------------------------------------
-- 9. EVOLUÇÃO LEVE EM get_calendario_financeiro_mes (Repasses Pendentes ⏳)
-- -----------------------------------------------------------------------------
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
      (
        l.tipo = 'Receita'
        AND l.status::TEXT = 'Pendente'
        AND l.perfil_trabalho_id IS NOT NULL
      ) AS eh_repasse_pendente,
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
      cx.icone  AS caixinha_icone,
      ptrab.nome AS perfil_trabalho_nome
    FROM public.lancamentos l
    LEFT JOIN public.faturas f               ON f.id = l.fatura_id
    LEFT JOIN public.cartoes c               ON c.id = l.cartao_id
    LEFT JOIN public.potes pt                ON pt.id = l.pote_id
    LEFT JOIN public.categorias cat          ON cat.id = l.categoria_id
    LEFT JOIN public.subcategorias sub       ON sub.id = l.subcategoria_id
    LEFT JOIN public.contas cta              ON cta.id = l.conta_id
    LEFT JOIN public.cartoes crt             ON crt.id = l.cartao_id
    LEFT JOIN public.caixinhas_teto cx       ON cx.id = l.caixinha_id
    LEFT JOIN public.perfis_trabalho ptrab   ON ptrab.id = l.perfil_trabalho_id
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
      COALESCE(SUM(CASE WHEN le.eh_repasse_pendente THEN le.valor ELSE 0 END), 0) AS total_repasses_pendentes,
      BOOL_OR(le.eh_repasse_pendente) AS tem_repasse_pendente,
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
          'data_trabalho', le.data_trabalho::TEXT,
          'data_vencimento', COALESCE(le.data_vencimento_orig, le.data_efetiva)::TEXT,
          'data_pagamento', COALESCE(le.fatura_data_pagamento, le.data_pagamento)::TEXT,
          'competencia_mes', le.competencia_mes::TEXT,
          'perfil_trabalho_id', le.perfil_trabalho_id,
          'perfil_trabalho_nome', le.perfil_trabalho_nome,
          'eh_repasse_pendente', le.eh_repasse_pendente,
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

GRANT EXECUTE ON FUNCTION public.get_painel_trabalho_periodo(UUID, DATE, DATE) TO authenticated;
GRANT EXECUTE ON FUNCTION public.get_resumo_trabalho_dashboard(DATE, DATE)     TO authenticated;
GRANT EXECUTE ON FUNCTION public.confirmar_repasse_trabalho(UUID, DATE, UUID)  TO authenticated;

NOTIFY pgrst, 'reload schema';
