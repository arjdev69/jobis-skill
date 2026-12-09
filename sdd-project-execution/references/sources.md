# Fontes e proveniência

Pesquisa pública realizada em 2026-12-09. O conteúdo integral da comunidade e de alguns cursos do TLC pode exigir associação; não foi usado nem alegamos representá-lo. Esta skill é uma síntese independente, ajustada à distinção entre aprovar um plano e autorizar execução.

## Fontes primárias da Tech Leads Club

- [Agent Skills — repositório do TLC](https://github.com/tech-leads-club/agent-skills): catálogo público e skills versionadas. A [tlc-spec-driven](https://github.com/tech-leads-club/agent-skills/blob/main/packages/skills-catalog/skills/%28development%29/tlc-spec-driven/SKILL.md) organiza Specify, Design, Tasks e Execute; liga critérios a testes e gates, orienta trabalho incremental e separa implementação local de operações como push/deploy.
- [Issue #150 — execução resiliente e autorização](https://github.com/tech-leads-club/agent-skills/issues/150): discussão pública baseada em uso brownfield e multi-sessão. Identifica risco de repetir tarefas, perder trabalho parcial e confundir aprovação do plano com autorização de execução. A resolução documentada em [PR #153](https://github.com/tech-leads-club/agent-skills/pull/153) priorizou reconciliar estado narrativo com Git, manter status e evidência no commit da tarefa e explicitar o limite entre trabalho local e operações externas.
- [NJ MMO — repositório público do TLC](https://github.com/tech-leads-club/nj-mmo): projeto grande com roadmap por fases, dependências, critérios de conclusão e resultado verificável. As fases só avançam após validação independente registrada; o projeto demonstra rastreabilidade entre roadmap, critérios e testes concretos.
- [Post público do TLC sobre PRD/TDD, slices e execução](https://pt.linkedin.com/posts/tech-leads-club_o-jeito-de-trabalhar-como-dev-mudou-bastante-activity-7487619829869510658-IpSN): descreve alinhar documentos de contexto antes do projeto, decompor em slices de tamanho adequado à maturidade, criar spec/plano por slice, implementar, abrir PR e avançar.
- [TLC Share Day #05 — Spec-Driven Development](https://www.youtube.com/watch?v=sUDP1eH1rtI): descrição e tópicos públicos abordam uso de Spec Kit, limites para agentes, planejamento técnico e tarefas antes da execução. A transcrição integral do vídeo não foi consultada.

## Aplicação nesta skill

- Adotei trabalho incremental que liga critérios de aceite à verificação, em vez de executar o documento inteiro como um único pedido sem checkpoints.
- Diferenciei **aprovação do SDD** de **autorização para editar código**; o pedido explícito "execute este SDD" concede apenas o escopo local identificado.
- Tornei retomada baseada em evidência: branch, alterações, commits, tarefas e gates prevalecem sobre handoff stale.
- Tratei push, deploy, produção, alterações destrutivas e publicação como autorização separada.
- A execução de fases, agentes, commits e validações se adapta às instruções locais e ao escopo realmente autorizado; os exemplos públicos não são regras universais.
