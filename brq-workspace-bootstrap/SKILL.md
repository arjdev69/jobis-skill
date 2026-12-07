---
name: brq-workspace-bootstrap
version: 1.0.0
argument-hint: "[raiz] [owner] [repo: responsabilidade ...]"
description: >-
  Prepara, valida ou repara um workspace local com vários repositórios GitHub independentes:
  confirma raiz e owner, inventaria local e remoto sem mutar, cria só o remoto que falta, clona,
  inicializa repositório vazio com README mínimo e verifica cada um, sem scaffolding de aplicação.
  Idempotente. Use quando pedir "monta o workspace com os repos X, Y e Z", "cria os repositórios
  do projeto no GitHub" ou "valida o bootstrap do workspace". Não use para migrar setup para o
  Codex (brq-codex-bootstrap) nem criar espaço de cliente no BRQ-AI (brq-client-onboarding).
---

# Skill: Bootstrap de Workspace Multi-repo

## Não usar para

- **Scaffolding de aplicação** — nada de `flutter create`, `npm init`, framework, dependência, código
  de produção, PRD, GDD ou SDD. A skill entrega repositórios prontos para receber esse trabalho.
- **Outra forja** — Azure DevOps, GitLab e Bitbucket estão fora do escopo; a skill usa só `gh`.
- **Mudar configuração de repositório existente** — visibilidade, branch padrão, permissões, proteção
  de branch e times continuam como estão; a skill reporta a divergência.
- **Monorepo, submódulos ou raiz versionada** — a raiz é um workspace comum, nunca um repositório Git.
- **CI/CD, nuvem e publicação de pacote** — fora do escopo.
- **Migrar o setup do Claude Code para o Codex** — use `brq-codex-bootstrap`.
- **Criar o espaço de um cliente no BRQ-AI** — use `brq-client-onboarding`.

## Skills relacionadas

- `brq-codex-bootstrap` — vizinha de nome: prepara o ambiente do Codex, não repositórios.
- `brq-client-onboarding` — vizinha de nome: cria o espaço de cliente dentro do BRQ-AI.
- `brq-resolve-merge` — quando o reparo esbarrar em histórico local e remoto divergentes.
- `brq-obsidian-save` — registrar o resultado do bootstrap, se a pessoa quiser.

## Objetivo

Deixar uma raiz local com N repositórios GitHub independentes, cada um clonado na própria pasta,
com `origin` correto, branch padrão esperada, upstream configurado e worktree limpa, sem duplicar nada
numa segunda execução e sem tocar no que já existe além do que a pessoa aprovou. Cada repositório
recebe só um README mínimo com o nome e a responsabilidade dele.

## Adaptação de host

- Precisa de acesso à máquina local, ao `git` e ao `gh` autenticado. Se o host roda em nuvem ou
  sandbox sem acesso ao disco da pessoa, parar, reportar a limitação e orientar a rodar a skill
  numa sessão local. Nunca trocar a raiz por um caminho de sandbox.
- O `gh` precisa de rede e a raiz costuma ficar fora do workspace da sessão: pedir as aprovações
  normais do sandbox do Codex quando ele bloquear; nunca contornar permissão.

## Execução

Variáveis usadas abaixo: `ROOT` (raiz absoluta, com `~` expandido), `OWNER` (login exato no GitHub),
`BRANCH` (padrão `main`), `VIS` (padrão `private`), `REPO` e `RESP` (nome e responsabilidade de cada
repositório). Executar no agente atual, repositório por repositório, sem subagentes.

### Fase 1 — Manifesto e escopo (gate)

1. Montar o manifesto a partir do pedido, de um arquivo que a pessoa indicar ou de uma única
   pergunta à pessoa com o que faltar, sem inventar resposta:

   ```yaml
   raiz: ~/Workspaces/acme
   owner: acme-labs
   tipo_owner: org
   visibilidade: private
   branch: main
   repositorios:
     - nome: acme-design
       responsabilidade: Documentação de produto, design e protótipos
     - nome: acme-mobile
       responsabilidade: App Android em Flutter
     - nome: acme-api
       responsabilidade: API e motor de conteúdo
   exclusoes: [portal institucional]
   ```

