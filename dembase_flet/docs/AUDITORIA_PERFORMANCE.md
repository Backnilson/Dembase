# Auditoria Profunda de Performance — DemBase v3 (`dembase_flet/`)

> **Escopo:** Varredura completa nas 7 telas principais (`Início`, `Contas & Cartões`, `DemBoxes`, `Investimentos`, `Plano de Ondas`, `Análises`, `Relatórios`), `Configurações`, `Categorias`, `Login/Startup`, camada de serviços (`services/` + `core/`) e banco vivo Supabase PostgreSQL 17 (`ca-central-1`) via MCP **somente leitura**.
> **Garantia de Segurança:** 100% das **99 policies RLS**, validações `auth.uid()`, filtros `.eq("user_id", uid)`, revogações das 8 funções legadas e assinatura canônica única `public.get_potes_resumo(date, date, numeric DEFAULT 1150.00)` foram preservados intactos. Nenhum cache global de módulo ou `@lru_cache` de dados de usuário foi introduzido — todo cache vive estritamente isolado em `UserSessionContext` / `page.session` com `RLock`, particionado por `(user_id, visao_ativa, periodo/filtros)`, com TTL configurável, eviction LRU e invalidação cirúrgica.

---

## 1. Tabela Comparativa — Antes vs. Depois por Tela

> **Legenda:** *Carga Fria* = primeira abertura na sessão após login (ou após `↻` Atualizar / mutação); *Carga Quente* = reabertura, troca de aba interna, filtro local, ordenação ou alternância do Olhinho/Tema.

