---
name: sdd-project-execution
description: Implementa um SDD aprovado em um repositório existente, conduzindo fatias rastreáveis do planejamento autorizado à validação e ao handoff. Use quando a pessoa disser "execute este SDD", "implemente o projeto conforme o design doc" ou "avance a próxima fase aprovada". Não use para criar ou aprovar o SDD, revisar somente a arquitetura, fazer manutenção sem especificação ou executar deploy/operações externas sem autorização específica.
metadata:
  short-description: Executa um SDD aprovado com gates e evidências
---

# Execução de SDD

Converta um SDD e suas decisões aprovadas em mudanças incrementais de software, mantendo o escopo, o estado de execução e a evidência de validação rastreáveis. Leia [references/runbook.md](references/runbook.md) antes de iniciar ou retomar trabalho. Para projetos longos ou com várias sessões, mantenha o registro em [templates/progress.md](templates/progress.md).

## Gate de autorização

A aprovação do SDD confirma o conteúdo e as decisões do documento; sozinha, não autoriza começar a codificar. Antes de editar arquivos de implementação, confirme ambos:

1. O SDD, a fatia ou a tarefa que será executada está aprovado pelos papéis exigidos pela governança do projeto. Se o estado não estiver claro ou houver decisão crítica em aberto, pare e pergunte.
2. Há autorização explícita para executar esse escopo. Um pedido direto como "execute este SDD" autoriza mudanças locais dentro do escopo indicado. Registre o limite autorizado e pare ao alcançá-lo.

Essa autorização cobre apenas os atos que a pessoa ou política do projeto autorizou. Push, deploy, alteração destrutiva, mudança em produção, publicação externa, criação de tickets e outras operações fora do repositório exigem autorização específica para a ação. Não infira autorização para uma fase futura a partir da aprovação de uma fase anterior.

## Regras essenciais

- Leia as instruções locais, o SDD e as referências pertinentes. No brownfield, inspecione a implementação atual, convenções e gates do projeto antes de desenhar a mudança.
- Preserve o escopo aprovado. Contradição, requisito incompleto, falha existente que impeça verificar a mudança ou necessidade de alterar uma decisão aprovada é bloqueio a registrar, não permissão para redefinir o produto.
- Relacione cada tarefa e mudança aos IDs de requisito e critérios de aceite do SDD. Os testes devem afirmar resultados definidos pelo contrato, não copiar o comportamento observado na implementação.
- Execute uma unidade de trabalho por vez com seu gate. Atualize o estado e a evidência antes de declará-la concluída. Nunca marque como aprovada uma verificação não executada.
- Respeite os padrões de branch, autoria, commit, testes e revisão do repositório. Não acrescente coautoria de agente quando as regras do projeto a proibirem.
- Nunca faça push, deploy ou alteração de produção como parte implícita da implementação local.
- Na conclusão, apresente mudanças, critérios cobertos, comandos e resultados de validação, desvios, bloqueios, itens não verificados e o próximo gate. Use **concluído** somente quando critérios e gates exigidos tiverem evidência suficiente.

## Escopo da skill

Esta skill implementa e valida trabalho local. Ela pode preparar artefatos de prontidão para lançamento e handoff, mas operações de lançamento, migração de produção e transferência operacional só ocorrem com autorização específica e dentro das ferramentas e políticas disponíveis.

## Fontes e limites

O fluxo se inspira em materiais públicos da Tech Leads Club e em exemplos do GitHub, listados em [references/sources.md](references/sources.md). A skill é uma síntese independente; adapte gates e comandos ao SDD e ao repositório em uso.