2. Validar: raiz absoluta; nome de repositório em `[A-Za-z0-9._-]`, até 100 caracteres, sem
   repetir; uma responsabilidade de uma linha por repositório. Nome de exibição de organização
   ("Acme Labs") não é login: o login é confirmado na Fase 2.
3. `tipo_owner: user` só quando a pessoa declara que o owner é a própria conta. Conta pessoal nunca é
   fallback de organização ausente.
4. Mostrar o manifesto e esperar confirmação explícita antes de seguir.

### Fase 2 — Pré-requisitos e conta

```bash
git --version
gh --version
gh auth status --hostname github.com
git config --get user.name; git config --get user.email
gh api user --jq .login
gh api --paginate user/orgs --jq '.[].login'
gh api "user/memberships/orgs/$OWNER" --jq '.state + " " + .role'
```

- Ferramenta ausente ou `gh` sem login: pedir para a pessoa instalar ou autenticar e parar. Autor do
  Git sem configuração não bloqueia, porque a skill não commita: avisar que a pessoa vai precisar
  dele para o commit de um repositório `pendente-commit`. Nunca usar `--show-token`, imprimir token
  ou mudar configuração global do Git ou do `gh`.
- A última linha só vale para `tipo_owner: org`. `OWNER` fora da lista de organizações ou membership
  diferente de `active` → parar e confirmar o login com a pessoa. Nunca criar organização.
- Erro com `SAML` ou `SSO` → a pessoa precisa autorizar o token na organização; parar.

### Fase 3 — Inventário (somente leitura)

```bash
bash "${CODEX_HOME:-$HOME/.codex}/skills/brq-workspace-bootstrap/scripts/inventory.sh" \
  --root "$ROOT" --owner "$OWNER" --branch "$BRANCH" --visibility "$VIS" \
  acme-design acme-mobile acme-api
```

O script fica na pasta `scripts/` ao lado deste `SKILL.md` e não muda nada:
lê a raiz, cada pasta local e cada remoto, e devolve TSV com a linha `#raiz`, o cabeçalho e uma linha
por repositório, terminando na coluna `acao`. Ler o estado de cada coluna antes de propor qualquer
coisa:

| `acao` | Significado | O que a skill pode propor |
|---|---|---|
| `criar-remoto` | Remoto não encontrado; pasta local ausente ou vazia | Criar o remoto e clonar |
| `clonar` | Remoto válido com histórico; pasta local ausente ou vazia | Clonar |
| `clonar+inicializar` | Remoto válido e vazio; pasta local ausente ou vazia | Clonar e escrever o README no working tree |
| `inicializar` | Clone local sem commits, remoto vazio, `origin` certo | Escrever o README no working tree |
| `reusar` | Clone com `origin` certo e remoto conforme | Nada; só verificar |
| `bloqueado:<motivo>` | Conflito ou erro | Nada automático; reportar e pedir orientação |

- `nao-encontrado` vem de um 404 do GitHub, que responde igual para repositório inexistente e para
  repositório privado que a conta não enxerga. Por isso a criação só acontece com a confirmação da
  Fase 4, e uma recusa de `gh repo create` por nome já existente bloqueia o repositório em vez de
  insistir.
- Qualquer `erro-*` (autenticação, SSO, permissão, rede, rate limit) nunca é tratado como ausência.
- `bloqueado:raiz-*` trava todos os repositórios: a raiz está dentro de um repositório Git ou não é
  diretório.

### Fase 4 — Plano e gate

1. Apresentar uma tabela por repositório: estado local, estado remoto, `acao` e o comando exato que
   será rodado.
2. Listar à parte cada bloqueio com o motivo e a orientação necessária. Repositórios são
   independentes: a pessoa decide se os demais seguem enquanto um está bloqueado.
3. Pedir confirmação explícita do plano, nomeando cada remoto que será criado (`OWNER/REPO` e
   visibilidade), cada clone e cada arquivo que será escrito. `VIS=public` é publicação: exige uma
   confirmação separada, só para isso.
