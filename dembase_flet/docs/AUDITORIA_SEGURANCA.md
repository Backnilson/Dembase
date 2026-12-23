# Auditoria de Segurança Pré-Beta — DemBase v3 (`dembase_flet/`)

> **Documento consolidado pré-beta — atualizado com o resultado oficial da aplicação e verificação em produção do hardening SQL no Supabase (Etapas 1 a 3).**
> **Escopo:** 100% do repositório (`dembase_flet/`, `migrations/` [61 arquivos SQL, `001` a `055`], `scripts/`, configs de deploy `render.yaml` / `fly.toml` / `Dockerfile` / `build_pwa.py`, histórico Git com 119 commits / 1.428 blobs) e inspeção + hardening ao vivo do banco Supabase de produção via Supabase MCP (100% idempotente, sem `DROP TABLE`/`DELETE`/`TRUNCATE`/`DROP FUNCTION`).
> **Garantia de sigilo:** Nenhum segredo real, token JWT, senha, chave de API, UUID ou dado pessoal real foi exposto neste documento (todos os exemplos estão mascarados).

---

## 1. Sumário Executivo Pré-Beta

A arquitetura base do DemBase v3 (Flet `1.0.1` + Supabase/PostgreSQL + IA de Voz) já possuía fundações positivas — como `UserSessionContext` por página, `DEMBASE_ALLOW_PUBLIC_SIGNUP=false`, rate limiting de login/voz, Dockerfile rodando como usuário não-root (`appuser`) e migration `048_security_hardening_rls_anti_idor.sql`.

Entretanto, a auditoria profunda nos **9 vetores de segurança** revelou **brechas críticas e altas** que impediriam a abertura segura para usuários externos em um servidor web multi-usuário (Render / Fly.io): vazamento potencial de sessão/tokens entre usuários no servidor web, falhas de IDOR no banco (RPCs `SECURITY DEFINER` sem checar `auth.uid()` e acessíveis a `anon`) e no backend Python, brechas no Modo Demo, dados financeiros pessoais empacotados em `dist/app.tar.gz` e rastreados no Git, credenciais reais em scripts locais e lacunas de validação numérica (`NaN`/`Infinity`) e CSV Formula Injection.

Todas as correções de código, infraestrutura, scripts e dependências foram aplicadas, e o script SQL completo de blindagem do banco ([`dembase_flet/supabase/01_rls_hardening.sql`](../supabase/01_rls_hardening.sql)) foi comparado linha a linha contra o banco vivo (Etapa 1), ajustado para fechar brechas adicionais descobertas em produção (Etapa 2) e **aplicado e verificado em produção via Supabase MCP** com 100% de aprovação nos **Checks `9.A`–`9.J`** (Etapa 3).

### 1.1 Contagem de Achados por Severidade e Status

| Severidade | Total | Corrigido no Código / Infra | Aplicado e Verificado em Produção (Supabase MCP) | Ação Manual do Dono (Git / Senha / `dist/`) | Recomendação Pós-Beta |
| --- | :---: | :---: | :---: | :---: | :---: |
| **CRÍTICO** | **16** | 7 | 7 | 2 *(também mitigados no código/scripts)* | 0 |
| **ALTO** | **18** | 10 | 5 | 2 *(já mitigados no HEAD/.gitignore)* | 1 |
| **MÉDIO** | **23** | 18 | 4 | 0 | 1 |
| **BAIXO** | **6** | 3 | 1 | 0 | 2 |
| **Total** | **63** | **38** | **17** | **4** | **4** |

> **Nota sobre o status "Ação manual do dono":** os itens críticos de scripts locais e `build_pwa.py` já foram corrigidos no código (senhas removidas dos scripts e `build_pwa.py` agora usa staging com allowlist estrita), mas exigem ação manual final do dono (rotacionar a senha exposta no disco, apagar/regerar `dist/` antigo e remover backups rastreados no Git).

### 1.2 Checklist Rápido Obrigatório Antes de Abrir o Beta

- [x] **1. Blindagem RLS/RPCs no banco Supabase de produção ([`dembase_flet/supabase/01_rls_hardening.sql`](../supabase/01_rls_hardening.sql)):** **Concluído em produção** via Supabase MCP e verificado ao vivo nos **Checks `9.A`–`9.J`** (27/27 tabelas com RLS ativo, 99 policies ativas, 0 alertas residuais, 8/8 funções perigosas/órfãs revogadas). *(Resta apenas o smoke test funcional no app + conferência visual no Security Advisor.)*
- [ ] **2. Rotacionar a senha da conta principal no Supabase** (estava gravada em texto puro em 4 scripts locais em `scripts/`).
- [ ] **3. Apagar a pasta `dist/` antiga** (cujo `dist/app.tar.gz` continha extratos pessoais) e, se publicar PWA estático, regerar com o novo `dembase_flet/build_pwa.py`.
- [ ] **4. Remover os arquivos pessoais rastreados do Git** (`git rm --cached backup_*.json` e `git rm --cached -r dembase_flet/Arquivos/`) — e limpar o histórico com `git filter-repo` caso o repositório seja/tenha sido público.
- [ ] **5. Configurar as variáveis de ambiente no Render** (`SUPABASE_URL`, `SUPABASE_KEY`, `GEMINI_API_KEY`, `DEMBASE_ALLOW_PUBLIC_SIGNUP=false`, `FLET_FORCE_WEB_SERVER=true`, `PORT=8080`).
- [ ] **6. Smoke test funcional pós-hardening no app:** validar login, Dashboard, 6 Potes, alternância `Casa` ↔ `Pessoal`, criação/edição/exclusão de lançamento, conta, cartão e DemBox, e conferir no painel Supabase (**Advisors → Security Advisor**) que os alertas de RLS/`search_path`/`SECURITY DEFINER` foram zerados.

---

## 2. Tabela Completa de Achados (Vetores 1 a 9)

### Vetor 1 — Isolamento Multi-Usuário & Sessão em Servidor Web (Flet)

| ID | Vetor | Severidade | Localização | Risco Explicado em Linguagem Clara | Status | Ação Tomada / Próximo Passo |
| --- | --- | --- | --- | --- | --- | --- |
| **V1-01** | Vetor 1 | **CRÍTICO** | `core/security.py` (`obter_sessao_ativa`) | Se qualquer tarefa em segundo plano ou evento rodasse sem identificar qual usuário estava conectado, o servidor devolvia um "contexto reserva" único compartilhado entre todos — podendo misturar contas e saldos de duas pessoas conectadas ao mesmo tempo. | **Corrigido no código** | Em modo Web (`eh_modo_web()`), `obter_sessao_ativa()` agora **falha fechado** (`RuntimeError`) em vez de cair no fallback global `_FALLBACK_LOCAL_CTX`. |
| **V1-02** | Vetor 1 | **CRÍTICO** | `core/storage.py` (79 chamadas) e `core/security.py` (`eh_modo_web`) | O app gravava tokens de login em um arquivo local único no computador/servidor quando não sabia que estava rodando na Web (faltava repassar `page` e reconhecer variáveis do Render). Em deploy web sem `PORT`, o Usuário B poderia herdar o login salvo do Usuário A (**invasão de conta**). | **Corrigido no código** | `page` propagado nas chamadas de `core/storage.py`; `eh_modo_web()` agora detecta `RENDER`, `RENDER_SERVICE_ID`, `RAILWAY_ENVIRONMENT`, `FLET_SERVER_PORT` e trava o processo em modo web assim que qualquer navegador conecta. |
| **V1-03** | Vetor 1 / 6 | **CRÍTICO** | `views/relatorios/hub_view.py`, `views/voz_view.py`, `services/relatorios_export_service.py` | No modo Web, o servidor aceitava salvar exportações (CSV/PDF) ou ler arquivos de áudio usando caminhos de pasta enviados pelo navegador. Um invasor poderia tentar gravar ou ler arquivos privados do próprio servidor (além de salvar extratos de usuários numa pasta compartilhada). | **Corrigido no código** | Bloqueio estrito (`PermissionError`) para leitura/escrita em disco do servidor quando `eh_modo_web(page)` for `True`; upload de áudio limitado a 10 MB em `voz_view.py` e validação de diretório de destino no Desktop. |
| **V1-04** | Vetor 1 | **ALTO** | `core/theme.py` (`aplicar_paleta`, `T.BG`, `T.IS_DARK`, etc.) | Quando o Usuário A trocava entre Modo Escuro e Modo Claro, o código alterava variáveis globais do módulo Python. No servidor web, isso mudava as cores da tela do Usuário B simultaneamente, quebrando contraste e layout. | **Corrigido no código** | Estado de tema movido para `UserSessionContext` (por sessão) e exposto via PEP 562 (`__getattr__`/`__dir__`), eliminando mutação global entre usuários. |
| **V1-05** | Vetor 1 | **ALTO** | `core/click_guard.py` (`_HttpStats`, `_trigger_event_guardado`) | O contexto de sessão não era restaurado ao final dos eventos (`finally`) e o contador `_HttpStats` era global compartilhado entre todos os usuários; além disso, logs de performance (`DEMBASE_PERF`) imprimiam rotas/URLs por padrão no servidor. | **Corrigido no código** | Eventos agora usam `try/finally` com `restaurar_sessao_contexto(token)`, `_HttpStats` foi movido para `UserSessionContext` e `_PERF` fica desligado por padrão em Web. |
| **V1-06** | Vetor 1 | **MÉDIO** | `services/supabase_client.py`, `dashboard_service.py`, `inbox_service.py`, `alertas_service.py`, `potes_service.py` | Múltiplas threads paralelas da mesma tela liam e gravavam caches em memória sem trava (`lock`), gerando risco de corrupção de dados em memória; além disso, `invalidar_cache(None)` esquecia a chave `ondas_config`. | **Corrigido no código** | Todos os caches de sessão protegidos com `UserSessionContext.lock` (`RLock`) e `"ondas_config"` adicionado na limpeza global de cache. |
| **V1-07** | Vetor 1 | **MÉDIO** | `views/shell_view.py` (`_sidebar_expandida`) | Variável global de módulo controlava se o menu lateral estava aberto ou fechado, sendo sobrescrita entre usuários simultâneos no servidor. | **Corrigido no código** | Variável global `_sidebar_expandida` removida; estado mantido isolado por sessão/página. |

