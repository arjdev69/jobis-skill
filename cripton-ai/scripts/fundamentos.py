from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from comum import REDES, agora_utc, asset_key, de_epoch, numero, para_datetime
from http_util import HOSTS_DESCOBERTA, Cliente, ErroConfiguracao, ErroHttp, HostParado, nome_sem_distinguir_erro_http
from linguagem import ocorrencias_proibidas
from quarentena import extrair

URL_PROTOCOLOS = "https://api.llama.fi/protocols"
URL_LITE = "https://api.llama.fi/lite/protocols2?b=2"
URL_TAXAS = "https://api.llama.fi/overview/fees?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true"
URL_RECEITA = URL_TAXAS + "&dataType=dailyRevenue"
URL_HACKS = "https://api.llama.fi/hacks"

JANELA_NOVO_DIAS = 180
SEGUNDOS_POR_DIA = 86400.0
DIAS_POR_ANO = 365.0
DIAS_DA_JANELA_DE_RECEITA = 30.0
MOTIVO_CONFLITO = "R_ID_CONFLICT"
ROTULO_C2 = "série revisável"

PREFIXOS_REDE_LLAMA = {dados["llama"].lower(): rede for rede, dados in REDES.items()}
PREFIXOS_REDE_LLAMA.update({rede: rede for rede in REDES})
PREFIXOS_REDE_LLAMA.update({"eth": "ethereum", "binance": "bsc", "bnb": "bsc", "arbitrum-one": "arbitrum"})

CAMPOS_PROTOCOLO = {
    "id": "texto_tipado",
    "name": "emissor",
    "symbol": "emissor",
    "slug": "texto_tipado",
    "address": "texto_tipado",
    "gecko_id": "texto_tipado",
    "category": "texto_tipado",
    "chains": "lista_texto_tipado",
    "listedAt": "numero",
    "deprecated": "texto_tipado",
    "rugged": "texto_tipado",
    "deadFrom": "texto_tipado",
    "parentProtocol": "texto_tipado",
    "tvl": "numero",
    "change_1m": "numero",
}
CAMPOS_PAI = {
    "id": "texto_tipado",
    "name": "emissor",
    "gecko_id": "texto_tipado",
    "address": "texto_tipado",
    "chains": "lista_texto_tipado",
    "deprecated": "texto_tipado",
    "rugged": "texto_tipado",
}
CAMPOS_LITE = {
    "defillamaId": "texto_tipado",
    "geckoId": "texto_tipado",
    "parentProtocol": "texto_tipado",
    "tvl": "numero",
    "tvlPrevMonth": "numero",
    "listedAt": "numero",
    "category": "texto_tipado",
    "deprecated": "texto_tipado",
}
CAMPOS_DIMENSAO = {
    "defillamaId": "texto_tipado",
    "slug": "texto_tipado",
    "parentProtocol": "texto_tipado",
    "total30d": "numero",
    "total60dto30d": "numero",
    "category": "texto_tipado",
    "protocolType": "texto_tipado",
}
CAMPOS_HACK = {
    "defillamaId": "texto_tipado",
    "date": "numero",
    "name": "emissor",
    "amount": "numero",
}
_FALSOS = {"", "false", "none", "null", "0"}


def _verdadeiro(bruto: Any) -> bool:
    return bruto is not None and str(bruto).strip().lower() not in _FALSOS


def _texto_ou_nada(bruto: Any) -> Optional[str]:
    return bruto if _verdadeiro(bruto) else None


def _fonte(resposta: Any) -> Dict[str, Any]:
    return {"url": resposta.url, "sha256": resposta.sha256, "observed_at": resposta.observed_at}


def _formato_invalido(resposta: Any, esperado: str) -> ErroHttp:
    return ErroHttp(resposta.status, resposta.url, f"formato inesperado: {esperado}")


def _lista_de(resposta: Any, chave: Optional[str] = None) -> List[Any]:
    dados = resposta.dados
    if chave is not None:
        if not isinstance(dados, dict):
            raise _formato_invalido(resposta, "objeto esperado")
        dados = dados.get(chave)
    if not isinstance(dados, list):
        raise _formato_invalido(resposta, "lista esperada")
    return dados


