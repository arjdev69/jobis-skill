# [Nome do projeto] — Software Design Document

| Campo | Valor |
|---|---|
| Estado | Rascunho / Pronto para revisão / Aprovado |
| Owner do documento | [Pessoa ou papel] |
| Sponsor / decisor | [Pessoa ou papel] |
| Criado / atualizado | [Data] |
| Versão | [Versão] |
| Repositório / produto | [Link ou Não definido] |
| Audiência | [Produto, engenharia, operação, segurança etc.] |
| Referências | [Links e datas] |

> Marque cada item como confirmado, hipótese, recomendação ou pergunta quando o estado não estiver claro. Remova as instruções entre colchetes ao completar. Se a seção não se aplicar, explique brevemente por quê.

## 1. Resumo executivo

- **Oportunidade:** [problema e público]
- **Resultado esperado:** [mudança observável para usuários ou negócio]
- **Proposta:** [abordagem resumida, ainda sujeita às decisões listadas]
- **Escopo inicial:** [MVP ou primeira entrega]
- **Investimento / prazo:** [confirmado, estimativa fundamentada ou não definido]
- **Decisão solicitada:** [o que a audiência precisa decidir]
- **Principais riscos e dependências:** [síntese]
- **Status de prontidão:** [exploração / precisa de decisões / pronto para revisão / aprovado]

## 2. Contexto e oportunidade

### Problema

[Quem é afetado, em qual situação, o que acontece hoje e por que isso é um problema.]

### Evidências e limitações

| ID | Evidência ou fonte | Observação / data | O que sustenta | Limitação |
|---|---|---|---|---|
| EVID-001 | [fonte] | [data/contexto] | [conclusão limitada] | [viés, amostra ou ausência] |

### Usuários e partes interessadas

| Grupo / papel | Necessidade ou responsabilidade | Influência / impacto |
|---|---|---|

### Processo e alternativas atuais

[Jornada atual, soluções existentes e custos de não mudar.]

### Hipóteses

| ID | Hipótese | Como validar | Dono | Prazo / fase | Critério de decisão |
|---|---|---|---|---|---|
| HYP-001 | [hipótese] | [método] | [papel] | [fase] | [sinal] |

## 3. Objetivos e medidas de sucesso

### Objetivos

| ID | Objetivo / resultado | Baseline | Alvo e janela | Fonte de medição | Dono |
|---|---|---|---|---|---|
| OBJ-001 | [resultado] | [valor ou desconhecido] | [valor ou pendente] | [fonte] | [papel] |

### Métricas de proteção

| ID | O que não deve piorar | Limite / sinal | Ação se violado |
|---|---|---|---|

### Opções consideradas

| Opção | Benefícios | Custos / riscos | Adequação aos critérios |
|---|---|---|---|
| Não fazer / manter atual | | | |
| Alterar processo / comprar / integrar / construir | | | |

**Recomendação:** [opção e razões; não implica decisão aprovada]

## 4. Escopo e limites

### Dentro do escopo

- [resultado, capacidade ou usuário incluído]

### Fora do escopo

- [item explicitamente excluído e motivo]

### MVP e evolução

| Fase | Resultado verificável | Incluído | Critério para avançar |
|---|---|---|---|
| MVP | | | |
| Evolução | | | |

### Restrições e premissas

| ID | Tipo | Declaração | Origem / owner | Consequência se mudar |
|---|---|---|---|---|
| CON-001 | Restrição / premissa | | | |

## 5. Requisitos de produto

### Personas e jornadas

[Papéis, contextos, jornada principal e exceções relevantes.]

### Requisitos funcionais

| ID | Requisito observável | Prioridade e justificativa | Origem | Dependências |
|---|---|---|---|---|
| FR-001 | [O sistema deve...] | [P0/P1/P2 + motivo] | [EVID/HYP/stakeholder/DEC] | [IDs ou nenhuma] |

### Critérios de aceite

| ID | Requisito | Condição | Resultado observável | Método / evidência |
|---|---|---|---|---|
| AC-001 | FR-001 | [dado/estado/quando] | [então, com valor concreto] | [teste, demonstração, métrica] |

### Regras de negócio e estados

| ID | Regra / transição | Estado inicial | Gatilho | Estado / resultado final | Exceções |
|---|---|---|---|---|---|

## 6. Requisitos não funcionais

| ID | Categoria | Alvo verificável | Ambiente / condição de medição | Prioridade | Origem |
|---|---|---|---|---|---|
| NFR-001 | [desempenho, disponibilidade, acessibilidade etc.] | [limite ou pendente] | [carga, janela, ambiente] | [P0/P1/P2] | [fonte] |

Categorias aplicadas: [disponibilidade, desempenho, escala, acessibilidade, compatibilidade, privacidade, segurança, auditabilidade, custo, suporte, manutenção, recuperação, internacionalização]. Liste as não aplicáveis quando houver risco de omissão.

## 7. Solução proposta