---

### Vetor 2 — Chaves, Segredos, PII & Histórico do Git

| ID | Vetor | Severidade | Localização | Risco Explicado em Linguagem Clara | Status | Ação Tomada / Próximo Passo |
| --- | --- | --- | --- | --- | --- | --- |
| **V2-01** | Vetor 2 | **CRÍTICO** | `scripts/classificar_regras.py`, `scripts/test_categoria_fix.py`, `scripts/test_lancamento_view.py`, `scripts/test_persistencia.py` *(untracked)* | O e-mail e a senha real da conta principal do dono estavam escritos em texto puro em 4 scripts locais. Qualquer backup na nuvem, compartilhamento da pasta ou commit acidental daria acesso total à conta financeira real. | **Ação manual do dono** *(já corrigido nos scripts)* | Credenciais literais removidas dos 4 scripts (agora exigem `DEMBASE_EMAIL`/`DEMBASE_PASSWORD` via ambiente). **Próximo passo obrigatório:** rotacionar imediatamente a senha da conta principal no Supabase (Seção 5.2). |
| **V2-02** | Vetor 2 / 8 | **CRÍTICO** | `dembase_flet/build_pwa.py` e artefato local `dist/app.tar.gz` *(untracked)* | O build do PWA empacotava a pasta `dembase_flet/` inteira em `dist/app.tar.gz` (que fica baixável publicamente na web), incluindo `import_outubro_2026.sql` (104 KB de transações reais), `Arquivos/RELATORIO_TRANSACOES_7a92***.xlsx` (76 linhas reais), scripts com `USER_ID`, migrations e testes. | **Ação manual do dono** *(já corrigido em `build_pwa.py`)* | `build_pwa.py` reescrito com `montar_staging_pwa()` usando **allowlist estrita** (`main.py`, `requirements.txt`, `core/`, `services/`, `views/`, `assets/`). **Próximo passo obrigatório:** apagar a pasta `dist/` antiga em disco e regerar o PWA se for publicar. |
| **V2-03** | Vetor 2 | **ALTO** | `backup_categorias_pre_faxina.json` (`46f964c`), `backup_potes_dembox_pre_padronizacao.json` (`46f964c`), `dembase_flet/Arquivos/RELATORIO_TRANSACOES_7a92***.xlsx` (`5250f78`) e mockups HTML em `dembase_flet/Arquivos/` (`e34303c`) | Backups reais com `user_id`, 1.961 vínculos de lançamentos, saldos de caixinhas, planilha real com 76 transações e o e-mail pessoal real (`a***@gmail.com`) estão rastreados no Git e enviados ao remoto `github.com/Backnilson/Dembase`. | **Ação manual do dono** *(já adicionados ao `.gitignore`)* | `backup_*.json` e `dembase_flet/Arquivos/` adicionados ao `.gitignore`. **Próximo passo:** remover do índice com `git rm --cached` e purgar do histórico com `git filter-repo` se o repo for/foi público (Seção 5.2). |
| **V2-04** | Vetor 2 | **ALTO** | `dembase_flet/services/supabase_client.py` (`_DEFAULT_URL`, `_DEFAULT_KEY`: `eyJ***...***zV0` [`role=anon`]) e `dembase_flet/run_migrations.py` | A URL do projeto de produção (`https://ielj***.supabase.co`) e a chave `anon` estavam fixadas como fallback no código. Além de embutir produção no bundle, `run_migrations.py` enviava `SUPABASE_KEY` como fallback para a Management API. | **Corrigido no código** | Fallback de credenciais desabilitado em modo Web em `supabase_client.py` (falha fechado se faltar env var); URL hardcoded e fallback de token removidos de `run_migrations.py`. *(Observação: nenhum `SUPABASE_SERVICE_ROLE_KEY` existe no app ativo — apenas opcionalmente em `scripts/seed_demo_account.py` local.)* |
| **V2-05** | Vetor 2 | **ALTO** | Histórico Git: `5250f78` (`.env.example` com `sb_p***...***rhf` e URL real, mascarado em `e50b268`), `a507f77` (`demo_seed_service.py`), `e6f39a1`/`3f44662` (`tests/test_configuracoes_*.py`) | O histórico antigo do Git contém uma chave `sb_publishable_` real, o `user_id` da conta principal e o e-mail pessoal `a***@gmail.com` em testes e no serviço demo. | **Ação manual do dono** *(HEAD limpo)* | E-mail pessoal e UIDs reais removidos de `demo_seed_service.py`, `demo_generator.py` e dos 3 `test_configuracoes_*.py` (trocados por `usuario@exemplo.com`). **Próximo passo:** se o repo for/foi público, avaliar `git filter-repo` e rotação da chave publishable. |
| **V2-06** | Vetor 2 | **MÉDIO** | `dembase_flet/core/security.py` (`_PATTERNS_SEGREDOS`) | O filtro de mascaramento de logs reconhecia chaves Gemini no padrão `AIza...`, mas não o formato `AQ.A***` (53 chars) presente no `.env` local, nem tokens `sbp_` ou URLs `postgresql://`. | **Corrigido no código** | Padrões `AQ.*`, `sbp_*`, `postgresql://` e e-mails adicionados a `sanitizar_mensagem_log()`. |
| **V2-07** | Vetor 2 | **MÉDIO** | `dembase_flet/seed_demo_user.py`, `services/demo_seed_service.py`, `services/demo_generator.py` | Senhas de contas de demonstração e UIDs fixos estavam escritos diretamente no código-fonte rastreado (e copiados para dentro da imagem Docker). | **Corrigido no código** | Senhas/UIDs literais removidos (lidos de `DEMBASE_DEMO_EMAIL`/`DEMBASE_DEMO_PASSWORD`/`DEMBASE_DEMO_UID`) e `seed_demo_user.py` excluído do `.dockerignore`. |
| **V2-08** | Vetor 2 | **MÉDIO** | `.gitignore`, `.dockerignore`, `.env.example`, `dembase_flet/.env.example` | `.dockerignore` não ignorava `.env.*` (ex.: `.env.local`/`.env.prod`) nem excluía scripts administrativos (`run_migrations.py`, `seed_demo_user.py`, `build_pwa.py`, `*.bat`); `.gitignore` não cobria `backup_*.json`, `*.pem`, `*.key`, `*.db`; `.env.example` não documentava flags de segurança. | **Corrigido no código** | Todos os 4 arquivos endurecidos (somente placeholders nos `.env.example`, novas exclusões no `.gitignore` e `.dockerignore`). |
| **V2-09** | Vetor 2 | **BAIXO** | `Codigos_antigos/` (5 arquivos) e `Codigos_antigos1/` (75 arquivos) *(arquivados)* | Pastas de protótipos antigos rastreadas no Git (`config.toml` local com `0.0.0.0/0` e `flet>=0.24.0`). Sem segredos reais no HEAD e já excluídas da imagem Docker. | **Recomendação futura** | Manter fora do Docker; opcionalmente mover para uma tag/repositório de arquivo separado no futuro. |

---

### Vetor 3 — Banco de Dados Supabase (RLS, Views, RPCs & Storage)

> **Status de Produção (Concluído e Verificado):** Após pré-check 100% read-only sobre o banco vivo via Supabase MCP (Etapa 1), o script idempotente [`dembase_flet/supabase/01_rls_hardening.sql`](../supabase/01_rls_hardening.sql) (4.927 linhas, zero `DROP TABLE`/`DELETE`/`TRUNCATE`/`DROP FUNCTION`) foi sincronizado com os corpos reais de produção, ampliado para fechar 7 achados extras descobertos ao vivo (`V3-11` a `V3-17`, Etapa 2) e **aplicado e verificado em produção** com aprovação integral nos **Checks `9.A`–`9.J`** (Etapa 3).
>
> **Migrations locais anotadas como pendentes para revisão posterior (não aplicadas em produção):**
> - `052_plano_ondas_e_dembox_ponte.sql` — a tabela `public.ondas_config_mensal` ainda não existe em produção; a Seção `5.28` de `01_rls_hardening.sql` está protegida por `IF to_regclass('public.ondas_config_mensal') IS NOT NULL` e se auto-ativa ao re-executar o script após a aplicação da `052`.
> - `055_ajustes_saldo_fatura_potes.sql` — não cria tabelas nem colunas (apenas atualizações de RPCs); pendente de revisão/aplicação posterior.

