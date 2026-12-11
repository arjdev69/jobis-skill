---
name: commit-ready
description: >-
  Avalia se as alterações locais estão prontas para commit, identifica bloqueios,
  define o escopo e propõe uma mensagem conforme as convenções do repositório.
  Use ao preparar ou criar commits em projetos Git; não faz push.
metadata:
  short-description: Avalia prontidão e cria commits
---

# Commit Ready

Analise o estado real do repositório antes de recomendar ou criar um commit. A mensagem precisa descrever a mudança observada, respeitar as regras locais e ser útil no histórico do projeto.

## Avaliar prontidão

1. Confirme a raiz Git e leia instruções aplicáveis (`AGENTS.md`, `CONTRIBUTING`, guias de contribuição e configuração de commit lint). Inspecione `git status --short`, branch, alterações staged e unstaged, arquivos não rastreados, diff completo e commits recentes relevantes.
2. Determine se o conjunto forma uma unidade coerente e identificável. Separe alterações alheias, misturadas, geradas, sensíveis ou incompletas. Não inclua arquivos só porque estão no diretório de trabalho.
3. Verifique evidências de validação já disponíveis nesta sessão e os gates exigidos pelo projeto. Não afirme que testes, lint ou build passaram sem evidência. Não execute testes por padrão; se um gate exigido estiver pendente, classifique como pendência e peça a validação necessária.
4. Procure riscos que impeçam o commit: conflito ou operação Git em andamento, mudança claramente parcial, segredo ou dado pessoal, arquivo local de configuração, artefato indevido, falha conhecida em gate obrigatório, escopo ambíguo ou convenção de commit incerta.
5. Emita um veredito antes de qualquer commit:
   - **PRONTO**: escopo claro, nenhum bloqueio identificado e gates obrigatórios atendidos ou não aplicáveis.
   - **PRONTO COM RESSALVAS**: pode ser commitado, mas há limitação ou validação opcional pendente que deve ser informada.
   - **AGUARDAR**: bloqueio concreto ou falta de evidência essencial. Explique o que precisa ser resolvido; não crie o commit.

Não trate um diff pequeno como prova de prontidão. Se o repositório tiver um fluxo próprio de release, revisão, ticket ou etapa de trabalho, leve-o em conta e cite a evidência local. Se não houver evidência suficiente para concluir, declare a incerteza.

## Elaborar mensagem

Priorize nesta ordem: convenção explícita do projeto, exemplos recentes e consistentes do histórico, depois uma convenção amplamente usada. Não imponha Conventional Commits quando o projeto usar outro formato.

Na ausência de regra local, use Conventional Commits 1.0.0: `tipo(escopo opcional): descrição`; marque mudança incompatível com `!` e/ou rodapé `BREAKING CHANGE:` quando aplicável. Escolha o tipo pelo efeito principal (`feat`, `fix`, `docs`, `refactor`, `perf`, `test`, `build`, `ci` ou `chore`). Escreva uma descrição específica, curta e no idioma predominante do histórico; use modo imperativo quando natural. Não invente ticket, escopo, impacto, issue ou breaking change. Acrescente corpo ou rodapé apenas quando contexto, motivação, ticket ou breaking change melhorar o registro.

Base de referência: [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/) para estrutura e tipos com efeito de versão; [Git Book — Commit Guidelines](https://git-scm.com/book/en/v2/Distributed-Git-Contributing-to-a-Project) para assunto conciso e corpo explicativo quando necessário. Essas referências cedem às regras do repositório.

## Criar commit

- Só crie commit quando a pessoa pedir para executar o commit e o veredito for **PRONTO** ou **PRONTO COM RESSALVAS**. A análise ou pedido de sugestão de mensagem, por si só, não autoriza commit.
- Antes de executar, mostre o veredito, os arquivos exatos no escopo, ressalvas, a mensagem completa e o comando previsto. Aguarde aprovação explícita dessa proposta.
- Preserve mudanças staged preexistentes. Se nada estiver staged, proponha os caminhos exatos a adicionar e aguarde aprovação explícita para esse escopo; nunca use `git add -A` ou `git add .`.
- Depois de adicionar caminhos aprovados, reveja o staged diff integralmente. Se ele divergir do escopo ou contiver bloqueio, pare e explique. Não commite conteúdo que não foi revisado.
- Execute somente `git commit` com a mensagem aprovada. Não faça push, amend, rebase, reset, clean, cherry-pick ou commit de merge sem pedido e autorização específicos.
- Não adicione trailer `Co-Authored-By` do Codex nem declare coautoria do agente. Preserve a autoria configurada para a pessoa.
- Ao concluir, informe o hash, a mensagem e o resultado de `git status --short`. Se o commit falhar, relate a falha sem repetir a operação automaticamente.

## Formato do relatório

Resuma evidências do escopo, gates verificados e não verificados, riscos ou bloqueios, veredito e mensagem proposta. Diferencie fatos observados de inferências e não exponha o conteúdo de segredos detectados.
