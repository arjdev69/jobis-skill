from __future__ import annotations

import argparse
import json
import re
import unicodedata
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import gate
import http_util
import onchain
import protocolo as modulo_protocolo
from comum import (
    REDE_POR_CHAIN_DEXSCREENER,
    REDES,
    agora_utc,
    eh_sem_dado,
    garantir_em_dados,
    gravar_json,
    imprimir_json,
    ler_json,
    normalizar_endereco,
    numero,
    para_datetime,
    raiz_dados,
    sem_dado,
    separar_asset_key,
    valor,
)
from http_util import ErroHttp, HostNaoPermitido, HostParado
from linguagem import AVISO_PADRAO
from mercado import data_de_ms, extrair_par, liquidez_recalculada, pares_do_token, promocao_paga, resumo_mercado
from quarentena import (
    LIMITE_CHECAGEM_DE_INSTRUCAO,
    OMITIDO_INSTRUCAO,
    ROTULO_EMISSOR,
    campo_contem_trecho,
    chave_de_comparacao,
    chave_do_campo,
    extrair,
    mensagem_recusa_segredo,
    parece_instrucao,
    procurar_segredos,
    texto_emissor,
    texto_emissor_exibicao,
    texto_tipado,
)

CODIGO_OK = 0
CODIGO_FALHA_VALIDACAO = 1
CAMPOS_DO_EMISSOR_NA_SAIDA = frozenset({"name", "symbol", "nome", "simbolo"})
CHAVES_DO_EMISSOR_NA_EXIBICAO = frozenset(
    {
        "name",
        "symbol",
        "nome",
        "simbolo",
        "simbolos",
        "base_nome",
        "base_simbolo",
        "cotacao_nome",
        "cotacao_simbolo",
        "simbolo_coingecko",
        "clone_de",
        "homonimos",
    }
)
CHAVE_DE_TEXTO_DE_TERCEIRO_NA_EXIBICAO = "brutos"
NOTA_IGUAIS_DEPOIS_DO_FILTRO = "iguais depois do filtro da quarentena, mas diferentes no texto original do emissor"
CODIGO_ENTRADA_INVALIDA = 2
CODIGO_PARCIAL = 3

CORRETORAS_BRASILEIRAS = frozenset({"mercado_bitcoin", "foxbit", "novadax", "bitpreco", "brasil_bitcoin"})
PALAVRAS_DEX = (
    "uniswap",
    "pancakeswap",
    "sushiswap",
    "camelot",
    "aerodrome",
    "velodrome",
    "curve",
    "balancer",
    "traderjoe",
    "quickswap",
    "baseswap",
    "_v2",
    "_v3",
    "_v4",
    "dex",
)
LIMITE_BUSCA = 64
LIMITE_ORIGEM = 200
LIMITE_PARES = 200
TAMANHO_MINIMO_BUSCA_POR_NOME = 3
ROTULO_SINAL = "sinal, não prova"
ATRIBUICAO = "dados: CoinGecko, DEX Screener, GoPlus, Honeypot.is, Sourcify e RPC público"
URL_COINGECKO_CONTRATO = "https://api.coingecko.com/api/v3/coins/{plataforma}/contract/{endereco}"
URL_COINGECKO_MERCADOS_TOPO = "https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=250&page=1"
URL_DEX_TOKENS = "https://api.dexscreener.com/tokens/v1/{chain}/{enderecos}"
URL_DEX_PARES = "https://api.dexscreener.com/token-pairs/v1/{chain}/{endereco}"
URL_DEX_BUSCA = "https://api.dexscreener.com/latest/dex/search?q={consulta}"
NOMES_FONTES = {
    "api.coingecko.com": "CoinGecko",
    "api.dexscreener.com": "DEX Screener",
    "api.gopluslabs.io": "GoPlus",
    "api.honeypot.is": "Honeypot.is",
    "sourcify.dev": "Sourcify",
}
ERROS_DE_FONTE = (ErroHttp, HostParado, HostNaoPermitido)
DEFINICAO_FOTO_TODOS_OS_PARES = "todos_os_pares"

_REGEX_ENDERECO_LIVRE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_REGEX_FICHA_ID = re.compile(r"^[0-9]{8}T[0-9]{6}Z-[a-z]+-[0-9a-f]{8}$")
_ASPAS = re.compile("[\"“”«»`]")


class ErroColeta(Exception):
    def __init__(self, codigo: int, mensagem: str, identidade: Optional[Dict[str, Any]] = None):
        super().__init__(mensagem)
        self.codigo = codigo
        self.identidade = identidade


class ClienteRegistrado(http_util.Cliente):
    def __init__(self, *argumentos: Any, **opcoes: Any):
        super().__init__(*argumentos, **opcoes)
        self.fontes: List[Dict[str, Any]] = []

    def requisitar(self, metodo: str, url: str, corpo: Any = None, **opcoes: Any) -> http_util.Resposta:
        resposta = super().requisitar(metodo, url, corpo, **opcoes)
        registro = {"url": resposta.url, "sha256": resposta.sha256, "observed_at": resposta.observed_at, "metodo": metodo.upper(), "status": resposta.status}
        if isinstance(corpo, dict) and isinstance(corpo.get("method"), str):
            registro["rpc"] = texto_tipado(corpo["method"])
        self.fontes.append(registro)
        return resposta


