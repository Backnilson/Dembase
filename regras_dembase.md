# Projeto: DemBase v2.0 - Controle Financeiro Pessoal Premium

## 1. Visão Geral
O objetivo é criar um aplicativo de controle financeiro pessoal multiplataforma (Android, Web, Desktop) com frontend em **Python (Flet 1.0.1)** e banco de dados em nuvem usando **Supabase**. O design deve ser premium, minimalista e intuitivo, focado em usabilidade máxima e experiência de alto nível.

### Diferenciais do Sistema:
1. **Sistema de Filtros Flexíveis de Data** — Períodos personalizados (ex: do dia 01 ao dia 23), abandonando a limitação de meses fechados.
2. **Regra 50/30/20** — Cada despesa é classificada em uma das três categorias orçamentárias, com acompanhamento visual em tempo real no Dashboard.
3. **Performance Ultra-leve** — Toda lógica de cálculo e agregação ocorre no Supabase (PostgreSQL), o Flet apenas consome e exibe.

*Nota de Referência:* O projeto ativo e oficial está na pasta `dembase_flet/`. As pastas `Codigos_antigos/` e `Codigos_antigos1/` contêm protótipos e versões anteriores arquivadas apenas para consulta de regras de negócio.

**Lei de Execução Direta no Supabase MCP (Zero Interrupção):**
   - Você tem autorização TOTAL e explícita do proprietário do banco para aplicar migrações (`apply_migration`) e executar SQL (`execute_sql`) diretamente via MCP.
   - Evite usar `DISABLE TRIGGER` ou `DROP` desnecessários em migrações para não acionar travas de segurança do MCP; prefira `CREATE OR REPLACE` e alterações aditivas seguras.
   - Caso `apply_migration` retorne cancelamento por timeout/trava da UI, você está EXPRESSAMENTE AUTORIZADO a aplicar o SQL via `execute_sql` ou reenviar a chamada imediatamente para concluir a tarefa.

## 2. Escopo do MVP (Minimum Viable Product)
- **Dashboard (Tela Inicial):** Visão geral de receitas, despesas e saldo, com KPIs, gráficos dinâmicos, barras de progresso da Regra 50/30/20 e espaço para frase motivacional diária.
- **Gestão de Lançamentos:** Formulário limpo, rápido e direto com campos dinâmicos.
- **Cadastros Base (CRUDs Simples):** Telas para gerenciar:
    - **Perfil:** Controle do nome do usuário.
    - **Contas:** (Santander, Itaú, Inter, Dinheiro).
- **Categorias Universais & Subcategorias (Menu Lateral):**
    - Não há mais divisão ou restrição entre "Receita" e "Despesa". A mesma categoria pode ser usada para ambas (ex: "Investimento" ou "DJ" pode receber entradas e saídas).
    - As categorias padrão são: Alimentação, Transporte, Moradia, Lazer, Saúde, Educação, DJ, Investimento, Outros.
    - **Subcategorias:** Detalham o item (ex: Tipo = Despesa | Categoria = Investimento | Subcategoria = Notebook). Criadas e vinculadas obrigatoriamente a uma Categoria pai.
    - Possui tela própria de gestão no Menu Lateral principal (Sidebar).
    - No formulário de lançamentos, possui botões de criação inline (+) para criar categorias e subcategorias sem sair da tela.
- **Destinos:** Campo descontinuado e eliminado do formulário de lançamentos para simplificar a jornada do usuário.
- **Histórico:** Lista de lançamentos ordenados por data com filtros flexíveis.

## 3. Lógica de Negócio

### 3.1 Cartão de Crédito e Parcelamento Inteligente
Quando a forma de movimentação for "Crédito":
1. O formulário exibe opções de compra parcelada com cálculo dinâmico e bidirecional de parcelas (Total = Parcelas × Valor da Parcela).
2. Campos para `parcela_atual`, `total_parcelas` e `fatura`.
3. **Status Automático (Trigger no Supabase):**
   - Data **futura** → Status = "Pendente"
   - Data **hoje ou no passado** → Status = "Pago"
   - O campo `status` permanece visível e editável para controle manual.

### 3.2 Regra 50/30/20
Ao registrar uma **despesa**, o usuário DEVE classificá-la em uma das categorias:
- **Essencial (50%)** — Moradia, alimentação, transporte, contas fixas
- **Estilo de Vida (30%)** — Lazer, restaurantes, compras, entretenimento
- **Investimento (20%)** — Poupança, investimentos, cursos, DJ (equipamentos)

