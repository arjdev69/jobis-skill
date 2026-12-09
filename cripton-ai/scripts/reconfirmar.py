from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import comum
import http_util
import mercado

URL_TOKENS = "https://api.dexscreener.com/tokens/v1/{chain}/{enderecos}"
URL_TOKEN_PAIRS = "https://api.dexscreener.com/token-pairs/v1/{chain}/{endereco}"
DEFINICAO_TODOS_OS_PARES = "todos_os_pares"
STATUS_OK = "OK"
STATUS_RETIDO = "RETIDO_RECONFIRMACAO"
STATUS_NAO_VERIFICADO = "NAO_VERIFICADO"
MOTIVO_OK = "liquidez reconfirmada"
H1_AUSENTE_SUPORTADO = "nv_salvo_sem_negociacao_1h"
ROTULO_H1_SEM_NEGOCIACAO = "h1_sem_negociacao_1h"
MOTIVO_OK_SEM_H1 = "liquidez reconfirmada; variação h1 sem dado"
MOTIVO_NV_H1_COM_NEGOCIACAO = "variação h1 sem dado com negociação na última hora"
MOTIVO_NV_H1_SEM_TRANSACOES = "variação h1 sem dado e transações da última hora sem dado"


def _numero_de(campo: Any) -> Optional[float]:
    if isinstance(campo, dict):
        if comum.eh_sem_dado(campo):
            return None
        return comum.numero(campo.get("valor"))
    return comum.numero(campo)


