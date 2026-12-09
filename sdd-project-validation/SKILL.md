---
name: sdd-project-validation
description: Avalia um Software Design Document já elaborado quanto a clareza, completude proporcional ao risco, coerência, rastreabilidade e prontidão para decisão ou execução. Use quando a pessoa disser "valide este SDD", "revise o design doc antes de começar", "aponte lacunas na especificação" ou "o SDD está pronto para implementar?". Não use para criar o SDD do zero, implementar o documento ou avaliar se o código entregue cumpre a especificação.
metadata:
  short-description: Avalia qualidade e prontidão do SDD
---

# Validação de SDD

Faça uma revisão independente de um SDD existente e produza um diagnóstico acionável, ancorado no conteúdo do documento e nas fontes de contexto disponíveis. Esta skill valida o **artefato de especificação**; ela não aprova o projeto em nome das pessoas responsáveis.

Leia [references/runbook.md](references/runbook.md) para definir o alvo da revisão e conduzir a análise. Use [references/rubric.md](references/rubric.md) para ajustar a profundidade e classificar evidências e achados. Entregue o resultado conforme [templates/validation-report.md](templates/validation-report.md).

## Limites da validação

- Não confunda completude estrutural com qualidade: nem todo projeto precisa de todas as seções do template.
- Não invente requisito, decisão, dado técnico, obrigação legal ou evidência que não esteja no SDD ou em fonte verificável.
- Não reescreva uma decisão aprovada nem edite o SDD quando o pedido for apenas validar. Ofereça proposta de correção e aguarde pedido explícito para alterar o documento.
- Não transforme uma recomendação ou parecer do agente em aprovação humana. Registre separadamente o veredito técnico da revisão e o estado de aprovação do documento.
- Não avalie implementação como prova de qualidade do SDD. Se pedirem se o código está em conformidade, direcione para uma revisão de implementação contra critérios; essa é outra pergunta.
- Ajuste a profundidade à escala, risco e fase do projeto. Uma lacuna é material somente se afeta decisão, escopo, segurança, viabilidade, teste, entrega ou operação.

## Resultado

O relatório deve indicar **Não pronto**, **Pronto com ressalvas**, **Pronto para decisão humana** ou **Não avaliável com o material disponível**, sempre com evidências e bloqueios explícitos. "Pronto para decisão humana" significa que o documento é coerente o bastante para a pessoa responsável deliberar; não significa decisão aprovada nem autorização de implementação.

As fontes e a proveniência desta síntese estão em [references/sources.md](references/sources.md). A skill é complementar a criar e executar SDDs, mas permanece útil sem elas.