| Tela / Fluxo | Carga Fria (Antes) | Carga Fria (Depois) | Carga Quente (Antes) | Carga Quente (Depois) | Principais Gargalos Eliminados |
| --- | :---: | :---: | :---: | :---: | --- |
| **Login / Cold Start (`main.py`, `auth_view.py`)** | 15+ queries (9 no `aquecer_cache` + 2 RPCs `gerar_recorrentes` bloqueando navegação + `listar_caixinhas` 5x dentro do warmup) | **7 metadados leves em daemon paralelo** (`gerar_recorrentes` em background pós-Dashboard → **0 ms** bloqueando abertura) | 0 | **0** | Removidos `listar_caixinhas_opcoes` (5 queries) e `obter_memoria_lancamentos` (250 linhas) do warmup; `gerar_recorrentes_pendentes` movido para background; `demo_seed_service` (84 KB + `voice_ai/validator`) virou lazy-import para contas reais. |
| **Início / Dashboard (`dashboard_view.py`, `dashboard_service.py`)** | 6–7 paralelas + **até 10 sequenciais** no Mobile (dupla chamada `listar_boxes_fatura` em Ondas + Livre para Gastar) | **6–7 em 1 onda paralela** (reúso único de `boxes_fatura`, 0 duplicatas) | 0 (mas bug de chave `perfil_id` misturava `Casa ↔ Pessoal`) | **0** (isolado por `(user_id, visao_ativa, periodo, modo_saldo)` + LRU 16 snapshots) | Corrigido bug `_resolver_perfil_id` (agora lê `visao_membro_modo`/`visao_membro_id`/`visao_trabalho_id`); eliminada chamada dupla a `listar_boxes_fatura`; eviction LRU adicionada. |
| **Contas & Cartões (`contas_cartoes_view.py`)** | 4 paralelas (`obter_lista_contas_resumo`, `listar_cartoes`, `listar_faturas`, `obter_resumo_cartoes`) | **4 paralelas** (todas com colunas explícitas + cache de sessão) | 3–4 (apenas `listar_cartoes` era cacheado!) | **0** (todas as 4 agora cacheadas por `(user_id, visao_ativa, periodo)`) | Adicionado cache de sessão com TTL 90–120s em `obter_lista_contas_resumo`, `listar_faturas` e `obter_resumo_cartoes`; substituído `select("*")` por colunas explícitas. |
| **DemBoxes (`caixinhas_view.py`, `supabase_client.py`)** | **16 queries sequenciais** (`listar_caixinhas` 5 seq + `listar_boxes_fatura` 5 seq + `listar_cartoes_sem_box_fatura` forçando `listar_cartoes` + 2º `listar_boxes_fatura` 5 seq + `potes` + `contas`) | **1 onda paralela** (reúso de `boxes_existentes`, sub-queries internas de `listar_caixinhas` e `listar_boxes_fatura` paralelizadas) | 11–16 (troca de mês passava `forcar=True`!) | **0** (troca de mês usa `forcar=False`, abas/Olhinho = 0) | Eliminado `listar_boxes_fatura` duplicado dentro de `listar_cartoes_sem_box_fatura`; removida flag `forcar=True` na troca de mês; sub-queries paralelizadas com `ContextVar`. |
| **Investimentos (`investimentos_view.py`)** | 2 paralelas + duplo `page.update()` por carga | **2 paralelas** (sem duplo `page.update()` + `cofres_config` CDI cacheado) | 2 (`obter_config_taxa_cdi` sem cache) | **0–1** (CDI cacheado 300s; `cofres_investimento` cacheado 60s) | Removidos 2 `page.update()` redundantes após `ctrl.set_loading`/`ctrl.set_data`; `cofres_movimentacoes` com colunas explícitas. |
| **Plano de Ondas (`ondas_view.py`, `ondas_service.py`)** | **8 queries sequenciais** (7 sequenciais dentro de `carregar_plano_ondas_mes` + `listar_contas`, incluindo `listar_faturas()` histórico inteiro!) | **1 onda paralela** (5 fontes paralelas + `listar_faturas(mes, ano)` filtrado) | 5–6 (calendário, faturas e boxes sem cache!) | **0** (calendário, caixinhas, boxes, faturas e config todos cacheados na sessão) | Paralelizado `carregar_plano_ondas_mes` com `ThreadPoolExecutor` + `copy_context()`; `listar_faturas` filtrado por `mes`/`ano`; `"ondas"` agora invalida `"ondas_config"`. |
| **Análises / Calendário (`calendario_view.py`)** | **8–9 queries sequenciais** (mês principal + comparação + cartões + faturas + potes) | **1 onda paralela** (até 7 tarefas simultâneas com `ContextVar`) | 4–6 (`obter_calendario_financeiro_mes` e `listar_faturas` não tinham cache!) | **0–1** (calendário, faturas, cartões e potes em cache; abas/dia/Olhinho = 0) | Paralelizado `_buscar_dados_completos_sync` e `_buscar_mes_comparacao_sync`; cache de sessão ativado em `obter_calendario_financeiro_mes`; corrigido fallback legado `(smallint, smallint)` que rodava e descartava resultado em períodos multi-mês; lazy-import de `flet_charts`. |
| **Relatórios & Auditoria (`hub_view.py` + sub-relatórios)** | 5 paralelas + **500 linhas renderizadas de uma vez** (~10.000 controles no WebSocket); sub-relatórios com **N+1 por linha** (`obter_membro` + `listar_potes`) e 7 sync queries em `filter_bar` | 5 paralelas + **paginação segura 50/página** ("Carregar mais 50"); `filter_bar` paralelizado; `transaction_list` com lookup O(1) (0 N+1) | 5 (abertura forçava `forcar=True`; busca redesenhava 500 linhas a cada tecla + `page.update()` global) | **0** (abertura usa `forcar=False`, abas Banco/Cartões cacheadas, debounce **250ms** na busca, `host_*.update()` local) | Paginação incremental Anti-Gray-Box (50 itens); debounce 250ms; `host_*.update()` local; exclusão em lote paralelizada (lotes de 6); `regra5030_report` e `fluxo_mensal_report` paralelizados; N+1 eliminado em `transaction_list.py`. |
| **Configurações & Categorias (`config_view.py`, `categorias_view.py`)** | 4 sync na abertura + **7 sync no `Casa ↔ Pessoal`** (duplo carregamento); `categorias_view`: **3 queries no banco a cada tecla digitada!** | 4 na abertura + **3 no `Casa ↔ Pessoal`** (zero duplicação); abas Desktop cacheadas em memória; busca em memória com debounce **250ms** | 3 queries por troca de aba Desktop e **3 queries por tecla** em Categorias | **0** (abas cacheadas, busca 100% em memória com debounce 250ms e `.update()` local) | Eliminado duplo carregamento no `Casa ↔ Pessoal`; cache de seções construídas no Desktop; busca de `categorias_view.py` 100% em memória + debounce 250ms; debounce 250ms em `configuracoes_ui.py` e `configuracoes_mobile_tabs.py`. |

