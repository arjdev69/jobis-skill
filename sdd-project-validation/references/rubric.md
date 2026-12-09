# Rubrica para validar SDDs

Esta rubrica guia julgamento e rastreabilidade; não é uma pontuação numérica. Adapte dimensões ao contexto, registre N/A com motivo e não recompense volume de texto.

## Estado por dimensão

| Estado | Significado |
|---|---|
| Adequado | O SDD atende à necessidade desta dimensão com evidência suficiente para a decisão atual. |
| Lacuna | Falta conteúdo material ou há ambiguidade, contradição ou incoerência demonstrável. |
| Desconhecido | O material disponível não permite determinar se o SDD atende. |
| Não aplicável | O domínio não se aplica, com motivo explícito. |

## Severidade dos achados

| Severidade | Uso |
|---|---|
| Bloqueador | A lacuna pode mudar o resultado, torna o escopo ou comportamento central indeterminado, cria risco inaceitável ou impede uma decisão segura. A deliberação ou execução dependente precisa parar até ser resolvida. |
| Alto | Afeta decisão, arquitetura, segurança, dados, validação, cronograma ou operação de forma material; requer resolução antes do gate que depende dela. |
| Moderado | Melhora clareza ou reduz risco, mas existe caminho seguro para a decisão/fase atual com owner, condição ou hipótese explicitados. |
| Sugestão | Melhoria opcional que não bloqueia prontidão. Mantenha separada dos achados obrigatórios. |

Classifique pelo efeito demonstrável, não pela extensão do texto ou preferência estilística. Se o impacto depender de algo ainda desconhecido, explique a dependência.

## Dimensões de revisão

### Problema e sucesso

- O problema e público estão identificados e separados da solução proposta?
- Evidência, hipótese e incerteza estão diferenciadas?
- Objetivos e indicadores permitem decidir se a solução funcionou?
- Alternativas relevantes e custo de não agir foram considerados quando isso afeta a decisão?

### Escopo e governança

- MVP, itens dentro/fora, dependências e restrições são claros?
- Owners e decisores estão identificados sem atribuir aceite não dado?
- Perguntas em aberto têm responsável ou gate antes de afetarem execução?
- Versão, estado do documento e approvals têm evidência e escopo claros?

### Requisitos e experiência

- Atores, estados, fluxos principais e exceções críticas estão definidos?
- Cada requisito importante é rastreável e cada critério tem interpretação única e resultado observável?
- Erros, validação, limites, autorização, repetição e estados parciais são tratados quando relevantes?
- Termos vagos foram definidos ou convertidos em questão pendente?

### Solução e qualidade

- Fronteiras, componentes, contratos e fontes de dados estão coerentes com os requisitos?
- Dados têm origem, classificação, finalidade, acesso, retenção e exclusão adequados?
- Integrações incluem dependência, falha, timeout, retry, limites e plano de substituição/saída quando relevante?
- Requisitos não funcionais são verificáveis ou estão claramente pendentes?
- Segurança, privacidade, acessibilidade, resiliência e desempenho são proporcionais ao risco?

### Viabilidade, entrega e operação

- As premissas técnicas críticas estão verificadas ou propostas como experimento?
- Riscos, dependências e caminho crítico têm ação, sinal e owner?
- Fases/slices entregam resultados demonstráveis e critérios de saída?
- Testes, aceite, rollout, observabilidade, suporte, rollback e migração formam uma estratégia coerente?
- Handoff, custos recorrentes, revisão pós-lançamento e encerramento são tratados quando aplicáveis?

## Vereditos do relatório

| Veredito | Condição |
|---|---|
| Não pronto | Um ou mais bloqueadores, ou lacunas altas que impedem a decisão/fase solicitada. |
| Pronto com ressalvas | Nenhum bloqueador conhecido; lacunas, hipóteses ou decisões altas/moderadas continuam condicionando uma fase ou precisam de owner e prazo. |
| Pronto para decisão humana | O SDD é coerente e suficiente para a pessoa autorizada decidir ou aprovar a próxima etapa. Não significa que foi aprovado nem que a implementação foi autorizada. |
| Não avaliável com o material disponível | O artefato canônico, contexto ou evidência essencial não está disponível; não há base para emitir juízo global. |

O veredito pode ser limitado por etapa, por exemplo: "Pronto para revisão de produto; não pronto para execução técnica", desde que o relatório explique as evidências.
