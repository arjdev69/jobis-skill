from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional

from comum import REDE_POR_CHAIN_DEXSCREENER, REDES, de_epoch, normalizar_endereco, numero, sem_dado, valor
from http_util import ErroHttp, HostNaoPermitido, HostParado
from quarentena import extrair

URL_DEX_ORDENS = "https://api.dexscreener.com/orders/v1/{chain}/{endereco}"
STATUS_ORDEM_DESCARTADOS = frozenset({"cancelled", "rejected"})
LIMITE_ITENS_DE_ORDENS = 100
ERROS_DE_FONTE_DE_ORDENS = (ErroHttp, HostParado, HostNaoPermitido)

CAMPOS_PAR = {
    "chainId": "texto_tipado",
    "dexId": "texto_tipado",
    "labels": "lista_texto_tipado",
    "pairAddress": "id_hex",
    "baseToken.address": "endereco",
    "baseToken.symbol": "emissor",
    "baseToken.name": "emissor",
    "quoteToken.address": "endereco",
    "quoteToken.symbol": "emissor",
    "priceUsd": "numero",
    "priceNative": "numero",
    "liquidity.usd": "numero",
    "liquidity.base": "numero",
    "liquidity.quote": "numero",
    "fdv": "numero",
    "marketCap": "numero",
    "pairCreatedAt": "numero",
    "txns.h24.buys": "inteiro",
    "txns.h24.sells": "inteiro",
    "txns.h1.buys": "inteiro",
    "txns.h1.sells": "inteiro",
    "volume.h24": "numero",
    "priceChange.h1": "numero",
    "priceChange.h24": "numero",
}

RAZAO_V2_MAXIMA_PADRAO = 3.0


def versao_do_par(labels: Optional[List[str]]) -> Optional[str]:
    if not labels:
        return None
    normalizados = {str(rotulo).lower() for rotulo in labels}
    for versao in ("v2", "v3", "v4"):
        if versao in normalizados:
            return versao
    return None


def extrair_par(bruto: Dict[str, Any]) -> Dict[str, Any]:
    campos = extrair(bruto, CAMPOS_PAR)
    chain = campos["chainId"]
    return {
        "chain": chain,
        "rede": REDE_POR_CHAIN_DEXSCREENER.get(chain or ""),
        "dex_id": campos["dexId"],
        "versao": versao_do_par(campos["labels"]),
        "endereco_par": campos["pairAddress"],
        "base_endereco": campos["baseToken.address"],
        "base_simbolo": campos["baseToken.symbol"],
        "base_nome": campos["baseToken.name"],
        "cotacao_endereco": campos["quoteToken.address"],
        "cotacao_simbolo": campos["quoteToken.symbol"],
        "preco_usd": campos["priceUsd"],
        "preco_nativo": campos["priceNative"],
        "liq_usd": campos["liquidity.usd"],
        "liq_base": campos["liquidity.base"],
        "liq_cotacao": campos["liquidity.quote"],
        "fdv": campos["fdv"],
        "market_cap": campos["marketCap"],
        "criado_em_ms": campos["pairCreatedAt"],
        "compras_24h": campos["txns.h24.buys"],
        "vendas_24h": campos["txns.h24.sells"],
        "compras_1h": campos["txns.h1.buys"],
        "vendas_1h": campos["txns.h1.sells"],
        "volume_24h": campos["volume.h24"],
        "variacao_h1": campos["priceChange.h1"],
        "variacao_h24": campos["priceChange.h24"],
    }