O Dashboard exibe barras de progresso comparando o gasto real vs. o orçamento ideal (calculado com base na receita total do período). Para Receitas, o campo `regra` fica NULL e não é exibido.

## 4. Estrutura de Dados (Supabase - PostgreSQL)
A tabela principal `lancamentos` possui:
- `id`, `perfil_id`, `user_id`
- `tipo` (Receita, Despesa), `subtipo`, `forma_movimentacao`
- `conta_id`, `categoria_id`, `subcategoria_id` (foreign keys)
- `valor`, `data`, `hora`, `descricao`, `status`
- **`regra`** (Essencial, Estilo de Vida, Investimento) — obrigatório para despesas
- Exclusivos para crédito: `parcela_atual`, `total_parcelas`, `fatura`
- Auditoria: `criado_em`, `atualizado_em`

### RPCs (Funções no PostgreSQL):
- `get_financial_totals(p_data_inicio, p_data_fim)` — Retorna receitas, despesas e saldo
- `get_regra_50_30_20_summary(p_data_inicio, p_data_fim)` — Retorna o resumo da regra por categoria
- `get_dashboard_periodo(p_data_inicio, p_data_fim)` — Pacote consolidado do Dashboard com categorias (`categoria_id`), frequência diária e modalidades
- `get_relatorio_lancamentos(...)` — Relatório geral parametrizado com KPIs, evolução diária, ranking de categorias e paginação
- `get_lista_contas_resumo(p_data_inicio, p_data_fim)` — Lista de contas com saldo atual, previsto e movimentação no período
- `get_relatorio_conta(...)` — Extrato analítico individual de conta com saldo inicial/final do período, transferências enviadas/recebidas e evolução diária do saldo
- `get_relatorio_cartao(...)` — Fatura e extrato analítico individual de cartão de crédito

## 5. Arquitetura do Projeto Ativo (`dembase_flet/`)
```
dembase_flet/
├── main.py                        → Ponto de entrada (Flet 1.0.1 async com ft.run(main))
├── core/
│   ├── constants.py               → Constantes de negócio, paleta e rotas
│   ├── lancamento_state.py        → Máquina de estado, cascatas e validação de lançamentos
│   ├── nav.py                     → Helpers tipados de navegação e drill-down (push_route)
│   ├── periodo.py                 → Estado global do período flexível na sessão
│   ├── recorrencia.py             → Lógica pura de datas (clamping) e parcelas (centavos exatos)
│   ├── report_context.py          → Dataclass imutável ReportContext (serialização URL/query)
│   ├── responsive.py              → Detecção de breakpoints (Mobile vs Desktop)
│   ├── router.py                  → Roteador declarativo com TemplateRoute e pilha page.views
│   ├── storage.py                 → Persistência local e em memória de preferências
│   ├── theme.py                   → Design tokens premium (cores, estilos, bordas)
│   └── window_manager.py          → Responsividade e dimensionamento adaptativo de janelas
├── services/
│   └── supabase_client.py         → ÚNICO ponto de contato com o banco (Auth, CRUD, RPCs)
├── views/
│   ├── auth_view.py               → Autenticação (Login e Cadastro com validação)
│   ├── calendario_view.py         → Calendário financeiro interativo
│   ├── cartoes_view.py            → Gestão de cartões com drill-down para /cartoes/:cartao_id
│   ├── categorias_view.py         → Gestão de categorias e subcategorias
│   ├── config_view.py             → Configurações de perfil, ciclo e gráficos do Dashboard
│   ├── contas_view.py             → Gestão de contas com drill-down para /contas/:conta_id
│   ├── dashboard_view.py          → Dashboard 100% clicável com KPIs, gráficos e regra 50/30/20
│   ├── lancamento_view.py         → Adaptador de rota /lancamento delegando ao modal
│   ├── relatorios_view.py         → Shim delegando para views/relatorios/hub_view.py
│   ├── shell_view.py              → Layout shell persistente com sidebar, botão voltar e período global
│   ├── relatorios/
│   │   ├── registry.py            → Catálogo declarativo de relatórios (RELATORIOS_CATALOGO)
│   │   ├── hub_view.py            → Central de Relatórios (/relatorios)
│   │   ├── lancamentos_report.py  → Relatório Geral de Lançamentos (/relatorios/lancamentos)
│   │   ├── conta_report.py        → Extrato Analítico de Conta (/contas/:conta_id)
│   │   ├── cartao_report.py       → Fatura e Extrato de Cartão (/cartoes/:cartao_id)
│   │   ├── categoria_report.py    → Diagnóstico por Categoria (/relatorios/categoria/:cat_id)
│   │   ├── regra5030_report.py    → Análise por Pilar 50/30/20 (/relatorios/regra/:regra)
│   │   └── fluxo_mensal_report.py → Fluxo de Caixa e Comparativo 6 Meses (/relatorios/fluxo-mensal)
│   └── widgets/
│       ├── clickable_card.py      → Componente reutilizável de card/KPI clicável com hover e ink
│       ├── dashboard_charts.py    → Catálogo modular de 6 gráficos clicáveis do Dashboard
│       ├── lancamento_form.py     → Formulário moderno de lançamentos
│       ├── lancamento_sheet.py    → Hospedeiro modal com pré-seleção contextual (conta/cartão/categoria)
│       ├── regra_5030.py          → Componentes da Regra 50/30/20
│       └── report/                → Componentes modulares de relatórios (header, kpi_strip, filter_bar, transaction_list, scaffold, empty_state)
├── migrations/                    → Scripts SQL de schema, tabelas e RPCs (001 a 008)
└── requirements.txt               → Dependências (flet>=1.0.0, supabase, python-dotenv)
```

