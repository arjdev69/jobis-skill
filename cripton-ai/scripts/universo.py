from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from comum import (
    REDE_POR_PLATAFORMA_COINGECKO,
    REDES,
    agora_utc,
    asset_key,
    caminho_dados,
    de_epoch,
    eh_sem_dado,
    garantir_em_dados,
    gravar_json,
    json_canonico,
    ler_json,
    normalizar_endereco,
    numero,
    para_datetime,
    sem_dado,
    sha256_texto,
    substituir_atomicamente,
    valor,
)
from fundamentos import estado_do_token
from http_util import ErroHttp, HostParado, montar_url, nome_sem_distinguir_erro_http
from linguagem import ocorrencias_proibidas
from mercado import extrair_par, resumo_mercado
from protocolo import carregar
from quarentena import chave_do_campo, extrair

URL_MARKETS = "https://api.coingecko.com/api/v3/coins/markets"
URL_COINS_LIST = "https://api.coingecko.com/api/v3/coins/list?include_platform=true"
URL_CATEGORIAS_LISTA = "https://api.coingecko.com/api/v3/coins/categories/list"
URL_DEX_TOKENS = "https://api.dexscreener.com/tokens/v1/{chain}/{enderecos}"
URL_DEX_TOKEN_PAIRS = "https://api.dexscreener.com/token-pairs/v1/{chain}/{endereco}"

FRASE_UNIVERSO = (
    "U(t) = tokens listados no CoinGecko, com contrato em Ethereum/Arbitrum/Base/BSC, capitalização de "
    "US$ 1M a 100M, 30 dias ou mais de DEX e liquidez mínima. Não é o mercado cripto inteiro."
)

FRACAO_FRONTEIRA = 0.2
DEFINICAO_TODOS_OS_PARES = "todos_os_pares"
ROTULO_PARES_PARCIAIS = "pares_parciais_tokens_v1"
SEGUNDOS_POR_DIA = 86400.0
ARQUIVO_COINS_LIST = ("descoberta", "semanal", "coins_list.json")
ARQUIVO_CATEGORIAS = ("descoberta", "semanal", "categorias.json")
VERSAO_CACHE_SEMANAL = 1

CAMPOS_MOEDA = {
    "id": "texto_tipado",
    "symbol": "emissor",
    "name": "emissor",
    "current_price": "numero",
    "market_cap": "numero",
    "fully_diluted_valuation": "numero",
    "total_volume": "numero",
    "circulating_supply": "numero",
    "total_supply": "numero",
    "max_supply": "numero",
    "last_updated": "texto_tipado",
}

_REGEX_GECKO_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")
_REGEX_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,99}$")


def gecko_id_valido(gecko_id: Any) -> bool:
    return isinstance(gecko_id, str) and bool(_REGEX_GECKO_ID.match(gecko_id))


def numero_v(registro: Any) -> Optional[float]:
    if isinstance(registro, dict):
        if eh_sem_dado(registro):
            return None
        return numero(registro.get("valor"))
    return numero(registro)


def url_markets(pagina: int, por_pagina: int, categoria: Optional[str] = None) -> str:
    if categoria is None:
        return montar_url(URL_MARKETS, vs_currency="usd", order="market_cap_desc", per_page=int(por_pagina), page=int(pagina))
    if not _REGEX_SLUG.match(categoria):
        raise ValueError(f"slug de categoria invalido: {categoria!r}")
    return montar_url(
        URL_MARKETS,
        vs_currency="usd",
        category=categoria,
        order="market_cap_desc",
        per_page=int(por_pagina),
        page=int(pagina),
    )


def url_dex_tokens(rede: str, enderecos: Iterable[str]) -> str:
    normalizados = [normalizar_endereco(endereco) for endereco in enderecos]
    return URL_DEX_TOKENS.format(chain=REDES[rede]["dexscreener"], enderecos=",".join(normalizados))


def url_dex_token_pairs(rede: str, endereco: str) -> str:
    return URL_DEX_TOKEN_PAIRS.format(chain=REDES[rede]["dexscreener"], endereco=normalizar_endereco(endereco))


def _exigir_lista(resposta: Any) -> List[Any]:
    if not isinstance(resposta.dados, list):
        raise ErroHttp(resposta.status, resposta.url, "formato inesperado: lista esperada")
    return resposta.dados


def _fonte(resposta: Any) -> Dict[str, Any]:
    return {"url": resposta.url, "sha256": resposta.sha256, "observed_at": resposta.observed_at}


def extrair_moeda(bruto: Dict[str, Any], source_url: str, observed_at: str) -> Dict[str, Any]:
    campos = extrair(bruto, CAMPOS_MOEDA)
    return {
        "gecko_id": campos["id"],
        "simbolo": campos["symbol"],
        "simbolo_chave": chave_do_campo(bruto, "symbol"),
        "nome": campos["name"],
        "preco_usd": campos["current_price"],
        "market_cap": campos["market_cap"],
        "fdv": campos["fully_diluted_valuation"],
        "volume_24h": campos["total_volume"],
        "oferta_circulante": campos["circulating_supply"],
        "oferta_total": campos["total_supply"],
        "oferta_maxima": campos["max_supply"],
        "last_updated": campos["last_updated"],
        "source_url": source_url,
        "observed_at": observed_at,
    }


