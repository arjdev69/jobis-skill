# Ficha de investigação

A ficha registra o que se sabe sobre um ativo, de onde veio cada dado, o que falta e o que faria a tese cair. Ela não é recomendação. "Sem tese" e "não investigável" são resultados normais.

Tudo fica em `data/fichas/<ficha_id>/`, com `ficha_id = AAAAMMDDTHHMMSSZ-<rede>-<8 primeiros hex do endereço>`:

| Arquivo | Quem escreve |
|---|---|
| `snapshot.json` | `snapshot.py coletar` |
| `cenarios.json` | `cenarios.py calcular` |
| `ficha.json`, `ficha.md` | `ficha.py` (o Markdown é refeito a cada alteração) |
| `contestar_input.json` | `contestar.py preparar` |
| `congelada.json` | `ledger.py registrar` |

## Fluxo

1. `ficha.py config --ordem-usd X --limite-perda-pct Y [--espera-horas 24] [--taxa-pct 0.3] [--spread-pct 0.2]`. D5 é do investidor; sem ele, `ficha.py iniciar` sai com código 4.
2. `snapshot.py coletar <asset_key> --ficha-id <id> --origem "<de onde veio a ideia>"`. Identidade não confirmada em 2 fontes (alias divergente entre RPC e CoinGecko em endereço, símbolo ou casas decimais; endereço sem código; contrato fora do CoinGecko) sai com código 1 e "nenhuma ficha": não grava `snapshot.json`, não abre ficha e não acrescenta nada ao livro. Esse resultado não é registrado como ficha `não investigável`; a investigação termina aí. O símbolo é comparado pela chave do texto original (`symbol_chave`), não pelo texto filtrado: dois símbolos que a quarentena reduz ao mesmo "link removido" (`evil.com` e `USD.AI`) divergem, e a mensagem avisa que diferem no texto original. Símbolo igual nas duas fontes, mesmo com domínio, confirma a identidade. RPC ou CoinGecko indisponível sai com código 3 (rodar de novo), inclusive com todas as RPCs redirecionadas para host fora da allowlist do comando (G3h): a coleta para na identidade, antes do gate, e a mensagem não cita a allowlist. Protocolo ilegível ou com regra do gate fora do único valor suportado (M1–M4, M1b, M4b a M4g, G4b, P1; ver `references/descoberta.md`, "Configuração conferida na partida") sai com código 2 antes de qualquer chamada de rede, sem `snapshot.json`.
3. `cenarios.py calcular --ficha <id>` (exige `snapshot.json` e D5; sem D5, código 4). Rodado antes do passo 4, entra na ficha no `iniciar`; rodado ou refeito depois, carregue com `ficha.py cenarios <id>` antes da tese (sem `cenarios.json`, código 2). Status `tese` exige cenários carregados (ordem simulada e slippage).
4. `ficha.py iniciar <id> [--modelo M]`.
5. `ficha.py fonte <id> --url U --tipo primaria|secundaria --observed-at AAAA-MM-DDTHH:MM:SSZ --resumo "..."` (no máximo 6 fontes). Auditoria entra por `ficha.py fonte <id> --tipo auditoria --contrato <0x + 40 hex | commit de 7 a 40 hex> --url U --observed-at ... --resumo "..."`, só no domínio de um auditor da lista do investidor (ver "Auditoria no domínio do auditor").
6. `contestar.py preparar <id>`; um subagente com contexto separado lê só `contestar_input.json` e devolve `{"objecoes": [{"texto", "evidence_id"}], "modelo"}`; `contestar.py gravar <id> resposta.json`.
7. `ficha.py tese <id> tese.md` (só depois da contratese; horário estritamente posterior).
8. `ficha.py definir <id> <campo> arquivo.json` para os campos narrativos.
9. `ficha.py status <id> tese | "sem tese" | "não investigável"`.
10. `ficha.py render <id>` e `validar_ficha.py <id>`.
11. `ficha.py decisao <id> --decisao "..." --motivo "..." --confianca baixa|media|alta [--p 0..1]`, só com as palavras do investidor e depois do período de espera.
12. `ledger.py registrar <id>`.
13. Na data de revisão: `revisar.py pendentes`, novo snapshot, `revisar.py checar <id> <id_do_snapshot_novo>`, `revisar.py registrar <id> --snapshot-novo <id_do_snapshot_novo> --desfecho ... --decisao-tomada ...`. Antes da data, só com `--antecipada` (ver "Livro de teses").

