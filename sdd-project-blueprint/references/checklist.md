# Checklist de qualidade do SDD

Responda cada item como **sim**, **não**, **não aplicável** ou **bloqueado**. Para não aplicável, registre o motivo quando a omissão puder parecer lacuna. Para bloqueado, aponte a pergunta, o responsável e o ponto em que bloqueia.

## Oportunidade e valor

- O problema, o público afetado e o contexto atual estão descritos com evidência e limitações?
- O resultado esperado é observável e tem baseline, alvo ou plano para medi-los?
- A opção de não fazer nada e alternativas relevantes foram comparadas?
- Hipóteses e experimentos têm método, responsável e critério de decisão?
- Alguém com autoridade para decidir escopo, custo e sucesso está identificado?

## Produto e escopo

- O MVP tem limite claro e entrega valor ou testa uma hipótese relevante?
- O que está fora do escopo foi explicitado?
- Jornadas cobrem atores, pré-condições, caminho feliz, erros e recuperação importantes?
- Cada requisito tem ID, prioridade, origem e comportamento verificável?
- Critérios de aceite são atômicos, observáveis e sem palavras vagas sem limite definido?
- Estados, permissões, validações, limites, repetição e concorrência foram considerados quando pertinentes?

## Design e qualidade

- Componentes, fronteiras, interfaces e dependências respondem aos requisitos identificados?
- Fluxos críticos incluem falhas, timeout, repetição e modos degradados?
- Dados têm classificação, finalidade, acesso, ciclo de vida, retenção e exclusão?
- Integrações externas foram verificadas em documentação atual e têm limites, custos e tratamento de falhas conhecidos?
- Segurança, privacidade, acessibilidade, desempenho, disponibilidade e operação foram avaliados conforme o risco?
- Migração, compatibilidade e rollback de dados estão descritos quando necessários?
- Decisões caras de reverter registram opções, trade-offs, estado e responsável?

## Entrega e operação

- Marcos têm resultado demonstrável, requisitos atendidos, dependências e critérios de saída?
- Riscos têm sinais de alerta, mitigação, contingência e owner?
- Validação cobre requisitos e riscos com evidência de aprovação definida?
- Lançamento tem pré-condições, rollout, métricas para avançar/pausar/reverter e comunicação?
- Observabilidade aponta sinais, alertas, responsáveis e runbooks adequados?
- Suporte e operação têm responsáveis e aceite explicitados, sem ownership presumido?
- Existe plano para medir o resultado após o lançamento e decidir expansão, correção ou encerramento?
- Handoff, dívidas aceitas e descontinuação cobrem dados, acessos, contratos e comunicação quando aplicável?

## Rastreabilidade e clareza

- Cada objetivo se conecta a requisitos e métricas?
- Cada requisito se conecta a solução, aceite, validação e marco?
- Cada componente e dependência se conecta a decisões, riscos e operação?
- Perguntas abertas têm owner, prazo/fase e consequência de permanecerem abertas?
- O estado do documento é honesto e a aprovação só aparece quando dada explicitamente?
- O documento é legível para sua audiência e contém fontes datadas para afirmações que dependem de informação externa?