def _market_cap_do_ultimo(itens: List[Any]) -> Optional[float]:
    for bruto in reversed(itens):
        if isinstance(bruto, dict):
            return extrair(bruto, {"market_cap": "numero"})["market_cap"]
    return None


def baixar_markets(cliente: Any, protocolo: Dict[str, Any], paginas_amostra_mcap_zero: int = 0) -> Dict[str, Any]:
    regras = protocolo["universo"]
    por_pagina = int(regras["coingecko_per_page"])
    pagina_max = int(regras["coingecko_pagina_max"])
    mcap_min = float(regras["mcap_min_usd"])
    moedas: List[Dict[str, Any]] = []
    vistos = set()
    duplicadas: List[str] = []
    fontes: List[Dict[str, Any]] = []
    simbolos_top: Dict[str, str] = {}
    btc_usd = sem_dado("bitcoin ausente da pagina 1 do CoinGecko")
    motivo_parada = "pagina_max"
    parou_em_mcap: Optional[float] = None
    paginas_lidas = 0
    for pagina in range(1, pagina_max + 1):
        resposta = cliente.get_json(url_markets(pagina, por_pagina))
        itens = _exigir_lista(resposta)
        fontes.append(_fonte(resposta))
        paginas_lidas = pagina
        for bruto in itens:
            if not isinstance(bruto, dict):
                continue
            moeda = extrair_moeda(bruto, resposta.url, resposta.observed_at)
            gecko_id = moeda["gecko_id"]
            if gecko_id:
                if gecko_id in vistos:
                    duplicadas.append(gecko_id)
                    continue
                vistos.add(gecko_id)
            moedas.append(moeda)
            if pagina == 1:
                chave_simbolo = moeda["simbolo_chave"]
                if chave_simbolo and gecko_id and chave_simbolo not in simbolos_top:
                    simbolos_top[chave_simbolo] = gecko_id
                if gecko_id == "bitcoin" and moeda["preco_usd"] is not None:
                    btc_usd = valor(moeda["preco_usd"], resposta.url, resposta.observed_at)
        if not itens:
            motivo_parada = "pagina_vazia"
            break
        parou_em_mcap = _market_cap_do_ultimo(itens)
        if parou_em_mcap is None or parou_em_mcap < mcap_min:
            motivo_parada = "mcap_abaixo_do_minimo"
            break
        if len(itens) < por_pagina:
            motivo_parada = "ultima_pagina"
            break
    amostra = None
    if paginas_amostra_mcap_zero and paginas_amostra_mcap_zero > 0:
        amostra = {"paginas": [], "n_mcap_zero_ou_nulo": 0, "n_total": 0}
        if motivo_parada in ("mcap_abaixo_do_minimo", "pagina_max"):
            for pagina in range(paginas_lidas + 1, paginas_lidas + 1 + int(paginas_amostra_mcap_zero)):
                resposta = cliente.get_json(url_markets(pagina, por_pagina))
                itens = _exigir_lista(resposta)
                fontes.append(_fonte(resposta))
                amostra["paginas"].append(pagina)
                for bruto in itens:
                    if not isinstance(bruto, dict):
                        continue
                    amostra["n_total"] += 1
                    mcap = extrair(bruto, {"market_cap": "numero"})["market_cap"]
                    if mcap is None or mcap <= 0:
                        amostra["n_mcap_zero_ou_nulo"] += 1
                if len(itens) < por_pagina:
                    break
    return {
        "moedas": moedas,
        "paginas_lidas": paginas_lidas,
        "parou_em_mcap": parou_em_mcap,
        "motivo_parada": motivo_parada,
        "truncado_em_pagina_max": motivo_parada == "pagina_max",
        "duplicadas": sorted(set(duplicadas)),
        "simbolos_top": simbolos_top,
        "btc_usd": btc_usd,
        "amostra_mcap_zero": amostra,
        "fontes": fontes,
    }


def _cache_semanal_valido(registro: Any, validade_dias: float, assinatura: Dict[str, Any]) -> bool:
    if not isinstance(registro, dict):
        return False
    if registro.get("versao_cache") != VERSAO_CACHE_SEMANAL or registro.get("assinatura") != assinatura:
        return False
    try:
        baixado = para_datetime(str(registro.get("baixado_em")))
    except ValueError:
        return False
    idade = (para_datetime(agora_utc()) - baixado).total_seconds()
    return 0 <= idade < float(validade_dias) * SEGUNDOS_POR_DIA