def gerar_ficha_id(instante_utc: str, rede: str, endereco: str) -> str:
    compacto = para_datetime(instante_utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{compacto}-{rede}-{endereco[2:10]}"


def normalizar_simbolo(simbolo: Any) -> Optional[str]:
    return gate.normalizar_simbolo(simbolo)


def classificar_entrada(entrada: str) -> Tuple[str, str]:
    texto = str(entrada).strip()
    if ":" in texto:
        rede, resto = texto.split(":", 1)
        if _REGEX_ENDERECO_LIVRE.match(resto.strip()):
            rede_normalizada, endereco = separar_asset_key(f"{rede.strip()}:{resto.strip()}")
            return "asset_key", f"{rede_normalizada}:{endereco}"
    if _REGEX_ENDERECO_LIVRE.match(texto):
        return "endereco", normalizar_endereco(texto)
    if not texto:
        raise ValueError("entrada vazia")
    if len(texto) > LIMITE_BUSCA:
        raise ValueError(f"busca com mais de {LIMITE_BUSCA} caracteres")
    return "busca", texto


def _lista_de_pares(dados: Any) -> Optional[List[Dict[str, Any]]]:
    if isinstance(dados, list):
        return [item for item in dados[:LIMITE_PARES] if isinstance(item, dict)]
    if isinstance(dados, dict) and isinstance(dados.get("pairs"), list):
        return [item for item in dados["pairs"][:LIMITE_PARES] if isinstance(item, dict)]
    return None


def _candidatos_por_endereco(cliente: Any, endereco: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    candidatos: List[Dict[str, Any]] = []
    falhas: List[Dict[str, Any]] = []
    for rede, dados_rede in REDES.items():
        url = URL_DEX_TOKENS.format(chain=dados_rede["dexscreener"], enderecos=endereco)
        try:
            resposta = cliente.get_json(url)
        except ERROS_DE_FONTE as erro:
            falhas.append({"rede": rede, "erro": type(erro).__name__, "source_url": url})
            continue
        brutos = _lista_de_pares(resposta.dados)
        if brutos is None:
            falhas.append({"rede": rede, "erro": "resposta fora do formato", "source_url": url})
            continue
        pares = [extrair_par(bruto) for bruto in brutos]
        lado_base = [par for par in pares if par["rede"] == rede and par["base_endereco"] == endereco]
        lado_cotacao = [par for par in pares if par["rede"] == rede and par["cotacao_endereco"] == endereco]
        if not lado_base and not lado_cotacao:
            continue
        referencia = lado_base[0] if lado_base else None
        resumo = resumo_mercado(lado_base)
        candidatos.append(
            {
                "asset_key": f"{rede}:{endereco}",
                "rede": rede,
                "chain": dados_rede["dexscreener"],
                "endereco": endereco,
                "simbolo": referencia["base_simbolo"] if referencia else lado_cotacao[0]["cotacao_simbolo"],
                "nome": referencia["base_nome"] if referencia else None,
                "fora_do_v0": False,
                "n_pares": len(lado_base) + len(lado_cotacao),
                "liquidez_usd": _v_ou_sem_dado(resumo["liquidez_soma_usd"], url, resposta.observed_at, "liquidez sem cotação suficiente para recalcular"),
            }
        )
    return candidatos, falhas


def _candidatos_por_busca(cliente: Any, texto: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    url = URL_DEX_BUSCA.format(consulta=urllib.parse.quote(texto))
    try:
        resposta = cliente.get_json(url)
    except ERROS_DE_FONTE as erro:
        return [], [{"rede": None, "erro": type(erro).__name__, "source_url": url}]
    brutos = _lista_de_pares(resposta.dados)
    if brutos is None:
        return [], [{"rede": None, "erro": "resposta fora do formato", "source_url": url}]
    consulta_chave = chave_de_comparacao(texto)
    agrupados: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for bruto in brutos:
        campos = extrair(
            bruto,
            {"chainId": "texto_tipado", "baseToken.address": "texto_tipado", "baseToken.symbol": "emissor", "baseToken.name": "emissor", "liquidity.usd": "numero"},
        )
        chain = (campos["chainId"] or "").lower()
        endereco_bruto = campos["baseToken.address"]
        if not chain or not endereco_bruto:
            continue
        simbolo = campos["baseToken.symbol"]
        nome = campos["baseToken.name"]
        simbolo_confere = consulta_chave is not None and chave_do_campo(bruto, "baseToken.symbol") == consulta_chave
        nome_confere = consulta_chave is not None and chave_do_campo(bruto, "baseToken.name") == consulta_chave
        trecho_confere = campo_contem_trecho(bruto, "baseToken.name", texto, TAMANHO_MINIMO_BUSCA_POR_NOME)
        if not simbolo_confere and not nome_confere and not trecho_confere:
            continue
        rede = REDE_POR_CHAIN_DEXSCREENER.get(chain)
        if rede is not None:
            try:
                endereco = normalizar_endereco(endereco_bruto)
            except ValueError:
                continue
        else:
            endereco = endereco_bruto
        chave = (chain, endereco)
        if chave not in agrupados:
            agrupados[chave] = {
                "asset_key": f"{rede}:{endereco}" if rede else None,
                "rede": rede,
                "chain": chain,
                "endereco": endereco,
                "simbolo": simbolo,
                "nome": nome,
                "fora_do_v0": rede is None,
                "n_pares": 0,
                "_liquidez": None,
            }
        grupo = agrupados[chave]
        grupo["n_pares"] += 1
        if campos["liquidity.usd"] is not None:
            grupo["_liquidez"] = (grupo["_liquidez"] or 0.0) + campos["liquidity.usd"]
    candidatos = []
    for grupo in agrupados.values():
        liquidez = grupo.pop("_liquidez")
        grupo["liquidez_usd"] = _v_ou_sem_dado(liquidez, url, resposta.observed_at, "liquidez reportada ausente", rotulo="reportada pelo DEX Screener, sem recálculo")
        candidatos.append(grupo)
    return candidatos, []


def _ordem_candidato(candidato: Dict[str, Any]) -> Tuple[Any, ...]:
    liquidez = candidato["liquidez_usd"].get("valor") if isinstance(candidato.get("liquidez_usd"), dict) else None
    return (candidato["fora_do_v0"], -(liquidez if liquidez is not None else -1.0), candidato["chain"], candidato["endereco"])


def resolver(cliente: Any, entrada: str) -> Dict[str, Any]:
    resultado: Dict[str, Any] = {"entrada_tipo": None, "candidatos": [], "falhas": [], "codigo": CODIGO_ENTRADA_INVALIDA, "mensagem": ""}
    tipos_de_segredo = procurar_segredos(entrada)
    if tipos_de_segredo:
        resultado["codigo"] = CODIGO_FALHA_VALIDACAO
        resultado["mensagem"] = mensagem_recusa_segredo("entrada", tipos_de_segredo)
        return resultado
    try:
        tipo, conteudo = classificar_entrada(entrada)
    except ValueError as erro:
        resultado["mensagem"] = f"entrada inválida: {erro}"
        return resultado
    resultado["entrada_tipo"] = tipo
    if tipo == "asset_key":
        rede, endereco = conteudo.split(":", 1)
        resultado["candidatos"] = [{"asset_key": conteudo, "rede": rede, "chain": REDES[rede]["dexscreener"], "endereco": endereco, "fora_do_v0": False}]
        resultado["codigo"] = CODIGO_OK
        resultado["mensagem"] = "asset_key normalizado"
        return resultado
    if tipo == "endereco":
        candidatos, falhas = _candidatos_por_endereco(cliente, conteudo)
    else:
        candidatos, falhas = _candidatos_por_busca(cliente, conteudo)
    candidatos.sort(key=_ordem_candidato)
    resultado["candidatos"] = candidatos
    resultado["falhas"] = falhas
    no_v0 = [candidato for candidato in candidatos if not candidato["fora_do_v0"]]
    if falhas:
        resultado["mensagem"] = "consulta incompleta (fonte sem resposta): nenhuma ficha; informe rede:endereço"
    elif not candidatos:
        resultado["mensagem"] = "nenhum candidato encontrado: nenhuma ficha"
    elif len(candidatos) > 1:
        resultado["mensagem"] = f"{len(candidatos)} candidatos: nenhuma ficha; escolha um e rode coletar com rede:endereço"
    elif not no_v0:
        resultado["mensagem"] = "candidato fora das redes do v0: nenhuma ficha"
    else:
        resultado["codigo"] = CODIGO_OK
        resultado["mensagem"] = "um candidato"
    return resultado


def _v_ou_sem_dado(numero_bruto: Optional[float], url: Optional[str], observado: Optional[str], motivo: str, **extra: Any) -> Dict[str, Any]:
    if numero_bruto is None:
        return sem_dado(motivo, url, observado)
    return valor(numero_bruto, url, observado, **extra)


def _v_positivo(numero_bruto: Optional[float], url: str, observado: str, motivo_ausente: str, motivo_zero: str) -> Dict[str, Any]:
    if numero_bruto is None:
        return sem_dado(motivo_ausente, url, observado)
    if numero_bruto <= 0:
        return sem_dado(motivo_zero, url, observado)
    return valor(numero_bruto, url, observado)


def _primeiro_numero(*valores_brutos: Optional[float]) -> Optional[float]:
    for candidato in valores_brutos:
        if candidato is not None:
            return candidato
    return None


def _extrair_coingecko(dados: Dict[str, Any], plataforma: str) -> Dict[str, Any]:
    campos = extrair(
        dados,
        {
            "id": "texto_tipado",
            "symbol": "emissor",
            "name": "emissor",
            f"platforms.{plataforma}": "endereco",
            f"detail_platforms.{plataforma}.contract_address": "endereco",
            f"detail_platforms.{plataforma}.decimal_place": "inteiro",
            "market_data.current_price.usd": "numero",
            "market_data.current_price": "numero",
            "market_data.market_cap.usd": "numero",
            "market_data.market_cap": "numero",
            "market_data.fully_diluted_valuation.usd": "numero",
            "market_data.fully_diluted_valuation": "numero",
            "market_data.total_volume.usd": "numero",
            "market_data.total_volume": "numero",
            "market_data.circulating_supply": "numero",
            "market_data.total_supply": "numero",
            "market_data.max_supply": "numero",
        },
    )
    return {
        "gecko_id": campos["id"] or None,
        "symbol": campos["symbol"],
        "symbol_chave": chave_do_campo(dados, "symbol"),
        "name": campos["name"],
        "endereco_plataforma": campos[f"detail_platforms.{plataforma}.contract_address"] or campos[f"platforms.{plataforma}"],
        "decimals": campos[f"detail_platforms.{plataforma}.decimal_place"],
        "preco_usd": _primeiro_numero(campos["market_data.current_price.usd"], campos["market_data.current_price"]),
        "market_cap_usd": _primeiro_numero(campos["market_data.market_cap.usd"], campos["market_data.market_cap"]),
        "fdv_usd": _primeiro_numero(campos["market_data.fully_diluted_valuation.usd"], campos["market_data.fully_diluted_valuation"]),
        "volume_24h_usd": _primeiro_numero(campos["market_data.total_volume.usd"], campos["market_data.total_volume"]),
        "oferta_circulante": campos["market_data.circulating_supply"],
        "oferta_total": campos["market_data.total_supply"],
        "oferta_maxima": campos["market_data.max_supply"],
    }


def _eh_mercado_dex(identificador: str, base: Optional[str], alvo: Optional[str]) -> bool:
    for lado in (base, alvo):
        if lado and _REGEX_ENDERECO_LIVRE.match(lado):
            return True
    return any(palavra in identificador for palavra in PALAVRAS_DEX)


def _classificar_tickers(dados: Dict[str, Any]) -> Dict[str, Any]:
    tickers = dados.get("tickers")
    brasileira, estrangeira, dex = set(), set(), set()
    disponivel = isinstance(tickers, list)
    if disponivel:
        for ticker in tickers[:LIMITE_PARES]:
            if not isinstance(ticker, dict):
                continue
            campos = extrair(ticker, {"market.identifier": "texto_tipado", "base": "texto_tipado", "target": "texto_tipado", "is_anomaly": "booleano", "is_stale": "booleano"})
            identificador = (campos["market.identifier"] or "").lower()
            if not identificador or campos["is_anomaly"] is True or campos["is_stale"] is True:
                continue
            if identificador in CORRETORAS_BRASILEIRAS:
                brasileira.add(identificador)
            elif _eh_mercado_dex(identificador, campos["base"], campos["target"]):
                dex.add(identificador)
            else:
                estrangeira.add(identificador)
    return {"brasileira": sorted(brasileira), "estrangeira": sorted(estrangeira), "dex": sorted(dex), "tickers_disponiveis": disponivel}


def _identidade(cliente: Any, rede: str, endereco: str) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    try:
        token = onchain.ler_token(cliente, rede, endereco)
    except onchain.ErroOnchain:
        raise ErroColeta(CODIGO_PARCIAL, "identidade não confirmada: RPC público indisponível; rode de novo")
    fonte_rpc = {
        "fonte": "rpc",
        "source_url": token["source_url"],
        "observed_at": token["observed_at"],
        "name": token["name"],
        "symbol": token["symbol"],
        "symbol_chave": token.get("symbol_chave"),
        "decimals": token["decimals"],
        "gecko_id": None,
        "tem_codigo": token["tem_codigo"],
    }
    identidade: Dict[str, Any] = {"confirmada": False, "fontes": [fonte_rpc], "divergencias": [], "homonimos": []}
    if not token["tem_codigo"]:
        raise ErroColeta(CODIGO_FALHA_VALIDACAO, "endereço sem código de contrato nesta rede: nenhuma ficha", identidade)
    plataforma = REDES[rede]["coingecko"]
    url = URL_COINGECKO_CONTRATO.format(plataforma=plataforma, endereco=endereco)
    try:
        resposta = cliente.get_json(url, aceitar_status=(200, 404))
    except ERROS_DE_FONTE:
        raise ErroColeta(CODIGO_PARCIAL, "identidade não confirmada: CoinGecko indisponível; rode de novo", identidade)
    if resposta.status == 404 or not isinstance(resposta.dados, dict):
        raise ErroColeta(CODIGO_FALHA_VALIDACAO, "contrato não encontrado no CoinGecko: identidade com uma fonte só, nenhuma ficha", identidade)
    coingecko = _extrair_coingecko(resposta.dados, plataforma)
    coingecko["source_url"] = url
    coingecko["observed_at"] = resposta.observed_at
    tickers = _classificar_tickers(resposta.dados)
    fonte_coingecko = {
        "fonte": "coingecko",
        "source_url": url,
        "observed_at": resposta.observed_at,
        "name": coingecko["name"],
        "symbol": coingecko["symbol"],
        "symbol_chave": coingecko["symbol_chave"],
        "decimals": coingecko["decimals"],
        "gecko_id": coingecko["gecko_id"],
        "endereco_plataforma": coingecko["endereco_plataforma"],
    }
    identidade["fontes"].append(fonte_coingecko)
    divergencias: List[Dict[str, Any]] = []
    faltantes: List[str] = []
    if fonte_coingecko["endereco_plataforma"] is None:
        faltantes.append("endereco_plataforma")
    elif fonte_coingecko["endereco_plataforma"] != endereco:
        divergencias.append({"campo": "endereco_plataforma", "rpc": endereco, "coingecko": fonte_coingecko["endereco_plataforma"]})
    if fonte_rpc["symbol_chave"] is None or fonte_coingecko["symbol_chave"] is None:
        faltantes.append("symbol")
    elif fonte_rpc["symbol_chave"] != fonte_coingecko["symbol_chave"]:
        divergencias.append({"campo": "symbol", "rpc": fonte_rpc["symbol"], "coingecko": fonte_coingecko["symbol"]})
    if fonte_rpc["decimals"] is None or fonte_coingecko["decimals"] is None:
        faltantes.append("decimals")
    elif fonte_rpc["decimals"] != fonte_coingecko["decimals"]:
        divergencias.append({"campo": "decimals", "rpc": fonte_rpc["decimals"], "coingecko": fonte_coingecko["decimals"]})
    if not fonte_coingecko["gecko_id"]:
        faltantes.append("gecko_id")
    identidade["divergencias"] = divergencias
    if divergencias:
        raise ErroColeta(CODIGO_FALHA_VALIDACAO, "alias divergente entre RPC e CoinGecko: nenhuma ficha", identidade)
    if faltantes:
        identidade["faltantes"] = faltantes
        raise ErroColeta(CODIGO_FALHA_VALIDACAO, "identidade incompleta (" + ", ".join(faltantes) + "): nenhuma ficha", identidade)
    identidade["confirmada"] = True
    return identidade, coingecko, tickers


def _mercado(cliente: Any, rede: str, endereco: str, coingecko: Dict[str, Any], razao_v2_maxima: float) -> Dict[str, Any]:
    url_pares = URL_DEX_PARES.format(chain=REDES[rede]["dexscreener"], endereco=endereco)
    pares: List[Dict[str, Any]] = []
    falha = None
    observado_pares = None
    try:
        resposta = cliente.get_json(url_pares)
        observado_pares = resposta.observed_at
        brutos = _lista_de_pares(resposta.dados)
        if brutos is None:
            falha = "resposta do DEX Screener fora do formato"
        else:
            pares = pares_do_token([extrair_par(bruto) for bruto in brutos], endereco, rede)
    except ERROS_DE_FONTE as erro:
        falha = f"DEX Screener indisponível: {type(erro).__name__}"
    for par in pares:
        par["liquidez"] = liquidez_recalculada(par, razao_v2_maxima)
        par["source_url"] = url_pares
        par["observed_at"] = observado_pares
    resumo = resumo_mercado(pares, razao_v2_maxima)
    motivo_liquidez = falha or ("sem pares do token nesta rede" if not pares else "liquidez sem cotação suficiente para recalcular ou par inflado")
    url_cg = coingecko["source_url"]
    observado_cg = coingecko["observed_at"]
    maior = resumo["maior_par"]
    if coingecko["preco_usd"] is not None and coingecko["preco_usd"] > 0:
        preco = valor(coingecko["preco_usd"], url_cg, observado_cg)
    elif maior is not None and maior.get("preco_usd"):
        preco = valor(maior["preco_usd"], url_pares, observado_pares, fonte="maior par do DEX Screener")
    else:
        preco = sem_dado("preço sem dado no CoinGecko e no DEX Screener", url_cg, observado_cg)
    if coingecko["volume_24h_usd"] is not None and coingecko["volume_24h_usd"] >= 0:
        volume = valor(coingecko["volume_24h_usd"], url_cg, observado_cg)
    else:
        volume = _v_ou_sem_dado(resumo["volume_24h_usd"], url_pares, observado_pares, motivo_liquidez, fonte="soma dos pares do DEX Screener")
    if maior is not None:
        liquidez_maior = maior["liquidez"]
        maior_par = {
            "endereco_par": maior.get("endereco_par"),
            "dex_id": maior.get("dex_id"),
            "versao": maior.get("versao"),
            "cotacao_simbolo": maior.get("cotacao_simbolo"),
            "liquidez_conservadora_usd": valor(liquidez_maior["conservadora"], url_pares, observado_pares),
            "liquidez_reportada_usd": _v_ou_sem_dado(liquidez_maior["reportada"], url_pares, observado_pares, "liquidez reportada ausente"),
            "liquidez_recalculada_usd": _v_ou_sem_dado(liquidez_maior["recalculada"], url_pares, observado_pares, "sem cotação para recalcular"),
            "razao_reportada_recalculada": _v_ou_sem_dado(liquidez_maior["razao"], url_pares, observado_pares, "razão sem dado"),
            "source_url": url_pares,
            "observed_at": observado_pares,
        }
    else:
        maior_par = {
            "endereco_par": None,
            "dex_id": None,
            "versao": None,
            "cotacao_simbolo": None,
            "liquidez_conservadora_usd": sem_dado(motivo_liquidez, url_pares, observado_pares),
            "source_url": url_pares,
            "observed_at": observado_pares,
        }
    primeiro_ms = resumo["primeiro_par_criado_em_ms"]
    idade = None
    primeiro_criado = None
    if primeiro_ms:
        primeiro_criado = data_de_ms(primeiro_ms)
        if primeiro_criado is not None:
            idade = round((para_datetime(agora_utc()) - para_datetime(primeiro_criado)).total_seconds() / 86400.0, 2)
    return {
        "preco_usd": preco,
        "market_cap_usd": _v_positivo(coingecko["market_cap_usd"], url_cg, observado_cg, "market cap ausente no CoinGecko", "CoinGecko devolveu market cap 0: oferta circulante não informada"),
        "fdv_usd": _v_positivo(coingecko["fdv_usd"], url_cg, observado_cg, "FDV ausente no CoinGecko", "CoinGecko devolveu FDV 0"),
        "oferta_circulante": _v_positivo(coingecko["oferta_circulante"], url_cg, observado_cg, "oferta circulante ausente no CoinGecko", "CoinGecko devolveu oferta circulante 0"),
        "oferta_total": _v_positivo(coingecko["oferta_total"], url_cg, observado_cg, "oferta total ausente no CoinGecko", "CoinGecko devolveu oferta total 0"),
        "oferta_maxima": _v_positivo(coingecko["oferta_maxima"], url_cg, observado_cg, "sem max_supply no CoinGecko", "CoinGecko devolveu max_supply 0"),
        "volume_24h_usd": volume,
        "volume_24h_dex_usd": _v_ou_sem_dado(resumo["volume_24h_usd"], url_pares, observado_pares, motivo_liquidez),
        "liquidez_soma_usd": _v_ou_sem_dado(resumo["liquidez_soma_usd"], url_pares, observado_pares, motivo_liquidez),
        "liquidez_maior_par_usd": _v_ou_sem_dado(resumo["liquidez_maior_par_usd"], url_pares, observado_pares, motivo_liquidez),
        "compras_24h": _v_ou_sem_dado(resumo["compras_24h"], url_pares, observado_pares, motivo_liquidez),
        "vendas_24h": _v_ou_sem_dado(resumo["vendas_24h"], url_pares, observado_pares, motivo_liquidez),
        "maior_par": maior_par,
        "pares": pares,
        "pares_inflados": resumo["pares_inflados"],
        "pares_sem_liquidez": resumo["pares_sem_liquidez"],
        "idade_dias": _v_ou_sem_dado(idade, url_pares, observado_pares, "sem data de criação de par"),
        "primeiro_par_criado_em": primeiro_criado,
        "promocao_paga": promocao_paga(cliente, rede, endereco),
        "fonte_pares": {"source_url": url_pares, "observed_at": observado_pares, "falha": falha},
    }


def _simbolos_top(cliente: Any) -> Optional[Dict[str, List[str]]]:
    try:
        resposta = cliente.get_json(URL_COINGECKO_MERCADOS_TOPO)
    except ERROS_DE_FONTE:
        return None
    if not isinstance(resposta.dados, list):
        return None
    mapa: Dict[str, List[str]] = {}
    for moeda in resposta.dados[:250]:
        if not isinstance(moeda, dict):
            continue
        gecko_id = extrair(moeda, {"id": "texto_tipado"})["id"]
        chave = chave_do_campo(moeda, "symbol")
        if chave and gecko_id and gecko_id not in mapa.get(chave, []):
            mapa.setdefault(chave, []).append(gecko_id)
    return mapa


def _fotos_proprias(chave: str, ficha_atual: str) -> List[Dict[str, Any]]:
    fotos: List[Dict[str, Any]] = []
    caminho_fotos = raiz_dados() / "descoberta" / "fotos" / "liquidez.jsonl"
    if caminho_fotos.exists():
        with open(caminho_fotos, "r", encoding="utf-8") as entrada:
            for linha in entrada:
                try:
                    registro = json.loads(linha)
                except json.JSONDecodeError:
                    continue
                if isinstance(registro, dict) and registro.get("asset_key") == chave and registro.get("definicao") == DEFINICAO_FOTO_TODOS_OS_PARES:
                    fotos.append({"data": registro.get("data"), "liquidez_usd": registro.get("liquidez_usd"), "asset_key": chave})
    pasta_fichas = raiz_dados() / "fichas"
    if pasta_fichas.exists():
        for caminho in sorted(pasta_fichas.glob("*/snapshot.json")):
            if caminho.parent.name == ficha_atual:
                continue
            try:
                anterior = ler_json(caminho)
            except (OSError, ValueError):
                continue
            if not isinstance(anterior, dict) or anterior.get("asset_key") != chave:
                continue
            liquidez = (anterior.get("mercado") or {}).get("liquidez_soma_usd")
            if isinstance(liquidez, dict) and not eh_sem_dado(liquidez):
                fotos.append({"data": liquidez.get("observed_at"), "liquidez_usd": liquidez.get("valor"), "asset_key": chave})
    return fotos


def _origem(texto: Optional[str]) -> str:
    if texto is None:
        return "não informada"
    limpo = "".join(caractere for caractere in texto if unicodedata.category(caractere)[0] != "C" or caractere == " ")
    limpo = " ".join(limpo.split())
    return limpo[:LIMITE_ORIGEM] or "não informada"


def coletar(
    cliente: Any,
    chave: str,
    ficha_id: Optional[str] = None,
    origem: Optional[str] = None,
    protocolo: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Path]:
    tipos_de_segredo = (procurar_segredos(origem) or procurar_segredos(_origem(origem))) if origem is not None else []
    if tipos_de_segredo:
        raise ErroColeta(CODIGO_FALHA_VALIDACAO, mensagem_recusa_segredo("--origem", tipos_de_segredo))
    tipos_na_chave = procurar_segredos(chave)
    if tipos_na_chave:
        raise ErroColeta(CODIGO_FALHA_VALIDACAO, mensagem_recusa_segredo("asset_key", tipos_na_chave))
    try:
        rede, endereco = separar_asset_key(chave)
    except ValueError as erro:
        raise ErroColeta(CODIGO_ENTRADA_INVALIDA, f"asset_key inválido: {erro}")
    chave_normalizada = f"{rede}:{endereco}"
    as_of = agora_utc()
    ficha = ficha_id or gerar_ficha_id(as_of, rede, endereco)
    if not _REGEX_FICHA_ID.match(ficha):
        raise ErroColeta(CODIGO_ENTRADA_INVALIDA, "ficha_id fora do formato AAAAMMDDTHHMMSSZ-rede-xxxxxxxx")
    destino = garantir_em_dados(raiz_dados() / "fichas" / ficha / "snapshot.json")
    if destino.exists():
        raise ErroColeta(CODIGO_ENTRADA_INVALIDA, "já existe snapshot para esta ficha; use outro --ficha-id")
    if protocolo is None:
        try:
            protocolo = modulo_protocolo.carregar()[0]
        except (OSError, ValueError) as erro:
            raise ErroColeta(CODIGO_ENTRADA_INVALIDA, f"protocolo de descoberta ilegível ({type(erro).__name__}); nada foi coletado")
    try:
        gate.validar_protocolo_do_gate(protocolo)
    except ValueError as erro:
        raise ErroColeta(CODIGO_ENTRADA_INVALIDA, f"configuração inválida no protocolo: {erro}; nada foi coletado")
    except (TypeError, AttributeError) as erro:
        raise ErroColeta(CODIGO_ENTRADA_INVALIDA, f"configuração inválida no protocolo: seção fora do formato ({type(erro).__name__}); nada foi coletado")
    razao_v2_maxima = numero(protocolo["gate"]["liq_razao_v2_max"])
    identidade, coingecko, tickers = _identidade(cliente, rede, endereco)
    mercado_atual = _mercado(cliente, rede, endereco, coingecko, razao_v2_maxima)
    onde_negociavel = {
        "brasileira": tickers["brasileira"],
        "estrangeira": tickers["estrangeira"],
        "dex": tickers["dex"],
        "so_dex": (not tickers["brasileira"] and not tickers["estrangeira"] and bool(tickers["dex"] or mercado_atual["pares"])) if tickers["tickers_disponiveis"] else None,
        "tickers_disponiveis": tickers["tickers_disponiveis"],
        "source_url": coingecko["source_url"],
        "observed_at": coingecko["observed_at"],
    }
    snapshot: Dict[str, Any] = {
        "ficha_id": ficha,
        "asset_key": chave_normalizada,
        "as_of": as_of,
        "origem_ideia": _origem(origem),
        "identidade": identidade,
        "mercado": mercado_atual,
        "onde_negociavel": onde_negociavel,
        "gate": None,
        "fontes": [],
    }
    contexto = gate.contexto_de_snapshot(
        snapshot,
        protocolo,
        fotos_liquidez=_fotos_proprias(chave_normalizada, ficha),
        simbolos_top=_simbolos_top(cliente),
    )
    snapshot["gate"] = gate.executar_gate(cliente, contexto, {"goplus": 1})
    snapshot["fontes"] = [
        {chave_fonte: registro[chave_fonte] for chave_fonte in ("url", "sha256", "observed_at", "metodo", "status", "rpc") if chave_fonte in registro}
        for registro in getattr(cliente, "fontes", [])
    ]
    gravar_json(destino, snapshot)
    return snapshot, destino


def _citar(texto: Any) -> str:
    if texto is None:
        return "sem dado"
    return "“" + _ASPAS.sub("", str(texto)) + "”"


def _citar_emissor(texto: Any) -> str:
    return _citar(texto_emissor_exibicao(texto))


def _eh_campo_do_emissor(chave: str) -> bool:
    return chave in CHAVES_DO_EMISSOR_NA_EXIBICAO


def _exibir_conteudo_do_emissor(conteudo: Any, de_terceiro: bool = False) -> Any:
    if isinstance(conteudo, str):
        return texto_emissor_exibicao(conteudo)
    if isinstance(conteudo, list):
        return [_exibir_conteudo_do_emissor(item, de_terceiro) for item in conteudo]
    return para_exibicao_json(conteudo, de_terceiro)


def _exibir_texto_de_terceiro(texto: str) -> str:
    if parece_instrucao(texto) or parece_instrucao(texto_emissor(texto, LIMITE_CHECAGEM_DE_INSTRUCAO)):
        return OMITIDO_INSTRUCAO
    return texto


def para_exibicao_json(obj: Any, de_terceiro: bool = False) -> Any:
    if isinstance(obj, list):
        return [para_exibicao_json(item, de_terceiro) for item in obj]
    if isinstance(obj, str) and de_terceiro:
        return _exibir_texto_de_terceiro(obj)
    if not isinstance(obj, dict):
        return obj
    divergencia_do_emissor = obj.get("campo") in CAMPOS_DO_EMISSOR_NA_SAIDA
    copia: Dict[str, Any] = {}
    for chave, conteudo in obj.items():
        if _eh_campo_do_emissor(str(chave)) or (divergencia_do_emissor and chave in ("rpc", "coingecko")):
            copia[chave] = _exibir_conteudo_do_emissor(conteudo, de_terceiro)
        else:
            copia[chave] = para_exibicao_json(conteudo, de_terceiro or chave == CHAVE_DE_TEXTO_DE_TERCEIRO_NA_EXIBICAO)
    if divergencia_do_emissor and "rpc" in copia and copia.get("rpc") == copia.get("coingecko"):
        copia["nota"] = NOTA_IGUAIS_DEPOIS_DO_FILTRO
    return copia


def _nome_fonte(url: Optional[str]) -> str:
    if not url:
        return "fonte sem URL"
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return NOMES_FONTES.get(host, "RPC público" if host in http_util.HOSTS_TODOS else host)


def _formatar_v(registro: Any, prefixo: str = "US$ ", casas: int = 2, sufixo: str = "") -> str:
    if not isinstance(registro, dict):
        return "sem dado"
    if eh_sem_dado(registro):
        return f"sem dado ({registro.get('motivo')})"
    conteudo = registro.get("valor")
    if isinstance(conteudo, bool):
        texto = "sim" if conteudo else "não"
    elif isinstance(conteudo, (int, float)):
        texto = f"{prefixo}{conteudo:,.{casas}f}{sufixo}"
    else:
        texto = str(conteudo)
    return f"{texto} ({_nome_fonte(registro.get('source_url'))}, {registro.get('observed_at')})"


def _formatar_preco(registro: Any) -> str:
    if eh_sem_dado(registro):
        return f"sem dado ({registro.get('motivo') or 'sem motivo'})"
    if not isinstance(registro, dict) or numero(registro.get("valor")) is None:
        return "sem dado (preço sem valor numérico)"
    return f"US$ {numero(registro['valor']):.10g} ({_nome_fonte(registro.get('source_url'))}, {registro.get('observed_at') or 'sem data'})"


def _lista(itens: List[str]) -> str:
    return ", ".join(itens) if itens else "nenhum"


def texto_resolver(resultado: Dict[str, Any]) -> str:
    linhas = []
    if resultado["entrada_tipo"] == "asset_key" and resultado["candidatos"]:
        linhas.append(f"asset_key: {resultado['candidatos'][0]['asset_key']}")
        return "\n".join(linhas)
    linhas.append(f"Resolver ({resultado['entrada_tipo'] or 'entrada inválida'}): {resultado['mensagem']}")
    if resultado["candidatos"]:
        linhas.append(f"Candidatos ({len(resultado['candidatos'])}); nome e símbolo são {ROTULO_EMISSOR}:")
        for candidato in resultado["candidatos"]:
            identificador = candidato["asset_key"] or f"{candidato['chain']} {candidato['endereco']}"
            sufixo = " [fora_do_v0]" if candidato["fora_do_v0"] else ""
            linhas.append(
                f"- {identificador}{sufixo} | símbolo {_citar_emissor(candidato.get('simbolo'))} | nome {_citar_emissor(candidato.get('nome'))}"
                f" | pares: {candidato.get('n_pares')} | liquidez: {_formatar_v(candidato.get('liquidez_usd'))}"
            )
    for falha in resultado["falhas"]:
        linhas.append(f"- fonte sem resposta: {falha.get('rede') or 'busca'} ({falha.get('erro')})")
    if resultado["codigo"] != CODIGO_OK:
        linhas.append("Nenhuma ficha criada. Para seguir, rode: snapshot.py coletar <rede:endereço>")
    return "\n".join(linhas)


def texto_erro_coleta(erro: ErroColeta) -> str:
    linhas = [f"Coleta interrompida: {erro}"]
    identidade = erro.identidade or {}
    for divergencia in identidade.get("divergencias") or []:
        lado_rpc = _citar_emissor(divergencia.get("rpc"))
        lado_coingecko = _citar_emissor(divergencia.get("coingecko"))
        linha = f"- divergência em {divergencia['campo']}: rpc {lado_rpc} contra coingecko {lado_coingecko} ({ROTULO_EMISSOR})"
        if divergencia["campo"] in CAMPOS_DO_EMISSOR_NA_SAIDA and lado_rpc == lado_coingecko:
            linha += "; " + NOTA_IGUAIS_DEPOIS_DO_FILTRO
        linhas.append(linha)
    for faltante in identidade.get("faltantes") or []:
        linhas.append(f"- sem dado em {faltante}")
    return "\n".join(linhas)


def texto_coleta(snapshot: Dict[str, Any], caminho: Path) -> str:
    identidade = snapshot["identidade"]
    fonte_rpc = identidade["fontes"][0]
    mercado_atual = snapshot["mercado"]
    onde = snapshot["onde_negociavel"]
    resultado_gate = snapshot["gate"]
    maior_par = mercado_atual["maior_par"]
    so_dex = onde["so_dex"]
    linhas = [
        f"Snapshot gravado: {caminho}",
        f"ficha_id: {snapshot['ficha_id']} | asset_key: {snapshot['asset_key']} | as_of: {snapshot['as_of']}",
        f"Origem da ideia: {_citar(snapshot['origem_ideia'])}",
        f"Identidade confirmada em 2 fontes (rpc e coingecko): símbolo {_citar_emissor(fonte_rpc['symbol'])}, nome {_citar_emissor(fonte_rpc['name'])} ({ROTULO_EMISSOR}), {fonte_rpc['decimals']} casas",
        "Mercado:",
        f"- preço unitário: {_formatar_preco(mercado_atual['preco_usd'])} por token",
        f"- market cap: {_formatar_v(mercado_atual['market_cap_usd'])}",
        f"- FDV: {_formatar_v(mercado_atual['fdv_usd'])}",
        f"- oferta circulante / total / máxima: {_formatar_v(mercado_atual['oferta_circulante'], prefixo='')} / {_formatar_v(mercado_atual['oferta_total'], prefixo='')} / {_formatar_v(mercado_atual['oferta_maxima'], prefixo='')}",
        f"- volume 24h: {_formatar_v(mercado_atual['volume_24h_usd'])}",
        f"- liquidez recalculada (soma): {_formatar_v(mercado_atual['liquidez_soma_usd'])}",
        f"- maior par: {maior_par.get('endereco_par') or 'sem dado'} ({maior_par.get('versao') or 'versão desconhecida'}), {_formatar_v(maior_par['liquidez_conservadora_usd'])}",
        f"- pares inflados fora da soma: {len(mercado_atual['pares_inflados'])}",
        f"- idade: {_formatar_v(mercado_atual['idade_dias'], prefixo='', casas=1, sufixo=' dias')}",
        f"- promoção paga: {_formatar_v(mercado_atual['promocao_paga'])}",
        f"Onde é negociável: brasileira: {_lista(onde['brasileira'])}; estrangeira: {_lista(onde['estrangeira'])}; só DEX: {'sem dado' if so_dex is None else ('sim' if so_dex else 'não')}",
        f"Gate (modo {resultado_gate['modo']}): {resultado_gate['veredito']}",
        f"- vetos: {_lista(resultado_gate['vetos'])}",
        f"- não verificado: {_lista(resultado_gate['nao_verificado'])}",
        f"- requer explicação: {_lista(resultado_gate['requer_explicacao'])}",
        f"- rótulos: {_lista(resultado_gate['rotulos'])}",
        f"O gate é {ROTULO_SINAL}. {AVISO_PADRAO}",
        ATRIBUICAO,
    ]
    return "\n".join(linhas)


def _criar_cliente(argumentos: argparse.Namespace) -> ClienteRegistrado:
    if argumentos.offline:
        if not argumentos.fixtures:
            raise ValueError("--offline exige --fixtures PASTA")
        return ClienteRegistrado(offline=True, fixtures=Path(argumentos.fixtures), hosts_permitidos=http_util.HOSTS_DESCOBERTA)
    return ClienteRegistrado.do_ambiente(hosts_permitidos=http_util.HOSTS_DESCOBERTA)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="snapshot.py", description="Identidade, snapshot de mercado e gate de um ativo (cripton v0).")
    subcomandos = parser.add_subparsers(dest="comando")
    subcomandos.required = True
    resolver_parser = subcomandos.add_parser("resolver", help="rede:0x..., 0x... ou nome/ticker -> asset_key ou lista de candidatos")
    resolver_parser.add_argument("entrada")
    coletar_parser = subcomandos.add_parser("coletar", help="identidade em 2 fontes, mercado e gate (modo investigar)")
    coletar_parser.add_argument("asset_key")
    coletar_parser.add_argument("--ficha-id", dest="ficha_id")
    coletar_parser.add_argument("--origem", help="de onde veio a ideia (amigo, X, Reddit, notícia, busca própria, descobrir:<run_id>:<posição>)")
    for subparser in (resolver_parser, coletar_parser):
        subparser.add_argument("--json", action="store_true", help="saída em JSON")
        subparser.add_argument("--offline", action="store_true", help="usa fixtures em vez da rede")
        subparser.add_argument("--fixtures", help="pasta com manifest.json")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    argumentos = _parser().parse_args(argv)
    try:
        cliente = _criar_cliente(argumentos)
    except ValueError as erro:
        print(f"erro: {erro}")
        return CODIGO_ENTRADA_INVALIDA
    if argumentos.comando == "resolver":
        resultado = resolver(cliente, argumentos.entrada)
        if argumentos.json:
            imprimir_json(para_exibicao_json(resultado))
        else:
            print(texto_resolver(resultado))
        return resultado["codigo"]
    try:
        snapshot, caminho = coletar(cliente, argumentos.asset_key, argumentos.ficha_id, argumentos.origem)
    except ErroColeta as erro:
        if argumentos.json:
            imprimir_json(para_exibicao_json({"erro": str(erro), "codigo": erro.codigo, "identidade": erro.identidade}))
        else:
            print(texto_erro_coleta(erro))
        return erro.codigo
    if argumentos.json:
        imprimir_json(para_exibicao_json(dict(snapshot, caminho=str(caminho))))
    else:
        print(texto_coleta(snapshot, caminho))
    return CODIGO_OK


if __name__ == "__main__":
    raise SystemExit(main())