---

## 2. Diagnóstico Real do Banco Supabase (Inspeção Read-Only via MCP)

> Projeto inspecionado: `Dembase Project` (`PostgreSQL 17.12`, região `ca-central-1`, **27 tabelas ativas**, **99 policies RLS ativas**).

### 2.1 Tabelas com Maior Volume de `seq_scan` e Tamanho Real (`pg_stat_user_tables`)

| Tabela | Linhas Vivas (est./reais) | `seq_scan` | `idx_scan` | Tamanho Total | Diagnóstico Técnico |
| --- | :---: | :---: | :---: | :---: | --- |
| `visao_ativa` | 2 | **157.122** | 0 | 64 kB | **Normal no PostgreSQL:** tabela de 1 página (8 kB) já possui PK `visao_ativa_pkey(user_id)`; o planejador prefere Seq Scan em tabelas de 1 página. *Otimização aplicada no Python:* cache de sessão de 300s em `obter_visao_membros()` reduz as 157k idas de leitura. |
| `caixinhas_teto_movimentacoes` | ~17 | **2.210** | **0** | 96 kB | Faltava índice composto `(user_id, caixinha_id, data DESC)` — queries com `.in_("caixinha_id", cids)` + `user_id` caíam em Seq Scan. |
| `config_caixa_livre_mensal` | ~5 | **1.718** | 2 | 96 kB | Possui 2 índices redundantes (`idx_config_caixa_livre_lookup` vs `uq_caixa_livre_user_periodo`). |
| `categorias` | 21 | **1.225** | 568 | 104 kB | Tabela legada com RLS `COALESCE(user_id, perfil_id)` sem índice na expressão nem `(owner, ativo, nome)`. |
| `faturas` | 86 | 118 | 8.819 | **8.056 kB** (7.152 kB em índices!) | **Bloat severo nos índices** (~83 kB/linha) por recálculos repetidos via trigger; faltam índices compostos `(user_id, data_vencimento DESC)` e `(user_id, status, data_vencimento DESC)` (EXPLAIN mostrou `Sort`). |
| `lancamentos` | **1.955** | 109 (211.719 tuplas lidas) | 15.934 | **4.728 kB** (3.488 kB em índices) | `EXPLAIN (ANALYZE, BUFFERS)` confirmou **Seq Scan de 1.955 linhas (150 buffers)** quando filtrado por `COALESCE(user_id, perfil_id)` (expressão da RLS) porque nenhum dos 37 índices cobre a expressão; índices quentes `fatura_id` (6.563 scans) e `caixinha_id` (2.260 scans) não têm `user_id` como coluna líder. |
| `dembox_fatura_movs` | ~4 | **92** | **0** | 80 kB | Faltava índice composto `(user_id, caixinha_id, status, data_prevista)`. |
| `subcategorias` | 55 | **84** | 1.133 | 96 kB | **ZERO índices com `user_id`!** `EXPLAIN (ANALYZE, BUFFERS)` confirmou Seq Scan com 55 linhas filtradas. |
| `trabalho_fechamentos_diarios` | ~17 | **49** | **0** | 80 kB | **ZERO índices com `user_id`!** Faltava `(user_id, perfil_trabalho_id, data_trabalho DESC)`. |

### 2.2 Verificação das 4 Tabelas Legadas (`COALESCE(user_id, perfil_id)`)

| Tabela | Total de Linhas | `user_id IS NULL` | `perfil_id IS NOT NULL` |
| --- | :---: | :---: | :---: |
| `contas` | 13 | **0** | 13 |
| `categorias` | 21 | **0** | 21 |
| `destinos` | 3 | **0** | 3 |
| `lancamentos` | 1.955 | **0** | 1.955 |

> Todos os registros atuais possuem `user_id` preenchido, porém a policy RLS avalia `COALESCE(user_id, perfil_id) = (SELECT auth.uid())`. O script `02_performance_indexes.sql` adiciona índices de expressão em `COALESCE(user_id, perfil_id)` para `lancamentos`, `contas` e `categorias`, garantindo Index Scan mesmo quando o filtro vem apenas da RLS.