def _ler_cache_semanal(partes: Tuple[str, ...], validade_dias: float, assinatura: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    caminho = caminho_dados(*partes)
    if not caminho.exists():
        return None
    try:
        registro = ler_json(caminho)
    except (OSError, ValueError):
        return None
    return registro if _cache_semanal_valido(registro, validade_dias, assinatura) else None


def baixar_coins_list(cliente: Any, protocolo: Dict[str, Any]) -> Dict[str, Any]:
    validade = protocolo["universo"]["coins_list_validade_dias"]
    plataformas_d4 = sorted(REDE_POR_PLATAFORMA_COINGECKO)
    assinatura = {"plataformas": plataformas_d4}
    guardado = _ler_cache_semanal(ARQUIVO_COINS_LIST, validade, assinatura)
    if guardado is not None:
        return {
            "plataformas": guardado["plataformas"],
            "observed_at": guardado["observed_at"],
            "sha256": guardado["sha256"],
            "source_url": guardado["source_url"],
            "de_cache_semanal": True,
        }
    resposta = cliente.get_json(URL_COINS_LIST)
    itens = _exigir_lista(resposta)
    campos = {"id": "texto_tipado"}
    campos.update({f"platforms.{plataforma}": "endereco" for plataforma in plataformas_d4})
    plataformas: Dict[str, Dict[str, str]] = {}
    for bruto in itens:
        if not isinstance(bruto, dict):
            continue
        extraido = extrair(bruto, campos)
        gecko_id = extraido["id"]
        if not gecko_id_valido(gecko_id):
            continue
        contratos = {
            plataforma: extraido[f"platforms.{plataforma}"]
            for plataforma in plataformas_d4
            if extraido[f"platforms.{plataforma}"]
        }
        if contratos:
            plataformas[gecko_id] = contratos
    registro = {
        "versao_cache": VERSAO_CACHE_SEMANAL,
        "assinatura": assinatura,
        "baixado_em": agora_utc(),
        "plataformas": plataformas,
        "observed_at": resposta.observed_at,
        "sha256": resposta.sha256,
        "source_url": resposta.url,
    }
    gravar_json(caminho_dados(*ARQUIVO_COINS_LIST), registro)
    return {
        "plataformas": plataformas,
        "observed_at": resposta.observed_at,
        "sha256": resposta.sha256,
        "source_url": resposta.url,
        "de_cache_semanal": False,
    }


def baixar_categorias(cliente: Any, protocolo: Dict[str, Any]) -> Dict[str, Any]:
    regras = protocolo["universo"]
    por_pagina = int(regras["coingecko_per_page"])
    pagina_max = int(regras["coingecko_pagina_max"])
    mcap_min = float(regras["mcap_min_usd"])
    pedidos = sorted({str(slug) for slug in regras["categorias_excluidas"]})
    assinatura = {"slugs_pedidos": pedidos, "mcap_min_usd": mcap_min, "per_page": por_pagina, "pagina_max": pagina_max}
    guardado = _ler_cache_semanal(ARQUIVO_CATEGORIAS, regras["categorias_validade_dias"], assinatura)
    if guardado is not None:
        return {
            "por_categoria": guardado["por_categoria"],
            "slugs_desconhecidos": guardado["slugs_desconhecidos"],
            "observed_at": guardado["observed_at"],
            "fontes": guardado["fontes"],
            "de_cache_semanal": True,
        }
    resposta_lista = cliente.get_json(URL_CATEGORIAS_LISTA)
    conhecidos = set()
    for bruto in _exigir_lista(resposta_lista):
        if isinstance(bruto, dict):
            slug = extrair(bruto, {"category_id": "texto_tipado"})["category_id"]
            if slug:
                conhecidos.add(slug)
    fontes = [_fonte(resposta_lista)]
    desconhecidos = [slug for slug in pedidos if slug not in conhecidos or not _REGEX_SLUG.match(slug)]
    por_categoria: Dict[str, List[str]] = {}
    for slug in pedidos:
        if slug in desconhecidos:
            continue
        membros = set()
        for pagina in range(1, pagina_max + 1):
            resposta = cliente.get_json(url_markets(pagina, por_pagina, slug))
            itens = _exigir_lista(resposta)
            fontes.append(_fonte(resposta))
            for bruto in itens:
                if not isinstance(bruto, dict):
                    continue
                gecko_id = extrair(bruto, {"id": "texto_tipado"})["id"]
                if gecko_id_valido(gecko_id):
                    membros.add(gecko_id)
            if len(itens) < por_pagina:
                break
            ultimo = _market_cap_do_ultimo(itens)
            if ultimo is None or ultimo < mcap_min:
                break
        por_categoria[slug] = sorted(membros)
    observed_at = max(fonte["observed_at"] for fonte in fontes)
    registro = {
        "versao_cache": VERSAO_CACHE_SEMANAL,
        "assinatura": assinatura,
        "baixado_em": agora_utc(),
        "por_categoria": por_categoria,
        "slugs_desconhecidos": desconhecidos,
        "observed_at": observed_at,
        "fontes": fontes,
    }
    gravar_json(caminho_dados(*ARQUIVO_CATEGORIAS), registro)
    return {
        "por_categoria": por_categoria,
        "slugs_desconhecidos": desconhecidos,
        "observed_at": observed_at,
        "fontes": fontes,
        "de_cache_semanal": False,
    }


def _rejeicao(moeda: Dict[str, Any], regra: str, motivo: str) -> Dict[str, Any]:
    return {"gecko_id": moeda.get("gecko_id"), "simbolo": moeda.get("simbolo"), "regra": regra, "motivo": motivo}


def _estado_llama_morto(estados_llama: Dict[str, Any], gecko_id: str, contratos: Dict[str, str]) -> Optional[str]:
    chaves = [asset_key(rede, endereco) for rede, endereco in contratos.items()]
    estado = estado_do_token(estados_llama, gecko_id, chaves) or {}
    for campo in ("rugged", "deprecated", "deadFrom", "morto_em_todos"):
        if estado.get(campo):
            return campo
    return None


def filtrar_u1_u4(
    markets: Dict[str, Any],
    coins_list: Dict[str, Any],
    categorias: Dict[str, Any],
    estados_llama: Dict[str, Any],
    protocolo: Dict[str, Any],
) -> Dict[str, Any]:
    if categorias is None or estados_llama is None or coins_list is None:
        raise ValueError("U3/U4 exigem coins/list, categorias e estados do DefiLlama")
    regras = protocolo["universo"]
    mcap_min = float(regras["mcap_min_usd"])
    mcap_max = float(regras["mcap_max_usd"])
    fdv_max = float(regras["fdv_max_usd"])
    redes_d4 = [rede for rede in regras["redes"] if rede in REDES]
    rede_por_plataforma = {REDES[rede]["coingecko"]: rede for rede in redes_d4}
    excluidas = set(regras["categorias_excluidas"])
    simbolos_excluidos = {str(simbolo).lower() for simbolo in regras["simbolos_excluidos"]}
    categorias_por_gecko: Dict[str, List[str]] = {}
    for slug, ids in sorted((categorias.get("por_categoria") or {}).items()):
        if slug not in excluidas:
            continue
        for gecko_id in ids:
            categorias_por_gecko.setdefault(gecko_id, []).append(slug)
    plataformas = coins_list.get("plataformas") or {}
    contagens = {"lidas": 0, "U1_invalidas": 0, "U2_faixa": 0, "U2_mcap_zero": 0, "U3_redes": 0, "U4_exclusoes": 0, "membros": 0}
    rejeitados: List[Dict[str, Any]] = []
    pre_candidatos: List[Tuple[Dict[str, Any], Dict[str, str]]] = []
    for moeda in markets.get("moedas") or []:
        contagens["lidas"] += 1
        gecko_id = moeda.get("gecko_id")
        if not gecko_id_valido(gecko_id):
            contagens["U1_invalidas"] += 1
            rejeitados.append(_rejeicao(moeda, "U1", "U1_id_invalido"))
            continue
        mcap = moeda.get("market_cap")
        if mcap is None or mcap <= 0:
            contagens["U2_mcap_zero"] += 1
            rejeitados.append(_rejeicao(moeda, "U2", "U2_mcap_zero"))
            continue
        if mcap < mcap_min or mcap > mcap_max:
            contagens["U2_faixa"] += 1
            rejeitados.append(_rejeicao(moeda, "U2", "U2_fora_da_faixa"))
            continue
        fdv = moeda.get("fdv")
        if fdv is not None and fdv > fdv_max:
            contagens["U2_faixa"] += 1
            rejeitados.append(_rejeicao(moeda, "U2", "U2_fdv_acima_do_maximo"))
            continue
        contratos = {}
        for plataforma, endereco in sorted((plataformas.get(gecko_id) or {}).items()):
            rede = rede_por_plataforma.get(plataforma)
            if rede is None:
                continue
            try:
                contratos[rede] = normalizar_endereco(endereco)
            except (ValueError, TypeError):
                continue
        if not contratos:
            contagens["U3_redes"] += 1
            rejeitados.append(_rejeicao(moeda, "U3", "U3_sem_contrato_d4"))
            continue
        pre_candidatos.append((moeda, contratos))
    uso_endereco = Counter((rede, endereco) for _, contratos in pre_candidatos for rede, endereco in contratos.items())
    membros: List[Dict[str, Any]] = []
    for moeda, contratos in pre_candidatos:
        gecko_id = moeda["gecko_id"]
        unicos = {rede: endereco for rede, endereco in contratos.items() if uso_endereco[(rede, endereco)] == 1}
        removidos = sorted(asset_key(rede, endereco) for rede, endereco in contratos.items() if (rede, endereco) not in unicos.items())
        if not unicos:
            contagens["U3_redes"] += 1
            rejeitados.append(_rejeicao(moeda, "U3", "U3_endereco_compartilhado"))
            continue
        slugs = categorias_por_gecko.get(gecko_id)
        if slugs:
            contagens["U4_exclusoes"] += 1
            rejeitados.append(_rejeicao(moeda, "U4", "U4_categoria:" + sorted(slugs)[0]))
            continue
        if (moeda.get("simbolo") or "").lower() in simbolos_excluidos:
            contagens["U4_exclusoes"] += 1
            rejeitados.append(_rejeicao(moeda, "U4", "U4_simbolo_excluido"))
            continue
        estado = _estado_llama_morto(estados_llama, gecko_id, unicos)
        if estado:
            contagens["U4_exclusoes"] += 1
            rejeitados.append(_rejeicao(moeda, "U4", "U4_defillama_" + estado))
            continue
        rotulos = ["fdv_sem_dado"] if moeda.get("fdv") is None else []
        membro = dict(moeda)
        membro["contratos"] = unicos
        membro["contratos_compartilhados_removidos"] = removidos
        membro["rotulos"] = rotulos
        membros.append(membro)
    membros.sort(key=lambda item: item["gecko_id"])
    contagens["membros"] = len(membros)
    return {"membros": membros, "rejeitados": rejeitados, "contagens": contagens}


def _id_par(par: Dict[str, Any]) -> str:
    endereco_par = par.get("endereco_par")
    if endereco_par:
        return str(par.get("rede")) + ":" + str(endereco_par).lower()
    return sha256_texto(json_canonico(par))


def _baixar_tokens(
    cliente: Any,
    enderecos_por_rede: Dict[str, List[str]],
    lote: int,
    pares: Dict[Tuple[str, str], Dict[str, Dict[str, Any]]],
    fontes_por_chave: Dict[Tuple[str, str], List[Dict[str, Any]]],
    falhas: set,
    erros: List[Dict[str, Any]],
    fontes: List[Dict[str, Any]],
) -> None:
    for rede in sorted(enderecos_por_rede):
        enderecos = sorted(set(enderecos_por_rede[rede]))
        for inicio in range(0, len(enderecos), lote):
            grupo = enderecos[inicio : inicio + lote]
            url = url_dex_tokens(rede, grupo)
            try:
                resposta = cliente.get_json(url)
                itens = _exigir_lista(resposta)
            except (ErroHttp, HostParado) as erro:
                erros.append({"url": url, "erro": nome_sem_distinguir_erro_http(erro), "status": getattr(erro, "status", None)})
                falhas.update((rede, endereco) for endereco in grupo)
                continue
            fonte = _fonte(resposta)
            fontes.append(fonte)
            alvo = set(grupo)
            for bruto in itens:
                if not isinstance(bruto, dict):
                    continue
                par = extrair_par(bruto)
                if par["rede"] != rede or par["base_endereco"] not in alvo:
                    continue
                pares.setdefault((rede, par["base_endereco"]), {})[_id_par(par)] = par
            for endereco in grupo:
                fontes_por_chave.setdefault((rede, endereco), []).append(fonte)


def _baixar_token_pairs(
    cliente: Any,
    rede: str,
    endereco: str,
    pares: Dict[Tuple[str, str], Dict[str, Dict[str, Any]]],
    fontes_por_chave: Dict[Tuple[str, str], List[Dict[str, Any]]],
    erros: List[Dict[str, Any]],
    fontes: List[Dict[str, Any]],
) -> bool:
    url = url_dex_token_pairs(rede, endereco)
    try:
        resposta = cliente.get_json(url)
        itens = _exigir_lista(resposta)
    except (ErroHttp, HostParado) as erro:
        erros.append({"url": url, "erro": nome_sem_distinguir_erro_http(erro), "status": getattr(erro, "status", None)})
        return False
    fonte = _fonte(resposta)
    fontes.append(fonte)
    destino = pares.setdefault((rede, endereco), {})
    for bruto in itens:
        if not isinstance(bruto, dict):
            continue
        par = extrair_par(bruto)
        if par["rede"] != rede or par["base_endereco"] != endereco:
            continue
        destino[_id_par(par)] = par
    fontes_por_chave.setdefault((rede, endereco), []).insert(0, fonte)
    return True


def pares_completos(cliente: Any, rede: str, endereco: str, protocolo: Dict[str, Any], cache: bool = True) -> Dict[str, Any]:
    razao_v2 = float(protocolo.get("gate", {}).get("liq_razao_v2_max", 3))
    alvo = normalizar_endereco(endereco)
    url = url_dex_token_pairs(rede, alvo)
    resposta = cliente.get_json(url, cache=cache)
    itens = _exigir_lista(resposta)
    por_id: Dict[str, Dict[str, Any]] = {}
    for bruto in itens:
        if not isinstance(bruto, dict):
            continue
        par = extrair_par(bruto)
        if par["rede"] != rede or par["base_endereco"] != alvo:
            continue
        por_id[_id_par(par)] = par
    pares = [por_id[chave] for chave in sorted(por_id)]
    resumo = resumo_mercado(pares, razao_v2)
    return {
        "definicao": DEFINICAO_TODOS_OS_PARES,
        "rede": rede,
        "endereco": alvo,
        "source_url": resposta.url,
        "observed_at": resposta.observed_at,
        "sha256": resposta.sha256,
        "pares": pares,
        "n_pares": resumo["n_pares"],
        "liquidez_soma_usd": resumo["liquidez_soma_usd"],
        "liquidez_maior_par_usd": resumo["liquidez_maior_par_usd"],
        "maior_par": resumo["maior_par"],
        "pares_inflados": resumo["pares_inflados"],
        "pares_sem_liquidez": resumo["pares_sem_liquidez"],
        "volume_24h_usd": resumo["volume_24h_usd"],
        "vendas_24h": resumo["vendas_24h"],
        "compras_24h": resumo["compras_24h"],
    }


def _analisar(pares: List[Dict[str, Any]], razao_v2: float, agora_epoch: float) -> Dict[str, Any]:
    resumo = resumo_mercado(pares, razao_v2)
    primeiro = resumo["primeiro_par_criado_em_ms"]
    idade = None
    if primeiro is not None:
        idade = round((agora_epoch - float(primeiro) / 1000.0) / SEGUNDOS_POR_DIA, 4)
    return {"resumo": resumo, "idade_dias": idade}


def _na_fronteira(medida: Optional[float], limiar: float, fracao: float = FRACAO_FRONTEIRA) -> bool:
    if medida is None:
        return False
    return (1.0 - fracao) * limiar <= medida <= (1.0 + fracao) * limiar


def _rede_principal(pares: List[Dict[str, Any]], redes: List[str], razao_v2: float) -> Tuple[str, Dict[str, Optional[float]]]:
    por_rede: Dict[str, Optional[float]] = {}
    ordem = []
    for rede in redes:
        resumo = resumo_mercado([par for par in pares if par.get("rede") == rede], razao_v2)
        soma = resumo["liquidez_soma_usd"]
        maior = resumo["liquidez_maior_par_usd"]
        por_rede[rede] = soma
        ordem.append((-(soma if soma is not None else -1.0), -(maior if maior is not None else -1.0), rede))
    ordem.sort()
    return ordem[0][2], por_rede


def _v_ou_sem_dado(bruto: Optional[float], url: str, observed_at: str, motivo: str, **extra: Any) -> Dict[str, Any]:
    if bruto is None:
        return sem_dado(motivo, url, observed_at)
    return valor(bruto, url, observed_at, **extra)


def filtrar_u5_u6(
    cliente: Any,
    candidatos: List[Dict[str, Any]],
    protocolo: Dict[str, Any],
    ordem_referencia_usd: Optional[float] = None,
) -> Dict[str, Any]:
    regras = protocolo["universo"]
    razao_v2 = float(protocolo.get("gate", {}).get("liq_razao_v2_max", 3))
    lote = max(1, int(regras["dexscreener_lote"]))
    idade_min = float(regras["idade_min_dias"])
    soma_min = float(regras["liquidez_soma_min_usd"])
    fracao_fronteira = float(regras.get("fronteira_fracao", FRACAO_FRONTEIRA))
    maior_min = float(regras["liquidez_maior_par_min_usd"])
    volume_min = float(regras["volume_24h_min_usd"])
    vendas_min = float(regras["vendas_24h_min"])
    fracao_ordem = float(regras["ordem_max_fracao_liquidez"])
    ordem = numero(ordem_referencia_usd)
    d5_aplicado = ordem is not None and ordem > 0
    agora_epoch = para_datetime(agora_utc()).timestamp()
    enderecos_por_rede: Dict[str, List[str]] = {}
    for candidato in candidatos:
        for rede, endereco in (candidato.get("contratos") or {}).items():
            enderecos_por_rede.setdefault(rede, []).append(normalizar_endereco(endereco))
    pares: Dict[Tuple[str, str], Dict[str, Dict[str, Any]]] = {}
    fontes_por_chave: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    falhas: set = set()
    erros: List[Dict[str, Any]] = []
    fontes: List[Dict[str, Any]] = []
    _baixar_tokens(cliente, enderecos_por_rede, lote, pares, fontes_por_chave, falhas, erros, fontes)
    contagens = {
        "entradas": 0,
        "U5_idade": 0,
        "U5_sem_dado": 0,
        "U5_fonte_indisponivel": 0,
        "U6_liquidez": 0,
        "U6_ordem_d5": 0,
        "membros": 0,
        "fronteira_token_pairs": 0,
    }
    membros: List[Dict[str, Any]] = []
    rejeitados: List[Dict[str, Any]] = []

    def rejeitar(candidato: Dict[str, Any], regra: str, motivo: str) -> None:
        contagens[motivo] += 1
        rejeitados.append(_rejeicao(candidato, regra, motivo))

    for candidato in sorted(candidatos, key=lambda item: str(item.get("gecko_id"))):
        contagens["entradas"] += 1
        chaves = sorted((rede, normalizar_endereco(endereco)) for rede, endereco in (candidato.get("contratos") or {}).items())
        if not chaves or any(chave in falhas for chave in chaves):
            rejeitar(candidato, "U5", "U5_fonte_indisponivel")
            continue

        def juntar() -> List[Dict[str, Any]]:
            reunidos = []
            for chave in chaves:
                reunidos.extend(pares.get(chave, {}).values())
            return sorted(reunidos, key=_id_par)

        todos = juntar()
        analise = _analisar(todos, razao_v2, agora_epoch)
        fronteira = _na_fronteira(analise["resumo"]["liquidez_soma_usd"], soma_min, fracao_fronteira) or _na_fronteira(analise["idade_dias"], idade_min, fracao_fronteira)
        if fronteira:
            contagens["fronteira_token_pairs"] += 1
            completos = all(
                _baixar_token_pairs(cliente, rede, endereco, pares, fontes_por_chave, erros, fontes) for rede, endereco in chaves
            )
            if not completos:
                rejeitar(candidato, "U5", "U5_fonte_indisponivel")
                continue
            todos = juntar()
            analise = _analisar(todos, razao_v2, agora_epoch)
        resumo = analise["resumo"]
        idade = analise["idade_dias"]
        if idade is None:
            rejeitar(candidato, "U5", "U5_sem_dado")
            continue
        if idade < idade_min:
            rejeitar(candidato, "U5", "U5_idade")
            continue
        soma = resumo["liquidez_soma_usd"]
        maior = resumo["liquidez_maior_par_usd"]
        volume = resumo["volume_24h_usd"]
        vendas = resumo["vendas_24h"]
        if soma is None or soma < soma_min or maior is None or maior < maior_min:
            rejeitar(candidato, "U6", "U6_liquidez")
            continue
        if volume is None or volume < volume_min or vendas is None or vendas < vendas_min:
            rejeitar(candidato, "U6", "U6_liquidez")
            continue
        if d5_aplicado and ordem > fracao_ordem * maior:
            rejeitar(candidato, "U6", "U6_ordem_d5")
            continue
        redes = [rede for rede, _ in chaves]
        rede, liquidez_por_rede = _rede_principal(todos, redes, razao_v2)
        endereco = dict(chaves)[rede]
        fontes_token = []
        for chave in [(rede, endereco)] + [chave for chave in chaves if chave != (rede, endereco)]:
            for fonte in fontes_por_chave.get(chave, []):
                if fonte not in fontes_token:
                    fontes_token.append(fonte)
        url_dex = fontes_token[0]["url"]
        urls_dex = [fonte["url"] for fonte in fontes_token]
        observado_dex = max(fonte["observed_at"] for fonte in fontes_token)
        url_cg = candidato.get("source_url")
        observado_cg = candidato.get("observed_at")
        maior_par = resumo["maior_par"] or {}
        extra = {"source_urls": urls_dex}
        rotulos = list(candidato.get("rotulos") or [])
        if not d5_aplicado:
            rotulos.append("d5_nao_aplicado")
        rotulos.append("fronteira_token_pairs" if fronteira else ROTULO_PARES_PARCIAIS)
        membro = {
            "asset_key": asset_key(rede, endereco),
            "gecko_id": candidato["gecko_id"],
            "simbolo": candidato.get("simbolo"),
            "simbolo_chave": candidato.get("simbolo_chave"),
            "nome": candidato.get("nome"),
            "rede": rede,
            "endereco": endereco,
            "contratos": dict(chaves),
            "preco_usd": _v_ou_sem_dado(candidato.get("preco_usd"), url_cg, observado_cg, "preco ausente no CoinGecko"),
            "market_cap": _v_ou_sem_dado(candidato.get("market_cap"), url_cg, observado_cg, "market_cap ausente no CoinGecko"),
            "fdv": _v_ou_sem_dado(candidato.get("fdv"), url_cg, observado_cg, "fdv ausente no CoinGecko"),
            "volume_24h_usd": _v_ou_sem_dado(volume, url_dex, observado_dex, "volume sem dado", **extra),
            "vendas_24h": _v_ou_sem_dado(vendas, url_dex, observado_dex, "vendas sem dado", **extra),
            "compras_24h": _v_ou_sem_dado(resumo["compras_24h"], url_dex, observado_dex, "compras sem dado", **extra),
            "liquidez_soma_usd": _v_ou_sem_dado(soma, url_dex, observado_dex, "liquidez sem dado", **extra),
            "liquidez_maior_par_usd": _v_ou_sem_dado(maior, url_dex, observado_dex, "liquidez sem dado", **extra),
            "liquidez_por_rede": {
                rede_par: _v_ou_sem_dado(soma_rede, url_dex, observado_dex, "liquidez sem dado nesta rede", **extra)
                for rede_par, soma_rede in sorted(liquidez_por_rede.items())
            },
            "maior_par": resumo["maior_par"],
            "pares": todos,
            "pares_inflados": resumo["pares_inflados"],
            "pares_sem_liquidez": resumo["pares_sem_liquidez"],
            "idade_dias": _v_ou_sem_dado(idade, url_dex, observado_dex, "idade sem dado", **extra),
            "primeiro_par_criado_em": de_epoch(float(resumo["primeiro_par_criado_em_ms"]) / 1000.0),
            "variacao_h1": _v_ou_sem_dado(maior_par.get("variacao_h1"), url_dex, observado_dex, "variacao h1 sem dado", **extra),
            "variacao_h24": _v_ou_sem_dado(maior_par.get("variacao_h24"), url_dex, observado_dex, "variacao h24 sem dado", **extra),
            "fontes": {
                "coingecko": {"source_url": url_cg, "observed_at": observado_cg},
                "dexscreener": {
                    "source_urls": urls_dex,
                    "sha256": [fonte["sha256"] for fonte in fontes_token],
                    "observed_at": observado_dex,
                },
            },
            "rotulos": sorted(set(rotulos)),
            "d5_aplicado": d5_aplicado,
            "observed_at": max(item for item in (observado_dex, observado_cg) if item),
        }
        membros.append(membro)
    membros.sort(key=lambda item: item["asset_key"])
    contagens["membros"] = len(membros)
    return {
        "membros": membros,
        "rejeitados": rejeitados,
        "contagens": contagens,
        "fontes": fontes,
        "erros": erros,
        "cobertura_parcial": bool(erros),
        "d5_aplicado": d5_aplicado,
    }


def conteudo_u_t(membros: List[Dict[str, Any]]) -> str:
    ordenados = sorted(membros, key=lambda item: item["asset_key"])
    return "".join(json_canonico(membro) + "\n" for membro in ordenados)


def sha256_u_t(membros: List[Dict[str, Any]]) -> str:
    return sha256_texto(conteudo_u_t(membros))


def gravar_u_t(caminho: Path, membros: List[Dict[str, Any]]) -> str:
    destino = garantir_em_dados(caminho)
    destino.parent.mkdir(parents=True, exist_ok=True)
    texto = conteudo_u_t(membros)
    memoria = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=memoria, mtime=0) as saida:
        saida.write(texto.encode("utf-8"))
    with substituir_atomicamente(destino, binario=True) as saida_binaria:
        saida_binaria.write(memoria.getvalue())
    return sha256_texto(texto)