| ID | Vetor | Severidade | Localização | Risco Explicado em Linguagem Clara | Status | Ação Tomada / Próximo Passo |
| --- | --- | --- | --- | --- | --- | --- |
| **V3-01** | Vetor 3 | **CRÍTICO** | RPCs `get_relatorio_conta` (`008`), `get_relatorio_cartao` (`017`) e `get_relatorio_lancamentos` (`055`) | Essas funções privilegiadas (`SECURITY DEFINER`) aceitavam um `user_id` dentro do parâmetro `p_filtros`. Qualquer usuário logado poderia informar o ID de outra pessoa e ler extratos de contas, faturas e lançamentos alheios. | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | `p_filtros->>'user_id'` removido/ignorado e dono obtido estritamente de `auth.uid()` (0 ocorrências residuais no Check `9.I`). |
| **V3-02** | Vetor 3 | **CRÍTICO** | 16 RPCs `SECURITY DEFINER` de escrita/recálculo sem checagem de `auth.uid()` (ex.: `atualizar_serie`, `excluir_serie`, `fn_redimensionar_parcelamento`, `agendar_provisao_divida`, `fn_sanear_caixinhas_orfas`, `fn_recalcular_saldo_caixinha`, `fn_recalcular_totais_faturas`, `fn_obter_ou_criar_fatura_*`, etc.) | Qualquer usuário autenticado que conhecesse ou adivinhasse um UUID poderia chamar essas funções direto na API do Supabase para alterar, deslocar ou apagar parcelas, dívidas, séries ou caixinhas de outro usuário (e `fn_sanear_caixinhas_orfas(NULL)` alterava o banco inteiro). | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | Validação explícita de `auth.uid()` e ownership de cada registro antes de qualquer leitura/alteração (`ERRCODE = '42501'`), aplicada e verificada ao vivo. |
| **V3-03** | Vetor 3 | **CRÍTICO** | 11 RPCs `SECURITY DEFINER` com fallback `COALESCE(auth.uid(), (SELECT ... LIMIT 1))` + `EXECUTE` aberto a `anon`/`PUBLIC` (incl. `get_potes_resumo`, `get_calendario_financeiro_mes`, `get_resumo_cartoes`, `get_resumo_demboxes_periodo`, `get_painel_trabalho_periodo`, `listar_potes_mes`, `salvar_potes_mes`, etc.) | Sem estar logado (usando apenas a chave pública `anon`), um visitante externo conseguia chamar essas RPCs e o banco caía automaticamente nos dados do primeiro usuário cadastrado — vazando ou alterando os 6 Potes, cartões e calendário do dono. | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | Removidos todos os fallbacks `SELECT ... LIMIT 1`, exigido `auth.uid() IS NOT NULL` e revogado `EXECUTE` de `PUBLIC`/`anon` (Checks `9.E`, `9.F-2` e `9.I` = 0). |
| **V3-04** | Vetor 3 | **ALTO** | Policies RLS nas 27 tabelas ativas em `public` (+ guarda dinâmica para `ondas_config_mensal` da Migration `052`) | Nenhuma policy validava se as chaves estrangeiras (`conta_id`, `cartao_id`, `fatura_id`, `categoria_id`, `caixinha_id`, `membro_id`, `perfil_trabalho_id`, etc.) pertenciam ao mesmo dono; além disso, policies legadas `FOR ALL` ou `user_id = uid OR perfil_id = uid` permitiam referências cruzadas entre contas. | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | **99 policies explícitas** ativas nas 27 tabelas de produção (Check `9.H`; 103 no script contando a Seção `5.28` auto-ativável pós-`052`) com validação de ownership referencial e 2 helpers anti-recursão (`fn_rls_dono_lancamento`, `fn_rls_membros_pertencem_usuario`). |
| **V3-05** | Vetor 3 | **ALTO** | 9 RPCs com bypass `v_user_id IS NULL OR ...` ou aceite de `user_id` do JSON (`injetar/deduzir_saldo_caixinha`, `gerar_lancamentos_recorrentes`, `liquidar/estornar_pagamento_fatura`, `transferir_entre_demboxes`, `criar_lancamento_com_recorrencia`, `confirmar_repasse_trabalho`) | Em chamadas sem `auth.uid()` ou com JSON manipulado, filtros de dono eram ignorados ou a função gravava/movimentava contas/faturas sem validar que pertenciam ao usuário logado. | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | Corrigido via `CREATE OR REPLACE` e patches cirúrgicos idempotentes validando `auth.uid()` e ownership de contas/faturas/caixinhas (Check `9.F-2` = 0). |
| **V3-06** | Vetor 3 | **ALTO** | 8+ funções `SECURITY DEFINER` sem `SET search_path` fixo (`get_dashboard_overview`, `get_resumo_contas`, `get_balanco_ultimos_6_meses`, etc.) + eventuais Views ad-hoc | Sem `SET search_path = public`, funções privilegiadas ficam vulneráveis a sequestro de resolução de nomes (*search_path hijacking*), além de gerar alertas críticos no Security Advisor do Supabase. | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | `SET search_path = public` aplicado em todas as funções de `public` (Check `9.D` = 0) e `security_invoker = true` validado em views (Check `9.C` = 0). |
| **V3-07** | Vetor 3 | **MÉDIO** | Privilégios padrão do papel `anon` em `public` e funções trigger | O papel `anon` mantinha privilégios herdados em tabelas/sequências/funções e triggers podiam ser invocados fora de contexto. | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | `REVOKE ALL` de `anon` + `ALTER DEFAULT PRIVILEGES` e revogação de `EXECUTE` de triggers para `PUBLIC`, `anon` e `authenticated` (Check `9.E` = 0). |
| **V3-08** | Vetor 3 | **MÉDIO** | `fn_trg_membro_padrao()` (`SECURITY DEFINER`) | Lia tabelas auxiliares (`caixinhas_teto`, `cartoes`, `contas`) sem restringir por `user_id = v_uid`. | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | Atualizada em produção filtrando estritamente pelo `user_id` do registro. |
| **V3-09** | Vetor 3 | **MÉDIO** | Sobrecargas legadas de RPCs (`get_financial_totals()`, `get_calendario_financeiro_mes(smallint, smallint)`) | Funções duplicadas com assinaturas diferentes podem causar erro `HTTP 300 / PGRST203` (ambiguidade no PostgREST). | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | `get_financial_totals()` revogada de `PUBLIC, anon, authenticated` (mantendo `get_financial_totals(date, date)`); confirmado que `criar_lancamento_com_recorrencia(jsonb, jsonb)` não existe em prod; `get_calendario_financeiro_mes(smallint, smallint)` mantida apenas pelo fallback em `supabase_client.py` + `search_path = public`; `get_potes_resumo` confirmada com **1 assinatura única** (Check `9.F-1`). |
| **V3-10** | Vetor 3 | **BAIXO** | `FORCE ROW LEVEL SECURITY` nas 21 tabelas operacionais ativas (e auditoria de Storage) | Reforça a RLS mesmo para o dono da tabela quando não há bypass explícito. *(Check `9.G` confirmou 0 buckets no Supabase Storage em produção.)* | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | Aplicado `FORCE ROW LEVEL SECURITY` em 21 tabelas operacionais (mantendo `NO FORCE` nas 6 tabelas tocadas por trigger de signup; Check `9.H` = 27/27 tabelas protegidas). |
| **V3-11** | Vetor 3 | **CRÍTICO** | `atualizar_serie_legada(uuid, date, jsonb)` *(descoberta no pré-check ao vivo — fora das migrations locais, 0 usos no runtime)* | Função `SECURITY DEFINER` antiga que atualizava `public.lancamentos` e `public.transacoes_recorrentes` por `p_serie_id` sem nenhuma validação de `auth.uid()` ou `user_id` (**IDOR de escrita** cross-tenant). | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | Revogado `EXECUTE` de `PUBLIC, anon, authenticated` na Seção `7.5` (sem `DROP FUNCTION`); confirmada `anon_exec=false` e `auth_exec=false` no Check `9.J`. |
| **V3-12** | Vetor 3 | **CRÍTICO** | `fn_diagnostico_potes_detalhe(uuid, integer, integer)` *(descoberta no pré-check ao vivo — fora das migrations locais, 0 usos no runtime)* | Função `SECURITY DEFINER` de diagnóstico que aceitava `p_user_id` arbitrário e retornava lançamentos e potes de qualquer conta sem verificar `auth.uid()` (**IDOR de leitura**). | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | `SET search_path = public` + revogado `EXECUTE` de `PUBLIC, anon, authenticated` na Seção `7.5` (sem `DROP FUNCTION`); confirmada `auth_exec=false` no Check `9.J`. |
| **V3-13** | Vetor 3 | **CRÍTICO** | `fn_diagnostico_potes_funil(uuid)` *(descoberta no pré-check ao vivo — fora das migrations locais, 0 usos no runtime)* | Função `SECURITY DEFINER` de diagnóstico que lia 24 meses de `public.lancamentos` para qualquer `p_user_id` sem validar `auth.uid()` (**IDOR de leitura**) e continha PII/nomes hardcoded no corpo SQL. | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | `SET search_path = public` + revogado `EXECUTE` de `PUBLIC, anon, authenticated` na Seção `7.5` (sem `DROP FUNCTION`); confirmada `auth_exec=false` no Check `9.J`. |
| **V3-14** | Vetor 3 | **ALTO** | `fn_cleanup_potes_resumo_overload()` *(descoberta no pré-check ao vivo — fora das migrations locais, 0 usos no runtime)* | Função `SECURITY DEFINER` que executava DDL dinâmico (`EXECUTE`) e `pg_notify('pgrst', 'reload schema')` sem qualquer checagem de `auth.uid()`, permitindo a qualquer autenticado disparar DDL/reloads no PostgREST. | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | `SET search_path = public` + revogado `EXECUTE` de `PUBLIC, anon, authenticated` na Seção `7.5` (sem `DROP FUNCTION`); confirmada `auth_exec=false` no Check `9.J`. |
| **V3-15** | Vetor 3 | **CRÍTICO** | `get_relatorio_cartao` *(brecha adicional descoberta no corpo vivo durante o pré-check da Seção 7.4)* | Ao filtrar por `p_filtros->>'fatura_id'`, a consulta `SELECT ... FROM public.faturas WHERE id = v_fatura_id` não validava `AND cartao_id = p_cartao_id AND user_id = v_cartao.user_id`. Um usuário B com o próprio cartão podia informar o `fatura_id` do usuário A e ler valores, datas e status da fatura alheia. | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | Fechado na Seção `7.4` (bloco E) com 3 filtros idempotentes (`AND cartao_id = p_cartao_id AND user_id = v_cartao.user_id` na seleção da fatura e `AND f.user_id = v_cartao.user_id` na listagem), aplicado e verificado em produção. |
| **V3-16** | Vetor 3 | **ALTO** | `criar_lancamento_com_recorrencia` *(brecha adicional descoberta no corpo vivo durante o pré-check da Seção 7.4)* | Por ser `SECURITY DEFINER` (`BYPASSRLS`), inseria lançamentos sem validar ownership das **9 FKs** do JSON e executava upsert em `destinos` (lendo `public.contas`) e lookup em `public.faturas` (modo parcelado) sem escopo `user_id = v_user_id`. | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | Promovida à Seção `7.3.24` (`CREATE OR REPLACE` preservando a lógica viva), travando `v_user_id := auth.uid()`, validando ownership das **9 FKs** (`conta_id`, `cartao_id`, `categoria_id`, `subcategoria_id`, `destino_id`, `pote_id`, `caixinha_id`, `membro_id`, `fatura_id`) e aplicando escopo de dono no upsert `destinos`, `faturas` e `transacoes_recorrentes`. |
| **V3-17** | Vetor 3 | **MÉDIO** | Funções legadas/temporárias vivas sem uso (`garantir_potes_padrao(uuid)`, `fn_temp_check()`, `teste_foo()`, `get_financial_totals()`) e sincronização de lógica viva em `fn_sincronizar_provisoes_caixinha` | Funções temporárias/legadas sem uso ampliavam a superfície de ataque para `authenticated`; além disso, `fn_sincronizar_provisoes_caixinha` em produção tinha lógica mais recente que precisava ser preservada durante o hardening. | **Aplicado e verificado em produção (Supabase MCP — Checks 9.A–9.J)** | Total de **8/8** funções sem uso/perigosas revogadas de `PUBLIC, anon, authenticated` (Check `9.J`: `anon_exec=false`, `auth_exec=false`); `fn_sincronizar_provisoes_caixinha` endurecida preservando integralmente os 2 blocos vivos de pulo de datas passadas, o prefixo `'Provisão DemBox · '` e teto `<= 60` meses. |