def _inteiro_ou_nada(bruto: Any) -> Optional[int]:
    convertido = numero(bruto)
    return int(convertido) if convertido is not None else None


def extrair_protocolo(bruto: Dict[str, Any]) -> Dict[str, Any]:
    campos = extrair(bruto, CAMPOS_PROTOCOLO)
    return {
        "id": campos["id"],
        "name": campos["name"],
        "symbol": campos["symbol"],
        "slug": campos["slug"],
        "address": campos["address"],
        "gecko_id": campos["gecko_id"] or None,
        "category": campos["category"],
        "chains": campos["chains"] or [],
        "listedAt": _inteiro_ou_nada(campos["listedAt"]),
        "deprecated": _verdadeiro(campos["deprecated"]),
        "rugged": _verdadeiro(campos["rugged"]),
        "deadFrom": _texto_ou_nada(campos["deadFrom"]),
        "parentProtocol": campos["parentProtocol"] or None,
        "tvl": campos["tvl"],
        "change_1m": campos["change_1m"],
    }


def _extrair_pai(bruto: Dict[str, Any]) -> Dict[str, Any]:
    campos = extrair(bruto, CAMPOS_PAI)
    return {
        "id": campos["id"],
        "name": campos["name"],
        "gecko_id": campos["gecko_id"] or None,
        "address": campos["address"],
        "chains": campos["chains"] or [],
        "deprecated": _verdadeiro(campos["deprecated"]),
        "rugged": _verdadeiro(campos["rugged"]),
    }


def _extrair_dimensao(itens: List[Any]) -> Dict[str, Dict[str, Any]]:
    resultado: Dict[str, Dict[str, Any]] = {}
    for bruto in itens:
        if not isinstance(bruto, dict):
            continue
        campos = extrair(bruto, CAMPOS_DIMENSAO)
        identificador = campos["defillamaId"]
        if not identificador or campos["protocolType"] not in (None, "", "protocol"):
            continue
        resultado[identificador] = {
            "total30d": campos["total30d"],
            "total60dto30d": campos["total60dto30d"],
            "parentProtocol": campos["parentProtocol"] or None,
            "slug": campos["slug"],
            "category": campos["category"],
        }
    return resultado


def baixar_defillama(cliente: Any) -> Dict[str, Any]:
    fontes: List[Dict[str, Any]] = []
    resposta = cliente.get_json(URL_PROTOCOLOS, guardar_bruto=False, cache=False, timeout=90)
    fontes.append(_fonte(resposta))
    protocolos = [extrair_protocolo(bruto) for bruto in _lista_de(resposta) if isinstance(bruto, dict)]
    protocolos = sorted((item for item in protocolos if item["id"]), key=lambda item: item["id"])
    resposta = cliente.get_json(URL_LITE, guardar_bruto=False, cache=False, timeout=90)
    fontes.append(_fonte(resposta))
    lite: Dict[str, Dict[str, Any]] = {}
    for bruto in _lista_de(resposta, "protocols"):
        if not isinstance(bruto, dict):
            continue
        campos = extrair(bruto, CAMPOS_LITE)
        if not campos["defillamaId"]:
            continue
        lite[campos["defillamaId"]] = {
            "tvl": campos["tvl"],
            "tvlPrevMonth": campos["tvlPrevMonth"],
            "parentProtocol": campos["parentProtocol"] or None,
            "geckoId": campos["geckoId"] or None,
            "listedAt": _inteiro_ou_nada(campos["listedAt"]),
            "category": campos["category"],
            "deprecated": _verdadeiro(campos["deprecated"]),
        }
    pais: Dict[str, Dict[str, Any]] = {}
    for bruto in _lista_de(resposta, "parentProtocols"):
        if isinstance(bruto, dict):
            pai = _extrair_pai(bruto)
            if pai["id"]:
                pais[pai["id"]] = pai
    resposta = cliente.get_json(URL_TAXAS, timeout=60)
    fontes.append(_fonte(resposta))
    taxas = _extrair_dimensao(_lista_de(resposta, "protocols"))
    resposta = cliente.get_json(URL_RECEITA, timeout=60)
    fontes.append(_fonte(resposta))
    receita = _extrair_dimensao(_lista_de(resposta, "protocols"))
    resposta = cliente.get_json(URL_HACKS, timeout=60)
    fontes.append(_fonte(resposta))
    hacks = []
    for bruto in _lista_de(resposta):
        if not isinstance(bruto, dict):
            continue
        campos = extrair(bruto, CAMPOS_HACK)
        hacks.append(
            {
                "defillamaId": campos["defillamaId"] or None,
                "date": _inteiro_ou_nada(campos["date"]),
                "name": campos["name"],
                "amount": campos["amount"],
            }
        )
    hacks.sort(key=lambda item: (item["date"] if item["date"] is not None else -1, str(item["defillamaId"]), str(item["name"])))
    return {
        "protocolos": protocolos,
        "pais": pais,
        "lite": lite,
        "taxas": taxas,
        "receita": receita,
        "hacks": hacks,
        "fontes": fontes,
    }