`ficha.py ver <id>` mostra um resumo e o próximo passo. Depois do registro, `ver` e `render` leem `congelada.json`; se `ficha.json` divergir dela, avisam para rodar `ledger.py verify` e saem com código 1. Para ficha registrada, `ver` mostra a data de revisão efetiva do livro (com as correções de `ledger.py corrigir`, a mesma que `revisar.py pendentes` e `ledger.py list-due` usam) e, como próximo passo, a revisão e `ledger.py corrigir`, nunca `ledger.py registrar`. Para ficha ainda não registrada e barrada pelo gate (item (a) dentro de `gate`, ou item (n) da validação), o próximo passo é coletar um snapshot novo e abrir outra ficha (F11).

## Valores rastreáveis

Todo número vem como `{"valor", "source_url", "observed_at"}`. Dado ausente vem como `sem_dado`: `{"valor": null, "estado": "sem_dado", "motivo", ...}`. Nunca vira zero. Ao montar a ficha, um campo nulo ou um número sem fonte no snapshot vira `sem_dado` com o motivo.

Números que não são dado observado ficam fora dessa regra: `horizonte_meses`, as contagens de `cobertura`, `gate.chamadas`, o `limiar` das invalidações e os metadados de falha das etapas do gate (F6), que descrevem a execução e não o ativo. Esses metadados valem só no caminho exato, nunca como prefixo: `gate.etapas.G3.brutos.orcamento_goplus_antes` (saldo do orçamento GoPlus antes da chamada), `gate.etapas.G3.brutos.code_do_cache_descartado` (G3e), `erro_http.status` nos brutos do G3, do G4 e do G5 (`gate.etapas.<etapa>.brutos.erro_http.status`) e, em cada item de `gate.etapas.G0.brutos.erro_rpc`, `erro_http.status` e `codigo` (código de erro JSON-RPC). O mesmo nome de campo em outro caminho, e qualquer outro número de uma etapa que falhou sem resposta, inclusive dado do ativo, continuam exigindo `source_url` e `observed_at`. Assim, a ficha com o G3 ou o G4 sem resposta (recusa ou redirecionamento pela allowlist, erro HTTP, timeout, limite seguido ou redirecionamento com destino inválido, G3j) passa no item (a) da validação e entra no livro com o status que as regras de status permitem (por exemplo `não investigável`, ou `sem tese` com explicação registrada para `NV_HOST_NAO_PERMITIDO`). Os dados do ativo que uma etapa guarda vindos de outra fonte levam a fonte de origem (F7 e F8): `gate.etapas.G0.brutos.decimais_coingecko` é valor rastreável com a URL e o `observed_at` do CoinGecko da identidade, e `gate.etapas.G5.brutos.is_open_source_goplus` é valor rastreável com a URL e o `observed_at` da resposta do GoPlus (nulo quando o GoPlus não devolveu o campo: sem resposta, com code diferente de 1, sem o endereço ou sem o campo; ausente quando o Sourcify verificou o código). Com a consulta de pares do DEX Screener sem resposta, `gate.etapas.G1.brutos.n_pares` fica `sem_dado` com o motivo `consulta de pares sem resposta`, no lugar de um 0 que ninguém observou, e o G1 continua `NV_LIQUIDEZ` (F9); com resposta fora do formato (HTML ou objeto no lugar da lista de pares), o motivo é `consulta de pares com resposta fora do formato`. Assim, a ficha com o G0, o G1 ou o G5 sem resposta também passa no item (a): com o Sourcify sem resposta e o GoPlus provando código aberto, o G5 fica `ok` e, sem pendência em outra etapa, o gate é APROVADO e a ficha entra no livro com o status que as regras permitem. Ficha barrada pelo gate, com o item (a) dentro de `gate` ou com o item (n), fica fora do livro e não se conserta editando `ficha.json`: colete um snapshot novo e abra outra ficha (F11). Na tabela do gate do `ficha.md`, valor rastreável aparece só pelo valor, e a fonte dele fica no `ficha.json`. Valores do investidor (D5, `p`) usam `source_url` começando com `investidor:`. Os cenários entram embrulhados com `source_url = arquivo:fichas/<id>/cenarios.json`.

## Campos