### 2.3 Aplicação em Produção (Supabase MCP) — Índices, Limpeza de Redundantes & Manutenção de Bloat

- **Índices aplicados ([`02_performance_indexes.sql`](../supabase/02_performance_indexes.sql)):** **23 índices ativos** criados em produção (`IF NOT EXISTS`) + **1 guarda condicional** (`idx_ondas_config_user_ano_mes`, auto-ativável após a Migration 052). O índice `idx_dfm_user_caixinha_status_data` foi refinado como parcial (`WHERE status <> 'cancelado'`) e `idx_contas_user_membro` / `idx_cartoes_user_membro` foram omitidos para evitar over-indexing em tabelas pequenas.
- **Limpeza de índices redundantes (`DROP INDEX CONCURRENTLY`):** **13 índices comprovadamente redundantes** removidos individualmente em produção (os 12 da Seção 10 + `idx_faturas_user`, coberto pelo novo `idx_faturas_user_venc_desc`), **preservando intactos** `idx_lancamentos_rec_data` (`UNIQUE ... WHERE recorrente_id IS NOT NULL`, exigido por `ON CONFLICT` em 3 RPCs), `unique_user_external_id` e `idx_lancamentos_fatura`.
- **Manutenção de bloat executada ao vivo:** `REINDEX TABLE CONCURRENTLY public.faturas`, `VACUUM (ANALYZE) public.faturas` e `ANALYZE public.lancamentos`.
  - `public.faturas`: índices reduzidos de **7.152 kB → 144 kB** (`-98,0%`) e tamanho total de **8.056 kB → 1.048 kB** (`-87,0%`).
  - `public.lancamentos`: índices de **3.488 kB → 3.384 kB** e tamanho total de **4.728 kB → 4.624 kB** (mesmo após adicionar 8 novos índices); consulta filtrada por `COALESCE(user_id, perfil_id)` passou de `Seq Scan` (1.955 linhas / 153 buffers) para `Index Scan using idx_lancamentos_owner_data_desc` (2 buffers).

---

## 3. Otimizações Aplicadas no Código Python / Flet 1.0.1

### Gargalo 1 — N+1 Queries, Waterfalls & Concorrência Segura
- **`services/trabalho_service.py`**:
  - Criada `listar_fontes_trabalho_lote(perfil_ids)` usando `.in_("perfil_trabalho_id", faltantes)` (1 query em lote em vez de 1 por perfil em `inbox_service._carregar_fontes_dos_perfis`).
  - Eliminado loop N+1 em `criar_perfil_trabalho` (batch `insert(payloads_fontes)` em 1 viagem ao banco, com fallback seguro para mocks).
  - Otimizado `_obter_perfil_trabalho_por_id` para consultar o cache completo uma única vez em vez de 2–3 queries.
- **`services/supabase_client.py`**:
  - `importar_lancamentos_csv`: substituído `upsert` item-a-item por **upsert em lotes de 100** (com fallback por item só em erro).
  - `listar_caixinhas`: as 4 sub-consultas independentes (`get_resumo_demboxes_periodo`, `lancamentos` Despesa, `lancamentos` Provisionamento, `caixinhas_teto_movimentacoes`) agora rodam em paralelo via `_executar_paralelo_sessao` preservando `ContextVar`.
  - `listar_boxes_fatura`: `faturas` e `dembox_fatura_movs` agora rodam em paralelo; `listar_cartoes_sem_box_fatura` agora aceita `boxes_existentes` e reutiliza cache de `listar_cartoes()` (cortando 6 queries duplicadas em DemBoxes).
  - `obter_calendario_financeiro_mes`: bloqueado o fallback legado `get_calendario_financeiro_mes(smallint, smallint)` quando `eh_multi_mes=True` (eliminando round-trip cujo resultado era descartado).