def chave_de_endereco_llama(bruto: Any) -> Optional[str]:
    if not bruto or not isinstance(bruto, str):
        return None
    texto = bruto.strip()
    if ":" in texto:
        prefixo, endereco = texto.split(":", 1)
        rede = PREFIXOS_REDE_LLAMA.get(prefixo.strip().lower())
    else:
        rede, endereco = "ethereum", texto
    if rede is None:
        return None
    try:
        return asset_key(rede, endereco)
    except ValueError:
        return None


def _identidade_efetiva(protocolo: Dict[str, Any], defillama: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    pai = (defillama.get("pais") or {}).get(protocolo.get("parentProtocol") or "") or {}
    lite = (defillama.get("lite") or {}).get(protocolo.get("id") or "") or {}
    gecko_id = protocolo.get("gecko_id") or lite.get("geckoId") or pai.get("gecko_id")
    chave = chave_de_endereco_llama(protocolo.get("address"))
    if chave is None and not protocolo.get("address"):
        chave = chave_de_endereco_llama(pai.get("address"))
    return gecko_id, chave


def _morte_do_protocolo(protocolo: Dict[str, Any], defillama: Dict[str, Any]) -> Dict[str, Any]:
    pai = (defillama.get("pais") or {}).get(protocolo.get("parentProtocol") or "") or {}
    return {
        "deprecated": bool(protocolo.get("deprecated") or pai.get("deprecated")),
        "rugged": bool(protocolo.get("rugged") or pai.get("rugged")),
        "deadFrom": protocolo.get("deadFrom"),
    }


def _resumir_estado(registros: List[Tuple[str, Dict[str, Any]]]) -> Dict[str, Any]:
    ids = sorted({identificador for identificador, _ in registros})
    estados = [estado for _, estado in registros]
    mortos = [estado["deadFrom"] for estado in estados if estado["deadFrom"]]
    return {
        "deprecated": bool(estados) and all(estado["deprecated"] for estado in estados),
        "rugged": any(estado["rugged"] for estado in estados),
        "deadFrom": max(mortos) if estados and len(mortos) == len(estados) else None,
        "morto_em_todos": bool(estados) and all(estado["deprecated"] or estado["deadFrom"] for estado in estados),
        "defillama_ids": ids,
        "n_protocolos": len(ids),
        "n_deprecated": sum(1 for estado in estados if estado["deprecated"]),
        "n_dead": len(mortos),
    }


def estados_por_token(defillama: Dict[str, Any]) -> Dict[str, Any]:
    por_gecko: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    por_chave: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    por_protocolo: Dict[str, Dict[str, Any]] = {}
    for protocolo in defillama.get("protocolos") or []:
        gecko_id, chave = _identidade_efetiva(protocolo, defillama)
        estado = _morte_do_protocolo(protocolo, defillama)
        por_protocolo[protocolo["id"]] = estado
        if gecko_id:
            por_gecko.setdefault(gecko_id, []).append((protocolo["id"], estado))
        if chave:
            por_chave.setdefault(chave, []).append((protocolo["id"], estado))
    return {
        "por_gecko_id": {gecko_id: _resumir_estado(lista) for gecko_id, lista in sorted(por_gecko.items())},
        "por_asset_key": {chave: _resumir_estado(lista) for chave, lista in sorted(por_chave.items())},
        "por_protocolo": por_protocolo,
    }


def estado_do_token(estados: Dict[str, Any], gecko_id: Optional[str], chaves: Any) -> Optional[Dict[str, Any]]:
    por_gecko = estados.get("por_gecko_id") or {}
    por_chave = estados.get("por_asset_key") or {}
    grupos = [por_gecko[gecko_id]] if gecko_id and gecko_id in por_gecko else []
    grupos.extend(por_chave[chave] for chave in sorted(set(chaves)) if chave in por_chave)
    ids = sorted({identificador for grupo in grupos for identificador in grupo["defillama_ids"]})
    if not ids:
        return None
    por_protocolo = estados["por_protocolo"]
    return _resumir_estado([(identificador, por_protocolo[identificador]) for identificador in ids])


def estado_do_membro(estados: Dict[str, Any], membro: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return estado_do_token(estados, membro.get("gecko_id"), _chaves_do_membro(membro))


def _chaves_do_membro(membro: Dict[str, Any]) -> Set[str]:
    chaves = {membro["asset_key"]}
    for rede, endereco in (membro.get("contratos") or {}).items():
        try:
            chaves.add(asset_key(rede, endereco))
        except ValueError:
            continue
    return chaves


def ligar(
    membros_ut: List[Dict[str, Any]],
    defillama: Dict[str, Any],
    as_of: Optional[str] = None,
    janela_novo_dias: float = JANELA_NOVO_DIAS,
) -> Dict[str, Any]:
    referencia = para_datetime(as_of or agora_utc()).timestamp()
    janela = float(janela_novo_dias) * SEGUNDOS_POR_DIA
    info: Dict[str, Dict[str, Any]] = {}
    por_gecko: Dict[str, Set[str]] = {}
    por_chave: Dict[str, Set[str]] = {}
    filhos_por_pai: Dict[str, List[str]] = {}
    for protocolo in defillama.get("protocolos") or []:
        identificador = protocolo["id"]
        gecko_id, chave = _identidade_efetiva(protocolo, defillama)
        info[identificador] = {"gecko_id": gecko_id, "chave": chave, "protocolo": protocolo}
        if gecko_id:
            por_gecko.setdefault(gecko_id, set()).add(identificador)
        if chave:
            por_chave.setdefault(chave, set()).add(identificador)
        if protocolo.get("parentProtocol"):
            filhos_por_pai.setdefault(protocolo["parentProtocol"], []).append(identificador)
    u_f: List[Dict[str, Any]] = []
    conflitos: List[Dict[str, Any]] = []
    sem_ligacao: List[str] = []
    for membro in sorted(membros_ut, key=lambda item: item["asset_key"]):
        chaves = _chaves_do_membro(membro)
        gecko_membro = membro.get("gecko_id")
        ids = set(por_gecko.get(gecko_membro, set())) if gecko_membro else set()
        for chave in chaves:
            ids |= por_chave.get(chave, set())
        if not ids:
            sem_ligacao.append(membro["asset_key"])
            continue
        detalhes = []
        for identificador in sorted(ids):
            gecko_p = info[identificador]["gecko_id"]
            chave_p = info[identificador]["chave"]
            if gecko_p and gecko_p != gecko_membro:
                detalhes.append(f"protocolo {identificador}: endereco liga ao token, gecko_id aponta para {gecko_p}")
            if chave_p and chave_p not in chaves:
                detalhes.append(f"protocolo {identificador}: gecko_id liga ao token, endereco aponta para {chave_p}")
        if detalhes:
            conflitos.append({"asset_key": membro["asset_key"], "motivo": MOTIVO_CONFLITO, "detalhe": "; ".join(detalhes)})
            continue
        pais = sorted({info[identificador]["protocolo"].get("parentProtocol") for identificador in ids} - {None})
        grupo_listagem = set(ids)
        for pai in pais:
            grupo_listagem.update(filhos_por_pai.get(pai, []))
        listagens = [info[identificador]["protocolo"].get("listedAt") for identificador in sorted(grupo_listagem)]
        conhecidas = [item for item in listagens if item is not None]
        novo = bool(listagens) and len(conhecidas) == len(listagens) and all(0 <= referencia - item <= janela for item in conhecidas)
        maior_tvl = sorted(
            ids,
            key=lambda identificador: (
                -(numero(info[identificador]["protocolo"].get("tvl")) or 0.0),
                identificador,
            ),
        )
        categoria = None
        for identificador in maior_tvl:
            categoria = info[identificador]["protocolo"].get("category")
            if categoria:
                break
        ligado = dict(membro)
        ligado["protocolos"] = sorted(ids)
        ligado["protocolos_pais"] = pais
        ligado["categoria_llama"] = categoria
        ligado["novo_ou_estabelecido"] = "novo" if novo else "estabelecido"
        ligado["listed_at_min"] = de_epoch(min(conhecidas)) if conhecidas else None
        u_f.append(ligado)
    return {"u_f": u_f, "conflitos": conflitos, "sem_ligacao": sorted(sem_ligacao)}


def _fonte_por_url(defillama: Dict[str, Any], url: str) -> Dict[str, Any]:
    for fonte in defillama.get("fontes") or []:
        if fonte.get("url") == url:
            return fonte
    return {"url": url, "observed_at": None}


def _somar_pares(entradas: List[Dict[str, Any]], campo_atual: str, campo_base: str) -> Tuple[Optional[float], Optional[float], int]:
    completas = [
        (numero(entrada.get(campo_atual)), numero(entrada.get(campo_base)))
        for entrada in entradas
        if numero(entrada.get(campo_atual)) is not None and numero(entrada.get(campo_base)) is not None
    ]
    if not completas:
        return None, None, len(entradas)
    return sum(atual for atual, _ in completas), sum(base for _, base in completas), len(entradas) - len(completas)


def _razao(
    entradas: List[Dict[str, Any]],
    campo_atual: str,
    campo_base: str,
    base_minima: float,
    fonte: Dict[str, Any],
    motivo_sem_adaptador: str,
) -> Dict[str, Any]:
    resultado = {
        "valor": None,
        "valido": False,
        "atual_usd": None,
        "base_usd": None,
        "motivo": None,
        "entradas": len(entradas),
        "entradas_incompletas": 0,
        "source_url": fonte.get("url"),
        "observed_at": fonte.get("observed_at"),
    }
    if not entradas:
        resultado["motivo"] = motivo_sem_adaptador
        return resultado
    atual, base, incompletas = _somar_pares(entradas, campo_atual, campo_base)
    resultado["entradas_incompletas"] = incompletas
    if atual is None or base is None:
        resultado["motivo"] = "sem dado nas duas janelas"
        return resultado
    resultado["atual_usd"] = atual
    resultado["base_usd"] = base
    if base > 0:
        resultado["valor"] = atual / base
    if base < base_minima:
        resultado["motivo"] = "base abaixo do minimo"
        return resultado
    resultado["valido"] = resultado["valor"] is not None
    if not resultado["valido"]:
        resultado["motivo"] = "base sem valor positivo"
    return resultado


def _fdv_do_membro(membro: Dict[str, Any]) -> Optional[float]:
    fdv = membro.get("fdv")
    if isinstance(fdv, dict):
        if fdv.get("estado") == "sem_dado":
            return None
        return numero(fdv.get("valor"))
    return numero(fdv)


def componentes(membro_uf: Dict[str, Any], defillama: Dict[str, Any], protocolo: Dict[str, Any]) -> Dict[str, Any]:
    sinal = protocolo["sinal"]
    ids = list(membro_uf.get("protocolos") or [])
    taxas = defillama.get("taxas") or {}
    receita = defillama.get("receita") or {}
    lite = defillama.get("lite") or {}
    c1 = _razao(
        [taxas[identificador] for identificador in ids if identificador in taxas],
        "total30d",
        "total60dto30d",
        float(sinal["c1_base_min_usd"]),
        _fonte_por_url(defillama, URL_TAXAS),
        "sem adaptador de taxas no DefiLlama",
    )
    c2 = _razao(
        [lite[identificador] for identificador in ids if identificador in lite],
        "tvl",
        "tvlPrevMonth",
        float(sinal["c2_base_min_usd"]),
        _fonte_por_url(defillama, URL_LITE),
        "sem TVL no DefiLlama",
    )
    c2["rotulo"] = ROTULO_C2
    fonte_receita = _fonte_por_url(defillama, URL_RECEITA)
    entradas_receita = [receita[identificador] for identificador in ids if identificador in receita]
    valores_receita = [numero(entrada.get("total30d")) for entrada in entradas_receita]
    valores_receita = [item for item in valores_receita if item is not None]
    fdv = _fdv_do_membro(membro_uf)
    c3 = {
        "valor": None,
        "estado": "sem_dado",
        "receita_30d_usd": None,
        "fdv_usd": fdv,
        "motivo": None,
        "rotulo": "receita = proxy DefiLlama",
        "source_url": fonte_receita.get("url"),
        "observed_at": fonte_receita.get("observed_at"),
    }
    if not entradas_receita:
        c3["motivo"] = "sem adaptador de receita no DefiLlama"
    elif not valores_receita:
        c3["motivo"] = "receita 30d sem dado"
    else:
        receita_30d = sum(valores_receita)
        c3["receita_30d_usd"] = receita_30d
        if fdv is None or fdv <= 0:
            c3["motivo"] = "fdv sem dado"
        elif receita_30d == 0:
            c3["valor"] = 0.0
            c3["estado"] = "zero"
        else:
            c3["valor"] = receita_30d * (DIAS_POR_ANO / DIAS_DA_JANELA_DE_RECEITA) / fdv
            c3["estado"] = "ok"
    return {"c1": c1, "c2": c2, "c3": c3}


def _imprimir(linhas: List[str]) -> int:
    texto = "\n".join(linhas)
    if ocorrencias_proibidas(texto):
        print("saida bloqueada: vocabulario proibido detectado", file=sys.stderr)
        return 1
    print(texto)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="fundamentos.py",
        description="Fundamentos do DefiLlama para a descoberta: protocolos, taxas, receita, TVL e hacks, so com campos tipados.",
    )
    subcomandos = parser.add_subparsers(dest="comando")
    baixar = subcomandos.add_parser("baixar", help="baixa o DefiLlama (5 chamadas) e imprime as contagens")
    baixar.add_argument("--offline", action="store_true", help="usa fixtures em vez da rede")
    baixar.add_argument("--fixtures", help="pasta com manifest.json para o modo offline")
    baixar.add_argument("--json", action="store_true", help="imprime as contagens em JSON")
    argumentos = parser.parse_args(argv)
    if argumentos.comando != "baixar":
        parser.print_help()
        return 2
    if argumentos.offline and not argumentos.fixtures:
        print("--offline exige --fixtures", file=sys.stderr)
        return 2
    try:
        if argumentos.offline:
            cliente = Cliente(offline=True, fixtures=Path(argumentos.fixtures), hosts_permitidos=HOSTS_DESCOBERTA)
        else:
            cliente = Cliente.do_ambiente(hosts_permitidos=HOSTS_DESCOBERTA)
    except ErroConfiguracao as erro:
        print(str(erro), file=sys.stderr)
        return 2
    try:
        defillama = baixar_defillama(cliente)
    except (ErroHttp, HostParado) as erro:
        print(f"DefiLlama indisponivel ({nome_sem_distinguir_erro_http(erro)}); rode de novo mais tarde", file=sys.stderr)
        return 3
    estados = estados_por_token(defillama)
    mortos = sum(
        1
        for estado in estados["por_gecko_id"].values()
        if estado["rugged"] or estado["morto_em_todos"]
    )
    contagens = {
        "protocolos": len(defillama["protocolos"]),
        "pais": len(defillama["pais"]),
        "tvl": len(defillama["lite"]),
        "taxas": len(defillama["taxas"]),
        "receita": len(defillama["receita"]),
        "hacks": len(defillama["hacks"]),
        "tokens_com_gecko_id": len(estados["por_gecko_id"]),
        "tokens_com_endereco_d4": len(estados["por_asset_key"]),
        "tokens_com_protocolo_morto": mortos,
        "observed_at": max(fonte["observed_at"] for fonte in defillama["fontes"]),
    }
    if argumentos.json:
        print(json.dumps(contagens, ensure_ascii=False, indent=1, sort_keys=True))
        return 0
    linhas = [f"{chave}: {conteudo}" for chave, conteudo in contagens.items()]
    linhas.append("dados: DefiLlama (series revisaveis; receita e proxy)")
    return _imprimir(linhas)


if __name__ == "__main__":
    raise SystemExit(main())