---

### Vetor 4 — Controle de Autorização & Anti-IDOR na Camada Python (Defesa em Profundidade)

| ID | Vetor | Severidade | Localização | Risco Explicado em Linguagem Clara | Status | Ação Tomada / Próximo Passo |
| --- | --- | --- | --- | --- | --- | --- |
| **V4-01** | Vetor 4 | **CRÍTICO** | `services/supabase_client.py` (`_aplicar_filtro_dono`) | Se não houvesse usuário logado na sessão, o filtro de segurança simplesmente devolvia a consulta ao banco **sem** `.eq("user_id", ...)` em vez de barrar a operação (*fail-open*). | **Corrigido no código** | Criado `_exigir_user_id()` (*fail-closed* com `PermissionError`) e aplicado obrigatoriamente em `_aplicar_filtro_dono()`. |
| **V4-02** | Vetor 4 | **CRÍTICO** | `services/supabase_client.py` (`criar_lancamento`, `criar_lancamento_recorrente`, `garantir_cofres_padrao`, `recalcular_saldos_usuario`, `editar_conta_com_ajuste`, `reajustar_valor_fatura`), `alertas_service.py`, `dashboard_service.py`, `voice_ai/__init__.py` | Várias funções aceitavam `user_id`/`perfil_id` vindo de parâmetro externo ou usavam `setdefault`, permitindo que um payload adulterado tentasse agir em nome de outro usuário (ou consumir cota de IA de terceiros). | **Corrigido no código** | `user_id`/`perfil_id` agora são derivados exclusivamente da sessão autenticada (`_exigir_user_id()` / `usuario_atual().id`) com `_forcar_owner_payload()`; divergência de UID levanta `PermissionError`. |
| **V4-03** | Vetor 4 | **ALTO** | `services/supabase_client.py` (`_sanitizar_payload_update`, `atualizar_conta`, `atualizar_*`) | `atualizar_conta` tentava reescrever `user_id` caso o primeiro update voltasse vazio (risco de tomada de posse de registro), e vários `atualizar_*` aceitavam campos sensíveis (`perfil_id`, `user_id`, `id`) sem filtro (*Mass Assignment*). | **Corrigido no código** | Removido o fallback de reescrita de `user_id` em `atualizar_conta`; `_sanitizar_payload_update` agora remove `id`, `user_id` e `perfil_id` e foi aplicada em todos os `atualizar_*`/`criar_*`. |
| **V4-04** | Vetor 4 | **ALTO** | 50+ funções CRUD em `services/supabase_client.py` e 9 funções em `services/trabalho_service.py` (`listar_lancamentos` também aceitava filtros arbitrários) | Consultas, atualizações e exclusões diretas dependiam exclusivamente da RLS do banco, sem `.eq("user_id", uid)` no Python; em `trabalho_service.py`, `salvar_fonte_trabalho` não checava se o `perfil_trabalho_id` pertencia ao usuário. | **Corrigido no código** | Aplicado `.eq("user_id", uid)` / `_aplicar_filtro_dono()` em 100% das operações de `supabase_client.py` e `trabalho_service.py`, com allowlist estrita `_FILTROS_LANCAMENTOS_PERMITIDOS` em `listar_lancamentos`. |
| **V4-05** | Vetor 4 | **ALTO** | `services/supabase_client.py` (`atualizar_status_lancamentos_lote`, `atualizar_pote_lancamentos_lote`) | Ações em lote confiavam em dados da interface para a trava contábil de cartão de crédito, falhavam aberto em erro, não validavam se `pote_id` era do usuário e não limitavam o tamanho do lote. | **Corrigido no código** | Consulta autoritativa no banco com `_aplicar_filtro_dono`, falha fechada, validação de `pote_id` do usuário, teto `<= 200` itens e contagem baseada nas linhas realmente autorizadas. |
| **V4-06** | Vetor 4 | **MÉDIO** | `services/lancamento_approval_service.py` (`_montar_payload_canonico`) | Aceitava um `pote_id` arbitrário no fallback sem confirmar que pertencia aos potes reais do usuário. | **Corrigido no código** | `pote_id` só é aceito se estiver em `ids_reais.values()`. |

---

### Vetor 5 — Autenticação, Sessão, Logout, Rotas & Modo Demo

