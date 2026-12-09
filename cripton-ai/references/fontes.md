# Fontes de dados

Conferidas em 07/12/2026. Rever a cada 90 dias: limites e termos de APIs sem chave mudam sem aviso.

## Allowlist de hosts

Os scripts recusam qualquer host fora desta lista antes de abrir conexão (`scripts/http_util.py`). A descoberta usa a mesma lista sem o câmbio.

| Host | Uso | Ritmo e limite | Cuidados |
|---|---|---|---|
| `api.coingecko.com` | Universo da descoberta, identidade e mercado no `investigar`, desfechos | 13 s entre chamadas (~5/min por IP); histórico de 365 dias; `/coins/list/new` é pago | Atribuição obrigatória. "Não recomendado para produção". `market_cap` pode vir 0 |
| `api.llama.fi` | Sinal (protocolos, taxas, receita, TVL), hacks | 2 s entre chamadas | Séries revisáveis, não point-in-time. `/raises` e `/emissions` são pagos; `/unlocks` não existe. Termos não lidos |
| `api.dexscreener.com` | Pares, liquidez, idade, vendas, busca, rótulo de promoção paga (`orders/v1` no `investigar` e no estágio `gate` da descoberta) | 300/min; `/orders` 60/min | Licença revogável; proibido revender ou oferecer os dados a terceiros. Perfis, boosts, takeovers e anúncios são 100% pagos |
| `api.gopluslabs.io` | Gate de contrato | 9,5 s entre chamadas; 1 endereço por chamada | Limite vem como HTTP 200 com `code` 4029 e `result` vazio: tratado como `NAO_VERIFICADO`. Termos "Old", podem passar a cobrar |
| `api.honeypot.is` | Simulação de compra e venda (Ethereum, Base, BSC) | 1 s | 404 = `sem_cobertura`; cobriu 0 de 6 microcaps novos testados. Sem Arbitrum |
| `sourcify.dev` | Código verificado, deployer, proxy | 0,5 s | 404 = não verificado |
| `ethereum-rpc.publicnode.com` | Identidade on-chain (Ethereum) | 0,2 s | `eth_call` testado em 07/12/2026 |
| `arb1.arbitrum.io`, `arbitrum-one-rpc.publicnode.com` | Identidade on-chain (Arbitrum) | 0,2 s | Não é archive |
| `mainnet.base.org`, `base-rpc.publicnode.com` | Identidade on-chain (Base) | 0,2 s | |
| `bsc-dataseed.bnbchain.org`, `bsc-rpc.publicnode.com` | Identidade on-chain (BSC) | 0,2 s | |
| `api.frankfurter.dev` | Câmbio USD/BRL datado (BCE) | 0,5 s | Devolve o dia útil anterior quando não há cotação: a ficha guarda a data pedida e a efetiva |

## Comportamento comum dos scripts

- Dois limites seguidos (HTTP 429, `code` 4029 no GoPlus, ou erro JSON-RPC com código -32005 ou -32029 ou mensagem "rate limit") param o host para a run inteira. A mensagem "rate limit" não conta quando o erro é revert com motivo escrito pelo contrato (código 3, ou `data` com o seletor `0x08c379a0`). A exceção à parada por host é a rota `/orders` do DEX Screener: dois limites nela param só essa rota. Depois do primeiro limite o script espera 30 s. O que ficou sem resposta vira `NAO_VERIFICADO`, e a cobertura parcial aparece na saída. O relatório de hosts da descoberta conta os limites JSON-RPC à parte ("limite(s) JSON-RPC").
- Revert de `eth_call` só é reconhecido pelo código 3, ou pela palavra "revert" na mensagem quando o código é -32000, -32015 ou ausente. Erro -32005, -32029 ou -32603 com "revert" no texto não conta como revert.
- Cache em disco por URL e dia, em `data/cache/`. Resposta bruta guardada por sha256 em `data/raw/`, exceto as listas grandes do DefiLlama, das quais só ficam a extração tipada e o sha256.
- Quarentena: só campos tipados de uma allowlist saem dos scripts. Nome e símbolo de token são truncados, limpos de links e marcados "texto do emissor".
- User-Agent genérico (`cripton/0.1`). Nenhum dado do investidor vai em requisição.

## Fora do v0

| Fonte | Motivo |
|---|---|
| GeckoTerminal `new_pools` | Exige polling, que a documentação desaconselha; janela de minutos a horas |
| Hacken, Cyfrin, Sherlock, Snapshot | Volume e ligação ao contrato insuficientes para o v0 |
| Etherscan V2, CoinGecko Demo | Exigem conta e chave |
| Blockscout Arbitrum | 403 com desafio Cloudflare para automação |
| RugCheck | Só Solana, fora do D4 |

Ferramentas de uso manual, sem integração: Token Terminal, Artemis, Tokenomist (desbloqueios), Arkham, Nansen, Dune, Messari.

## Taxas-base disponíveis

| Dado | Fonte | Observação |
|---|---|---|
| ~2.000 tokens comprados ao cruzar US$ 20M (2013–2021): mediana de −78% contra o BTC em 1 ano | jumpcrypto.com/writing/new-markets-efficient-markets/ | Não vale para microcaps abaixo de US$ 20M |
| 53,2% dos tokens listados no GeckoTerminal (jul/2021 a dez/2025) deixaram de negociar | coingecko.com/research/publications/how-many-cryptocurrencies-failed | |
| 24 de 36 protocolos novos do DefiLlama perderam 30% ou mais de TVL em 30 dias; 2 de 36 subiram 50% ou mais | Medição própria, 07/12/2026, n=36 | Mercado em queda; mostrar ao lado de toda lista da descoberta |
| Fração de tokens que chegam a 10x ou 100x | Não encontrada | Por isso 50x e 100x ficam ocultos sem taxa-base com fonte |