def ler_u_t(caminho: Path) -> List[Dict[str, Any]]:
    with gzip.open(Path(caminho), "rt", encoding="utf-8") as entrada:
        return [json.loads(linha) for linha in entrada if linha.strip()]


def resumir_u_t(membros: List[Dict[str, Any]]) -> Dict[str, Any]:
    por_rede = Counter(membro.get("rede") for membro in membros)
    rotulos = Counter(rotulo for membro in membros for rotulo in membro.get("rotulos") or [])
    capitalizacoes = [numero_v(membro.get("market_cap")) for membro in membros]
    capitalizacoes = [item for item in capitalizacoes if item is not None]
    sem_fonte = [
        membro.get("asset_key")
        for membro in membros
        if any(
            eh_sem_dado(membro.get(campo)) or not isinstance(membro.get(campo), dict)
            for campo in ("market_cap", "liquidez_soma_usd", "idade_dias")
        )
    ]
    return {
        "n_membros": len(membros),
        "por_rede": dict(sorted(por_rede.items(), key=lambda item: str(item[0]))),
        "rotulos": dict(sorted(rotulos.items())),
        "market_cap_min_usd": min(capitalizacoes) if capitalizacoes else None,
        "market_cap_max_usd": max(capitalizacoes) if capitalizacoes else None,
        "sem_fonte_em_campo_obrigatorio": sorted(str(item) for item in sem_fonte),
        "sha256": sha256_u_t(membros),
    }


