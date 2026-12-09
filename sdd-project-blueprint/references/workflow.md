# Workflow para elaborar um SDD de projeto

Use este fluxo para conduzir conversas e construir o documento. Não transforme cada tópico em uma entrevista extensa: primeiro leia o contexto disponível, depois pergunte o que muda decisões. Se a pessoa preferir um primeiro rascunho rápido, produza-o e sinalize lacunas com clareza.

## 1. Orientar a conversa

Identifique o pedido, a audiência do documento, o estágio da ideia, o repositório ou material existente e a decisão que o SDD deve viabilizar. Confirme se a pessoa quer explorar viabilidade, planejar um projeto aprovado ou revisar uma solução já escolhida.

Comece com uma formulação provisória de problema e resultado, não com uma solução presumida. Perguntas iniciais úteis:

- Quem sente o problema e como ele é resolvido hoje?
- Que evidência mostra que o problema importa agora?
- Que resultado observável deve mudar para usuário ou negócio?
- Quem decide escopo, orçamento, segurança e lançamento?
- Há prazo, orçamento, tecnologia, plataforma, política ou dependência que realmente limite as opções?
- O que já foi decidido, testado ou prometido?

Pergunte em lotes pequenos. Não repita informação encontrada em arquivos ou fornecida antes. Quando uma resposta for desconhecida, registre como lacuna; use hipótese somente se ela não mascarar uma decisão de negócio, comportamento, privacidade, segurança ou custo.

## 2. Discovery: validar o problema e o valor

Registre usuários e partes interessadas, contexto e jornada atual, dores, frequência, impacto, alternativas existentes, evidências e limitações da evidência. Diferencie necessidade comprovada de oportunidade percebida.

Defina objetivo e indicadores de sucesso com baseline, alvo, janela e fonte de medição quando conhecidos. Inclua indicadores de proteção para evitar otimizar uma métrica às custas de qualidade, custo, segurança ou experiência. Se baseline ou alvo ainda não existir, proponha como e por quem serão medidos.

Considere explicitamente as opções de não fazer nada, mudar o processo, comprar, integrar ou construir. Compare apenas alternativas viáveis para o mesmo resultado, usando critérios relevantes e trade-offs. Uma recomendação é hipótese para decisão, não aprovação implícita.

**Gate de problema:** deve haver uma descrição verificável da necessidade, público afetado, resultado esperado e evidência disponível. Se ainda houver divergência material, marque o documento como exploração e proponha pesquisa, protótipo, spike ou experimento com hipótese, método, duração/limite e critério de decisão.

## 3. Delimitar produto, escopo e experiência

Descreva o produto e seus limites: usuários e papéis, canais, ambientes e sistemas vizinhos. Modele jornadas principais e estados relevantes. Para fluxos críticos, registre início, gatilho, ator, pré-condições, caminho feliz, alternativas, falhas, recuperação e resultado.

Defina MVP como menor conjunto que testa ou entrega o resultado, e separe explicitamente versões posteriores, fora de escopo e substituições manuais temporárias. Não use "MVP" como justificativa para omitir segurança, recuperação, acessibilidade ou operação necessárias.

Para cada requisito funcional:

- atribua ID estável `FR-###` e prioridade com justificativa;
- descreva comportamento de sistema observável e origem (stakeholder, evidência, regra, política ou decisão);
- escreva um ou mais critérios atômicos de aceite com condição e resultado observável;
- inclua permissões, validação, limites, estados vazios, erros, repetição e concorrência quando pertinentes;
- indique dependência ou relação com outros requisitos.

Não agrupe vários resultados independentes num único critério. Use exemplos e valores concretos quando conhecidos. Se o critério depender de uma decisão em aberto, marque-o como bloqueado por `Q-###`.

## 4. Definir qualidade, dados, segurança e conformidade

Identifique requisitos não funcionais que tenham consequência real para o projeto. Aplique categorias conforme o produto: disponibilidade e recuperação, latência e throughput, escala, acessibilidade, compatibilidade, usabilidade, auditabilidade, retenção e exclusão de dados, suporte, manutenção, custos, portabilidade, internacionalização e sustentabilidade operacional.

Atribua IDs `NFR-###`. Defina contexto de medição e alvo verificável, como percentil, volume, janela, ambiente e severidade. Se não há alvo aprovado, não invente um SLA: registre a pergunta, a recomendação e a decisão necessária.

Mapeie dados coletados, origem, classificação, finalidade, destino, acesso, retenção, exclusão, residência e fluxo entre terceiros. Avalie dados pessoais e sensíveis, threat model proporcional, identidade e autorização, gestão de segredo, criptografia, logging sem exposição indevida, abuso, fraude e resposta a incidentes. Registre obrigações legais ou normativas como a confirmar com responsável apropriado; não forneça parecer jurídico.

Para integrações e serviços externos, verifique comportamento, limites, custo, versionamento, disponibilidade, autenticação, tratamento de erro, timeout, retry, idempotência, fallback, exportabilidade e plano caso fornecedor ou API mude. Use documentação oficial atual e marque o que não pôde ser verificado.

## 5. Projetar a solução técnica