| Campo | Conteúdo |
|---|---|
| `identidade` | `asset_key`, nome e símbolo (texto do emissor; na exibição, o que parece instrução vira `[omitido: parece instrução]` e o que parece link ou domínio vira `link removido` no modo estrito, que pega também TLD aberto como `GRT.network`; o modo não estrito, gravado, já reduz TLD comum como `USD.AI` e `ether.fi`), `confirmada`, fontes da confirmação (RPC e CoinGecko, cada uma com `symbol_chave`), homônimos, divergências. A confirmação da identidade compara `symbol_chave`, a chave do texto original, nunca o texto filtrado |
| `origem_ideia` | De onde veio o ativo (amigo, X, notícia, `descobrir:<run_id>:<posição>`), nas palavras do investidor |
| `snapshot` | `as_of`, `mercado` (preço, market cap, FDV, ofertas, volume, liquidez soma e do maior par, idade, promoção paga), maior par, fontes com sha256. O id do maior par fica inteiro em `ficha.json`, inclusive o id de pool v4 (`0x` + 64 hex); o `ficha.md` mostra esse id encurtado |
| `onde_negociavel` | Exchanges brasileiras, estrangeiras, ou só DEX |
| `mecanismo_valor` | Como o token captura valor, se captura, com `evidence_id`. Obrigatório para status `tese` |
| `gate` | Veredito, vetos, não verificados, rótulos, valores brutos por etapa com fonte e data. Rótulo fixo "sinal, não prova" |
| `explicacoes_gate` | `{código: texto}` ou `{código: {"texto", "evidence_id"}}` para flags que pedem explicação. `NV_SOURCIFY` só aceita a segunda forma, citando uma evidência `fonte_primaria` |
| `contratese`, `contratese_em` | Objeções com `evidence_id`, modelo e hash da entrada usada |
| `tese`, `tese_em` | Texto da tese; `tese_em` > `contratese_em` |
| `catalisadores` | `[{texto, data, evidence_id}]`. Status `tese` exige ao menos um com data válida `AAAA-MM-DD` |
| `cenarios` | Saída de `cenarios.py`: ordem simulada, slippage, câmbio com data pedida e efetiva, linhas 2x/5x/10x; 50x e 100x só com taxa-base com fonte. A ficha mostra o preço unitário em USD e, quando preço e câmbio rastreáveis estiverem disponíveis, o equivalente convertido em BRL com fontes e datas. |
| `riscos`, `lacunas` | Status `tese` exige ao menos um risco. Lacunas automáticas (campos sem dado, cenários ausentes, wash trading sem fonte gratuita) somadas às da investigação |
| `invalidacoes` | `[(métrica, operador, limiar, prazo)]` |
| `regra_realizacao` | Padrão: reavaliar com snapshot novo, sem reancorar num múltiplo maior |
| `rubrica`, `cobertura` | Ver abaixo |
| `evento_alvo`, `moeda_referencia`, `horizonte_meses`, `data_revisao` | Retorno ≥ +100% contra o BTC em 12 meses, líquido de custos; BTC; 12; revisão padrão em 90 dias |
| `impacto_fiscal` | Sempre "não calculado" |
| `d5` | Cópia de `investidor.json` no momento de `iniciar` |
| `decisao_investidor`, `p` | Só o investidor preenche |
| `status` | `rascunho`, `tese`, `sem tese` ou `não investigável` |
| `versao_metodologia`, `modelo`, `criada_em`, `evidencias` | Metadados e evidências `E1`, `E2`, ... |

## Evidências

`E1` é o snapshot e `E2` é o gate, criadas por `iniciar`. As demais vêm de `ficha.py fonte`, com tipo `fonte_primaria` (documentação do projeto, contrato, página de código verificado no explorer) ou `fonte_secundaria` (notícia, fórum, agregador). Auditoria só entra por `--tipo auditoria` e fica gravada como `fonte_primaria` com `categoria: auditoria`; os tipos continuam sendo só `snapshot`, `gate`, `fonte_primaria` e `fonte_secundaria`. O resumo passa por `quarentena.procurar_segredos`, como todo texto do usuário (tese, contratese e o `modelo` dela, campos de `definir`, origem da ideia, `ficha.py iniciar --origem` e `--modelo`, `ledger.py corrigir`, inclusive `modelo`, `revisar.py registrar`, `snapshot.py resolver`, `snapshot.py coletar` com `asset_key` e `--origem`, `cenarios.py calcular --fonte-oferta` e `--taxas-base`, e `descobrir.py --modelo`): se houver seed phrase, chave privada em hexadecimal, xprv ou WIF, o comando para com código 1, não repete o segredo, não grava nada (nem arquivo, nem linha no livro) e pede para revogar ou rotacionar a chave. A checagem roda no texto bruto e na versão limpa que seria gravada, então chave partida por caractere invisível ou por pontuação que a limpeza remove também é recusada. Não há censura parcial. URL com sequência de 64 hex é recusada do mesmo jeito, salvo hash de transação no formato `/tx/0x…`.

