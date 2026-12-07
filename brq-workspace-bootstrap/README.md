# brq-workspace-bootstrap

> Prepara, valida ou repara um workspace local com vários repositórios GitHub independentes, sem scaffolding de aplicação e sem commit.

## O que faz

Recebe um manifesto (raiz, owner, visibilidade, branch padrão e a lista de repositórios com a responsabilidade de cada um), confirma o login do owner no GitHub, inventaria a raiz e cada repositório local e remoto sem mudar nada, propõe um plano por repositório e, só com OK explícito, cria o remoto que falta, clona e inicializa o que estiver vazio. Fecha verificando cada repositório e dizendo se o bootstrap está concluído ou parcial.

## Quando usar

- "Monta o workspace com os repos X, Y e Z na org W"
- "Cria os repositórios do projeto no GitHub e clona tudo em ~/Workspaces/projeto"
- "Valida o bootstrap do workspace" ou "repara o workspace" depois de uma execução interrompida
- Início de projeto novo com repositórios separados por responsabilidade (design, mobile, web, API)

## Particularidades

- **Inventário determinístico e somente leitura.** `scripts/inventory.sh` lê a raiz, cada pasta e cada remoto e devolve TSV com uma `acao` por repositório: `criar-remoto`, `clonar`, `clonar+inicializar`, `inicializar`, `reusar` ou `bloqueado:<motivo>`. Usa `git --no-optional-locks` para não escrever nem no índice.
- **Erro não é ausência.** Falha de autenticação, SSO, permissão, rede ou rate limit bloqueia o repositório. Um 404 do GitHub vira `nao-encontrado` com a ressalva de que pode ser repositório privado sem acesso.
- **Nenhum commit, nenhum push.** O README de repositório novo nasce do `gh repo create --add-readme`, dentro da criação aprovada. Para remoto que já existe vazio, o README fica no working tree e a pessoa commita.
- **Nada destrutivo.** Não sobrescreve `origin`, não faz force push, reset, clean, nem muda visibilidade ou configuração de repositório existente. Pasta com arquivos e sem Git é bloqueio, nunca adoção.
- **Idempotente.** A segunda execução termina com `reusar` em todos os repositórios concluídos.
- **Só GitHub.** Azure DevOps, GitLab e Bitbucket ficam fora do escopo.

## Saídas

1. Manifesto confirmado.
2. Tabela de inventário e plano por repositório, com o gate de aprovação.
3. Tabela final com caminho local, remoto, visibilidade, branch, upstream, status (`criado`, `clonado`, `reusado`, `pendente-commit`, `bloqueado`) e evidência.
4. Veredito **concluído** ou **parcial**, com bloqueios, comandos que falharam e próximo passo.