def liquidez_recalculada(par: Dict[str, Any], razao_v2_maxima: float = RAZAO_V2_MAXIMA_PADRAO) -> Dict[str, Any]:
    reportada = numero(par.get("liq_usd"))
    preco_usd = numero(par.get("preco_usd"))
    preco_nativo = numero(par.get("preco_nativo"))
    liq_cotacao = numero(par.get("liq_cotacao"))
    recalculada = None
    if preco_usd is not None and preco_nativo and liq_cotacao is not None:
        preco_cotacao_usd = preco_usd / preco_nativo
        recalculada = 2.0 * liq_cotacao * preco_cotacao_usd
    razao = None
    if reportada is not None and recalculada:
        razao = reportada / recalculada
    versao = par.get("versao")
    inflada = bool(versao == "v2" and razao is not None and razao > razao_v2_maxima)
    if inflada:
        conservadora = None
    elif reportada is not None and recalculada is not None:
        conservadora = min(reportada, recalculada)
    else:
        conservadora = None
    return {
        "reportada": reportada,
        "recalculada": recalculada,
        "razao": razao,
        "versao": versao,
        "inflada": inflada,
        "conservadora": conservadora,
        "motivo_sem_dado": None if conservadora is not None or inflada else "liquidez sem cotacao suficiente para recalcular",
    }


def pares_do_token(pares: Iterable[Dict[str, Any]], endereco: str, rede: Optional[str] = None) -> List[Dict[str, Any]]:
    alvo = normalizar_endereco(endereco)
    selecionados = []
    for par in pares:
        if par.get("base_endereco") != alvo:
            continue
        if rede is not None and par.get("rede") != rede:
            continue
        selecionados.append(par)
    return selecionados


def resumo_mercado(pares: List[Dict[str, Any]], razao_v2_maxima: float = RAZAO_V2_MAXIMA_PADRAO) -> Dict[str, Any]:
    soma = 0.0
    contabilizados = 0
    maior_par = None
    maior_liquidez = None
    inflados = []
    sem_liquidez = []
    volume = 0.0
    compras = 0
    vendas = 0
    tem_volume = tem_compras = tem_vendas = False
    criados = []
    for par in pares:
        liquidez = liquidez_recalculada(par, razao_v2_maxima)
        if liquidez["inflada"]:
            inflados.append({"endereco_par": par.get("endereco_par"), "reportada": liquidez["reportada"], "recalculada": liquidez["recalculada"], "razao": liquidez["razao"]})
        elif liquidez["conservadora"] is None:
            sem_liquidez.append(par.get("endereco_par"))
        else:
            soma += liquidez["conservadora"]
            contabilizados += 1
            if maior_liquidez is None or liquidez["conservadora"] > maior_liquidez:
                maior_liquidez = liquidez["conservadora"]
                maior_par = dict(par, liquidez=liquidez)
        if par.get("volume_24h") is not None:
            volume += par["volume_24h"]
            tem_volume = True
        if par.get("compras_24h") is not None:
            compras += par["compras_24h"]
            tem_compras = True
        if par.get("vendas_24h") is not None:
            vendas += par["vendas_24h"]
            tem_vendas = True
        if par.get("criado_em_ms"):
            criados.append(par["criado_em_ms"])
    return {
        "n_pares": len(pares),
        "n_pares_contabilizados": contabilizados,
        "liquidez_soma_usd": soma if contabilizados else None,
        "liquidez_maior_par_usd": maior_liquidez,
        "maior_par": maior_par,
        "pares_inflados": inflados,
        "pares_sem_liquidez": sem_liquidez,
        "volume_24h_usd": volume if tem_volume else None,
        "compras_24h": compras if tem_compras else None,
        "vendas_24h": vendas if tem_vendas else None,
        "primeiro_par_criado_em_ms": min(criados) if criados else None,
    }


def razao_alta_sem_versao(liquidez: Dict[str, Any], razao_maxima: float = RAZAO_V2_MAXIMA_PADRAO) -> bool:
    razao = numero(liquidez.get("razao"))
    return bool(liquidez.get("versao") is None and razao is not None and razao > razao_maxima)


def atinge_limiar(medida: float, limiar: float) -> bool:
    return medida >= limiar or math.isclose(medida, limiar, rel_tol=1e-9)


def soma_das_fracoes(pesos: List[Dict[str, Any]], fracao_material: float) -> Dict[str, Any]:
    conhecidas = [peso["fracao_da_reportada"] for peso in pesos if peso.get("fracao_da_reportada") is not None]
    sem_fracao = [peso.get("endereco_par") for peso in pesos if peso.get("fracao_da_reportada") is None]
    soma = math.fsum(conhecidas)
    return {
        "pares": [peso.get("endereco_par") for peso in pesos],
        "soma_fracoes": soma,
        "pares_sem_fracao": sem_fracao,
        "atinge_fracao_material": bool(sem_fracao) or atinge_limiar(soma, fracao_material),
    }