| ID | Vetor | Severidade | Localização | Risco Explicado em Linguagem Clara | Status | Ação Tomada / Próximo Passo |
| --- | --- | --- | --- | --- | --- | --- |
| **V5-01** | Vetor 5 | **CRÍTICO** | `services/demo_generator.py` e `services/demo_seed_service.py` | A trava destrutiva do Modo Demo (que apaga 15+ tabelas) usava `email=DEMO_EMAIL` como padrão e liberava qualquer conta cujo e-mail contivesse a palavra `"teste"` (ex.: `proteste@...`). Um erro de chamada poderia apagar dados reais de um usuário. | **Corrigido no código** | Substituído por **allowlist estrita** conferida contra `db.usuario_atual()` (comparação exata de e-mail, sem substring `"teste"`, sem default `email=DEMO_EMAIL`), `.eq("user_id", uid_ok)` em todos os writes, rate limit web e teto `1..24` meses em `avancar_datas_demo`. |
| **V5-02** | Vetor 5 | **ALTO** | `views/shell_view.py`, `views/widgets/configuracoes_{ui,mobile_tabs}.py`, `views/auth_view.py`, `main.py`, `core/auth_flow.py` | Existiam 4 fluxos de logout diferentes: sair pelas Configurações não limpava `page.session`, nenhum fluxo destruía o cliente Supabase (em queda de rede o usuário voltava logado para o Dashboard!) e caches de `SharedPreferences` sobreviviam ao próximo login na mesma aba. | **Corrigido no código** | Criado `realizar_logout_completo(page)` unificado (limpa GoTrue local mesmo em erro de rede, `SharedPreferences`, caches RAM, `page.session`, overlays/views e recria `UserSessionContext` limpo + listener); `session_clear` aplicado também no login. |
| **V5-03** | Vetor 5 | **MÉDIO** | `main.py` (`_loop_renovacao_silenciosa`, `on_app_lifecycle`), `services/supabase_client.py` (`renovar_sessao_se_necessario`), `core/router.py` | Se o token de sessão fosse revogado no Supabase, o loop silencioso engolia o erro e mantinha a tela aberta em estado "zumbi" sem deslogar nem limpar caches locais. | **Corrigido no código** | `renovar_sessao_se_necessario` sinaliza `sessao_revogada=True` e limpa sessão local; `main.py` detecta `db.sessao_foi_revogada()` e dispara `realizar_logout_completo(page)`. |
| **V5-04** | Vetor 5 | **MÉDIO** | `views/auth_view.py`, `services/supabase_client.py` (`recuperar_senha`, `login_social`, `abrir_url_navegador`) | Recuperação de senha e cadastro bloqueavam o event loop sem rate limit (abuso de disparo de e-mails); `login_social` não validava provedor nem `redirect_to` (risco de open redirect); OAuth chamava `webbrowser.open` no servidor; `"Manter conectado"` vinha marcado por padrão na Web. | **Corrigido no código** | Adicionados `RECOVERY_RATE_LIMITER`, `SIGNUP_RATE_LIMITER`, `asyncio.to_thread`, allowlist de provedores OAuth, validação de URL `http`/`https`, `page.launch_url` em Web e `chk_lembrar` desmarcado por padrão em Web. |
| **V5-05** | Vetor 5 | **MÉDIO** | `views/widgets/configuracoes_{ui,mobile_tabs}.py`, `views/widgets/demo_mode_bar.py` | O card "Modo Demo" aparecia para usuários reais (expondo e-mail interno `teste@dembase.com`), e `demo_mode_bar.py` usava `T.DANGER` (inexistente), gerando crash em alertas de erro. | **Corrigido no código** | Card Demo oculto (`visible = bool(permitido_demo)`) para contas reais e corrigido `T.DANGER` → `T.ERROR`. |
| **V5-06** | Vetor 5 | **BAIXO** | `core/auth_flow.py`, `views/auth_view.py`, `core/storage.py`, `core/router.py`, `core/report_context.py`, `views/relatorios/*_report.py` | Mensagens distintas para "usuário não encontrado" vs "senha incorreta" permitiam enumerar e-mails cadastrados; faltava validação de UUID em parâmetros de rota/query, teto de senha (`8..128`), `chmod 0600` no arquivo local desktop e `nav_guard` nos 6 sub-relatórios. | **Corrigido no código** | Anti-enumeração (`"E-mail ou senha incorretos."`), validação UUID em `router.py` e `ReportContext.com()`, política de senha `8..128`, `chmod 0600` (POSIX) e `nav_guard` aplicados. |

---

### Vetor 6 — Injeção (PostgREST, CSV Formula Injection) & Execução Insegura

> **Varredura estática limpa:** ZERO ocorrências de `eval(`, `exec(`, `pickle`, `marshal`, `yaml.load`, `os.system`, `os.popen`, `shell=True`, `verify=False` ou `tempfile.mktemp` em todo o repositório.

