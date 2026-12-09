# ADR-001 — Skill primeiro, plataforma só com motivo medido

- **Estado:** aceito pelo investidor em 07/12/2026 (propostas P1–P10 do handoff v1.3).
- **Contexto:** a v1.1 descrevia uma plataforma com 6 camadas, 37 skills, FastAPI, Postgres, LangGraph, Docker e dashboards, para um único usuário. Uma pessoa não mantém esse escopo, e o valor do projeto está na disciplina de pesquisa, não em infraestrutura.

## Decisão

A Cripton é uma skill pessoal, chamada só por invocação explícita, com:

- `SKILL.md` curto e detalhes em `references/`;
- scripts em Python 3.9 da biblioteca padrão, sem instalar nada;
- armazenamento local em arquivos sob `data/`, ignorado pelo git, com livros só de acréscimo encadeados por sha256;
- fontes gratuitas e sem chave, custo zero;
- instalação apenas no Codex, por symlink em `~/.codex/skills/cripton` (decisão do investidor em 07/12/2026).

## Quando revisitar

A plataforma só volta à mesa se acontecer pelo menos um destes casos:

1. mais de um usuário;
2. necessidade real de dashboard, demonstrada no uso;
3. volume que arquivos locais não aguentem.

Cada item da visão de longo prazo volta individualmente, com motivo medido no uso do v0.

## Consequências

- Não há monitoramento nem alerta: a skill só age quando chamada. Coortes e desfechos dependem de invocação manual ou de um agendamento que rode só scripts (D8, pendente).
- Um livro local não prova data perante terceiros. Âncora externa de tempo fica para a v1, se o investidor quiser.
- Na semana 8 de uso há revisão de continuar ou encerrar: encerrar se as fichas não mudaram nenhuma decisão ou se as revisões não estão sendo feitas.