### Contexto do sistema

```mermaid
flowchart LR
    User[Usuário ou sistema ator] --> Product[Sistema proposto]
    Product --> External[Dependência externa]
```

[Substitua o diagrama ilustrativo por um diagrama que corresponda à solução real ou remova-o.]

### Arquitetura e componentes

| Componente | Responsabilidade | Interface / contrato | Dados | Dependências | Requisitos atendidos |
|---|---|---|---|---|---|

### Fluxos críticos e falhas

[Descreva caminho principal, falhas, timeout, repetição, idempotência, fallback e recuperação. Use sequência ou fluxo Mermaid quando ajudar.]

### Dados e ciclo de vida

| Entidade / dado | Origem | Classificação | Finalidade | Acesso | Retenção / exclusão | Destino / terceiro |
|---|---|---|---|---|---|---|

### Integrações e contratos

| Sistema / fornecedor | Contrato e versão | Autenticação | Limite / custo | Falhas e fallback | Dono / dependência |
|---|---|---|---|---|---|

### Segurança, privacidade e abuso

- Fronteiras de confiança e dados sensíveis: [detalhe]
- Autenticação e autorização: [detalhe]
- Ameaças e abusos relevantes: [detalhe]
- Segredos, criptografia e logging: [detalhe]
- Obrigações a validar com responsável: [detalhe]

### Migração e compatibilidade

[Clientes e dados legados, sequência, dual-run se aplicável, compatibilidade, rollback e critério de retirada do caminho antigo.]

## 8. Decisões técnicas

| ID | Estado | Contexto e decisão necessária | Opções e trade-offs | Recomendação / decisão | Owner / data | Reversibilidade |
|---|---|---|---|---|---|---|
| DEC-001 | Aberta / aceita / rejeitada | | | | | |

## 9. Plano de entrega

| Marco / slice | Resultado demonstrável | Requisitos / critérios | Dependências | Riscos mitigados | Critério de entrada e saída |
|---|---|---|---|---|---|
| M1 | | | | | |

### Dependências e caminho crítico

[Times, fornecedores, ambientes, aprovações, dados, decisão e sequência que condicionam a entrega.]

### Backlog inicial (opcional)

| Épico / slice | Capacidade | Prioridade | Dependências | Critério de conclusão |
|---|---|---|---|---|

## 10. Riscos e respostas

| ID | Evento / causa | Probabilidade e impacto | Sinal de alerta | Mitigação | Contingência | Owner / fase |
|---|---|---|---|---|---|---|
| RISK-001 | | | | | | |

## 11. Estratégia de validação e qualidade

| Requisito / risco | Verificação | Tipo / ambiente | Evidência de aprovação | Responsável |
|---|---|---|---|---|

Inclua o que fizer sentido: protótipo e pesquisa com usuário, critérios funcionais, testes unitários/integração/contrato/e2e, desempenho, segurança, acessibilidade, migração, recuperação e aceite de negócio. Diferencie proposta de validação de execução concluída.

## 12. Lançamento e reversão

- Estratégia e população inicial: [piloto, gradual, canário, corte direto ou outra]
- Pré-condições e checklist de lançamento: [detalhe]
- Sinais para avançar, pausar ou reverter: [métricas, limiares e janela]
- Plano de rollback ou recuperação: [ações, owner e limite]
- Comunicação, treinamento e suporte: [audiência e responsável]
- Limites do rollback e consequências para dados: [detalhe]

## 13. Operação e observabilidade

| Sinal / SLO | Alvo | Fonte / dashboard | Alerta / limiar | Responsável | Runbook / escalonamento |
|---|---|---|---|---|---|

- Operação contínua e cobertura: [owner e aceite pendente ou confirmado]
- Backup, restauração e continuidade: [objetivos e evidência]
- Custo recorrente e limites: [estimativa ou origem]
- Incidentes, suporte e comunicação: [processo e responsáveis]

## 14. Medição pós-lançamento e encerramento

- Revisão de resultados: [janela, owner, métricas, baseline e alvo]
- Critério para expandir, corrigir, pausar ou parar: [detalhe]
- Hipóteses a confirmar ou refutar: [IDs]
- Handoff e artefatos operacionais: [destino e responsável]
- Dívidas aceitas e itens pendentes: [owner, prioridade e consequência]
- Encerramento ou descontinuação: [migração/exportação, retenção/exclusão, revogação, comunicação e evidência]

## 15. Perguntas abertas e decisões bloqueadoras

| ID | Pergunta / decisão | Recomendação | Owner da decisão | Necessária até / fase | Impacto se pendente | Bloqueia |
|---|---|---|---|---|---|---|
| Q-001 | | | | | | Sim / não |

## 16. Aprovações e histórico

| Papel / área | Nome | Estado | Data | Escopo da aprovação / ressalvas |
|---|---|---|---|---|

| Versão | Data | Alteração | Autor |
|---|---|---|---|