## Auditoria no domínio do auditor

Um PDF de auditoria hospedado pelo próprio projeto não prova nada sobre o auditor. Por isso a auditoria só vale como fonte quando a URL está no domínio de um auditor escolhido pelo investidor.

- Lista de auditores: `ficha.py auditores adicionar <dominio>`, `ficha.py auditores remover <dominio>` e `ficha.py auditores listar`. Ela começa vazia e só o investidor escolhe os domínios. Fica em `data/config/auditores.jsonl` (na pasta de dados, nunca no repositório), só de acréscimo, com a mesma cadeia SHA-256 do livro. A versão da lista é o hash do último registro. Domínio repetido ao adicionar, ou ausente ao remover, sai com código 2 sem gravar nada.
- O domínio passa pelas mesmas checagens dos outros textos do investidor: segredo ou texto que parece instrução saem com código 1, sem repetir o texto e sem gravar nada. Formato: só o nome do host (`auditor-exemplo.org`), sem esquema, caminho, porta ou `@`; caixa e ponto final são normalizados. Formato inválido sai com código 2.
- `ficha.py fonte <id> --tipo auditoria --contrato <c> --url U ...`:
  - lista vazia: código 4 (falta decisão do investidor), com a instrução de como adicionar;
  - host da URL igual a um domínio da lista ou subdomínio dele (`relatorios.auditor-exemplo.org` vale para `auditor-exemplo.org`; `auditor-exemplo.org.outro.net` e `falso-auditor-exemplo.org` não): caso contrário, código 1;
  - URL com userinfo (qualquer `@` antes do host) é recusada (código 2);
  - `--contrato` obrigatório: endereço `0x` com 40 hex ou hash de commit com 7 a 40 hex, gravado em minúsculas (fora disso, código 2; `--contrato` com outro tipo, código 2). Segredo ou instrução no contrato, na URL ou no resumo: código 1, nada gravado;
  - endereço em `--contrato` tem de ser o do `asset_key` da ficha ou uma implementação registrada no gate (`G3.brutos.proxy.implementacao` ou `G5.brutos.implementacoes`); outro endereço sai com código 1, sem gravar. Commit não é conferido pelo script: o agente confere contra o código implantado antes de registrar;
  - a evidência guarda `contrato`, `contrato_tipo` (`endereco` ou `commit`), `dominio_auditor`, `lista_auditores_seq` e `lista_auditores_hash` (a versão da lista no momento do registro). Remover o domínio depois não muda evidências já registradas.
- `validar_ficha.py` confere cada auditoria: tipo `fonte_primaria`, contrato no formato (e, se for endereço, o do ativo ou de uma implementação registrada no gate), URL no domínio gravado e sem userinfo, versão existente na lista (hash e seq) e domínio presente na lista naquela versão.

## Campos definíveis (`ficha.py definir`)

Lista fechada. `tese`, `contratese`, `decisao_investidor`, `p`, `status` e números do snapshot são recusados (código 2).

| Campo | JSON |
|---|---|
| `mecanismo_valor` | `{"texto": "...", "evidence_id": "E3"}` |
| `catalisadores` | `[{"texto": "...", "data": "2027-02-01", "evidence_id": "E3"}]` (`evidence_id` obrigatório) |
| `riscos` | `["...", {"texto": "...", "evidence_id": "E4"}]` |
| `lacunas` | `["..."]` (substitui só as lacunas da investigação) |
| `invalidacoes` | `[{"metrica": "liquidez_soma_usd", "operador": "<", "limiar": 100000, "prazo": "2027-06-01"}]` |
| `regra_realizacao` | `"..."` |
| `rubrica` | `{"liquidez": {"nivel": "fraco", "motivo": "...", "evidence_id": "E1"}}` (atualiza só as dimensões enviadas) |
| `data_revisao` | `"2027-03-01"` |
| `explicacoes_gate` | `{"requer_explicacao:mint_com_owner": "..."}` ou `{"NV_SOURCIFY": {"texto": "...", "evidence_id": "E3"}}` (o código precisa aparecer no gate; `evidence_id`, quando vier, precisa existir) |
| `origem_ideia` | `"..."` |
| `modelo` | `"..."` |

