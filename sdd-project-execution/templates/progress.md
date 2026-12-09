# Execução de [nome do projeto ou fase]

Este ledger registra estado de trabalho, não concede aprovação nem amplia autorização. Não inclua segredos, tokens ou credenciais.

## Controle

| Campo | Valor |
|---|---|
| Status | Não iniciado / Em andamento / Bloqueado / Pausado / Concluído |
| SDD e versão aprovados | [caminho, link ou ID] |
| Aprovação do SDD | [referência e estado verificável] |
| Autorização de execução | [pedido explícito, responsável, data] |
| Escopo autorizado | [fases/slices/tarefas/IDs] |
| Operações autorizadas | [mudanças locais / commit local / outra autorizada] |
| Operações fora do limite | [push, deploy, produção etc.] |
| Repositório / branch | [caminho e branch] |
| Commit de referência | [SHA de início da fatia] |
| Atualizado em | [data/hora e fuso] |

## Estado reconciliado

- `git status --short --branch`: [resultado resumido]
- `git diff --stat`: [resultado resumido]
- `git diff --cached --stat`: [resultado resumido]
- Último commit: [SHA e mensagem]
- Alterações pré-existentes preservadas: [arquivos/origem ou nenhuma observada]
- Reconciliação com handoff anterior: [concorda / ajuste e evidência]

## Fatias e evidências

| ID / fatia | Requisitos e critérios | Status | Verificação executada | Resultado / evidência | Commit |
|---|---|---|---|---|---|
| [ID] | [REQ/AC] | Não iniciada / Em andamento / Bloqueada / Verificada | [comando ou revisão] | [resultado e referência] | [SHA ou pendente] |

## Checkpoint atual

- **Tarefa em andamento:** [ID e resumo ou nenhuma]
- **Arquivos alterados:** [paths e estado]
- **Último comando executado:** [comando]
- **Resultado:** [saída/status]
- **Próximo passo autorizado:** [ação concreta dentro do limite]
- **Não fazer sem nova autorização:** [ações fora do limite]

## Decisões, bloqueios e desvios

| ID | Tipo | Descrição e evidência | Impacto | Responsável / ação necessária | Status |
|---|---|---|---|---|---|

## Handoff

- **Última fatia verde:** [ID ou nenhuma]
- **Gates pendentes:** [comando, motivo e dono]
- **Riscos residuais:** [risco e mitigação]
- **Próxima ação recomendada:** [ação e condição para iniciar]