def _fonte_dexscreener(membro: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    fontes = membro.get("fontes")
    fonte = fontes.get("dexscreener") if isinstance(fontes, dict) else None
    if isinstance(fonte, dict):
        return fonte.get("source_url") or fonte.get("url"), fonte.get("observed_at") or membro.get("observed_at")
    return None, membro.get("observed_at")


def liquidez_antes(membro: Dict[str, Any], rede: str, endereco: str, razao_v2_maxima: float) -> Optional[float]:
    pares = [par for par in membro.get("pares") or [] if isinstance(par, dict)]
    if pares:
        resumo = mercado.resumo_mercado(mercado.pares_do_token(pares, endereco, rede), razao_v2_maxima)
        if resumo["liquidez_soma_usd"] is not None:
            return resumo["liquidez_soma_usd"]
    return _numero_de(membro.get("liquidez_soma_usd"))


def _resultado(
    asset_key: Any,
    status: str,
    motivo: str,
    antes: Dict[str, Any],
    agora: Dict[str, Any],
    queda: Dict[str, Any],
    variacao_h1: Dict[str, Any],
    observed_at: Optional[str],
    transacoes_h1: Optional[Dict[str, Any]] = None,
    rotulos: Optional[List[str]] = None,
) -> Dict[str, Any]:
    resultado = {
        "asset_key": asset_key,
        "liquidez_antes": antes,
        "liquidez_agora": agora,
        "queda_pct": queda,
        "variacao_h1": variacao_h1,
        "status": status,
        "motivo": motivo,
        "rotulos": list(rotulos or []),
        "observed_at": observed_at,
    }
    if transacoes_h1 is not None:
        resultado["transacoes_h1"] = transacoes_h1
    return resultado


def conferir_protocolo(protocolo: Dict[str, Any]) -> None:
    secao = protocolo.get("reconfirmacao")
    configurado = secao.get("h1_ausente") if isinstance(secao, dict) else None
    if configurado != H1_AUSENTE_SUPORTADO:
        raise http_util.ErroConfiguracao(
            f"reconfirmacao.h1_ausente deve ser {H1_AUSENTE_SUPORTADO!r} (único suportado); encontrado {comum.eco_curto(configurado)}"
        )


def _contagem_h1(bruto: Any) -> Optional[int]:
    if isinstance(bruto, bool) or not isinstance(bruto, int) or bruto < 0:
        return None
    return bruto


def _transacoes_h1(maior_par: Dict[str, Any], url: str, observed_at: str) -> Tuple[Optional[Tuple[int, int]], Dict[str, Any]]:
    compras = _contagem_h1(maior_par.get("compras_1h"))
    vendas = _contagem_h1(maior_par.get("vendas_1h"))
    if compras is None or vendas is None:
        return None, comum.sem_dado("txns.h1 sem compras e vendas com valor no maior par", url, observed_at)
    return (compras, vendas), comum.valor({"compras": compras, "vendas": vendas}, url, observed_at)


def _nao_verificado(asset_key: Any, motivo: str, url: Optional[str] = None) -> Dict[str, Any]:
    instante = comum.agora_utc()
    vazio = comum.sem_dado(motivo, url, instante)
    return _resultado(asset_key, STATUS_NAO_VERIFICADO, motivo, vazio, vazio, vazio, vazio, instante)


def _avaliar(
    membro: Dict[str, Any],
    rede: str,
    endereco: str,
    pares: List[Dict[str, Any]],
    url: str,
    observed_at: str,
    queda_maxima: float,
    h1_minimo: float,
    razao_v2_maxima: float,
) -> Dict[str, Any]:
    chave = membro.get("asset_key")
    url_antes, observado_antes = _fonte_dexscreener(membro)
    antes = liquidez_antes(membro, rede, endereco, razao_v2_maxima)
    resumo = mercado.resumo_mercado(mercado.pares_do_token(pares, endereco, rede), razao_v2_maxima)
    agora = resumo["liquidez_soma_usd"]
    variacao = comum.numero((resumo["maior_par"] or {}).get("variacao_h1"))
    antes_v = comum.valor(antes, url_antes, observado_antes) if antes is not None else comum.sem_dado("liquidez da run sem dado", url_antes, observado_antes)
    agora_v = comum.valor(agora, url, observed_at) if agora is not None else comum.sem_dado("nenhum par com liquidez recalculável agora", url, observed_at)
    variacao_v = comum.valor(variacao, url, observed_at) if variacao is not None else comum.sem_dado("variação h1 ausente na resposta", url, observed_at)
    if antes is None or antes <= 0:
        queda_v = comum.sem_dado("liquidez da run sem dado", url, observed_at)
        return _resultado(chave, STATUS_NAO_VERIFICADO, "liquidez da run sem dado", antes_v, agora_v, queda_v, variacao_v, observed_at)
    if agora is None:
        queda_v = comum.sem_dado("liquidez agora sem dado", url, observed_at)
        return _resultado(chave, STATUS_NAO_VERIFICADO, "liquidez agora sem dado", antes_v, agora_v, queda_v, variacao_v, observed_at)
    queda = (antes - agora) / antes * 100.0
    queda_v = comum.valor(round(queda, 6), url, observed_at, base_observed_at=observado_antes)
    if queda > queda_maxima:
        return _resultado(chave, STATUS_RETIDO, f"queda de liquidez acima de {queda_maxima:g}%", antes_v, agora_v, queda_v, variacao_v, observed_at)
    if variacao is not None and variacao <= h1_minimo:
        return _resultado(chave, STATUS_RETIDO, f"variação h1 menor ou igual a {h1_minimo:g}%", antes_v, agora_v, queda_v, variacao_v, observed_at)
    if variacao is not None:
        return _resultado(chave, STATUS_OK, MOTIVO_OK, antes_v, agora_v, queda_v, variacao_v, observed_at)
    contagens, transacoes_v = _transacoes_h1(resumo["maior_par"] or {}, url, observed_at)
    if contagens is None:
        return _resultado(chave, STATUS_NAO_VERIFICADO, MOTIVO_NV_H1_SEM_TRANSACOES, antes_v, agora_v, queda_v, variacao_v, observed_at, transacoes_v)
    if contagens != (0, 0):
        return _resultado(chave, STATUS_NAO_VERIFICADO, MOTIVO_NV_H1_COM_NEGOCIACAO, antes_v, agora_v, queda_v, variacao_v, observed_at, transacoes_v)
    return _resultado(
        chave, STATUS_OK, MOTIVO_OK_SEM_H1, antes_v, agora_v, queda_v, variacao_v, observed_at, transacoes_v, [ROTULO_H1_SEM_NEGOCIACAO]
    )


def _reconfirmar_um(
    cliente: Any, membro: Dict[str, Any], queda_maxima: Optional[float], h1_minimo: Optional[float], razao: float
) -> Dict[str, Any]:
    chave = membro.get("asset_key")
    if queda_maxima is None or h1_minimo is None:
        return _nao_verificado(chave, "limiar de reconfirmação ausente no protocolo")
    try:
        rede, endereco = comum.separar_asset_key(chave)
    except (ValueError, TypeError):
        return _nao_verificado(chave, "asset_key inválido")
    if membro.get("definicao_pares") != DEFINICAO_TODOS_OS_PARES:
        return _nao_verificado(chave, "liquidez da run sem todos os pares (token-pairs); comparação com outra definição não é feita")
    url = URL_TOKEN_PAIRS.format(chain=comum.REDES[rede]["dexscreener"], endereco=endereco)
    try:
        resposta = cliente.get_json(url, cache=False)
    except http_util.HostParado:
        return _nao_verificado(chave, "host parado após limites seguidos", url)
    except http_util.HostNaoPermitido:
        return _nao_verificado(chave, "host fora da allowlist", url)
    except http_util.ErroHttp as erro:
        return _nao_verificado(chave, f"erro HTTP {erro.status}", url)
    if not isinstance(resposta.dados, list):
        return _nao_verificado(chave, "resposta fora do formato esperado", url)
    pares = [mercado.extrair_par(par) for par in resposta.dados if isinstance(par, dict)]
    return _avaliar(membro, rede, endereco, pares, url, resposta.observed_at, queda_maxima, h1_minimo, razao)


def reconfirmar(cliente: Any, finalistas: List[Dict[str, Any]], protocolo: Dict[str, Any]) -> List[Dict[str, Any]]:
    conferir_protocolo(protocolo)
    limites = protocolo.get("reconfirmacao") or {}
    queda_maxima = comum.numero(limites.get("queda_liquidez_max_pct"))
    h1_minimo = comum.numero(limites.get("h1_min_pct"))
    razao = comum.numero((protocolo.get("gate") or {}).get("liq_razao_v2_max")) or mercado.RAZAO_V2_MAXIMA_PADRAO
    return [_reconfirmar_um(cliente, membro, queda_maxima, h1_minimo, razao) for membro in finalistas]