Textos com o vocabulário proibido fora de citações são recusados (código 1). Para registrar o que alguém escreveu, use aspas: “...”.

## Condições de invalidação

Formato `(métrica, operador, limiar, prazo)`:

- Métricas: `preco_usd`, `market_cap_usd`, `fdv_usd`, `liquidez_soma_usd`, `liquidez_maior_par_usd`, `volume_24h_usd`.
- Operadores: `<`, `<=`, `>`, `>=`.
- Prazo: `AAAA-MM-DD`, não pode ter passado.

Leitura: a tese cai se, numa checagem feita até o prazo, a métrica satisfizer a condição. Escreva condições que são falsas hoje; `definir` avisa quando uma já é verdadeira no snapshot atual. `revisar.py checar` devolve, por condição, `disparada`, `não disparada`, `sem dado` (métrica ausente no snapshot novo; nunca conta como disparada nem como não disparada) ou `prazo vencido`.

## Rubrica e cobertura

Rubrica ordinal, sem pesos e sem nota: fundamentos, tokenomics, crescimento, catalisadores, adoção, liquidez, segurança, atenção. Cada dimensão recebe `forte`, `neutro`, `fraco` ou `sem dado`, com uma linha de motivo. Nível diferente de `sem dado` exige `evidence_id`.

Cobertura: "X de N campos obrigatórios com fonte primária", com N = 22:

- identidade (fonte primária = confirmação on-chain por RPC);
- 10 números do snapshot (preço, market cap, FDV, oferta circulante, total e máxima, volume 24h, liquidez soma, liquidez do maior par, idade);
- gate (veredito `APROVADO` ou `VETO`; `NAO_VERIFICADO` conta como sem dado);
- mecanismo de valor, catalisadores e as 8 dimensões da rubrica, conforme o tipo da evidência citada (`snapshot`, `gate` e `fonte_primaria` contam como primária; `fonte_secundaria` não).

Campo sem dado conta em N, não em X, e aparece nas lacunas.

## Regras de status