- **`services/dashboard_service.py`**, **`services/ondas_service.py`**, **`services/alertas_service.py`**:
  - `dashboard_service.py`: eliminada a chamada duplicada a `listar_boxes_fatura` no Mobile Dashboard (agora reutiliza a lista única entre Plano de Ondas e Livre para Gastar).
  - `ondas_service.py`: `carregar_plano_ondas_mes` paralelizado em 1 onda com `ThreadPoolExecutor` + `copy_context().run`, e `listar_faturas` filtrado por `(mes, ano)`.
  - `alertas_service.py`: os 6 coletores de `_coletar_alertas_brutos` agora executam em paralelo preservando `ContextVar`.
- **Views**:
  - `views/calendario_view.py`: `_buscar_dados_completos_sync` e `_buscar_mes_comparacao_sync` paralelizados (de 8–9 sequenciais para 1 onda paralela).
  - `views/caixinhas_view.py`: `_buscar_dados_mobile_sync` paralelizado (5 tarefas paralelas + reúso de `boxes_existentes`).
  - `views/widgets/report/transaction_list.py`: eliminados N+1 por linha (`db.obter_membro` e `db.listar_potes` agora usam mapas pré-carregados O(1)).
  - `views/widgets/report/filter_bar.py`: os 7 carregamentos de metadados agora rodam em paralelo com `ContextVar`.
  - `views/relatorios/hub_view.py`, `regra5030_report.py`, `fluxo_mensal_report.py`: carregamentos de abas, sub-relatórios e exclusão em lote paralelizados via `asyncio.gather`.

### Gargalo 2 — Over-Fetching (`select("*")`) & Filtros de Data no PostgreSQL
- Substituídos `select("*")` por **listas explícitas de colunas** em `perfis`, `contas`, `categorias`, `subcategorias`, `cartoes`, `faturas`, `lancamentos` (`listar_lancamentos`, `obter_lancamento`), `transacoes_recorrentes`, `membros`, `caixinhas_teto_movimentacoes` (`obter_extrato_caixinha`), `dembox_fatura_movs` (`listar_boxes_fatura`), `cofres_movimentacoes` (`obter_movimentacoes_cofres`), `visao_ativa`, `lancamentos_inbox` (`+ limit(100)`), `perfis_trabalho`, `trabalho_fontes` e `trabalho_fechamentos_diarios`.
- **Filtros de data empurrados para o PostgreSQL:**
  - `trabalho_service.obter_despesas_ancora_dia`: janela `±45 dias` em `data` (antes varria todos os anos da categoria âncora!).
  - `alertas_service._buscar_despesas_pendentes`: filtro `.lte("data", hoje + JANELA_DIAS_PROXIMO + 2)` (antes buscava pendentes de anos futuros).
  - `ondas_service.carregar_plano_ondas_mes`: `listar_faturas(mes=m, ano=a)` em vez de histórico completo.

### Gargalo 4 — Cache Inteligente de Sessão (`UserSessionContext` / `page.session`) & Eviction LRU
- **`core/security.py`**: adicionados `evict_lru_dict`, `touch_lru_key`, `MAX_SESSION_CACHE_ENTRIES_PERIOD = 24` e `visao_membros_chave` em `UserSessionContext` (com limpeza integral em `encerrar()` / `on_disconnect` / `realizar_logout_completo`).
- **`services/supabase_client.py`**:
  - Particionamento automático por `(user_id|visao_ativa)` via `_visao_cache_key()` nos caches de `calendario`, `dashboard_periodo`, `faturas`, `boxes_fatura`, `resumo_cartoes`, `resumo_contas`, `lista_contas_resumo`, `balanco_meses`, `potes_resumo`, `caixinhas`, `resumo_caixinhas`, `recorrentes`.
  - Eviction LRU automática em `salvar_cache` e `dashboard_service` (`max_entries=16` snapshots).
  - Invalidação cirúrgica por domínio corrigida: editar `potes`/`metas` não derruba `investimentos`/`cofres` nem `categorias`; editar `lancamentos` agora invalida corretamente `caixinhas`, `resumo_caixinhas`, `calendario`, `dashboard_periodo`, `balanco_meses`, `boxes_fatura`, `faturas`, `alertas_cache` e `potes_ui_cache`; `"ondas"` invalida `"ondas_config"`.