def materialidade_dos_pares(pares: List[Dict[str, Any]], fracao_material: float) -> Dict[str, Any]:
    reportadas = [numero(par.get("liq_usd")) for par in pares]
    presentes = [reportada for reportada in reportadas if reportada is not None]
    soma = sum(presentes) if presentes else None
    maior = max(presentes) if presentes else None
    por_par = []
    for par, reportada in zip(pares, reportadas):
        if reportada is None:
            por_par.append({"endereco_par": par.get("endereco_par"), "reportada": None, "fracao_da_reportada": None, "maior_por_reportada": None, "material": None})
            continue
        fracao = reportada / soma if soma is not None and soma > 0 else None
        maior_por_reportada = maior is not None and reportada >= maior
        material = maior_por_reportada or fracao is None or atinge_limiar(fracao, fracao_material)
        por_par.append(
            {
                "endereco_par": par.get("endereco_par"),
                "reportada": reportada,
                "fracao_da_reportada": fracao,
                "maior_por_reportada": maior_por_reportada,
                "material": material,
            }
        )
    return {
        "soma_reportada_usd": soma,
        "maior_reportada_usd": maior,
        "n_pares_com_reportada": len(presentes),
        "fracao_material": fracao_material,
        "pares": por_par,
    }


def data_de_ms(bruto: Optional[float]) -> Optional[str]:
    if bruto is None:
        return None
    segundos = bruto / 1000.0 if bruto > 1e11 else bruto
    try:
        return de_epoch(segundos)
    except (OverflowError, OSError, ValueError):
        return None


CHAVES_DE_ORDENS = ("orders", "boosts")


def promocao_paga(cliente: Any, rede: str, endereco: str) -> Dict[str, Any]:
    url = URL_DEX_ORDENS.format(chain=REDES[rede]["dexscreener"], endereco=endereco)
    try:
        resposta = cliente.get_json(url)
    except ERROS_DE_FONTE_DE_ORDENS as erro:
        return sem_dado(f"ordens pagas indisponíveis: {type(erro).__name__}", url)
    dados = resposta.dados
    if not isinstance(dados, dict):
        return sem_dado("ordens pagas fora do formato", url, resposta.observed_at)
    listas_presentes = [chave for chave in CHAVES_DE_ORDENS if isinstance(dados.get(chave), list)]
    fora_do_formato = [chave for chave in CHAVES_DE_ORDENS if chave in dados and not isinstance(dados.get(chave), list)]
    if not listas_presentes or fora_do_formato:
        return sem_dado("ordens pagas fora do formato", url, resposta.observed_at)
    itens: List[Dict[str, Any]] = []
    ordens = dados.get("orders") if isinstance(dados.get("orders"), list) else []
    for ordem in ordens[:LIMITE_ITENS_DE_ORDENS]:
        if not isinstance(ordem, dict):
            continue
        campos = extrair(ordem, {"type": "texto_tipado", "status": "texto_tipado", "paymentTimestamp": "numero"})
        if (campos["status"] or "").lower() in STATUS_ORDEM_DESCARTADOS:
            continue
        itens.append({"tipo": campos["type"], "status": campos["status"], "data": data_de_ms(campos["paymentTimestamp"])})
    impulsos = dados.get("boosts") if isinstance(dados.get("boosts"), list) else []
    for impulso in impulsos[:LIMITE_ITENS_DE_ORDENS]:
        if not isinstance(impulso, dict):
            continue
        campos = extrair(impulso, {"amount": "numero", "paymentTimestamp": "numero"})
        itens.append({"tipo": "boost", "quantidade": campos["amount"], "data": data_de_ms(campos["paymentTimestamp"])})
    datas = sorted({item["data"] for item in itens if item["data"]})
    return valor(bool(itens), url, resposta.observed_at, datas=datas, itens=itens)