- `tese` exige: identidade confirmada em 2 fontes; liquidez verificada (soma e maior par com fonte); pelo menos uma evidência `fonte_primaria`; gate sem `VETO`; nenhum código do gate sem explicação; contratese e tese gravadas, nessa ordem; pelo menos uma condição de invalidação; cenários carregados com ordem simulada e slippage; conteúdo mínimo: `mecanismo_valor` com texto, ao menos um item em `riscos` e ao menos um item em `catalisadores` com data válida `AAAA-MM-DD`. Faltando algo, `ficha.py status <id> tese` sai com código 1, lista o que falta e a ficha continua em rascunho. Gate `NAO_VERIFICADO` em `NV_IDENTIDADE`, `NV_LIQUIDEZ`, `NV_VENDABILIDADE`, `NV_HOST_NAO_PERMITIDO` ou gate ausente não se resolve com explicação. Para esses códigos, `ficha.py definir <id> explicacoes_gate` ainda aceita um texto, mas ele só tira a flag pendente: a ficha pode fechar como `sem tese`, nunca como `tese`.
- Os `NAO_VERIFICADO` explicáveis formam uma lista fechada, registrada também no protocolo (`ficha.nv_explicaveis`): `NV_GOPLUS_CAMPOS_NULOS` e `NV_HONEYPOT_HEURISTICA`, explicáveis em texto livre, e `NV_SOURCIFY` quando o Sourcify respondeu (status 404 sem erro, ou status 200 com corpo objeto que traga a lista de implementações). Qualquer outro código NV, inclusive um que a lista não conheça (por exemplo `NV_GOPLUS_LIMITE`, `NV_GOPLUS_CODIGO`, `NV_GOPLUS_SEM_ENDERECO`, `NV_GOPLUS_ORCAMENTO`, `NV_HOST_PARADO`, `NV_ERRO_REDE`, `NV_ERRO_INTERNO` ou `NV_SOURCIFY` sem resposta válida), não se resolve com explicação e bloqueia a tese. Colete um snapshot novo e abra outra ficha. `NV_HOST_NAO_PERMITIDO` (G3f: GoPlus ou Honeypot.is fora da allowlist do comando; G3h: redirecionamento de um deles para host fora dela) também não se resolve com explicação: é erro de configuração, não falha de rede. Corrija a allowlist, colete um snapshot novo e abra outra ficha, sem pedir explicação ao investidor. Na G3h, o host de destino do redirecionamento fica inteiro em `erro_http.host_destino` do G3 ou do G4 no `snapshot.json`, que é onde conferi-lo, quando é um nome de host válido ou um IP literal sem cara de instrução nem de segredo (senão fica `host inválido`; ver `references/descoberta.md`); na cópia do gate na ficha, a quarentena troca o host que parece domínio (por exemplo `redirecionado.example.com`) por `link removido`, no `host_destino` e no `detalhe`. Sem explicação registrada para ele, `ficha.py status`, com `tese` ou `sem tese`, deixa a ficha em `não investigável` (código 1) e mostra essa orientação entre os motivos, no lugar da dica de registrar explicação; a orientação fica também em `status_motivo`, que aparece no `ficha.md`. Com uma explicação registrada (item anterior), `status tese` sai com código 1 e traz a mesma orientação entre as faltas, `status sem tese` é aceito e `não investigável` continua disponível.
- Desde 08/12/2026, `NV_GOPLUS_CAMPOS_NULOS` também cobre `cannot_sell_all` ausente sem simulação de venda bem-sucedida no Honeypot.is (M3) e LP v2 não avaliado com um par v2 como o maior, ou sem como saber se é (M4): com posição NFT, entradas fungíveis queimadas ou travadas somando menos que `gate.lp_fungivel_cobertura_min_pct` (ou soma desconhecida; M4b e M4c) ou todas as entradas fungíveis somando mais de 100 mais `gate.lp_lista_tolerancia_pct` (M4g); sem NFT, lista do GoPlus que não passa no teste de consistência do top N contra `lp_holder_count` (M4d), que tem menos entradas que `gate.lp_holders_top_n` com holders de LP fora dela (M4e) ou que soma mais de 100 mais `gate.lp_lista_tolerancia_pct` (M4f). Na cópia do gate na ficha, cada texto é cortado em 160 caracteres, e o `motivo` longo de `lp_v2_sem_avaliacao` perde o fim; o motivo inteiro fica no `snapshot.json`, e `lista_curta`, `soma_acima_do_maximo` e os demais campos de `lp_v2_cobertura_fungivel` dizem qual regra valeu. Continua explicável (F1). Par sem versão reconhecida, material e com razão alta vira `NV_LIQUIDEZ` (M2), assim como pares sem versão com razão alta que somam a fração material (M1b); `NV_LIQUIDEZ` não se explica, e pares v2 inflados que somam a fração material vetam `G_LIQ_INFLADA`. Os rótulos `par_inflado_fora_da_soma`, `razao_alta_sem_versao`, `cannot_sell_all_sem_dado_goplus` e `lp_v2_sem_avaliacao` aparecem entre os rótulos do gate; as regras estão em `references/descoberta.md`, "Regras do gate decididas em 08/12/2026". O `nv_transitorios` do gate (G3c e G3e) só serve à reavaliação do `descobrir`: na ficha, o que se explica continua decidido pelo código NV e por `ficha.nv_explicaveis`.
- `NV_HONEYPOT_HEURISTICA` (G4b) aparece quando o Honeypot.is marca `isHoneypot` mas a simulação de compra e venda passou com as três taxas no limite: a marca vem só da análise de holders. Explica-se em texto livre, citando o que os brutos `honeypot_heuristica` do G4 mostram (motivo, `flags`, fração de falhas e taxas simuladas). Esses textos vêm do Honeypot.is e não são confiáveis: na cópia do gate da ficha e no `--json` do snapshot, motivo ou flag que pareça instrução aparece como "[omitido: parece instrução]", e a explicação diz que o texto foi omitido e se apoia nos números (fração de falhas e taxas). Simulação que falhou, ou taxa ausente ou acima do limite, continua veto `G_HONEYPOT_SIMULADO`, e gate com veto não chega a `tese`.
- `NV_SOURCIFY` (código não verificado em nenhuma fonte) só se explica citando o `evidence_id` de uma evidência `fonte_primaria` já registrada na ficha (por exemplo a página de código verificado no explorer, ou uma auditoria registrada por `--tipo auditoria`); `E1` (snapshot) e `E2` (gate) não servem (protocolo: `ficha.nv_sourcify_exige_evidencia = "fonte_primaria"`). Texto livre, citação de snapshot, gate, `fonte_secundaria` ou evidência inexistente: `definir` sai com código 1 e não grava nada. Sem essa citação, a flag continua pendente.
- Flag crítica sem explicação (veto, `requer_explicacao` ou não verificado sem texto em `explicacoes_gate`, ou `NV_SOURCIFY` sem a citação acima) força `não investigável`, mesmo que o pedido seja `tese` ou `sem tese` (código 1).
- `ficha.py status`, `ficha.py definir <id> explicacoes_gate`, `validar_ficha.py` e `ledger.py registrar` conferem o bloco `ficha` do protocolo: `nv_explicaveis` diferente da lista do código, ou `nv_sourcify_exige_evidencia` ausente ou diferente de `fonte_primaria` (o único valor suportado), é erro de configuração (código 2; `ValueError` em `ficha.conferir_protocolo_da_ficha`).
- `não investigável` é sempre aceito.
- O status não muda depois da decisão do investidor; a tese não muda depois do status.

