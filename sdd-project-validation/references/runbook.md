# Runbook de validação de SDD

## 1. Definir o objeto e a pergunta de revisão

Confirme qual arquivo/versão é o SDD canônico, para qual produto ou fase, em que momento do projeto ele será usado e qual decisão a revisão deve apoiar. Se a solicitação já deixa isso claro, prossiga sem perguntar novamente.

Determine se a pessoa quer:

- uma revisão de prontidão para discussão/aprovação;
- uma revisão de prontidão para planejar ou iniciar execução;
- uma revisão de mudança entre versões;
- uma crítica focal em escopo, arquitetura, segurança, dados, critérios ou operação.

Não avalie código como proxy de clareza do documento. Se o SDD está num repositório, examine as instruções locais e use o histórico/diff do documento para identificar alterações quando isso ajudar a revisão. Preserve alterações existentes e não edite o SDD durante uma revisão read-only.

## 2. Montar a base de evidências

Leia o SDD completo, incluindo tabelas, links e diagramas relevantes. Leia apenas o contexto necessário para verificar intenção e coerência: brief/PRD, pedidos da pessoa, decisões, políticas do projeto, restrições de plataforma, arquitetura existente ou docs oficiais referenciadas.

Classifique cada afirmação importante como:

- **Documentada** — explicitamente declarada no SDD ou numa fonte nomeada;
- **Verificada externamente** — conferida em fonte autoritativa, com link e data;
- **Inferência** — conclusão limitada derivada das evidências disponíveis;
- **Desconhecida** — sem fonte suficiente.

Não trate ausência de informação como prova de que algo não existe. Não invente evidência. Se uma fonte externa puder ter mudado e isso afetar decisão técnica, consulte documentação oficial atual; se não puder confirmar, registre a incerteza.

## 3. Dimensionar a profundidade

Avalie o que o tipo de sistema, fase e risco exigem. Por exemplo, uma ferramenta interna sem dados persistentes pode não precisar de plano de migração; autenticação, pagamentos, dados pessoais, operação crítica ou integrações externas exigem escrutínio mais profundo.

Não penalize seções ausentes que sejam justificadamente inaplicáveis. Penalize a omissão somente quando a ausência deixa uma decisão necessária sem resposta ou torna comportamento, segurança, validação, lançamento ou operação impraticáveis.

## 4. Verificar intenção, escopo e comportamento

Confira que o documento identifica o problema, quem é afetado, resultado esperado e evidência disponível; diferencia fato de hipótese; descreve objetivo e medida de sucesso; compara alternativas relevantes; delimita MVP, fora de escopo, premissas e restrições.

Para requisitos, critérios e regras:

- procure cada comportamento importante nos critérios de aceite;
- confira se cada critério tem interpretação única e resultado observável;
- divida critérios que unem resultados independentes;
- identifique termos sem limite mensurável, atores ou condições ausentes, fluxo de erro e estado sem definição;
- confira prioridade, origem e dependência quando forem necessárias para execução;
- verifique que não se introduziu no design comportamento fora do escopo declarado.

Não exija uma notação específica. A notação é adequada se reduz ambiguidade para a audiência e permite verificação.

## 5. Verificar coerência e rastreabilidade

Faça a leitura causal nos dois sentidos:

`problema e objetivos → escopo e requisitos → critérios de aceite → solução e dados → validação → marcos → rollout e operação`

Confira se:

- objetivos têm requisitos e indicadores correspondentes;
- requisitos têm critérios verificáveis, tratamento de erro e cobertura na solução;
- arquitetura resolve os requisitos e respeita limites/restrições;
- dados, atores, permissões, dependências e integrações têm fluxo descrito;
- decisões e riscos aparecem no plano de validação, fases ou rollout;
- cada fase termina numa evidência de entrega definida;
- operação cobre observabilidade, suporte, recuperação, custo, migração, rollback e encerramento quando aplicável.

Registre contradições, lacunas de cobertura, referências quebradas, IDs duplicados ou instáveis, definições conflitantes, requisitos sem origem e requisitos sem caminho de verificação. Cite localização precisa: heading, tabela, ID, página ou linha quando disponível.

## 6. Examinar prontidão técnica e operacional

Avalie se o design contém detalhe suficiente para decidir ou executar sem prescrever código desnecessário. Verifique fronteiras do sistema, componentes, contratos, fontes de verdade, modelo/ciclo de vida de dados, falhas, idempotência, concorrência, segurança, privacidade, desempenho, disponibilidade, acessibilidade e observabilidade conforme o risco.

Confira dependências, riscos, caminho crítico, validação, rollout, reversão, suporte, ownership e condição de encerramento. Diferencie:

- fato confirmado por fonte;
- risco técnico ainda não resolvido;
- decisão que cabe a produto/negócio;
- questão que deve ser encaminhada a segurança, jurídico, privacidade, operação ou outro especialista.

Não dê parecer jurídico nem declare conformidade apenas porque o SDD menciona uma lei ou controle.

## 7. Priorizar achados e formular correções

Leia [rubric.md](rubric.md) para severidade e vereditos. Para cada achado, escreva:

1. evidência concreta no documento/contexto;
2. por que isso importa e qual decisão, requisito, teste ou fase afeta;
3. severidade e se bloqueia a deliberação ou execução;
4. correção proposta ou pergunta objetiva;
5. responsável apropriado para decidir, se não for decisão técnica delegável.

Não misture achados e sugestões opcionais. Não prescreva redesign completo para fechar uma lacuna pequena. Não faça a decisão pelo owner: ofereça recomendação e trade-off.

## 8. Dar o veredito

Use um dos quatro vereditos definidos em `rubric.md`. Explique o veredito com achados e gates. A presença de um template preenchido não prova prontidão; a ausência de seção opcional também não prova falha.

Se a revisão for somente estrutural ou faltar contexto essencial, classifique como **Não avaliável com o material disponível** ou limite o veredito a uma dimensão. Não converta isso em aprovação implícita.

## 9. Entregar relatório sem alterar o documento

Produza o relatório conforme [../templates/validation-report.md](../templates/validation-report.md). Liste o SDD e a versão analisados, os limites da revisão, o resumo executivo, os achados ordenados por impacto, os gates de prontidão e as decisões necessárias. Apresente-o na conversa, a menos que a pessoa indique um destino ou exista uma convenção de projeto clara para salvar revisões.

Deixe claro que só a pessoa ou governança autorizada pode aprovar o SDD ou autorizar implementação. Se pedirem correções, altere somente as partes autorizadas e preserve a distinção entre mudanças editoriais e decisões de produto/arquitetura.