Leia o código e a documentação do projeto antes de propor mudanças em sistema existente. Separe arquitetura atual de arquitetura proposta e não atribua capacidades a bibliotecas ou serviços sem verificar fonte confiável.

Descreva:

- contexto e fronteiras do sistema, atores e sistemas externos;
- componentes e responsabilidades, interfaces e protocolos;
- fluxos principais e fluxos de erro, em diagrama quando isso reduzir ambiguidade;
- entidades e ciclo de vida dos dados, armazenamento, consistência, concorrência, migração e exclusão;
- identidade, autorização, limites de confiança, segurança e privacidade;
- observabilidade, operação, desempenho, escala, custos e modos de degradação;
- compatibilidade com arquitetura, padrões e código existentes;
- opções consideradas, trade-offs e decisões que criam custo de reversão.

Não force uma arquitetura específica. Para decisões com impacto amplo ou difícil reversão, registre opções viáveis e critérios; faça recomendação justificada e mantenha a decisão como pendente até aprovação. Registre escolhas confirmadas como `DEC-###`, com contexto, decisão, estado, consequências e responsável/data quando disponível. Uma escolha local reversível pode ficar sob discrição técnica, desde que os limites estejam claros.

Inclua migração e compatibilidade quando altere dados, APIs, clientes, infraestrutura, permissões ou contratos existentes. Considere estratégia expand/contract, dados legados, leitura/escrita durante transição, reversão possível e critérios para remover caminho antigo.

## 6. Planejar entrega do início ao fim

Divida o trabalho em marcos e slices verticais que entregam comportamento observável, validam risco cedo e podem ser demonstrados. Cada marco deve declarar objetivo, capacidades/requisitos cobertos, dependências, evidência de conclusão e critério de saída. Não invente datas, equipe, estimativas ou compromissos. Se solicitarem prazo, exponha premissas e incerteza; se faltarem dados, proponha estimar após decompor e validar dependências.

Mapeie caminho crítico, sequência de habilitadores, decisões e validações antecipadas. Associe riscos a fase de mitigação. Inclua discovery técnico ou experimento quando incerteza de viabilidade possa invalidar uma arquitetura ou cronograma. O detalhamento de tickets/tarefas é opcional; quando útil, gere backlog inicial com `EPIC`, slice, prioridade, dependências e aceite, mas não publique em tracker sem pedido explícito.

Para cada risco `RISK-###`, registre evento, causa, impacto, probabilidade qualitativa ou estimativa fundamentada, exposição, mitigação, contingência, sinal de alerta, responsável e fase de revisão. Separe risco de problema já ocorrido. Inclua risco de execução, adoção, dependência, dados, segurança, operação e não atingir valor.

## 7. Planejar validação, lançamento e operação

Associe estratégia de qualidade às necessidades e aos critérios: revisão de requisitos, protótipo, usabilidade, testes automatizados, integração, contratos, desempenho, segurança, acessibilidade, migração e aceite de negócio. Indique evidência necessária, ambiente e responsável; não declare teste como aprovado quando ainda é uma proposta.

Planeje lançamento progressivo adequado ao risco: piloto, feature flag, coorte, canário ou corte direto; público e pré-condições; critério de seguir, pausar e reverter; plano de migração e rollback; comunicação, documentação, treinamento, suporte e donos de incidentes. Para cada gatilho de rollback, indique sinal e ação, reconhecendo quando desfazer dados não é seguro ou possível.

Defina observabilidade vinculada a objetivos e falhas: métricas, logs, traces, alertas, dashboards, SLO/SLI quando aplicável, amostragem e retenção. Determine quem responde, horário/cobertura e runbooks necessários, sem assumir que um time já aceitou essa responsabilidade.

## 8. Fechar o ciclo: medir, transferir e encerrar

Inclua uma revisão pós-lançamento com data ou janela a decidir, dono, indicadores, baseline e comparação ao alvo. Registre critérios de adoção, sucesso, correção, expansão, pausa ou descontinuação. Identifique o que permanece experimental e quais hipóteses foram confirmadas ou refutadas.

Documente handoff para operação e suporte: owners, acessos, alertas, runbooks, contratos, dependências, custos recorrentes, obrigações de dados, backup/restauração e escalonamento. Deixe explícito o aceite operacional ainda necessário.

Defina encerramento de projeto e ciclo de vida do produto: condições de conclusão, itens transferidos, dívidas aceitas com owner, desligamento ou substituição, exportação/migração, retenção e exclusão de dados, revogação de acessos, comunicação a usuários, contratos e evidência de conclusão. Não confunda entrega do projeto com sucesso do produto.

## 9. Fazer revisão de consistência

Use [checklist.md](checklist.md) antes de entregar. Faça uma passagem de rastreabilidade nos dois sentidos:

- problema e objetivos → requisitos e métricas;
- requisito → solução, critério de aceite, validação e marco;
- componente e integração → requisito/decisão, risco e operação;
- risco e pergunta em aberto → owner, mitigação ou gate;
- rollout → observabilidade, limite de decisão e rollback;
- lançamento → suporte, medição pós-lançamento e encerramento.

Relate contradições e decisões sem owner. Uma cobertura incompleta deve aparecer como lacuna real, não ser apagada por linguagem confiante.