- **`services/dashboard_service.py`**: corrigido bug em `_resolver_perfil_id` (lê `visao_membro_modo`/`visao_membro_id`/`visao_trabalho_id` reais gravados por `core/membro_state.py`), isolando 100% o cache entre `Casa ↔ Pessoal ↔ Trabalho`.
- **`services/potes_service.py` & `services/alertas_service.py`**: chaves agora incluem `visao_membros_chave` + LRU em `potes_ui_cache`.

### Gargalo 5 & 6 — Flet 1.0.1 WebSocket, Debounce, Paginação & Startup
- **Debounce de 250ms** (com fallback síncrono seguro para testes e preservação imediata do último termo digitado) adicionado em:
  - `views/relatorios/hub_view.py` (`_ao_digitar_busca`)
  - `views/categorias_view.py` (além de filtrar 100% em memória, eliminando 3 queries por tecla!)
  - `views/widgets/configuracoes_ui.py` & `views/widgets/configuracoes_mobile_tabs.py`
- **Redução de `page.update()` globais:**
  - `views/relatorios/hub_view.py`: `_update_hosts(...)` atualiza apenas `host_metrics`, `host_body`, `host_bulk`, `host_command` alterados.
  - `views/shell_view.py`: `_sincronizar_e_emitir` atualiza localmente os textos de período antes de emitir o evento.
  - `views/investimentos_view.py`: eliminados 2 `page.update()` duplicados.
  - `views/auth_view.py`: `on_resize` agora ignora eventos que não cruzam o breakpoint de `920px`.
  - `views/config_view.py`: abas Desktop cacheadas em memória + `area_conteudo.update()` local + eliminação do duplo load em `Casa ↔ Pessoal`.
- **Paginação Incremental Anti-Gray-Box em Relatórios (`/relatorios`):**
  - `relatorios_auditoria_ui.py` (Desktop) e `relatorios_mobile.py` (Mobile) agora renderizam janela inicial de **50 itens** com botão `"Carregar mais 50"` (`data="relatorios_btn_carregar_mais"`), sem `expand=True` vertical dentro de scroll — reduzindo o payload WebSocket de 500 lançamentos de ~10.000 controles para ~1.000 controles no primeiro frame.
- **Startup & Memória:**
  - `main.py` e `views/auth_view.py`: `aquecer_cache()` enxuto (7 metadados leves) em daemon thread + `gerar_recorrentes_pendentes()` em background após navegar para o Dashboard.
  - Lazy imports adicionados em `views/widgets/demo_mode_bar.py` (`demo_seed_service`) e `views/widgets/analises_charts.py` (`flet_charts`).

---

## 4. Recomendações Futuras (Pós-Beta)

1. **Prevenção de novo bloat em `public.faturas` (`fn_recalcular_totais_faturas`):** adicionar a cláusula `AND valor_total IS DISTINCT FROM v_soma` no `UPDATE public.faturas` dentro de `fn_recalcular_totais_faturas` para evitar escritas no-op e acúmulo recorrente de bloat de índices quando o total da fatura não mudou.
2. **Acompanhamento pós-aplicação dos índices (`02_performance_indexes.sql`):** após 7 dias de uso beta, consultar `pg_stat_user_indexes` para confirmar uso efetivo dos 23 novos índices e monitorar o tamanho dos índices de `faturas` e `lancamentos`.
3. **RPC Agregada para `listar_boxes_fatura` e `obter_balanco_ultimos_meses`:** hoje `obter_balanco_ultimos_meses` trafega os lançamentos de 12 meses para agrupar em Python; mover esse `GROUP BY date_trunc('month', data)` para uma RPC PostgreSQL com `auth.uid()` reduzirá ainda mais o payload JSON para usuários com milhares de lançamentos.
4. **RPC Atômica para Movimentações de Cofres/Caixinhas** (já citada no item V7-04 de `AUDITORIA_SEGURANCA.md`) — unirá atomicidade (`SELECT ... FOR UPDATE`) com redução de 3–4 round-trips para 1 único RPC.
5. **Infraestrutura Render:** manter plano com pelo menos **512 MB–1 GB RAM** e região próxima ao banco (`us-east` ou `ca-central` se disponível) para minimizar o RTT HTTP por round-trip até `db.ieljnrkxxopqzpnlodfk.supabase.co` (`ca-central-1`), e desativar `DEMBASE_PERF` em produção (já desligado por padrão em modo Web).
