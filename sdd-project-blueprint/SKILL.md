---
name: sdd-project-blueprint
description: Elabora ou continua um Software Design Document para transformar uma ideia de software em um projeto viável e executável, cobrindo discovery, escopo, requisitos, solução, entrega, lançamento, operação e encerramento. Use quando a pessoa disser "transforme esta ideia em um SDD", "estruture o projeto de ponta a ponta" ou "prepare o design doc do projeto". Não use para validar independentemente um SDD existente (use sdd-project-validation), implementar o projeto, criar apenas uma especificação isolada de feature ou fazer somente uma análise de arquitetura.
metadata:
  short-description: SDD de projeto do discovery ao encerramento
---

# SDD de Projeto de Ponta a Ponta

Transforme uma ideia inicial em um documento de decisão e execução que conecte valor de negócio, comportamento do produto, solução técnica e ciclo de vida operacional. O documento deve ajudar pessoas de produto, engenharia, design, segurança e operação a decidir se, o que e como construir, além de deixar claro como lançar, medir, manter e encerrar a solução.

Este trabalho produz um SDD revisável. Não implemente, publique, crie tickets nem altere sistemas externos como consequência automática da elaboração do documento.

## Princípios de trabalho

- Comece pela necessidade e pelo resultado desejado; não trate a primeira solução sugerida como problema comprovado.
- Separe fatos observados, fontes, decisões confirmadas, hipóteses, recomendações e perguntas em aberto. Não transforme suposições em requisitos.
- Faça perguntas em rodadas curtas, priorizando as que alteram escopo, valor, risco, arquitetura ou custo. Dê uma recomendação quando ela ajudar, mas preserve a escolha da pessoa responsável.
- Verifique afirmações técnicas que possam ter mudado ou dependam de fornecedores, legislação, segurança, padrões ou produtos atuais. Prefira documentação oficial e evidência primária; registre fonte e data. Não invente fatos nem alegue acesso a áreas privadas.
- Dimensione o documento à complexidade e ao risco. Use seções aplicáveis e marque as demais como "Não aplicável — motivo" quando sua ausência puder ser confundida com esquecimento.
- Dê IDs estáveis a requisitos, critérios, decisões, riscos e fases. Mantenha rastreabilidade entre problema, requisitos, solução, validação e operação.
- Escreva critérios que possam ser verificados por observação, teste, métrica ou evidência. Substitua termos vagos como "rápido", "fácil" ou "seguro" por limites ou por uma pergunta pendente.
- Identifique explicitamente limites do MVP, itens fora de escopo, dependências, pontos sem retorno e condições que fariam a equipe parar ou reconsiderar.
- Use linguagem direta e diagramas Mermaid quando esclarecerem contexto, fluxo, sequência ou implantação. Não adicione diagramas decorativos.

## Escolha do modo

1. **Criar**: a pessoa traz uma ideia, oportunidade ou problema sem SDD aprovado. Conduza a descoberta e gere um rascunho completo no nível de detalhe adequado.
2. **Continuar**: existe um documento ou decisão anterior. Leia os artefatos e o contexto relevantes, preserve decisões confirmadas e atualize apenas o que mudou; registre alterações e impactos.

Para uma avaliação independente de um SDD existente, use `sdd-project-validation` quando essa skill estiver disponível. Não misture criação/alteração do documento com o parecer de validação.

Se o repositório ou destino do documento estiver claro, examine primeiro os arquivos relevantes, instruções locais, arquitetura existente, convenções, requisitos e decisões do projeto. Para uma ideia greenfield sem repositório, não invente estado atual. Respeite o destino indicado pela pessoa; se nenhum destino fizer sentido, apresente o documento na conversa ou proponha um local antes de criar estruturas extensas.

## Fluxo

Leia [references/workflow.md](references/workflow.md) para conduzir discovery, arquitetura, planejamento e definição de prontidão com gates proporcionais ao risco.

Use [templates/sdd-project.md](templates/sdd-project.md) como estrutura inicial do documento. Adapte, remova duplicações e mantenha somente conteúdo que ajude uma decisão ou trabalho futuro.

### Encerramento da elaboração

Antes de entregar:

1. Verifique se a oportunidade, o usuário, o resultado, o escopo e o critério de sucesso estão conectados.
2. Confira que cada requisito tem origem, prioridade, critério verificável e cobertura na solução ou no plano de validação.
3. Confira que arquitetura, dados, integrações, segurança, privacidade, falhas, migração, operação e encerramento foram considerados conforme o contexto.
4. Confira dependências, riscos, marcos, critérios de entrada e saída, rollout, observabilidade, suporte e rollback.
5. Liste decisões ainda necessárias, responsável sugerido, prazo ou fase em que bloqueiam e consequência de não decidir.
6. Declare o estado do artefato: **Rascunho**, **Pronto para revisão** ou **Aprovado pela pessoa responsável**. Só use aprovado quando a pessoa tiver aprovado expressamente.

Apresente um resumo executivo curto, o caminho do artefato, o estado, as principais decisões abertas e eventuais limitações da pesquisa. Não declare o projeto "pronto para desenvolvimento" se perguntas críticas, riscos sem tratamento ou critérios de aceite estiverem pendentes.

## Fontes e proveniência

A abordagem desta skill foi informada por práticas públicas de Spec-Driven Development, planejamento de projetos, documentação técnica e skills publicadas pela Tech Leads Club. Veja [references/sources.md](references/sources.md) para fontes e o limite da pesquisa. As instruções e o template desta skill são uma síntese original para SDD de ciclo completo; não substituem o julgamento das pessoas responsáveis pelo projeto.