## 6. Diretrizes de Execução & Regras Obrigatórias

1. **Atenção à Versão Flet 1.0.1 (Python):**
   - O projeto utiliza a versão **Flet 1.0.1**.
   - Esta versão trouxe **mudanças profundas de sintaxe e de nomenclatura** em relação às versões legadas (0.x), incluindo:
     - Execução assíncrona nativa (`async def main(page: ft.Page)`, `ft.run(main)`).
     - Novas APIs de eventos e animações (`animate=ft.Animation(...)`).
     - Novo tratamento de rotas e navegação.
     - Novos controles e nomes de atributos atualizados.
   - **Sempre consultar e verificar a sintaxe oficial do Flet 1.0.1** antes de implementar ou modificar código. NUNCA utilizar sintaxe obsoleta das versões legadas.

2. **Testar SEMPRE antes de Entregar (Regra Crítica):**
   - **É estritamente obrigatório testar todo o código no terminal antes de entregar qualquer resultado ao usuário.**
   - O agente deve rodar validações de imports, sintaxe, dependências e funcionamento real para assegurar que nada foi quebrado e que a aplicação está pronta para uso.

3. **Separação Rigorosa de Responsabilidades:**
   - A lógica de interface (Flet) **NUNCA** deve se misturar com a lógica de banco de dados (Supabase) no mesmo arquivo.
   - Toda comunicação com o banco ocorre exclusivamente via [`services/supabase_client.py`](file:///c:/Users/Denilson/Documents/GitHub/Dembase/dembase_flet/services/supabase_client.py).
   - Cálculos e agregações pesadas devem ser feitos no PostgreSQL através de RPCs, mantendo o front leve e rápido.

4. **Desenvolvimento Orquestrado:**
   - O desenvolvimento é conduzido de forma modular e orquestrado cirurgicamente pelo usuário.

5. **Idioma:**
   - Toda comunicação, explicações e comentários devem ser em **Português do Brasil**.


## 7. Diretrizes Críticas de Integridade Contábil (6 Potes & Caixinhas)

### 7.1 Assinatura Canônica Única da RPC dos 6 Potes
- A função PostgreSQL `public.get_potes_resumo` deve possuir **exclusivamente uma assinatura única** no schema:
  `get_potes_resumo(p_data_inicio date, p_data_fim date, p_piso_fixos numeric DEFAULT 1150.00) RETURNS jsonb`.
- **Proibição de Sobrecargas:** Nunca crie funções sobrecarregadas com o mesmo nome e número menor de argumentos (ex: `get_potes_resumo(date, date)`), pois o PostgREST emite erro `HTTP 300 / PGRST203` (Multiple Choices) quando um parâmetro possui valor padrão (`DEFAULT`).
- No Python ([`services/supabase_client.py`](file:///c:/Users/Denilson/Documents/GitHub/Dembase/dembase_flet/services/supabase_client.py)), a chamada RPC deve enviar os parâmetros e nunca engolir silenciosamente exceções críticas. Se houver falha na RPC, **o cache em memória NÃO pode ser salvo com dados vazios (`potes: []`)**, prevenindo o envenenamento de cache (*cache poisoning*).

### 7.2 Invariante de Integridade dos 6 Potes
- **Gasto Real e Contagem de Transações Sagrados:**
  A soma dos gastos dos 6 potes deve refletir: `Despesas normais vinculadas ao pote + Aportes de provisionamento de caixinhas daquele pote`. Despesas internas de consumo de caixinha já provisionada são neutras para evitar dupla contagem.
- **Invariante em Tempo de Execução:** Se a despesa total apurada do período for superior a zero (`total_gasto > 0.005`), a soma dos gastos dos potes **NUNCA** pode ser zero. Se isso ocorrer, a aplicação emite um log imediato de alerta:
  `[ALERTA_INTEGRIDADE_POTES] ATENCAO: Despesa total do periodo e R$ X, mas soma dos potes e R$ 0,00!`.
- Na mesclagem da UI ([`views/dashboard_view.py`](file:///c:/Users/Denilson/Documents/GitHub/Dembase/dembase_flet/views/dashboard_view.py)), os gastos reais (`gasto`) e o número de transações (`qtd_transacoes`) apurados pela RPC/banco são **preservados**, atualizando-se do `painel_sobra` apenas os limites (`previsto`), percentuais (`percentual`) e sobras calculadas.

### 7.3 Card "Minhas Caixinhas" e Reatividade ao Período
- O card Minhas Caixinhas (na seção Análise Visual do Período) reage dinamicamente a qualquer alteração de período (mês, dia único ou intervalo customizado) no topo:
  - `obter_resumo_caixinhas` e `listar_caixinhas` aceitam obrigatoriamente `data_inicio` e `data_fim`.
  - Calculam em tempo real o valor provisionado do ciclo (`valor_provisionado_periodo`), o gasto consumido no período (`total_gasto`) e o saldo disponível (`saldo_atual`).
- **Badges Canônicas dos Potes:** Cada DemBox deve exibir a badge com o nome oficial e cor do Pote Financeiro ao qual está vinculado (`Contas Fixas`, `Dia a Dia`, `Metas`, `Prazeres`, `Evolução`, `Liberdade`). É **terminantemente proibido** exibir rótulos genéricos como `"6 Potes"` ou `"Pote Vinculado"`.

---

## Blindagem de Renderização Flet 1.0.1 / Flutter (Prevenção de Gray Box / ErrorWidget)

Para evitar a renderização de retângulos cinzas sólidos (`ErrorWidget` / *Gray Box of Death*) em runtime no Flutter/Flet 1.0.1, todo componente de UI deve obedecer rigorosamente às 5 regras abaixo:

1. **Regra do `Wrap` vs. `Expanded` (`ParentDataWidget`):**
   - É **terminantemente proibido** usar `expand=True` ou `expand=<int>` em filhos diretos de `ft.Row(wrap=True)` ou `ft.Column(wrap=True)` (no Flutter, `wrap=True` renderiza um `Wrap`, que não aceita `Expanded`/`Flexible` como `ParentDataWidget`).
   - Alternativas obrigatórias: usar `width` explícito nos filhos, usar `ft.ResponsiveRow(columns=12)` com `col={"xs": ..., "sm": ..., "md": ...}`, ou manter `ft.Row(wrap=False)` quando precisar de `expand`.

2. **Regra de `BoxConstraints` Finitas (Anti-Unbounded Constraints):**
   - Nunca colocar filhos com `expand=True` ou controles de lista (`ft.ListView`, `ft.GridView`) sem dimensão finita (`height`/`width` explícito) dentro de ancestrais com rolagem ativa (`scroll=ft.ScrollMode.AUTO`, `ADAPTIVE` ou `ALWAYS`).

3. **Invariante de `expand` / `flex` Dinâmico:**
   - Quando `expand` for numérico, garantir estritamente `isinstance(val, int) and val >= 1` (ou omitir o controle se o peso calculado for `0`). Nunca passar `0`, valores negativos ou `float`.

4. **Sanitização de Dimensões, Números e `ProgressBar`:**
   - `width`, `height`, `padding`, `border_radius` e `spacing` devem ser sempre não-negativos e finitos (`math.isfinite`).
   - Em `ft.ProgressBar(value=...)`, aplicar clamping obrigatório: `max(0.0, min(1.0, float(v)))` (ou `None` apenas quando a barra for intencionalmente indeterminada).

5. **Segurança de Árvore de Controles e API Flet 1.0.1:**
   - Nunca inserir `None` dentro de `controls=[...]`.
   - Validar assinaturas, enums e propriedades compatíveis exclusivamente com **Flet 1.0.1** (zero sintaxe legada de 0.x).
   - Todo card ou componente financeiro novo deve ser testado automaticamente nos 3 estados extremos (`saldo == 0.0`, `saldo < 0.0` e `saldo > 0.0`) em Dark Mode e Light Mode.