def _estado_cache(partes: Tuple[str, ...], validade_dias: float) -> Dict[str, Any]:
    caminho = caminho_dados(*partes)
    if not caminho.exists():
        return {"arquivo": "/".join(partes), "existe": False}
    try:
        registro = ler_json(caminho)
    except (OSError, ValueError):
        return {"arquivo": "/".join(partes), "existe": True, "legivel": False}
    try:
        baixado = para_datetime(str(registro.get("baixado_em")))
        idade_dias = round((para_datetime(agora_utc()) - baixado).total_seconds() / SEGUNDOS_POR_DIA, 2)
    except ValueError:
        idade_dias = None
    return {
        "arquivo": "/".join(partes),
        "existe": True,
        "legivel": True,
        "baixado_em": registro.get("baixado_em"),
        "idade_dias": idade_dias,
        "validade_dias": validade_dias,
        "valido": idade_dias is not None and 0 <= idade_dias < float(validade_dias),
    }


def _imprimir(linhas: List[str]) -> int:
    texto = "\n".join(linhas)
    if ocorrencias_proibidas(texto):
        print("saida bloqueada: vocabulario proibido detectado", file=sys.stderr)
        return 1
    print(texto)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="universo.py",
        description="Universo U(t) da descoberta: resumo de um arquivo u_t e estado do cache semanal do CoinGecko.",
    )
    subcomandos = parser.add_subparsers(dest="comando")
    resumo = subcomandos.add_parser("resumo", help="resume um arquivo data/descoberta/u_t/<run_id>.jsonl.gz")
    resumo.add_argument("arquivo", help="caminho do arquivo u_t (.jsonl.gz)")
    resumo.add_argument("--json", action="store_true", help="imprime o resumo em JSON")
    cache = subcomandos.add_parser("cache", help="mostra o estado do cache semanal (coins/list e categorias)")
    cache.add_argument("--json", action="store_true", help="imprime o estado em JSON")
    argumentos = parser.parse_args(argv)
    if argumentos.comando == "resumo":
        try:
            membros = ler_u_t(Path(argumentos.arquivo))
        except (OSError, ValueError, EOFError) as erro:
            print(f"arquivo u_t ilegivel: {type(erro).__name__}", file=sys.stderr)
            return 2
        dados = resumir_u_t(membros)
        if argumentos.json:
            print(json.dumps(dados, ensure_ascii=False, indent=1, sort_keys=True))
            return 0
        linhas = [
            FRASE_UNIVERSO,
            f"membros: {dados['n_membros']}",
            "por rede: " + (", ".join(f"{rede} {quantidade}" for rede, quantidade in dados["por_rede"].items()) or "nenhum"),
            "rotulos: " + (", ".join(f"{rotulo} {quantidade}" for rotulo, quantidade in dados["rotulos"].items()) or "nenhum"),
            f"capitalizacao: de {dados['market_cap_min_usd']} a {dados['market_cap_max_usd']} USD",
            f"membros com campo obrigatorio sem fonte: {len(dados['sem_fonte_em_campo_obrigatorio'])}",
            f"sha256 do conteudo: {dados['sha256']}",
        ]
        return _imprimir(linhas)
    if argumentos.comando == "cache":
        protocolo, _hash = carregar()
        regras = protocolo["universo"]
        estados = [
            _estado_cache(ARQUIVO_COINS_LIST, regras["coins_list_validade_dias"]),
            _estado_cache(ARQUIVO_CATEGORIAS, regras["categorias_validade_dias"]),
        ]
        if argumentos.json:
            print(json.dumps(estados, ensure_ascii=False, indent=1, sort_keys=True))
            return 0
        linhas = []
        for estado in estados:
            if not estado["existe"]:
                linhas.append(f"{estado['arquivo']}: ausente")
            elif not estado.get("legivel"):
                linhas.append(f"{estado['arquivo']}: ilegivel")
            else:
                situacao = "valido" if estado["valido"] else "vencido"
                linhas.append(f"{estado['arquivo']}: {situacao}, baixado em {estado['baixado_em']} ({estado['idade_dias']} dias)")
        return _imprimir(linhas)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