## Decisão do investidor

Só o investidor decide. O agente roda `ficha.py decisao` apenas com o que o investidor disse, depois do período de espera de D5 (padrão 24 h, contado a partir do status final). `p` é a probabilidade subjetiva do investidor para o evento-alvo, entre 0 e 1, pontuada depois por Brier. O texto da decisão fica citado na ficha e não é repetido na saída.

## Validação (`validar_ficha.py <id>` ou `--todas`)

- (a) todo número tem `source_url` e `observed_at`, ou é `sem_dado`; ficam fora só os números listados em "Valores rastreáveis", e os metadados de falha do gate (F6) valem só no caminho exato, nunca como prefixo: o mesmo nome de campo em outro caminho, ou um dado do ativo na mesma etapa, continua recusado;
- (b) campos obrigatórios presentes;
- (c) vocabulário proibido fora de citações: zero em `ficha.json` e `ficha.md` (texto do emissor, origem da ideia e decisão do investidor ficam citados);
- (d) 50x e 100x só com taxa-base com fonte e disponível até o `as_of`; ordem e slippage presentes; status `tese` sem cenários falha;
- (e) D5 presente;
- (f) `contratese_em` < `tese_em`;
- (g) `impacto_fiscal` = "não calculado";
- (h) regras de status, inclusive o conteúdo mínimo da tese (mecanismo de valor, um risco e um catalisador com data);
- (i) nenhum segredo (código 1). Sequência `0x` + 64 hex em texto do usuário é acusada; o id de par vindo da API nas chaves `endereco_par` e `par` (40 ou 64 hex) não é;
- (j) BRL só com câmbio que traga data pedida e data efetiva;
- (k) nenhum campo proibido pela quarentena;
- (l) toda referência a `evidence_id` existe, inclusive a de `explicacoes_gate`; explicação de `NV_SOURCIFY` cita uma evidência `fonte_primaria` (qualquer que seja o status); evidência com `categoria` só existe como `fonte_primaria` com `categoria: auditoria` e passa nas checagens da seção "Auditoria no domínio do auditor";
- (m) `ficha.md` presente, atualizada (hash do conteúdo no rodapé) e com os rótulos "texto do emissor", "sinal, não prova" e "impacto fiscal: não calculado". Numa ficha registrada cujo `ficha.json` diverge da `congelada.json`, a mensagem manda rodar `ledger.py verify`: `ficha.py render` não resolve;
- (n) numa ficha ainda não registrada, o gate da ficha é igual à cópia do gate do `snapshot.json` da pasta da ficha, refeita com o código atual, e o `snapshot.json` confere com o `arquivo_sha256` gravado na ficha; `snapshot.json` ausente ou ilegível também falha (F10). Ficha registrada não é reconferida: a integridade dela vem da `congelada.json` e da cadeia do livro. A checagem pega a edição à mão do gate de `ficha.json` ou só do `snapshot.json`, mas não prova integridade: editar o `snapshot.json` e o hash gravado, ou rodar `ficha.py iniciar` de novo sobre um snapshot editado, passa. Como a cópia é refeita com o código e o Python atuais, uma ficha iniciada com outra versão da quarentena ou do Python pode falhar no (n); o caminho também é coletar um snapshot novo e abrir outra ficha.

Nos itens (a), (c) e (i), o caminho de cada valor é estrutural (F12): a chave de um objeto que começa com `[` é chave, não índice de lista, e aparece na mensagem depois de um ponto (`sha256.[k]`). Assim, `{"sha256": {"[k]": ...}}` não herda a dispensa de campo de hash, e um segredo nele é acusado.

## Livro de teses (`ledger.py`)