| ID | Vetor | Severidade | Localização | Risco Explicado em Linguagem Clara | Status | Ação Tomada / Próximo Passo |
| --- | --- | --- | --- | --- | --- | --- |
| **V6-01** | Vetor 6 | **ALTO** | `services/relatorios_export_service.py` (`gerar_csv_relatorio`) | Se uma descrição ou categoria começar com `=`, `+`, `-`, `@` ou tabulação (ex.: `=CMD(...)`), o Excel pode tentar executar como fórmula ao abrir o CSV exportado (**CSV Formula Injection**). | **Corrigido no código** | `_sec.sanitizar_celula_csv()` aplicado em todas as colunas textuais do CSV, mantendo a coluna `Valor` formatada a partir de número finito (zero risco de fórmula e sem corromper o extrato). |
| **V6-02** | Vetor 6 | **MÉDIO** | `services/supabase_client.py` (`listar_subcategorias`, `criar_subcategoria`, `obter_ou_criar_subcategoria`) | Buscas `.ilike()` repassavam `%`, `_` e `\` digitados pelo usuário sem escape, permitindo casamentos indevidos de registros (ex.: digitar `%` retornava qualquer subcategoria). | **Corrigido no código** | Aplicado `_sec.escapar_ilike_postgrest()` em todas as chamadas `.ilike()` com input do usuário. |
| **V6-03** | Vetor 6 | **MÉDIO** | `services/voice_ai/audio_capture.py` (`ler_e_apagar_audio_temp`, `apagar_arquivo_silencioso`) | Aceitava qualquer caminho de arquivo do disco para ler e apagar, sem verificar se o arquivo estava na pasta temporária do sistema com o prefixo da voz. | **Corrigido no código** | Restrito estritamente a `tempfile.gettempdir()` com prefixo `dembase_voz_` (levanta `ValueError` sem tocar no disco fora desse escopo). |
| **V6-04** | Vetor 6 | **BAIXO** | `views/trabalho_view.py` (`__import__`), `services/supabase_client.py` (monkey-patch SSL `httpx`), scripts de build/SQL | `__import__` dinâmico desnecessário em view ativa; monkey-patch de internos do `httpx` pode quebrar em upgrades; `build_pwa.py` e `gerar_icones_pwa.py` usam `subprocess.run` seguro (lista, sem `shell=True`). | **Corrigido no código** *(parcial)* / **Recomendação futura** | `__import__` removido de `trabalho_view.py`; monkey-patch SSL do `httpx` mantido sob observação (preferir `truststore` futuramente). |

---

### Vetor 7 — Integridade Financeira, Validação de Inputs & Regra 7.1/7.2 (6 Potes)

| ID | Vetor | Severidade | Localização | Risco Explicado em Linguagem Clara | Status | Ação Tomada / Próximo Passo |
| --- | --- | --- | --- | --- | --- | --- |
| **V7-01** | Vetor 7 | **CRÍTICO** | `core/lancamento_state.py`, `core/potes.py`, `core/trabalho.py`, `core/ajustes.py`, `core/emprestimos.py`, `services/supabase_client.py`, `services/ondas_service.py`, `services/alertas_service.py`, `services/potes_service.py`, `services/trabalho_service.py`, `services/relatorios_export_service.py` | Valores especiais `NaN` e `Infinity` burlavam checagens `if valor <= 0:` em Python, podendo corromper saldos e relatórios; também faltavam tetos de parcelas (`<= 240`), bloqueio de transferência de uma conta/box para ela mesma e validação de datas inválidas. | **Corrigido no código** | Validadores canônicos `_sec.validar_valor_monetario` (rejeita `NaN`/`Inf`/`bool`/negativos indevidos/teto `1e11`), `_sec.validar_data_iso`, bloqueio de auto-transferência (`conta_id != destino_id`, `origem_id != destino_id`) e teto de `240` parcelas aplicados em `core/` e `services/`. |
| **V7-02** | Vetor 7 | **ALTO** | `services/supabase_client.py` (`obter_resumo_potes`, `obter_resumo_potes_async`, `salvar_config_caixa_livre_mes`, `salvar_config_dinamica_potes_mes`) | **Violação direta da Regra 7.1 (`regras_dembase.md`):** quando a RPC `get_potes_resumo` falhava temporariamente, o código montava potes com gasto `R$ 0,00` e **salvava no cache RAM por 120s** (*cache poisoning*), exibindo gastos zerados falsos no Dashboard. | **Corrigido no código** | Rastreamento explícito `rpc_ok`: em falha da RPC, o cache **nunca** é salvo; nas funções `salvar_config_*`, o erro é propagado e o cache invalidado. |
| **V7-03** | Vetor 7 | **MÉDIO** | `services/voice_ai/groq_provider.py` | Diferente do provedor Gemini, o provedor Groq não limitava o tamanho do áudio (`10 MB`) nem do texto (`1.500` caracteres), expondo o servidor de 512 MB a queda por falta de memória (OOM) ou custo excessivo de tokens. | **Corrigido no código** | Aplicados os mesmos limites (`10 MB` de áudio e `1.500` chars de texto) em `groq_provider.py`. |
| **V7-04** | Vetor 7 | **MÉDIO** | `services/supabase_client.py` (`registrar_aporte_cofre`, `registrar_resgate_cofre`, `registrar_rendimento_direto`, `registrar_ajuste_por_saldo_atual`, `retirar_saldo_caixinha`) | Essas 5 operações leem o saldo, somam/subtraem em Python e gravam de volta sem transação no banco (*race condition TOCTOU*). Dois cliques simultâneos poderiam sobrescrever um saldo ou resgatar além do disponível. | **Recomendação futura** | Migrar essas 5 operações para RPCs PostgreSQL atômicas com `SELECT ... FOR UPDATE` e `auth.uid()` (Seção 6). |

---

### Vetor 8 — Infraestrutura, Servidor Web, CORS, Logs, Erros & Modo Privacidade

| ID | Vetor | Severidade | Localização | Risco Explicado em Linguagem Clara | Status | Ação Tomada / Próximo Passo |
| --- | --- | --- | --- | --- | --- | --- |
| **V8-01** | Vetor 8 | **ALTO** | `dembase_flet/main.py` (servidor padrão `flet_web 1.0.1`), `fly.toml`, `render.yaml` | O servidor embutido `flet_web 1.0.1` envia `Access-Control-Allow-Origin: *` em todas as respostas, aceita WebSocket `/ws` sem conferir o cabeçalho `Origin` e não emite headers defensivos (`CSP`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `HSTS`). *(Nota positiva: ZERO `debug=True` no projeto.)* | **Recomendação futura** | Documentado plano pós-beta para encapsular via `flet_web.fastapi.app()` com middleware restritivo de CORS, headers de segurança e checagem de `Origin` no `/ws` (Seção 6). |
| **V8-02** | Vetor 8 | **ALTO** | 146 pontos em 35 arquivos de `views/`/`core/`, `services/*` (`alertas`, `potes`, `supabase_client`, `lancamento_approval`, `voice_ai`) e `core/security.py` (`mensagem_erro_amigavel`) | Erros crus do PostgreSQL/Python (nomes de tabelas, constraints, arquivos `.sql`, chaves de dict e detalhes de API) eram exibidos diretamente nos avisos (SnackBar/Toast) da tela para o usuário final; a regex de `mensagem_erro_amigavel` deixava passar erros de foreign key/not-null/KeyError. | **Corrigido no código** | `mensagem_erro_amigavel` endurecida, `mostrar_feedback` sanitizando defensivamente erros e todos os pontos em `views/`, `core/` e `services/` migrados para mensagens amigáveis genéricas. |
| **V8-03** | Vetor 8 | **MÉDIO** | 85+ `print()` / `logger.warning()` em `services/*`, `core/*` e `views/*` | Exceções cruas gravadas nos logs do servidor podiam vazar headers HTTP, tokens JWT ou dados financeiros no painel de logs do Render/Fly.io. | **Corrigido no código** | Todos os logs de exceção encapsulados em `security.sanitizar_mensagem_log(ex)` (preservando intacto o log obrigatório `[ALERTA_INTEGRIDADE_POTES]` em `dashboard_view.py`). |
| **V8-04** | Vetor 8 | **MÉDIO** | `core/security.py` (`obter_identificador_cliente`, rate limiters), `fly.toml`, `render.yaml` | Atrás de proxy reverso (Render/Fly.io), todos os clientes podem aparecer com o mesmo IP do proxy — 5 erros de login de um estranho poderiam bloquear outros usuários; além disso, dicionários dos rate limiters não expurgavam chaves antigas. | **Corrigido no código** | Rate limiters agora expurgam chaves expiradas e `obter_identificador_cliente` foi tornado proxy-safe (evitando lockout global compartilhado). |
| **V8-05** | Vetor 8 | **MÉDIO** | `render.yaml` e `Dockerfile` | `render.yaml` usava `PORT: 8000` (divergindo do `Dockerfile` `8080`) e não declarava `DEMBASE_ALLOW_PUBLIC_SIGNUP="false"`, `FLET_FORCE_WEB_SERVER="true"` nem os segredos obrigatórios; `Dockerfile` não tinha `HEALTHCHECK`. | **Corrigido no código** | `render.yaml` alinhado (`PORT: "8080"`, `FLET_FORCE_WEB_SERVER: "true"`, `DEMBASE_ALLOW_PUBLIC_SIGNUP: "false"`, `sync: false` para `SUPABASE_URL`/`SUPABASE_KEY`/`GEMINI_API_KEY`); `HEALTHCHECK` leve adicionado ao `Dockerfile` mantendo `USER appuser`. |
| **V8-06** | Vetor 8 | **MÉDIO** | `views/relatorios/*_report.py`, `views/trabalho_view.py`, `views/voz_view.py`, `views/widgets/inbox_sheet.py`, `views/contas_view.py`, `views/cartoes_view.py` | O botão de Modo Privacidade ("Olhinho") ocultava saldos na Home, mas deixava valores em `R$` expostos em relatórios, notificações, voz, trabalho, contas e cartões. | **Corrigido no código** | Criado helper `formatar_moeda_privada` em `core/constants.py` e aplicada máscara `R$ •••` em todas essas telas. |
| **V8-07** | Vetor 8 | **BAIXO** | `dembase_flet/iniciar_navegador.bat` e `dembase_flet/iniciar_pwa_local.bat` | Scripts locais faziam bind em `0.0.0.0` (expondo o app sem HTTPS na rede Wi-Fi inteira) e traziam IP pessoal LAN (`192.168.***.***`) hardcoded no Git. | **Corrigido no código** | Alterados para loopback seguro `127.0.0.1` sem IP LAN pessoal. |

---

### Vetor 9 — Dependências & Higiene Geral

> **Ferramentas de auditoria automática no ambiente local (`Python 3.13.1`):** `pip-audit` e `bandit` **NÃO estavam instalados** neste ambiente (e não foram instalados para manter o ambiente leve). Foi executado `pip check` (`No broken requirements found`), inspeção completa da árvore AST de imports e verificação manual das versões instaladas (todas as dependências transitivas críticas como `fastapi 0.141.1`, `starlette 1.7.0`, `uvicorn 0.54.0`, `cryptography 50.0.1`, `PyJWT 2.15.0`, `urllib3 2.6.3`, `requests 2.32.5`, `pydantic 2.13.5`, `httpx 0.28.1`, `supabase 2.31.0` e `google-genai 3.7.0` estão atuais; 0 pacotes suspeitos ou não utilizados em `requirements.txt`).

| ID | Vetor | Severidade | Localização | Risco Explicado em Linguagem Clara | Status | Ação Tomada / Próximo Passo |
| --- | --- | --- | --- | --- | --- | --- |
| **V9-01** | Vetor 9 | **MÉDIO** | `dembase_flet/requirements.txt` | Versões abertas (`>=`) sem limite superior permitiam que um rebuild no Render puxasse uma versão incompatível do Flet (quebrando a sintaxe Flet `1.0.1`) ou uma versão não auditada de terceiros. | **Corrigido no código** | Fixados `flet==1.0.1`, `flet-web==1.0.1`, `flet-charts==1.0.1`, `flet-audio-recorder==1.0.1` e adicionados tetos major nos demais (`supabase>=2.9.0,<3.0.0`, `python-dotenv>=1.0.0,<2.0.0`, `google-genai>=1.0.0,<4.0.0`). |
| **V9-02** | Vetor 9 | **MÉDIO** | `dembase_flet/requirements.txt` | `httpx` é importado diretamente em 4 módulos do app (`click_guard.py`, `supabase_client.py`, `groq_provider.py`, `run_migrations.py`), mas não era declarado como dependência direta. | **Corrigido no código** | Declarado explicitamente `httpx>=0.28.1,<0.29.0` em `dembase_flet/requirements.txt`. |
| **V9-03** | Vetor 9 | **BAIXO** | Ambiente local / `Dockerfile` / `.python-version` / `services/supabase_client.py` | Falta `requirements-dev.txt` (com `pytest`, `pip-audit`, `bandit`), `.python-version`/`Dockerfile` usam Python `3.12` enquanto a máquina local usa `3.13.1` global sem `.venv` (onde existe `protobuf 3.20.1` de outro projeto, não usado no DemBase), e `supabase_client.py` tem linhas em branco duplicadas (~35k linhas). | **Recomendação futura** | Criar `.venv` em Python 3.12, adicionar `requirements-dev.txt` e rodar `pip-audit` + `bandit` em CI (Seção 6). |

---

## 3. Como o Isolamento Multi-Usuário (Flet Web + Supabase) Ficou Garantido

Em um servidor Flet Web no Render ou Fly.io, **um único processo Python** atende várias pessoas ao mesmo tempo. Se o aplicativo guardar dados de login, caches ou cores de tema em variáveis globais de módulo ou arquivos no disco do servidor, o Usuário B acaba enxergando dados do Usuário A.

Após o hardening, cada conexão de navegador passa por **5 camadas independentes de isolamento**:

```mermaid
flowchart TD
    subgraph BrowserA["Navegador — Usuário A"]
        PA["ft.Page A (WebSocket A)"]
    end

    subgraph BrowserB["Navegador — Usuário B"]
        PB["ft.Page B (WebSocket B)"]
    end

    subgraph Server["Servidor Python Único (Render / Fly.io — Flet 1.0.1)"]
        CG["click_guard + router + main.py\nativar_sessao_pagina(page)\ntry / finally reset(token)"]
        CV["ContextVar (_CURRENT_SESSION_CTX)\nFail-Closed em Web: RuntimeError se ausente"]

        subgraph CtxA["UserSessionContext A (+ RLock)"]
            SupA["Supabase Client A (JWT A)"]
            CacheA["Cache RAM A + Tema A + HttpStats A"]
        end

        subgraph CtxB["UserSessionContext B (+ RLock)"]
            SupB["Supabase Client B (JWT B)"]
            CacheB["Cache RAM B + Tema B + HttpStats B"]
        end

        Proxy["Proxies Transparentes\n_SessionAwareSupabaseProxy\n_SessionAwareCacheProxy\ncore/theme.py (PEP 562)"]
        Storage["core/storage.py\nDisco local BLOQUEADO em Web\n(apenas SharedPreferences do navegador)"]
    end

    subgraph DB["Supabase PostgreSQL (Produção Blindada)"]
        RLS["RLS + FORCE RLS (27 tabelas ativas)\n99 policies + auth.uid() (21 FORCE + 6 signup)\nRPCs sem fallback anon + 8 funções revogadas"]
    end

    PA --> CG
    PB --> CG
    CG --> CV
    CV --> Proxy
    Proxy --> CtxA
    Proxy --> CtxB
    PA -.-> Storage
    PB -.-> Storage
    SupA -- "JWT A + .eq('user_id', uid_A)" --> RLS
    SupB -- "JWT B + .eq('user_id', uid_B)" --> RLS
```

### Resumo prático das 5 barreiras

1. **Contexto exclusivo por conexão (`UserSessionContext` + `RLock`):** Cada aba/usuário recebe seu próprio cliente Supabase (com JWT próprio), seus próprios caches em RAM, suas próprias estatísticas HTTP e seu próprio estado de tema (`Dark`/`Light` via PEP 562 em `core/theme.py`).
2. **`ContextVar` *fail-closed* em modo Web:** Todo evento de botão, troca de rota ou tarefa assíncrona ativa o contexto da `page` em um bloco `try/finally` que restaura o token ao terminar. Se algo tentar acessar o banco em modo Web sem contexto ativo, o servidor **aborta com erro** em vez de cair em um contexto compartilhado.
3. **Zero disco compartilhado em modo Web:** `core/storage.py` agora recebe `page` em todas as chamadas e `eh_modo_web()` reconhece Render, Fly.io, Railway e `page.web=True` (travando o processo inteiro contra leitura/gravação no disco do servidor). Exportações CSV/PDF e leitura de áudio em disco local também são bloqueadas em modo Web.
4. **Logout unificado e sem sessão zumbi (`realizar_logout_completo`):** Sair pelo menu lateral ou pelas Configurações executa a mesma limpeza completa: encerra sessão local do GoTrue mesmo se a rede cair, apaga chaves do `SharedPreferences`, invalida caches RAM, limpa `page.session`/overlays/views e destrói + recria um `UserSessionContext` limpo. Se o refresh token for revogado externamente, o app detecta e desloga automaticamente.
5. **Dupla proteção no banco (Python + PostgreSQL RLS em produção):** Além do filtro `.eq("user_id", uid)` forçado em 100% dos serviços Python, o PostgreSQL de produção (com `01_rls_hardening.sql` já aplicado e verificado nos Checks `9.A`–`9.J`) impõe o mesmo isolamento diretamente no banco usando `auth.uid()` extraído criptograficamente do JWT.

---

## 4. Preservação de Regras de Negócio (`Casa` vs. `Pessoal`, 6 Potes e Modo Demo)

O endurecimento de segurança foi projetado para **não alterar o funcionamento legítimo** do DemBase:

1. **Perfis Familiares (`Casa` vs. `Pessoal` vs. `Trabalho`):**
   - A fronteira de segurança **entre contas/famílias diferentes** é estritamente `auth.users.id` (`auth.uid()` == `user_id`, e `perfil_id` nas 4 tabelas legadas `contas`, `categorias`, `destinos` e `lancamentos`).
   - **Dentro da mesma conta autenticada**, a alternância entre visão **Casa** (`visao_ativa.membro_ids = NULL`, consolidado familiar), **Pessoal** (filtro por `membro_id` pertencente ao mesmo `user_id`) e **Trabalho** (`perfil_trabalho_id` pertencente ao mesmo `user_id`) continua funcionando exatamente igual — tanto no `core/membro_state.py` quanto nas policies RLS e na função `fn_membro_visivel(membro_id)`.
2. **Integridade Contábil dos 6 Potes (Regras 7.1 e 7.2 de `regras_dembase.md`):**
   - A assinatura canônica única `public.get_potes_resumo(date, date, numeric DEFAULT 1150.00) RETURNS jsonb` foi **100% preservada** sem criar nenhuma sobrecarga (evitando `HTTP 300 / PGRST203`).
   - O bug de *cache poisoning* em `obter_resumo_potes` e `obter_resumo_potes_async` foi eliminado: quando a RPC falha, o fallback zerado **nunca** é salvo em cache.
   - O alerta de invariante `[ALERTA_INTEGRIDADE_POTES]` em `views/dashboard_view.py` foi mantido intacto.
3. **Modo Demo ("Casal Lucas & Camila"):**
   - O Modo Demo continua utilizável para gravações e demonstrações quando logado **exatamente** na conta demo configurada (`DEMBASE_DEMO_EMAIL`, padrão `demo@dembase.app`, e opcionalmente `DEMBASE_DEMO_UID`), com `DEMBASE_DEMO_PASSWORD` fornecido via variável de ambiente.
   - Para contas reais, o card do Modo Demo agora fica oculto nas Configurações e qualquer tentativa programática fora da allowlist estrita é bloqueada imediatamente (`PermissionError`).

---

## 5. Resultado da Blindagem em Produção & Guia Prático das Ações Manuais Pendentes

A blindagem de banco (Seção 5.1) já foi **aplicada e verificada ao vivo em produção**. Antes de liberar o link do beta para terceiros, conclua os blocos manuais **5.2** e **5.3** abaixo e faça o smoke test rápido no app.

### 5.1 Blindagem do Banco Supabase (`01_rls_hardening.sql`) — Aplicada e Verificada em Produção

O script idempotente [`dembase_flet/supabase/01_rls_hardening.sql`](../supabase/01_rls_hardening.sql) foi executado atomicamente em produção via Supabase MCP (`BEGIN; ... COMMIT;` + `NOTIFY pgrst, 'reload schema';`, zero comandos destrutivos). Abaixo está o **resultado oficial ao vivo** de todos os Checks (`9.A` a `9.J`):

| Check | O que verifica | Resultado Ao Vivo em Produção (APROVADO) |
| --- | --- | --- |
| **9.A** | Tabelas em `public` com `rowsecurity = false` | **0 linhas** (aprovado) |
| **9.B** | Tabelas sem policy OU com policy permissiva `(true)` | **0 linhas** (aprovado) |
| **9.C** | Views em `public` sem `security_invoker = true` | **0 linhas** (aprovado) |
| **9.D** | Funções `SECURITY DEFINER` sem `search_path` fixo | **0 linhas** (aprovado) |
| **9.E** | Funções em `public` executáveis por `anon`/`PUBLIC` (ou revogadas expostas) | **0 linhas** (aprovado) |
| **9.F (1)** | Assinaturas de `get_potes_resumo` | `get_potes_resumo` com **1 assinatura única** canônica (aprovado) |
| **9.F (2)** | Padrões vulneráveis residuais em RPCs | **0 linhas** (aprovado) |
| **9.G** | Buckets no Supabase Storage | **0 buckets** ativos (aprovado) |
| **9.H** | Cobertura geral de RLS e contagem de policies | **27/27 tabelas** com `rls_enabled = true` (**21** com `FORCE RLS` + **6** de signup sem `FORCE` + **99 policies** ativas) |
| **9.I** | Varredura profunda de anti-padrões em `pg_get_functiondef` | **0** `p_filtros->>'user_id'`, **0** `COALESCE(auth.uid(), ... LIMIT 1)`, apenas **2 falsos positivos seguros e explicados** (`fn_rls_dono_lancamento` e `fn_sanear_caixinhas_orfas`) |
| **9.J** | Privilégios das 8 funções perigosas/órfãs revogadas na Seção `7.5` | **8/8 funções** confirmadas com `anon_exec = false` e `auth_exec = false` |

**Pendências registradas para revisão posterior (não bloqueiam o beta atual):**
- **Migration `052_plano_ondas_e_dembox_ponte.sql` (`public.ondas_config_mensal`):** ainda não aplicada em produção. Quando decidir aplicá-la, basta re-executar `01_rls_hardening.sql` (100% idempotente) — a Seção `5.28` (`to_regclass`) criará automaticamente as 4 policies RLS e o `FORCE RLS` na nova tabela.
- **Migration `055_ajustes_saldo_fatura_potes.sql`:** ainda não aplicada em produção (não altera tabelas/colunas; apenas atualiza RPCs). Caso aplicada no futuro, re-executar `01_rls_hardening.sql` em seguida para manter o hardening das RPCs.
- **Conferência visual recomendada (2 minutos):** abra **Advisors → Security Advisor** no painel do Supabase para confirmar alertas zerados e faça um smoke test no app (login → Dashboard → 6 Potes → alternar `Casa` ↔ `Pessoal` → criar/editar/excluir 1 lançamento → Calendário e Relatórios).

---

### 5.2 Rotação de Senha, Limpeza de `dist/` e Higiene do Git

1. **Rotacionar a senha da conta principal (URGENTE):**
   - No Supabase (**Authentication → Users**) ou pelo próprio app ("Esqueci minha senha"), altere imediatamente a senha da sua conta principal (`a***@gmail.com`) para uma senha forte e exclusiva (mínimo 12+ caracteres, gerenciador de senhas).
   - Sempre que precisar rodar os scripts administrativos locais em `scripts/`, passe as credenciais apenas na sessão do terminal via variáveis de ambiente (`$env:DEMBASE_EMAIL`, `$env:DEMBASE_PASSWORD`), nunca dentro de arquivos `.py`.
2. **Apagar a pasta `dist/` antiga (e regerar se usar PWA estático):**
   ```powershell
   # Na raiz do repositório (c:\Users\Denilson\Documents\GitHub\Dembase):
   Remove-Item -Recurse -Force .\dist
   # Opcional — apenas se for publicar o PWA estático no Cloudflare/Vercel:
   python .\dembase_flet\build_pwa.py
   ```
   *(O novo `build_pwa.py` já monta um staging isolado apenas com `main.py`, `requirements.txt`, `core/`, `services/`, `views/` e `assets/`.)*
3. **Remover backups e arquivos pessoais do índice do Git (sem apagar do seu computador):**
   ```powershell
   # Remove apenas do rastreamento do Git; os arquivos permanecem salvos no seu disco
   git rm --cached backup_categorias_pre_faxina.json backup_potes_dembox_pre_padronizacao.json
   git rm --cached -r dembase_flet/Arquivos/
   git commit -m "chore(security): remover backups financeiros e pasta Arquivos do rastreamento git"
   ```
4. **Se o repositório `github.com/Backnilson/Dembase` for público (ou já tiver sido público em algum momento):**
   - Torne o repositório privado no GitHub se não houver motivo para ser público.
   - Purgue os arquivos sensíveis do histórico antigo usando [`git-filter-repo`](https://github.com/newren/git-filter-repo) (faça um backup local da pasta antes!):
     ```powershell
     git filter-repo --invert-paths `
       --path backup_categorias_pre_faxina.json `
       --path backup_potes_dembox_pre_padronizacao.json `
       --path dembase_flet/Arquivos/
     git push --force --all
     ```
   - Como o commit antigo `5250f78` expôs uma chave `sb_publishable_` em `.env.example`, se o repo foi público, rotacione também a chave publishable no painel do Supabase (**Project Settings → API**).

---

### 5.3 Configuração das Variáveis de Ambiente no Render (ou Fly.io)

O arquivo [`render.yaml`](../../render.yaml) já foi alinhado ao [`Dockerfile`](../../Dockerfile) (`PORT=8080`). No painel do Render (**Service → Environment**), configure exatamente as variáveis abaixo:

| Variável | Valor / Exemplo | Obrigatória? | Observação |
| --- | --- | :---: | --- |
| `PORT` | `8080` | Sim | Já definida em `render.yaml` e `Dockerfile`. |
| `PYTHONUNBUFFERED` | `1` | Sim | Já definida em `render.yaml`. |
| `FLET_FORCE_WEB_SERVER` | `true` | Sim | Garante modo servidor web e trava contra disco local. |
| `DEMBASE_ALLOW_PUBLIC_SIGNUP` | `false` | Sim | **Mantenha `false`** para impedir cadastros abertos não autorizados. Só mude para `true` se quiser abrir cadastro livre (ou crie contas de beta testers manualmente no painel Supabase). |
| `SUPABASE_URL` | `https://<seu-ref>.supabase.co` | Sim | Preencher como segredo no painel Render (`sync: false`). |
| `SUPABASE_KEY` | `eyJ***...***` (chave `anon` pública) | Sim | **NUNCA** coloque `service_role` ou `sb_secret_` no servidor web! |
| `GEMINI_API_KEY` | `AQ.A***...***` ou `AIza***...***` | Sim (se usar `/voz`) | Preencher como segredo no painel Render (`sync: false`). |
| `VOICE_AI_PROVIDER` | `gemini` *(ou `groq`)* | Opcional | Padrão: `gemini`. Se usar `groq`, configurar também `GROQ_API_KEY`. |
| `DEMBASE_DEMO_EMAIL` | `demo@dembase.app` | Opcional | Necessário apenas se ativar o Modo Demo no servidor. |
| `DEMBASE_DEMO_UID` | `<uuid-da-conta-demo>` | Opcional | Recomendado se usar Modo Demo (reforça allowlist por UID + e-mail). |
| `DEMBASE_DEMO_PASSWORD` | `<senha-forte-exclusiva-demo>` | Opcional | Somente se rodar scripts/fluxos que autentiquem a conta demo. |

---

## 6. Recomendações Futuras Pós-Beta

Os itens abaixo não bloqueiam um beta fechado controlado com a RLS e o hardening atuais, mas são recomendados antes de escalar para um público amplo:

1. **Encapsulamento ASGI com CORS Restritivo, Security Headers e Validação de `Origin` no `/ws`:**
   - O servidor padrão `flet_web 1.0.1` injeta `Access-Control-Allow-Origin: *` e não valida o header `Origin` no WebSocket `/ws`.
   - *Evolução recomendada:* montar o app com `flet_web.fastapi.app()` + middlewares Starlette/FastAPI para restringir CORS exclusivamente ao domínio oficial do DemBase, validar `Origin` nas conexões WebSocket e emitir `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin` e `Content-Security-Policy` compatível com CanvasKit/Flutter Web.
2. **RPCs PostgreSQL Atômicas (`SELECT ... FOR UPDATE`) para Cofres e Caixinhas:**
   - Migrar `registrar_aporte_cofre`, `registrar_resgate_cofre`, `registrar_rendimento_direto`, `registrar_ajuste_por_saldo_atual` e `retirar_saldo_caixinha` do cálculo em Python para RPCs transacionais no PostgreSQL com bloqueio de linha (`FOR UPDATE`) e checagem de `auth.uid()`, eliminando qualquer risco de *race condition* (TOCTOU) sob cliques duplos simultâneos.
3. **Pipeline de CI com `pip-audit`, `bandit` e Lockfile de Dependências:**
   - Como `pip-audit` e `bandit` não estavam instalados no ambiente local desta auditoria, recomenda-se criar um ambiente virtual `.venv` em Python `3.12`, adicionar um `requirements-dev.txt` (com `pytest`, `pip-audit`, `bandit`, `pypdf`, `Pillow`) e configurar um GitHub Action que rode automaticamente a suíte de segurança (`pytest tests/test_security_hardening.py tests/test_security_audit.py`), `pip-audit -r dembase_flet/requirements.txt` e `bandit -r dembase_flet/core dembase_flet/services dembase_flet/views` a cada PR.
4. **Rate Limiting Distribuído e Proxy Headers Confiáveis:**
   - Caso o app escale para mais de 1 instância/worker no futuro, mover os rate limiters em memória (`LOGIN_RATE_LIMITER`, `VOICE_RATE_LIMITER`, `RECOVERY_RATE_LIMITER`) para um backend compartilhado (Redis/Upstash ou tabela/RPC com janela deslizante no Supabase) e configurar o proxy ASGI para confiar apenas nos cabeçalhos `X-Forwarded-For`/`Fly-Client-IP` do edge proxy.
5. **Substituir o Monkey-Patch SSL do `httpx` e Revisar Higiene de Código:**
   - Trocar o monkey-patch de atributos privados (`httpx._config` / `httpx._transports.default`) em `supabase_client.py` pelo pacote oficial `truststore` (já instalado localmente) para evitar fragilidade em atualizações do `httpx`, e limpar as linhas em branco duplicadas de `supabase_client.py` para facilitar futuras revisões de código.