4. Sem OK, parar sem mutar nada.

### Fase 5 — Execução (só o aprovado)

Para cada repositório aprovado, na ordem do manifesto:

1. **Raiz ausente:** `mkdir -p "$ROOT"`, só no caminho autorizado. Se faltar mais de um ancestral,
   confirmar antes.
2. **`criar-remoto`:**

   ```bash
   gh repo create "$OWNER/$REPO" --private --add-readme --description "$RESP"
   gh repo view "$OWNER/$REPO" --json visibility,defaultBranchRef,url,isArchived
   ```

   Trocar `--private` por `--internal` ou `--public` conforme `VIS`. O `--add-readme` faz o GitHub
   criar o README inicial na própria criação, sem commit local. Se a branch padrão vier diferente de
   `BRANCH` (configuração da organização), perguntar antes de renomear, só neste repositório recém-criado:
   `gh api -X POST "repos/$OWNER/$REPO/branches/<atual>/rename" -f new_name="$BRANCH"`.
3. **Clonar** (`criar-remoto`, `clonar`, `clonar+inicializar`):
   `gh repo clone "$OWNER/$REPO" "$ROOT/$REPO"`. Depois de criar, conferir que o README tem
   `# <repo>` e a linha de responsabilidade; se faltar, ajustar no working tree e deixar para a
   pessoa commitar.
4. **Inicializar** (`clonar+inicializar`, `inicializar`), só com remoto vazio e sem `README.md` local:

   ```bash
   git -C "$ROOT/$REPO" symbolic-ref HEAD "refs/heads/$BRANCH"
   printf '# %s\n\n%s\n' "$REPO" "$RESP" > "$ROOT/$REPO/README.md"
   ```

   Parar aí: a skill não commita nem faz push. Entregar à pessoa os comandos
   `git -C "$ROOT/$REPO" add README.md`, `git -C "$ROOT/$REPO" commit -m "chore: initialize repository"`
   e `git -C "$ROOT/$REPO" push -u origin "$BRANCH"`, e marcar o repositório como `pendente-commit`.
   O primeiro push define a branch padrão do remoto vazio; a próxima execução verifica.
5. **Reparo de `bloqueado:origin-ausente`**, só se a pessoa pedir: obter o SHA da branch padrão com
   `gh api "repos/$OWNER/$REPO/commits/$BRANCH" --jq .sha` e conferir com
   `git -C "$ROOT/$REPO" cat-file -e "<sha>^{commit}"`. Só com o commit presente localmente
   (histórico compatível) propor, sob nova confirmação, `git -C "$ROOT/$REPO" remote add origin <url>`
   no protocolo de `gh config get git_protocol -h github.com`. Sem o commit, é conflito: reportar.
6. Comando que falhar: registrar o comando e a mensagem sem segredo, não repetir em loop, não
   contornar, e seguir para o próximo repositório só se ele for independente da falha.

### Fase 6 — Verificação e relatório

Rodar de novo o inventário da Fase 3 e, por repositório (`P="$ROOT/$REPO"`):

```bash
git -C "$P" rev-parse --show-toplevel
git -C "$P" remote get-url origin
git -C "$P" branch --show-current
git -C "$P" rev-parse --abbrev-ref --symbolic-full-name @{u}
git -C "$P" --no-optional-locks status --short
git -C "$P" rev-parse HEAD
gh api "repos/$OWNER/$REPO/commits/$BRANCH" --jq .sha
gh repo view "$OWNER/$REPO" --json visibility,defaultBranchRef,url,isArchived
```

- Todo repositório: o toplevel é a própria pasta, `origin` aponta para `OWNER/REPO` e a visibilidade
  e a branch padrão do remoto batem com o manifesto.
- Repositório criado, clonado ou inicializado nesta execução: além disso, a branch atual é `BRANCH`
  com upstream `origin/BRANCH`, a worktree está limpa e o `HEAD` local é igual ao SHA remoto.