- `registrar <id>`: exige validação ok e status final; com status `tese`, exige `p` e decisão (código 4). Grava a cópia de `ficha.json` num temporário, acrescenta a entrada em `data/ledger.jsonl` com cadeia SHA-256 e só então cria `congelada.json`. `sem tese` e `não investigável` também entram, inclusive com uma etapa do gate sem resposta (F6 a F9, ver "Valores rastreáveis"). Quando a recusa vem de ficha barrada pelo gate (item (a) dentro de `gate`, ou item (n)), a mensagem do `ledger.py registrar` e a saída do `validar_ficha.py` acrescentam a orientação: a ficha fica fora do livro, não se edita `ficha.json`, e o caminho é coletar um snapshot novo (`snapshot.py coletar <asset_key>`) e abrir outra ficha (F11). Depois disso a ficha não muda (código 5). Se o registro for interrompido depois do acréscimo, ou se houver `congelada.json` sem entrada e igual a `ficha.json`, rodar `registrar` de novo conclui o congelamento; com `ficha.json` diferente, recusa (código 1).
- `verify`: confere cadeia, cabeça, sha256 de cada `congelada.json` e de cada `ficha.json` registrada, `congelada.json` sem entrada no livro, ordem contratese/tese e referências de correções e revisões. Um byte alterado faz falhar, inclusive quando quebra o JSON.
- `list-due [--data AAAA-MM-DD]`: fichas com revisão vencida e sem revisão agendada registrada depois da última data definida. Revisão antecipada não conta: a ficha continua na fila (igual em `revisar.py pendentes`), e a linha dela avisa "revisão antecipada já registrada (seq N), não conta como a agendada".
- `list-due`, `corrigir`, `registrar` e `revisar.py` conferem a cadeia antes de ler o livro: livro corrompido sai com código 1, sem listar nem registrar nada. Cabeça ou linha com JSON válido que não é objeto conta como corrupção.
- `corrigir <id> arquivo.json` com `{"motivo": "...", "campos": {...}}`: acrescenta uma entrada nova de correção que referencia a original; nada é editado. Só vale para ficha já registrada no livro (fora dele, código 2). Segredo ou vocabulário proibido no texto: código 1, nada gravado. Corrigíveis: `data_revisao`, `invalidacoes`, `origem_ideia`, `modelo`, `nota`. `p`, `status`, decisão, dados de mercado em t e definições da metodologia não são corrigíveis; se a visão mudou, abra uma ficha nova.
- `revisar.py registrar <id> --snapshot-novo <id> --desfecho ... --decisao-tomada ... [--retorno-vs-btc 0.25] [--antecipada]`: acrescenta a revisão. Retorno não informado fica `sem_dado`.
  - Toda revisão exige snapshot novo: sem `--snapshot-novo`, código 2 e nada registrado. Na revisão agendada (sem `--antecipada`), o `as_of` do snapshot novo também precisa ser da `data_revisao` efetiva ou de depois dela; snapshot mais antigo sai com código 2 e a ficha continua na fila.
  - Antes da `data_revisao` efetiva da ficha (data UTC de hoje menor que ela, já contando correções), sai com código 5 e não registra nada. Com `--antecipada`, registra e marca `antecipada: true` no livro; a ficha continua em `list-due` e `revisar.py pendentes` até uma revisão na data ou depois dela. `--antecipada` na data ou depois dela sai com código 2.
  - Revisões antigas, sem a marca, contam como agendadas; marca diferente de `false` conta como antecipada.
- `revisar.py checar` e `--snapshot-novo` só aceitam snapshot de outra `ficha_id`, do mesmo ativo, ainda não usado em outra revisão e com `as_of` posterior ao registro da tese e à última revisão registrada da ficha (código 2).

Limite declarado: a cadeia de hash detecta edição, mas não prova a data. Âncora externa de tempo fica para a v1.

## Códigos de saída

| Código | Significado |
|---|---|
| 0 | ok |
| 1 | falha de validação (vocabulário, segredo, texto que parece instrução, requisito de status, evidência inexistente, `NV_SOURCIFY` sem fonte primária, auditoria fora da lista de auditores, livro ou lista de auditores corrompidos) |
| 2 | entrada inválida (campo fora da lista, formato, ficha inexistente, snapshot novo ausente ou antigo) ou configuração do protocolo diferente da suportada |
| 4 | falta decisão do investidor (D5 ausente; `p` ou decisão ausentes no registro de uma tese; lista de auditores vazia) |
| 5 | ordem violada (tese antes da contratese, contratese depois da tese, decisão antes do status ou do período de espera, ficha já registrada, revisão antes da data sem `--antecipada`) |