- Repositório reusado: outra branch, commits à frente ou atrás e worktree suja são trabalho de
  alguém; reportar como observação, sem corrigir e sem reprovar o repositório por isso.
- A raiz continua fora de qualquer repositório: `git -C "$ROOT" rev-parse --is-inside-work-tree` tem
  de falhar.
- Worktree suja que já existia é preservada e reportada, nunca limpa.
- Prova de idempotência: o inventário final mostra `reusar` para todo repositório concluído.

## Regras

1. **Inventário antes de mutar.** Nenhuma criação, clone ou escrita antes da Fase 3 e do OK da Fase 4.
2. **Erro não é ausência.** Só `nao-encontrado` permite propor criação; todo `erro-*` bloqueia.
3. **Owner confirmado, nunca presumido.** Nunca criar organização nem cair para a conta pessoal.
4. **Só cria o que falta.** Repositório existente não muda de visibilidade, branch padrão, permissão
   ou configuração. Remoto público, arquivado ou com branch padrão inesperada fica bloqueado até a
   pessoa orientar. A única exceção é renomear a branch de um repositório criado nesta execução, sob
   confirmação.
5. **Nada destrutivo.** Nunca sobrescrever `origin`, `push --force`, `reset`, `clean`, apagar ou
   renomear branch existente, fazer merge de históricos não relacionados ou adotar arquivos de pasta
   que não é Git.
6. **Nenhum commit, nenhum push.** O README de repositório novo nasce do `--add-readme`, dentro da
   criação aprovada. O de repositório remoto vazio fica no working tree, e quem commita e faz push é
   a pessoa.
7. **Raiz é workspace.** Nunca `git init` na raiz, nunca submódulo, nunca escrever fora da raiz
   autorizada.
8. **Idempotente.** Uma segunda execução reusa o que está válido, não duplica remoto nem README e
   termina com `reusar` em todos.
9. **Segredo fora do relatório.** Sem token, sem URL com credencial, caminhos com `~` no lugar do home.
10. **Concluído só com todos no alvo.** Qualquer repositório `bloqueado` ou `pendente-commit` deixa
    o bootstrap parcial; a skill para e espera a próxima instrução.

## Saída esperada

Uma tabela por repositório e um veredito:

| Repositório | Caminho local | Remoto | Visibilidade | Branch | Upstream | Status | Evidência |
|---|---|---|---|---|---|---|---|
| acme-design | `~/Workspaces/acme/acme-design` | `github.com/acme-labs/acme-design` | private | main | origin/main | criado | HEAD = remoto `3f2a1c0`, worktree limpa |
| acme-mobile | `~/Workspaces/acme/acme-mobile` | `github.com/acme-labs/acme-mobile` | private | main | — | pendente-commit | README no working tree, remoto vazio |
| acme-api | `~/Workspaces/acme/acme-api` | — | — | — | — | bloqueado | pasta com arquivos e sem Git |

Status possíveis: `criado`, `clonado`, `reusado`, `pendente-commit` e `bloqueado`. Depois da tabela:
mudanças parciais feitas, bloqueios com a orientação necessária, comandos que falharam (sem segredo)
e o veredito: **concluído** só quando todos estão em `criado`, `clonado` ou `reusado`; senão
**parcial**, com o próximo passo de cada pendência.

### Exemplo (resumido)

Pedido: "monta o workspace em ~/Workspaces/acme com acme-design, acme-mobile e acme-api na org
acme-labs, todos privados".

- Fase 1: manifesto confirmado, `tipo_owner: org`.
- Fase 2: `gh` autenticado, `acme-labs` na lista, membership `active member`.
- Fase 3: `acme-design` → `criar-remoto`; `acme-mobile` → `clonar+inicializar` (remoto vazio já
  existia); `acme-api` → `bloqueado:local-pasta-com-arquivos`.
- Fase 4: a pessoa aprova criar e clonar `acme-design` e clonar e inicializar `acme-mobile`;
  `acme-api` fica para orientação.
- Fase 5–6: `acme-design` criado e verificado; `acme-mobile` com README no working tree e os
  comandos de commit entregues; veredito **parcial**.
