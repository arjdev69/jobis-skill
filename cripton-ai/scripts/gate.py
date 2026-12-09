from __future__ import annotations

import math
import unicodedata
import urllib.error
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

import onchain
from comum import REDES, agora_utc, eh_sem_dado, normalizar_endereco, numero, para_datetime, sem_dado, separar_asset_key, valor
from http_util import DETALHE_REDIRECIONAMENTO_FORA_DA_ALLOWLIST, ErroHttp, HostNaoPermitido, HostParado, RedirecionamentoForaDaAllowlist, provedor_de
from mercado import atinge_limiar, liquidez_recalculada, materialidade_dos_pares, pares_do_token, razao_alta_sem_versao, resumo_mercado, soma_das_fracoes
from quarentena import censurar, eh_chave_de_comparacao, extrair, host_exibivel, texto_emissor_exibicao, texto_tipado

MODO_DESCOBRIR = "descobrir"
MODO_INVESTIGAR = "investigar"
MODOS = (MODO_DESCOBRIR, MODO_INVESTIGAR)

VEREDITO_APROVADO = "APROVADO"
VEREDITO_VETO = "VETO"
VEREDITO_NAO_VERIFICADO = "NAO_VERIFICADO"

ESTADO_OK = "ok"
ESTADO_VETO = "veto"
ESTADO_NAO_VERIFICADO = "nao_verificado"
ESTADO_NAO_EXECUTADO = "nao_executado"
ESTADO_PENDENTE = "pendente"

G_ID_DIVERGENTE = "G_ID_DIVERGENTE"
G_SEM_CODIGO = "G_SEM_CODIGO"
G_CLONE_TICKER = "G_CLONE_TICKER"
G_LIQ_INFLADA = "G_LIQ_INFLADA"
G_FDV_LIQ = "G_FDV_LIQ"
G_SO_COMPRAS = "G_SO_COMPRAS"
G_COLAPSO = "G_COLAPSO"
G_DRENAGEM = "G_DRENAGEM"
G_HACK_180D = "G_HACK_180D"
G_PROTOCOLO_MORTO = "G_PROTOCOLO_MORTO"
G_GOPLUS_IS_HONEYPOT = "G_GOPLUS_IS_HONEYPOT"
G_GOPLUS_CANNOT_SELL_ALL = "G_GOPLUS_CANNOT_SELL_ALL"
G_GOPLUS_CANNOT_BUY = "G_GOPLUS_CANNOT_BUY"
G_GOPLUS_SLIPPAGE_MODIFIABLE = "G_GOPLUS_SLIPPAGE_MODIFIABLE"
G_GOPLUS_HIDDEN_OWNER = "G_GOPLUS_HIDDEN_OWNER"
G_GOPLUS_CAN_TAKE_BACK_OWNERSHIP = "G_GOPLUS_CAN_TAKE_BACK_OWNERSHIP"
G_GOPLUS_OWNER_CHANGE_BALANCE = "G_GOPLUS_OWNER_CHANGE_BALANCE"
G_GOPLUS_SELFDESTRUCT = "G_GOPLUS_SELFDESTRUCT"
G_GOPLUS_HONEYPOT_WITH_SAME_CREATOR = "G_GOPLUS_HONEYPOT_WITH_SAME_CREATOR"
G_TAXA_ALTA = "G_TAXA_ALTA"
G_PAUSA_COM_OWNER = "G_PAUSA_COM_OWNER"
G_BLACKLIST_COM_OWNER = "G_BLACKLIST_COM_OWNER"
G_PROXY_ADMIN_EOA = "G_PROXY_ADMIN_EOA"
G_LP_DESTRAVADO = "G_LP_DESTRAVADO"
G_CONCENTRACAO = "G_CONCENTRACAO"
G_HONEYPOT_SIMULADO = "G_HONEYPOT_SIMULADO"
G_TAXA_VENDA_ALTA = "G_TAXA_VENDA_ALTA"
G_CODIGO_NAO_VERIFICADO = "G_CODIGO_NAO_VERIFICADO"

NV_IDENTIDADE = "NV_IDENTIDADE"
NV_GOPLUS_LIMITE = "NV_GOPLUS_LIMITE"
NV_GOPLUS_CODIGO = "NV_GOPLUS_CODIGO"
NV_GOPLUS_SEM_ENDERECO = "NV_GOPLUS_SEM_ENDERECO"
NV_GOPLUS_ORCAMENTO = "NV_GOPLUS_ORCAMENTO"
NV_GOPLUS_CAMPOS_NULOS = "NV_GOPLUS_CAMPOS_NULOS"
NV_HOST_PARADO = "NV_HOST_PARADO"
NV_ERRO_REDE = "NV_ERRO_REDE"
NV_HOST_NAO_PERMITIDO = "NV_HOST_NAO_PERMITIDO"
NV_VENDABILIDADE = "NV_VENDABILIDADE"
NV_PROXY_ADMIN_DESCONHECIDO = "NV_PROXY_ADMIN_DESCONHECIDO"
NV_SOURCIFY = "NV_SOURCIFY"
NV_LIQUIDEZ = "NV_LIQUIDEZ"
NV_ERRO_INTERNO = "NV_ERRO_INTERNO"
NV_HONEYPOT_HEURISTICA = "NV_HONEYPOT_HEURISTICA"

R_MINT_COM_OWNER = "requer_explicacao:mint_com_owner"
R_PROXY_ADMIN_EOA = "requer_explicacao:proxy_admin_eoa"
R_PROXY_ADMIN_DESCONHECIDO = "requer_explicacao:proxy_admin_desconhecido"
R_PAUSA_COM_OWNER = "requer_explicacao:pausa_com_owner"
R_BLACKLIST_COM_OWNER = "requer_explicacao:blacklist_com_owner"
R_OWNER_CHANGE_BALANCE = "requer_explicacao:owner_change_balance"
R_SLIPPAGE_MODIFIABLE = "requer_explicacao:slippage_modifiable"

ROTULO_TOP10 = "top10_acima_80"
ROTULO_PROMOCAO_PAGA = "promocao_paga"
MOTIVO_SIMBOLO_SEM_CHAVE = "chave de comparacao do simbolo ausente (dado antigo ou simbolo vazio); identidade e clone nao comparaveis"
MOTIVO_SIMBOLO_DIFERE_NO_ORIGINAL = "simbolos iguais depois do filtro da quarentena, mas diferentes no texto original do emissor"
MOTIVO_SIMBOLOS_TOP_INDISPONIVEL = "lista de simbolos grandes indisponivel ou sem chave de comparacao (dado antigo)"
ROTULO_POOL_VERSAO_DESCONHECIDA = "pool_versao_desconhecida"
ROTULO_SEM_COBERTURA_HONEYPOT = "sem_cobertura_honeypot"
ROTULO_SINAL_NAO_PROVA = "sinal_nao_prova"
ROTULO_PROTOCOLO_SEM_DADO = "protocolo_sem_dado_defillama"
ROTULO_PAR_INFLADO_FORA_DA_SOMA = "par_inflado_fora_da_soma"
ROTULO_RAZAO_ALTA_SEM_VERSAO = "razao_alta_sem_versao"
ROTULO_CANNOT_SELL_ALL_SEM_DADO = "cannot_sell_all_sem_dado_goplus"
ROTULO_LP_V2_SEM_AVALIACAO = "lp_v2_sem_avaliacao"
MOTIVO_RAZAO_ALTA_SEM_VERSAO_MATERIAL = "par sem versao reconhecida, material, com razao reportada/recalculada acima de liq_razao_v2_max: liquidez nao verificavel"
MOTIVO_RAZAO_ALTA_SEM_VERSAO_CONJUNTO = "pares sem versao reconhecida com razao reportada/recalculada acima de liq_razao_v2_max somam a fracao material da liquidez reportada: liquidez nao verificavel"
MOTIVO_LIQ_INFLADA_CONJUNTO = "pares v2 inflados somam a fracao material da liquidez reportada"
MOTIVO_LP_V2_SO_NO_GOPLUS = "pool v2 so aparece no liquidity_type do GoPlus, sem par v2 nos pares do DEX Screener: nao da para saber se e o maior par"
MOTIVO_LP_V2_MAIOR_PAR = "um par v2 é o maior par do token por liquidez reportada"
MOTIVO_LP_V2_SEM_REPORTADA = "par v2 sem liquidez reportada: nao da para saber se e o maior par"
MOTIVO_LP_V2_MENOR = "nenhum par v2 é o maior par do token por liquidez reportada"
MOTIVO_PARES_SEM_RESPOSTA = "consulta de pares sem resposta"
MOTIVO_PARES_FORA_DO_FORMATO = "consulta de pares com resposta fora do formato"
EFEITO_LP_AVALIADO_PELOS_FUNGIVEIS = "lp_avaliado_pelas_entradas_fungiveis"
CONTAGEM_SO_QUEIMADAS_OU_TRAVADAS = "so_queimadas_ou_travadas"
REGRA_LP_COM_NFT = "so_queimadas_ou_travadas_e_soma_ate_100_mais_tolerancia"
CONTAGEM_TODAS_AS_FUNGIVEIS = "todas_as_fungiveis"
REGRA_LP_SEM_NFT = "consistencia_top_n_lista_cheia_e_soma_ate_100_mais_tolerancia"
CASO_LP_PERCENTUAL_INVALIDO = "percentual_invalido"
CASO_LP_TOTAL_DESCONHECIDO = "total_desconhecido"
CASO_LP_LISTA_COMPLETA = "lista_completa"
CASO_LP_TOP_N = "top_n"
MOTIVO_LP_NAO_AVALIADO = "lp_holders não avaliado"
MOTIVO_LP_COM_NFT_PERCENTUAL_INVALIDO = "com posição NFT, há entrada fungível com percentual desconhecido"
MOTIVO_LP_COM_NFT_ABAIXO_DO_MINIMO = "com posição NFT, as entradas fungíveis queimadas ou travadas somam menos que lp_fungivel_cobertura_min_pct"
MOTIVO_LP_COM_NFT_SOMA_ACIMA = "com posição NFT, a lista é inconsistente: a soma das entradas fungíveis passa de 100 mais lp_lista_tolerancia_pct"
MOTIVO_LP_SEM_NFT_POR_CASO = {
    CASO_LP_PERCENTUAL_INVALIDO: "sem posição NFT, há entrada com percentual desconhecido",
    CASO_LP_TOTAL_DESCONHECIDO: "sem posição NFT e sem lp_holder_count válido, a soma da lista fica abaixo de 100 menos lp_lista_tolerancia_pct",
    CASO_LP_LISTA_COMPLETA: "sem posição NFT e com a lista completa, a soma da lista fica abaixo de 100 menos lp_lista_tolerancia_pct",
    CASO_LP_TOP_N: "sem posição NFT, a lista fica inconsistente com lp_holder_count: a soma mais o menor percentual listado para cada holder de LP fora dela fica abaixo de 100 menos lp_lista_tolerancia_pct",
}
MOTIVO_LP_SEM_NFT_HOLDER_FORA_NO_LIMITE = "sem posição NFT, um holder de LP fora da lista poderia ter lp_destravado_max_pct ou mais"
MOTIVO_LP_SEM_NFT_LISTA_CURTA = "sem posição NFT, a lista é inconsistente com o top N do GoPlus: tem menos entradas que lp_holders_top_n e lp_holder_count indica holders de LP fora dela"
MOTIVO_LP_SEM_NFT_SOMA_ACIMA = "sem posição NFT, a lista é inconsistente: a soma passa de 100 mais lp_lista_tolerancia_pct"
TOLERANCIA_LISTA_LP_MAXIMA_PCT = 10.0
ORIGEM_SOURCIFY_SEM_RESPOSTA_POR_REDE = "sourcify_sem_resposta_por_rede"
ORIGEM_GOPLUS_SEM_RESPOSTA = "goplus_sem_resposta"
ORIGEM_HONEYPOT_SEM_RESPOSTA_POR_REDE = "honeypot_sem_resposta_por_rede"
ORIGEM_POR_CODE_GOPLUS = {2: "goplus_code_2", 5000: "goplus_code_5000"}
NV_DE_FALHA_DE_REDE = frozenset({NV_ERRO_REDE, NV_HOST_PARADO, NV_GOPLUS_LIMITE})
NV_FORA_DE_NV_TRANSITORIOS = NV_DE_FALHA_DE_REDE | {NV_HOST_NAO_PERMITIDO}
ERRO_HOST_FORA_DA_ALLOWLIST = "host fora da allowlist"
ERROS_DE_ALLOWLIST = frozenset({HostNaoPermitido.__name__, RedirecionamentoForaDaAllowlist.__name__})
CAMPOS_NULOS_QUE_O_HONEYPOT_PREENCHE = frozenset({"cannot_sell_all", "buy_tax", "sell_tax"})
LIMITE_DETALHE_ERRO_HTTP = 200
FONTE_LIMIAR_VENDABILIDADE = "arquivo:protocolo/protocolo_descoberta_v1.json#gate.vendas_24h_min_vendabilidade"

FLAGS_GOPLUS_VETO = (
    "is_honeypot",
    "cannot_sell_all",
    "cannot_buy",
    "slippage_modifiable",
    "hidden_owner",
    "can_take_back_ownership",
    "owner_change_balance",
    "selfdestruct",
    "honeypot_with_same_creator",
)
CODIGO_FLAG_GOPLUS = {flag: "G_GOPLUS_" + flag.upper() for flag in FLAGS_GOPLUS_VETO}
EXPLICAVEIS_NO_INVESTIGAR = {
    "owner_change_balance": R_OWNER_CHANGE_BALANCE,
    "slippage_modifiable": R_SLIPPAGE_MODIFIABLE,
}
FLAGS_GOPLUS_OBRIGATORIAS = (
    "is_honeypot",
    "cannot_buy",
    "slippage_modifiable",
    "hidden_owner",
    "can_take_back_ownership",
    "owner_change_balance",
    "selfdestruct",
    "honeypot_with_same_creator",
    "transfer_pausable",
    "is_blacklisted",
    "is_mintable",
    "is_proxy",
    "is_open_source",
)
CAMPOS_GOPLUS = {
    "is_honeypot": "bool01",
    "cannot_sell_all": "bool01",
    "cannot_buy": "bool01",
    "slippage_modifiable": "bool01",
    "personal_slippage_modifiable": "bool01",
    "hidden_owner": "bool01",
    "can_take_back_ownership": "bool01",
    "owner_change_balance": "bool01",
    "selfdestruct": "bool01",
    "honeypot_with_same_creator": "bool01",
    "transfer_pausable": "bool01",
    "is_blacklisted": "bool01",
    "is_whitelisted": "bool01",
    "is_mintable": "bool01",
    "is_proxy": "bool01",
    "is_open_source": "bool01",
    "external_call": "bool01",
    "trading_cooldown": "bool01",
    "is_anti_whale": "bool01",
    "anti_whale_modifiable": "bool01",
    "is_in_dex": "bool01",
    "buy_tax": "numero",
    "sell_tax": "numero",
    "transfer_tax": "numero",
    "owner_address": "endereco",
    "creator_address": "endereco",
    "owner_percent": "numero",
    "creator_percent": "numero",
    "holder_count": "inteiro",
    "lp_holder_count": "inteiro",
    "total_supply": "numero",
    "lp_total_supply": "numero",
}
CAMPOS_HOLDER = {"address": "endereco", "percent": "numero", "is_contract": "bool01", "is_locked": "bool01", "tag": "texto_tipado"}
CAMPOS_DEX_GOPLUS = {"liquidity_type": "texto_tipado", "pair": "id_hex", "pool_manager": "endereco"}
CAMPOS_HONEYPOT = {
    "honeypotResult.isHoneypot": "booleano",
    "simulationSuccess": "booleano",
    "simulationResult.buyTax": "numero",
    "simulationResult.sellTax": "numero",
    "simulationResult.transferTax": "numero",
    "contractCode.isProxy": "booleano",
    "contractCode.openSource": "booleano",
    "honeypotResult.honeypotReason": "texto_tipado",
    "flags": "lista_texto_tipado",
    "summary.riskLevel": "numero",
    "holderAnalysis.holders": "inteiro",
    "holderAnalysis.failed": "inteiro",
}
CAMPOS_SOURCIFY = {
    "match": "texto_tipado",
    "creationMatch": "texto_tipado",
    "runtimeMatch": "texto_tipado",
    "proxyResolution.isProxy": "booleano",
    "proxyResolution.proxyType": "texto_tipado",
    "deployment.deployer": "endereco",
}
MATCHES_SOURCIFY_VALIDOS = ("exact_match", "match")
ENDERECOS_QUEIMA = frozenset({"0x0000000000000000000000000000000000000000", "0x000000000000000000000000000000000000dead"})
LIMIARES_OBRIGATORIOS = (
    "taxa_max_pct",
    "liq_razao_v2_max",
    "fdv_liq_max",
    "so_compras_min_compras",
    "colapso_h24_pct",
    "drenagem_queda_pct",
    "drenagem_janela_dias",
    "hack_janela_dias",
    "vendas_24h_min_vendabilidade",
    "lp_destravado_max_pct",
    "holder_unico_max_pct",
    "top10_rotulo_pct",
    "liq_inflada_fracao_material",
    "lp_fungivel_cobertura_min_pct",
    "lp_lista_tolerancia_pct",
    "lp_holders_top_n",
)
REGRAS_DE_TEXTO_DO_GATE = {
    "cannot_sell_all_ausente": "nv_sem_simulacao_ok",
    "lp_v2_sem_avaliacao": "nv_se_v2_maior_par_e_lp_nao_avaliado",
    "lp_cobertura_com_nft": REGRA_LP_COM_NFT,
    "lp_cobertura_sem_nft": REGRA_LP_SEM_NFT,
    "liq_inflada_conjunto": "soma_das_fracoes_contra_fracao_material",
    "honeypot_so_heuristica": "nv_com_simulacao_ok_e_taxas_no_limite",
    "reavaliacao_nv_rede": "uma_vez_no_fim_do_gate_e_na_retomada_sem_host_parado",
    "nv_reavaliaveis": "rede_sem_allowlist_derivados_de_rede_e_goplus_code_2_ou_5000",
    "protocolo_morto": "deprecated_ou_deadfrom_em_todos_rugged_em_qualquer",
}
ORDEM_ETAPAS = ("G1", "G2", "G0", "G5", "G4", "G3")
NOMES_ETAPAS = ("G0", "G1", "G2", "G3", "G4", "G5")
URL_LLAMA_HACKS = "https://api.llama.fi/hacks"
URL_LLAMA_PROTOCOLOS = "https://api.llama.fi/protocols"
CONTAGENS_ESTADO_LLAMA = ("n_protocolos", "n_deprecated", "n_dead")


def url_goplus(rede: str, endereco: str) -> str:
    return f"https://api.gopluslabs.io/api/v1/token_security/{REDES[rede]['goplus']}?contract_addresses={normalizar_endereco(endereco)}"


def url_honeypot(rede: str, endereco: str) -> Optional[str]:
    cadeia = REDES[rede]["honeypot"]
    if cadeia is None:
        return None
    return f"https://api.honeypot.is/v2/IsHoneypot?address={normalizar_endereco(endereco)}&chainID={REDES[rede]['chain_id']}"


def url_sourcify(rede: str, endereco: str) -> str:
    return f"https://sourcify.dev/server/v2/contract/{REDES[rede]['sourcify']}/{normalizar_endereco(endereco)}?fields=proxyResolution,deployment"


def normalizar_simbolo(simbolo: Any) -> Optional[str]:
    if simbolo is None:
        return None
    texto = unicodedata.normalize("NFKC", str(simbolo)).casefold().strip()
    return texto or None


def _numero_de_v(registro: Any) -> Optional[float]:
    if registro is None or eh_sem_dado(registro):
        return None
    if isinstance(registro, dict):
        return numero(registro.get("valor"))
    return numero(registro)


def _valor_com_a_fonte(dado: Any, fonte: Any) -> Any:
    if dado is None:
        return None
    origem = _fonte(fonte)
    return valor(dado, origem["source_url"], origem["observed_at"])


def _booleano_de_v(registro: Any) -> Optional[bool]:
    if registro is None or eh_sem_dado(registro):
        return None
    if isinstance(registro, dict):
        conteudo = registro.get("valor")
        return None if conteudo is None else _verdadeiro(conteudo)
    return _verdadeiro(registro)


def _verdadeiro(bruto: Any) -> bool:
    if isinstance(bruto, bool):
        return bruto
    if isinstance(bruto, (int, float)):
        return bruto != 0
    if isinstance(bruto, str):
        return bruto.strip().lower() in ("1", "true", "sim", "yes")
    return False


def _morto_desde(bruto: Any) -> bool:
    if bruto is None or bruto is False:
        return False
    if isinstance(bruto, str):
        return bool(bruto.strip())
    return True


def _ids_texto(ids: Any) -> List[str]:
    if not isinstance(ids, (list, tuple, set)):
        return []
    return sorted({str(item) for item in ids if item is not None and str(item).strip()})


def _normalizar_estado_llama(estado_llama: Any, ids_extras: Iterable[Any] = ()) -> Optional[Dict[str, Any]]:
    extras = _ids_texto(list(ids_extras))
    if not isinstance(estado_llama, dict):
        if not extras:
            return None
        return {"deprecated": None, "rugged": None, "deadFrom": None, "morto_em_todos": None, "defillama_ids": extras}
    normalizado = {
        "deprecated": estado_llama.get("deprecated"),
        "rugged": estado_llama.get("rugged"),
        "deadFrom": estado_llama.get("deadFrom"),
        "morto_em_todos": estado_llama.get("morto_em_todos"),
        "defillama_ids": sorted(set(_ids_texto(estado_llama.get("defillama_ids"))) | set(extras)),
    }
    for contagem in CONTAGENS_ESTADO_LLAMA:
        quantidade = estado_llama.get(contagem)
        if isinstance(quantidade, int) and not isinstance(quantidade, bool):
            normalizado[contagem] = quantidade
    return normalizado


def _filtrar_hacks(hacks: Any, ids: List[str]) -> List[Dict[str, Any]]:
    if not isinstance(hacks, list) or not ids:
        return []
    alvo = set(ids)
    filtrados = []
    for hack in hacks:
        if not isinstance(hack, dict):
            continue
        identificador = hack.get("defillamaId")
        if identificador is None or str(identificador) not in alvo:
            continue
        data = hack.get("date")
        filtrados.append({"defillamaId": str(identificador), "date": data if isinstance(data, (int, float, str)) and not isinstance(data, bool) else None})
    return filtrados


def _filtrar_fotos(fotos: Any, chave: str) -> List[Dict[str, Any]]:
    if not isinstance(fotos, list):
        return []
    filtradas = []
    for foto in fotos:
        if not isinstance(foto, dict):
            continue
        if foto.get("asset_key") not in (None, chave):
            continue
        filtradas.append({"data": foto.get("data"), "liquidez_usd": _numero_de_v(foto.get("liquidez_usd"))})
    return filtradas


def _normalizar_simbolos_top(simbolos_top: Any) -> Optional[Dict[str, List[str]]]:
    if not isinstance(simbolos_top, dict):
        return None
    normalizados: Dict[str, List[str]] = {}
    for chave, gecko in simbolos_top.items():
        if not eh_chave_de_comparacao(chave):
            return None
        valores = gecko if isinstance(gecko, (list, tuple, set)) else [gecko]
        normalizados.setdefault(chave, [])
        for item in valores:
            if item is not None and str(item) not in normalizados[chave]:
                normalizados[chave].append(str(item))
    return normalizados


def _fonte(registro: Any) -> Dict[str, Any]:
    if not isinstance(registro, dict):
        return {"source_url": None, "observed_at": None}
    return {"source_url": registro.get("source_url") or registro.get("url"), "observed_at": registro.get("observed_at")}


def _fonte_dos_pares(registro: Any) -> Dict[str, Any]:
    fonte = _fonte(registro)
    fonte["falha"] = registro.get("falha") if isinstance(registro, dict) else None
    return fonte


def _limiares(protocolo: Dict[str, Any]) -> Dict[str, Any]:
    secao = protocolo.get("gate") or {}
    if not isinstance(secao, dict):
        raise ValueError(f"gate no protocolo deve ser objeto JSON; encontrado {type(secao).__name__}")
    limiares = dict(secao)
    _validar_limiares(limiares)
    return limiares


def _validar_limiares(limiares: Dict[str, Any]) -> None:
    ausentes = [nome for nome in LIMIARES_OBRIGATORIOS if numero(limiares.get(nome)) is None]
    if ausentes:
        raise ValueError(f"limiares do gate ausentes no protocolo: {ausentes}")
    fracao_material = numero(limiares.get("liq_inflada_fracao_material"))
    if not 0 < fracao_material <= 1:
        raise ValueError(f"gate.liq_inflada_fracao_material fora do intervalo (0, 1]: {fracao_material}")
    cobertura_minima = numero(limiares.get("lp_fungivel_cobertura_min_pct"))
    if not 1 < cobertura_minima <= 100:
        raise ValueError(f"gate.lp_fungivel_cobertura_min_pct fora do intervalo (1, 100], em pontos percentuais (ex.: 50): {cobertura_minima}")
    tolerancia_lista = numero(limiares.get("lp_lista_tolerancia_pct"))
    if not 0 <= tolerancia_lista <= TOLERANCIA_LISTA_LP_MAXIMA_PCT:
        raise ValueError(f"gate.lp_lista_tolerancia_pct fora do intervalo [0, 10], em pontos percentuais (ex.: 1): {tolerancia_lista}")
    tamanho_top_n = numero(limiares.get("lp_holders_top_n"))
    if not tamanho_top_n.is_integer() or tamanho_top_n < 1:
        raise ValueError(f"gate.lp_holders_top_n deve ser inteiro maior ou igual a 1 (ex.: 10): {tamanho_top_n}")
    divergentes = [nome for nome, suportado in sorted(REGRAS_DE_TEXTO_DO_GATE.items()) if limiares.get(nome) != suportado]
    if divergentes:
        suportados = {nome: REGRAS_DE_TEXTO_DO_GATE[nome] for nome in divergentes}
        raise ValueError(f"regras de texto do gate ausentes ou sem suporte no protocolo: {divergentes}; unico valor suportado: {suportados}")


def validar_protocolo_do_gate(protocolo: Dict[str, Any]) -> None:
    _limiares(protocolo)


def contexto_de_membro(
    membro_ut: Dict[str, Any],
    modo: str,
    protocolo: Dict[str, Any],
    estado_llama: Optional[Dict[str, Any]] = None,
    hacks: Optional[List[Dict[str, Any]]] = None,
    fotos_liquidez: Optional[List[Dict[str, Any]]] = None,
    simbolos_top: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if modo not in MODOS:
        raise ValueError(f"modo invalido: {modo!r}")
    rede, endereco = separar_asset_key(membro_ut["asset_key"])
    chave = f"{rede}:{endereco}"
    gecko_id = texto_tipado(membro_ut.get("gecko_id")) or None
    plataforma_confere: Optional[bool] = None
    contratos = membro_ut.get("contratos")
    if isinstance(contratos, dict) and contratos.get(rede):
        try:
            plataforma_confere = normalizar_endereco(contratos[rede]) == endereco
        except ValueError:
            plataforma_confere = False
    elif gecko_id and membro_ut.get("endereco") and membro_ut.get("rede") == rede:
        try:
            plataforma_confere = normalizar_endereco(membro_ut["endereco"]) == endereco
        except ValueError:
            plataforma_confere = False
    estado = _normalizar_estado_llama(estado_llama, membro_ut.get("protocolos") or [])
    fontes = membro_ut.get("fontes") if isinstance(membro_ut.get("fontes"), dict) else {}
    return {
        "modo": modo,
        "asset_key": chave,
        "rede": rede,
        "endereco": endereco,
        "gecko_id": gecko_id,
        "simbolo_coingecko": membro_ut.get("simbolo"),
        "simbolo_chave_coingecko": _chave_ou_nada(membro_ut.get("simbolo_chave")),
        "decimais_coingecko": None,
        "plataforma_confere": plataforma_confere,
        "pares": list(membro_ut.get("pares") or []),
        "fdv_usd": _numero_de_v(membro_ut.get("fdv")),
        "estado_llama": estado,
        "hacks": _filtrar_hacks(hacks, estado["defillama_ids"] if estado else []),
        "fotos_liquidez": _filtrar_fotos(fotos_liquidez, chave),
        "simbolos_top": _normalizar_simbolos_top(simbolos_top),
        "promocao_paga": _booleano_de_v(membro_ut.get("promocao_paga")),
        "fontes_mercado": _fonte(fontes.get("dexscreener")),
        "fontes_llama": {"source_url": URL_LLAMA_PROTOCOLOS, "observed_at": None} if estado else {"source_url": None, "observed_at": None},
        "limiares": _limiares(protocolo),
    }


def contexto_de_snapshot(
    snapshot: Dict[str, Any],
    protocolo: Dict[str, Any],
    estado_llama: Optional[Dict[str, Any]] = None,
    hacks: Optional[List[Dict[str, Any]]] = None,
    fotos_liquidez: Optional[List[Dict[str, Any]]] = None,
    simbolos_top: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    rede, endereco = separar_asset_key(snapshot["asset_key"])
    chave = f"{rede}:{endereco}"
    identidade = snapshot.get("identidade") or {}
    fonte_coingecko = None
    for fonte in identidade.get("fontes") or []:
        if isinstance(fonte, dict) and fonte.get("fonte") == "coingecko":
            fonte_coingecko = fonte
            break
    plataforma_confere: Optional[bool] = None
    gecko_id = None
    simbolo = None
    simbolo_chave = None
    decimais = None
    if fonte_coingecko is not None:
        gecko_id = texto_tipado(fonte_coingecko.get("gecko_id")) or None
        simbolo = fonte_coingecko.get("symbol")
        simbolo_chave = _chave_ou_nada(fonte_coingecko.get("symbol_chave"))
        decimais = _valor_com_a_fonte(fonte_coingecko.get("decimals"), fonte_coingecko)
        try:
            plataforma_confere = normalizar_endereco(fonte_coingecko.get("endereco_plataforma") or "") == endereco
        except ValueError:
            plataforma_confere = False
    mercado = snapshot.get("mercado") or {}
    estado = _normalizar_estado_llama(estado_llama)
    return {
        "modo": MODO_INVESTIGAR,
        "asset_key": chave,
        "rede": rede,
        "endereco": endereco,
        "gecko_id": gecko_id,
        "simbolo_coingecko": simbolo,
        "simbolo_chave_coingecko": simbolo_chave,
        "decimais_coingecko": decimais,
        "plataforma_confere": plataforma_confere,
        "pares": list(mercado.get("pares") or []),
        "fdv_usd": _numero_de_v(mercado.get("fdv_usd")),
        "estado_llama": estado,
        "hacks": _filtrar_hacks(hacks, estado["defillama_ids"] if estado else []),
        "fotos_liquidez": _filtrar_fotos(fotos_liquidez, chave),
        "simbolos_top": _normalizar_simbolos_top(simbolos_top),
        "promocao_paga": _booleano_de_v(mercado.get("promocao_paga")),
        "fontes_mercado": _fonte_dos_pares(mercado.get("fonte_pares")),
        "fontes_llama": {"source_url": URL_LLAMA_PROTOCOLOS, "observed_at": None} if estado else {"source_url": None, "observed_at": None},
        "limiares": _limiares(protocolo),
    }


def _detalhe_curto(bruto: Any) -> Optional[str]:
    exibido = texto_emissor_exibicao(bruto, LIMITE_DETALHE_ERRO_HTTP) if bruto else None
    if not exibido:
        return None
    censurado, _tipos = censurar(exibido)
    return censurado[:LIMITE_DETALHE_ERRO_HTTP] or None


def _causa_de_rede(erro: BaseException) -> Optional[str]:
    origem = erro.__cause__ if erro.__cause__ is not None else erro.__context__
    if not isinstance(origem, OSError):
        return None
    motivo = origem.reason if isinstance(origem, urllib.error.URLError) else None
    if isinstance(motivo, BaseException):
        return f"{type(origem).__name__}/{type(motivo).__name__}"
    return type(origem).__name__


def _erro_http(erro: Exception) -> Dict[str, Any]:
    if isinstance(erro, RedirecionamentoForaDaAllowlist):
        status = erro.status if isinstance(erro.status, int) and not isinstance(erro.status, bool) else None
        host_destino = host_exibivel(erro.host_destino)
        return {
            "tipo": type(erro).__name__,
            "status": status,
            "detalhe": DETALHE_REDIRECIONAMENTO_FORA_DA_ALLOWLIST.format(host=host_destino)[:LIMITE_DETALHE_ERRO_HTTP],
            "host_destino": host_destino,
        }
    if isinstance(erro, HostParado):
        return {"tipo": type(erro).__name__, "status": None, "detalhe": texto_tipado(f"host parado apos limites seguidos: {erro.host}", LIMITE_DETALHE_ERRO_HTTP)}
    if not isinstance(erro, ErroHttp):
        return {"tipo": type(erro).__name__, "status": None, "detalhe": None}
    status = erro.status if isinstance(erro.status, int) and not isinstance(erro.status, bool) else None
    registro = {"tipo": type(erro).__name__, "status": status, "detalhe": _detalhe_curto(erro.detalhe)}
    causa = _causa_de_rede(erro) if status is None else None
    if causa is not None:
        registro["causa"] = causa
    return registro


def _falhas_rpc_com_erro_http(cliente: Any, falhas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    erros_http = getattr(cliente, "erros_http", None)
    erros_por_url = erros_http if isinstance(erros_http, dict) else {}
    registradas = []
    for falha in falhas:
        registro = dict(falha)
        tipo = registro.get("erro")
        if tipo in (ErroHttp.__name__, HostParado.__name__, RedirecionamentoForaDaAllowlist.__name__):
            gravado = erros_por_url.get(registro.get("url"))
            registro["erro_http"] = gravado if isinstance(gravado, dict) and gravado.get("tipo") == tipo else {"tipo": tipo, "status": None, "detalhe": None}
        registradas.append(registro)
    return registradas


class _ClienteContado:
    def __init__(self, cliente: Any):
        self._cliente = cliente
        self.chamadas = {"goplus": 0, "honeypot": 0, "sourcify": 0, "rpc": 0}
        self.erros_http: Dict[str, Dict[str, Any]] = {}

    def _contar(self, url: str) -> None:
        try:
            _host, provedor = provedor_de(url)
        except HostNaoPermitido:
            return
        if provedor in self.chamadas:
            self.chamadas[provedor] += 1

    def _requisitar(self, executar: Callable[[], Any], url: str) -> Any:
        parado_antes = self._cliente.esta_parado(url)
        try:
            resposta = executar()
        except RedirecionamentoForaDaAllowlist as erro:
            self.erros_http[url] = _erro_http(erro)
            self._contar(url)
            raise
        except HostNaoPermitido:
            raise
        except (ErroHttp, HostParado) as erro:
            self.erros_http[url] = _erro_http(erro)
            if not parado_antes:
                self._contar(url)
            raise
        if not getattr(resposta, "de_cache", False):
            self._contar(url)
        return resposta

    def get_json(self, url: str, **opcoes: Any) -> Any:
        return self._requisitar(lambda: self._cliente.get_json(url, **opcoes), url)

    def post_json(self, url: str, corpo: Any, **opcoes: Any) -> Any:
        return self._requisitar(lambda: self._cliente.post_json(url, corpo, **opcoes), url)

    def esta_parado(self, url_ou_host: str) -> bool:
        return self._cliente.esta_parado(url_ou_host)


def _acrescentar(lista: List[str], codigo: str) -> None:
    if codigo not in lista:
        lista.append(codigo)


class _Etapa:
    def __init__(self, source_url: Optional[str] = None, observed_at: Optional[str] = None):
        self.vetos: List[str] = []
        self.nao_verificado: List[str] = []
        self.rotulos: List[str] = []
        self.requer_explicacao: List[str] = []
        self.brutos: Dict[str, Any] = {}
        self.source_url = source_url
        self.observed_at = observed_at
        self.pendente = False

    def veto(self, codigo: str) -> None:
        _acrescentar(self.vetos, codigo)

    def nv(self, codigo: str) -> None:
        _acrescentar(self.nao_verificado, codigo)

    def rotulo(self, codigo: str) -> None:
        _acrescentar(self.rotulos, codigo)

    def requer(self, codigo: str) -> None:
        _acrescentar(self.requer_explicacao, codigo)

    def estado(self) -> str:
        if self.vetos:
            return ESTADO_VETO
        if self.nao_verificado:
            return ESTADO_NAO_VERIFICADO
        if self.pendente:
            return ESTADO_PENDENTE
        return ESTADO_OK

    def falha_de_rede(self, erro: Exception) -> None:
        self.brutos["erro"] = f"falha de rede: {type(erro).__name__}"
        self.brutos["erro_http"] = _erro_http(erro)

    def falha_de_allowlist(self, erro: HostNaoPermitido) -> None:
        self.brutos["erro"] = ERRO_HOST_FORA_DA_ALLOWLIST
        self.brutos["erro_http"] = _erro_http(erro)
        self.nv(NV_HOST_NAO_PERMITIDO)

    def registro(self) -> Dict[str, Any]:
        return {
            "estado": self.estado(),
            "brutos": self.brutos,
            "source_url": self.source_url,
            "observed_at": self.observed_at,
            "vetos": list(self.vetos),
            "nao_verificado": list(self.nao_verificado),
            "rotulos": list(self.rotulos),
            "requer_explicacao": list(self.requer_explicacao),
        }


def _registro_nao_executado() -> Dict[str, Any]:
    return {
        "estado": ESTADO_NAO_EXECUTADO,
        "brutos": {},
        "source_url": None,
        "observed_at": None,
        "vetos": [],
        "nao_verificado": [],
        "rotulos": [],
        "requer_explicacao": [],
    }


def _pares_do_contexto(contexto: Dict[str, Any]) -> List[Dict[str, Any]]:
    pares = [par for par in contexto.get("pares") or [] if isinstance(par, dict)]
    return pares_do_token(pares, contexto["endereco"], contexto["rede"])


def _resumo_pares(contexto: Dict[str, Any]) -> Dict[str, Any]:
    return resumo_mercado(_pares_do_contexto(contexto), numero(contexto["limiares"]["liq_razao_v2_max"]))


def _instante(bruto: Any) -> Optional[datetime]:
    if bruto is None or isinstance(bruto, bool):
        return None
    if isinstance(bruto, (int, float)):
        segundos = float(bruto) / 1000.0 if float(bruto) > 1e11 else float(bruto)
        try:
            return datetime.fromtimestamp(segundos, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    texto = str(bruto).strip()
    try:
        return para_datetime(texto)
    except ValueError:
        pass
    try:
        convertido = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None
    if convertido.tzinfo is None:
        convertido = convertido.replace(tzinfo=timezone.utc)
    return convertido.astimezone(timezone.utc)


def _etapa_g1(cliente: Any, contexto: Dict[str, Any], compartilhado: Dict[str, Any], orcamento: Dict[str, Any]) -> _Etapa:
    limiares = contexto["limiares"]
    fonte = contexto.get("fontes_mercado") or {}
    etapa = _Etapa(fonte.get("source_url"), fonte.get("observed_at"))
    razao_maxima = numero(limiares["liq_razao_v2_max"])
    pares = _pares_do_contexto(contexto)
    if not pares and (not etapa.observed_at or fonte.get("falha")):
        motivo = MOTIVO_PARES_FORA_DO_FORMATO if etapa.observed_at else MOTIVO_PARES_SEM_RESPOSTA
        etapa.brutos["n_pares"] = sem_dado(motivo, etapa.source_url, etapa.observed_at)
        etapa.brutos["motivo"] = motivo
        etapa.nv(NV_LIQUIDEZ)
        return etapa
    etapa.brutos["n_pares"] = len(pares)
    if not pares:
        etapa.brutos["motivo"] = "sem pares do token nas redes do v0"
        etapa.nv(NV_LIQUIDEZ)
        return etapa
    fracao_material = numero(limiares["liq_inflada_fracao_material"])
    materialidade = materialidade_dos_pares(pares, fracao_material)
    por_par = []
    inflados_fora_da_soma = []
    sem_versao_materiais = []
    pesos_inflados = []
    pesos_razao_alta_sem_versao = []
    inflado_material_isolado = False
    for par, peso in zip(pares, materialidade["pares"]):
        liquidez = liquidez_recalculada(par, razao_maxima)
        razao_alta = razao_alta_sem_versao(liquidez, razao_maxima)
        por_par.append(
            {
                "endereco_par": par.get("endereco_par"),
                "dex_id": par.get("dex_id"),
                "versao": par.get("versao"),
                "reportada_usd": liquidez["reportada"],
                "recalculada_usd": liquidez["recalculada"],
                "razao": liquidez["razao"],
                "inflada": liquidez["inflada"],
                "conservadora_usd": liquidez["conservadora"],
                "razao_alta_sem_versao": razao_alta,
                "fracao_da_reportada": peso["fracao_da_reportada"],
                "maior_por_reportada": peso["maior_por_reportada"],
                "material": peso["material"],
            }
        )
        if liquidez["inflada"]:
            pesos_inflados.append(peso)
            if peso["material"] is False:
                inflados_fora_da_soma.append(par.get("endereco_par"))
                etapa.rotulo(ROTULO_PAR_INFLADO_FORA_DA_SOMA)
            else:
                inflado_material_isolado = True
                etapa.veto(G_LIQ_INFLADA)
        if par.get("versao") is None:
            etapa.rotulo(ROTULO_POOL_VERSAO_DESCONHECIDA)
            if razao_alta:
                pesos_razao_alta_sem_versao.append(peso)
                if peso["material"] is False:
                    etapa.rotulo(ROTULO_RAZAO_ALTA_SEM_VERSAO)
                else:
                    sem_versao_materiais.append(par.get("endereco_par"))
    etapa.brutos["pares"] = por_par
    etapa.brutos["materialidade"] = {
        "fracao_material": fracao_material,
        "soma_reportada_usd": materialidade["soma_reportada_usd"],
        "maior_reportada_usd": materialidade["maior_reportada_usd"],
        "n_pares_com_reportada": materialidade["n_pares_com_reportada"],
    }
    etapa.brutos["pares_inflados_fora_da_soma"] = inflados_fora_da_soma
    etapa.brutos["pares_razao_alta_sem_versao_materiais"] = sem_versao_materiais
    conjunto_inflados = soma_das_fracoes(pesos_inflados, fracao_material)
    conjunto_sem_versao = soma_das_fracoes(pesos_razao_alta_sem_versao, fracao_material)
    conjunto_inflados["efeito"] = G_LIQ_INFLADA if conjunto_inflados["atinge_fracao_material"] else None
    conjunto_sem_versao["efeito"] = NV_LIQUIDEZ if conjunto_sem_versao["atinge_fracao_material"] else None
    etapa.brutos["liq_inflada_conjunto"] = {
        "regra": limiares["liq_inflada_conjunto"],
        "fracao_material": fracao_material,
        "inflados": conjunto_inflados,
        "razao_alta_sem_versao": conjunto_sem_versao,
    }
    if conjunto_inflados["atinge_fracao_material"]:
        if not inflado_material_isolado:
            etapa.brutos["motivo_liq_inflada"] = MOTIVO_LIQ_INFLADA_CONJUNTO
        etapa.veto(G_LIQ_INFLADA)
    if sem_versao_materiais:
        etapa.brutos["motivo_razao_alta_sem_versao"] = MOTIVO_RAZAO_ALTA_SEM_VERSAO_MATERIAL
        etapa.nv(NV_LIQUIDEZ)
    elif conjunto_sem_versao["atinge_fracao_material"]:
        etapa.brutos["motivo_razao_alta_sem_versao"] = MOTIVO_RAZAO_ALTA_SEM_VERSAO_CONJUNTO
        etapa.nv(NV_LIQUIDEZ)
    resumo = resumo_mercado(pares, razao_maxima)
    liquidez_soma = resumo["liquidez_soma_usd"]
    etapa.brutos["liquidez_soma_usd"] = liquidez_soma
    etapa.brutos["liquidez_maior_par_usd"] = resumo["liquidez_maior_par_usd"]
    fdv = numero(contexto.get("fdv_usd"))
    origem_fdv = "contexto"
    if fdv is None:
        fdvs_pares = [numero(par.get("fdv")) for par in pares if numero(par.get("fdv")) is not None]
        fdv = max(fdvs_pares) if fdvs_pares else None
        origem_fdv = "maior fdv dos pares" if fdv is not None else None
    etapa.brutos["fdv_usd"] = fdv
    etapa.brutos["fdv_origem"] = origem_fdv
    razao_fdv = None
    if liquidez_soma is None:
        if not etapa.vetos:
            etapa.brutos["motivo"] = "liquidez sem cotacao suficiente para recalcular"
            etapa.nv(NV_LIQUIDEZ)
    elif fdv is None:
        etapa.brutos["motivo"] = "fdv sem dado"
        etapa.nv(NV_LIQUIDEZ)
    elif liquidez_soma <= 0:
        etapa.veto(G_FDV_LIQ)
    else:
        razao_fdv = fdv / liquidez_soma
        if razao_fdv > numero(limiares["fdv_liq_max"]):
            etapa.veto(G_FDV_LIQ)
    etapa.brutos["fdv_liquidez_razao"] = razao_fdv
    compras = resumo["compras_24h"]
    vendas = resumo["vendas_24h"]
    etapa.brutos["compras_24h"] = compras
    etapa.brutos["vendas_24h"] = vendas
    if vendas == 0 and compras is not None and compras > numero(limiares["so_compras_min_compras"]):
        etapa.veto(G_SO_COMPRAS)
    maior_par = resumo["maior_par"] or {}
    variacao_h24 = numero(maior_par.get("variacao_h24"))
    etapa.brutos["variacao_h24_maior_par_pct"] = variacao_h24
    if variacao_h24 is not None and variacao_h24 <= numero(limiares["colapso_h24_pct"]):
        etapa.veto(G_COLAPSO)
    agora = para_datetime(agora_utc())
    inicio_janela = agora - timedelta(days=numero(limiares["drenagem_janela_dias"]))
    fotos_na_janela = []
    for foto in contexto.get("fotos_liquidez") or []:
        instante = _instante(foto.get("data"))
        liquidez_foto = numero(foto.get("liquidez_usd"))
        if instante is None or liquidez_foto is None or instante < inicio_janela or instante > agora:
            continue
        fotos_na_janela.append(liquidez_foto)
    maximo = max(fotos_na_janela) if fotos_na_janela else None
    queda_pct = None
    if maximo is not None and maximo > 0 and liquidez_soma is not None:
        queda_pct = (maximo - liquidez_soma) / maximo * 100.0
        if queda_pct > numero(limiares["drenagem_queda_pct"]):
            etapa.veto(G_DRENAGEM)
    etapa.brutos["drenagem"] = {
        "janela_dias": numero(limiares["drenagem_janela_dias"]),
        "n_fotos_na_janela": len(fotos_na_janela),
        "maximo_janela_usd": maximo,
        "atual_usd": liquidez_soma,
        "queda_pct": queda_pct,
    }
    compartilhado["vendas_24h"] = vendas
    return etapa


def _etapa_g2(cliente: Any, contexto: Dict[str, Any], compartilhado: Dict[str, Any], orcamento: Dict[str, Any]) -> _Etapa:
    limiares = contexto["limiares"]
    estado = contexto.get("estado_llama")
    fonte = contexto.get("fontes_llama") or {}
    etapa = _Etapa(fonte.get("source_url"), fonte.get("observed_at"))
    if estado is None:
        etapa.rotulo(ROTULO_PROTOCOLO_SEM_DADO)
        etapa.brutos["ligado_defillama"] = False
        etapa.brutos["motivo"] = "sem dado do DefiLlama nesta coleta: hack, rugged, deprecated e deadFrom nao verificados"
        return etapa
    agora = para_datetime(agora_utc())
    inicio = agora - timedelta(days=numero(limiares["hack_janela_dias"]))
    recentes = []
    for hack in contexto.get("hacks") or []:
        instante = _instante(hack.get("date"))
        if instante is None or instante >= inicio:
            recentes.append({"defillamaId": hack.get("defillamaId"), "date": hack.get("date"), "data_conhecida": instante is not None})
    if recentes:
        etapa.veto(G_HACK_180D)
        etapa.source_url = URL_LLAMA_HACKS
    etapa.brutos["ligado_defillama"] = estado is not None
    etapa.brutos["hacks_na_janela"] = recentes
    etapa.brutos["hack_janela_dias"] = numero(limiares["hack_janela_dias"])
    if estado is not None:
        etapa.brutos["deprecated"] = estado.get("deprecated")
        etapa.brutos["rugged"] = estado.get("rugged")
        etapa.brutos["deadFrom"] = estado.get("deadFrom")
        etapa.brutos["morto_em_todos"] = estado.get("morto_em_todos")
        etapa.brutos["defillama_ids"] = estado.get("defillama_ids")
        etapa.brutos["regra_protocolo_morto"] = limiares["protocolo_morto"]
        for contagem in CONTAGENS_ESTADO_LLAMA:
            if contagem in estado:
                etapa.brutos[contagem] = estado[contagem]
        if (
            _verdadeiro(estado.get("deprecated"))
            or _verdadeiro(estado.get("rugged"))
            or _morto_desde(estado.get("deadFrom"))
            or _verdadeiro(estado.get("morto_em_todos"))
        ):
            etapa.veto(G_PROTOCOLO_MORTO)
    return etapa


def _chave_ou_nada(chave: Any) -> Optional[str]:
    return chave if eh_chave_de_comparacao(chave) else None


def _clone_de(chave: Optional[str], simbolos_top: Dict[str, List[str]], gecko_id: Optional[str]) -> Optional[str]:
    if chave is None or chave not in simbolos_top:
        return None
    donos = simbolos_top[chave]
    if gecko_id is not None and gecko_id in donos:
        return None
    return donos[0] if donos else None


def _so_falhas_de_allowlist(falhas: Any) -> bool:
    return isinstance(falhas, list) and bool(falhas) and all(isinstance(falha, dict) and falha.get("erro") in ERROS_DE_ALLOWLIST for falha in falhas)


def _nv_de_falha_rpc(cliente: Any, rede: str, falhas: Any = None) -> str:
    if all(cliente.esta_parado(url) for url in REDES[rede]["rpcs"]):
        return NV_HOST_PARADO
    if _so_falhas_de_allowlist(falhas):
        return NV_HOST_NAO_PERMITIDO
    return NV_ERRO_REDE


def _etapa_g0(cliente: Any, contexto: Dict[str, Any], compartilhado: Dict[str, Any], orcamento: Dict[str, Any]) -> _Etapa:
    etapa = _Etapa()
    gecko_id = contexto.get("gecko_id")
    simbolo_coingecko = contexto.get("simbolo_coingecko")
    chave_coingecko = _chave_ou_nada(contexto.get("simbolo_chave_coingecko"))
    plataforma_confere = contexto.get("plataforma_confere")
    simbolos_top = contexto.get("simbolos_top")
    etapa.brutos.update(
        {
            "gecko_id": gecko_id,
            "simbolo_coingecko": simbolo_coingecko,
            "decimais_coingecko": contexto.get("decimais_coingecko"),
            "plataforma_confere": plataforma_confere,
            "simbolos_top_disponivel": simbolos_top is not None,
        }
    )
    if plataforma_confere is False:
        etapa.veto(G_ID_DIVERGENTE)
    elif plataforma_confere is None:
        etapa.brutos["motivo_plataforma"] = "contrato nao confirmado pela plataforma do CoinGecko"
        etapa.nv(NV_IDENTIDADE)
    if simbolo_coingecko is None:
        etapa.nv(NV_IDENTIDADE)
    elif chave_coingecko is None:
        etapa.brutos["motivo_simbolo"] = MOTIVO_SIMBOLO_SEM_CHAVE
        etapa.nv(NV_IDENTIDADE)
    if simbolos_top is None:
        etapa.brutos["motivo_clone"] = MOTIVO_SIMBOLOS_TOP_INDISPONIVEL
        etapa.nv(NV_IDENTIDADE)
    else:
        clone = _clone_de(chave_coingecko, simbolos_top, gecko_id)
        if clone is not None:
            etapa.brutos["clone_de"] = clone
            etapa.veto(G_CLONE_TICKER)
    try:
        token = onchain.ler_token(cliente, contexto["rede"], contexto["endereco"])
    except onchain.ErroOnchain as erro:
        etapa.brutos["erro_rpc"] = _falhas_rpc_com_erro_http(cliente, erro.falhas)
        etapa.nv(_nv_de_falha_rpc(cliente, contexto["rede"], erro.falhas))
        return etapa
    etapa.source_url = token["source_url"]
    etapa.observed_at = token["observed_at"]
    etapa.brutos.update(
        {
            "name": token["name"],
            "symbol": token["symbol"],
            "decimals": token["decimals"],
            "tem_codigo": token["tem_codigo"],
            "falhas_rpc": token.get("falhas") or [],
        }
    )
    if not token["tem_codigo"]:
        etapa.veto(G_SEM_CODIGO)
        return etapa
    chave_onchain = _chave_ou_nada(token.get("symbol_chave"))
    if token["symbol"] is None or token["decimals"] is None:
        etapa.nv(NV_IDENTIDADE)
    if token["symbol"] is not None and chave_onchain is None:
        etapa.brutos["motivo_simbolo"] = MOTIVO_SIMBOLO_SEM_CHAVE
        etapa.nv(NV_IDENTIDADE)
    if chave_onchain is not None and chave_coingecko is not None and chave_onchain != chave_coingecko:
        if normalizar_simbolo(token["symbol"]) == normalizar_simbolo(simbolo_coingecko):
            etapa.brutos["motivo_simbolo"] = MOTIVO_SIMBOLO_DIFERE_NO_ORIGINAL
        etapa.veto(G_ID_DIVERGENTE)
    decimais_coingecko = _numero_de_v(contexto.get("decimais_coingecko"))
    if decimais_coingecko is not None and token["decimals"] is not None and int(decimais_coingecko) != token["decimals"]:
        etapa.veto(G_ID_DIVERGENTE)
    if simbolos_top is not None:
        clone = _clone_de(chave_onchain, simbolos_top, gecko_id)
        if clone is not None:
            etapa.brutos["clone_de"] = clone
            etapa.veto(G_CLONE_TICKER)
    return etapa


def _etapa_g5(cliente: Any, contexto: Dict[str, Any], compartilhado: Dict[str, Any], orcamento: Dict[str, Any]) -> _Etapa:
    url = url_sourcify(contexto["rede"], contexto["endereco"])
    etapa = _Etapa(url)
    sourcify: Dict[str, Any] = {"respondeu": False, "verificado": False, "is_proxy": None, "falha_de_rede": False}
    compartilhado["sourcify"] = sourcify
    try:
        resposta = cliente.get_json(url, aceitar_status=(200, 404))
    except HostParado as erro:
        etapa.brutos["erro"] = "host parado"
        etapa.brutos["erro_http"] = _erro_http(erro)
        etapa.pendente = True
        sourcify["falha_de_rede"] = True
        return etapa
    except (ErroHttp, HostNaoPermitido) as erro:
        etapa.falha_de_rede(erro)
        etapa.pendente = True
        sourcify["falha_de_rede"] = not isinstance(erro, HostNaoPermitido)
        return etapa
    etapa.observed_at = resposta.observed_at
    sourcify["respondeu"] = True
    etapa.brutos["status_http"] = resposta.status
    if resposta.status == 404 or not isinstance(resposta.dados, dict):
        etapa.brutos["match"] = None
        etapa.pendente = True
        return etapa
    campos = extrair(resposta.dados, CAMPOS_SOURCIFY)
    implementacoes = []
    bruto_impl = (resposta.dados.get("proxyResolution") or {}).get("implementations") if isinstance(resposta.dados.get("proxyResolution"), dict) else None
    if isinstance(bruto_impl, list):
        for item in bruto_impl[:10]:
            endereco_impl = extrair(item, {"address": "endereco"})["address"] if isinstance(item, dict) else None
            if endereco_impl:
                implementacoes.append(endereco_impl)
    etapa.brutos.update(
        {
            "match": campos["match"],
            "creationMatch": campos["creationMatch"],
            "runtimeMatch": campos["runtimeMatch"],
            "is_proxy": campos["proxyResolution.isProxy"],
            "proxy_type": campos["proxyResolution.proxyType"],
            "implementacoes": implementacoes,
            "deployer": campos["deployment.deployer"],
        }
    )
    sourcify["is_proxy"] = campos["proxyResolution.isProxy"]
    sourcify["verificado"] = campos["match"] in MATCHES_SOURCIFY_VALIDOS
    if not sourcify["verificado"]:
        etapa.pendente = True
    return etapa


def _analise_honeypot(campos: Dict[str, Any]) -> Dict[str, Any]:
    holders = campos["holderAnalysis.holders"]
    falhas = campos["holderAnalysis.failed"]
    fracao_falha = None
    if holders is not None and holders > 0 and falhas is not None and 0 <= falhas <= holders:
        fracao_falha = falhas / holders
    return {
        "honeypot_reason": campos["honeypotResult.honeypotReason"] or None,
        "flags": campos["flags"],
        "risk_level": campos["summary.riskLevel"],
        "holders": holders,
        "failed": falhas,
        "fracao_falha": fracao_falha,
    }


def _taxas_simuladas_no_limite(taxas: Iterable[Optional[float]], taxa_maxima: float) -> bool:
    return all(taxa is not None and 0 <= taxa <= taxa_maxima for taxa in taxas)


def _etapa_g4(cliente: Any, contexto: Dict[str, Any], compartilhado: Dict[str, Any], orcamento: Dict[str, Any]) -> _Etapa:
    limiares = contexto["limiares"]
    taxa_maxima = numero(limiares["taxa_max_pct"])
    minimo_vendas = numero(limiares["vendas_24h_min_vendabilidade"])
    url = url_honeypot(contexto["rede"], contexto["endereco"])
    etapa = _Etapa(url)
    vendas = compartilhado.get("vendas_24h")
    if "vendas_24h" not in compartilhado:
        vendas = _resumo_pares(contexto)["vendas_24h"]
    fonte_mercado = contexto.get("fontes_mercado") or {}
    if vendas is not None and fonte_mercado.get("source_url") and fonte_mercado.get("observed_at"):
        etapa.brutos["vendas_24h"] = valor(vendas, fonte_mercado["source_url"], fonte_mercado["observed_at"])
    else:
        etapa.brutos["vendas_24h"] = sem_dado("vendas em 24h sem fonte de mercado")
    etapa.brutos["vendas_24h_minimo"] = valor(minimo_vendas, FONTE_LIMIAR_VENDABILIDADE, agora_utc())
    simulacao_ok = False
    compartilhado["honeypot_simulacao_ok"] = False
    compartilhado["honeypot_falha_de_rede"] = False
    if url is None:
        etapa.brutos["cobertura"] = "rede sem cobertura do Honeypot.is"
        etapa.rotulo(ROTULO_SEM_COBERTURA_HONEYPOT)
    else:
        try:
            resposta = cliente.get_json(url, aceitar_status=(200, 404))
        except HostParado as erro:
            etapa.brutos["erro"] = "host parado"
            etapa.brutos["erro_http"] = _erro_http(erro)
            etapa.nv(NV_HOST_PARADO)
            compartilhado["honeypot_falha_de_rede"] = True
            return etapa
        except HostNaoPermitido as erro:
            etapa.falha_de_allowlist(erro)
            return etapa
        except ErroHttp as erro:
            etapa.falha_de_rede(erro)
            etapa.nv(NV_ERRO_REDE)
            compartilhado["honeypot_falha_de_rede"] = True
            return etapa
        etapa.observed_at = resposta.observed_at
        etapa.brutos["status_http"] = resposta.status
        if resposta.status == 404:
            etapa.brutos["cobertura"] = "sem_cobertura"
            etapa.rotulo(ROTULO_SEM_COBERTURA_HONEYPOT)
        else:
            campos = extrair(resposta.dados if isinstance(resposta.dados, dict) else {}, CAMPOS_HONEYPOT)
            eh_honeypot = campos["honeypotResult.isHoneypot"]
            sucesso = campos["simulationSuccess"]
            taxa_compra = campos["simulationResult.buyTax"]
            taxa_venda = campos["simulationResult.sellTax"]
            taxa_transferencia = campos["simulationResult.transferTax"]
            etapa.brutos.update(
                {
                    "cobertura": "coberto",
                    "is_honeypot": eh_honeypot,
                    "simulation_success": sucesso,
                    "taxa_compra_pct": taxa_compra,
                    "taxa_venda_pct": taxa_venda,
                    "taxa_transferencia_pct": taxa_transferencia,
                    "is_proxy": campos["contractCode.isProxy"],
                    "open_source": campos["contractCode.openSource"],
                }
            )
            compartilhado["honeypot_taxas"] = {"compra": taxa_compra, "venda": taxa_venda}
            taxas_no_limite = _taxas_simuladas_no_limite((taxa_compra, taxa_venda, taxa_transferencia), taxa_maxima)
            efeito_honeypot = None
            if sucesso is True and eh_honeypot is True and taxas_no_limite:
                efeito_honeypot = NV_HONEYPOT_HEURISTICA
                etapa.nv(NV_HONEYPOT_HEURISTICA)
            elif eh_honeypot is True or sucesso is False:
                efeito_honeypot = G_HONEYPOT_SIMULADO
                etapa.veto(G_HONEYPOT_SIMULADO)
            etapa.brutos["honeypot_heuristica"] = dict(
                _analise_honeypot(campos),
                regra=limiares["honeypot_so_heuristica"],
                taxas_no_limite=taxas_no_limite,
                efeito=efeito_honeypot,
            )
            if taxa_venda is not None and taxa_venda > taxa_maxima:
                etapa.veto(G_TAXA_VENDA_ALTA)
            if (taxa_compra is not None and taxa_compra > taxa_maxima) or (taxa_transferencia is not None and taxa_transferencia > taxa_maxima):
                etapa.veto(G_TAXA_ALTA)
            simulacao_ok = sucesso is True and eh_honeypot is False
            compartilhado["honeypot_simulacao_ok"] = simulacao_ok
    if etapa.vetos:
        return etapa
    if simulacao_ok:
        etapa.brutos["prova_vendabilidade"] = "simulacao"
    elif vendas is not None and vendas >= minimo_vendas:
        etapa.brutos["prova_vendabilidade"] = "vendas_24h"
    else:
        etapa.brutos["prova_vendabilidade"] = None
        etapa.nv(NV_VENDABILIDADE)
    return etapa


def _estado_owner(entrada: Dict[str, Any]) -> Tuple[str, Optional[str]]:
    if "owner_address" not in entrada or entrada.get("owner_address") is None:
        return "desconhecido", None
    texto = str(entrada.get("owner_address")).strip()
    if not texto:
        return "vazio", None
    try:
        endereco = normalizar_endereco(texto)
    except ValueError:
        return "desconhecido", None
    if endereco in ENDERECOS_QUEIMA:
        return "renunciado", endereco
    return "ativo", endereco


def _percentual(fracao: Optional[float]) -> Optional[float]:
    return fracao * 100.0 if fracao is not None else None


def _holders(bruto: Any) -> Optional[List[Dict[str, Any]]]:
    if not isinstance(bruto, list) or not bruto:
        return None
    lista = []
    for item in bruto[:50]:
        if not isinstance(item, dict):
            continue
        campos = extrair(item, CAMPOS_HOLDER)
        lista.append(
            {
                "endereco": campos["address"],
                "percentual": _percentual(campos["percent"]),
                "eh_contrato": campos["is_contract"],
                "travado": campos["is_locked"],
                "rotulo": campos["tag"],
            }
        )
    return lista or None


def _lp_holders(bruto: Any) -> Optional[List[Dict[str, Any]]]:
    if not isinstance(bruto, list):
        return None
    lista = []
    for item in bruto[:50]:
        if not isinstance(item, dict):
            continue
        campos = extrair(item, CAMPOS_HOLDER)
        fim_trava = []
        detalhes = item.get("locked_detail")
        if isinstance(detalhes, list):
            for detalhe in detalhes[:10]:
                if isinstance(detalhe, dict):
                    fim_trava.append(texto_tipado(detalhe.get("end_time")))
        lista.append(
            {
                "endereco": campos["address"],
                "percentual": _percentual(campos["percent"]),
                "eh_contrato": campos["is_contract"],
                "travado": campos["is_locked"],
                "rotulo": campos["tag"],
                "posicao_nft": isinstance(item.get("NFT_list"), list) and bool(item.get("NFT_list")),
                "fim_trava": fim_trava,
            }
        )
    return lista


def _dex_goplus(bruto: Any) -> List[Dict[str, Any]]:
    if not isinstance(bruto, list):
        return []
    lista = []
    for item in bruto[:50]:
        if isinstance(item, dict):
            campos = extrair(item, CAMPOS_DEX_GOPLUS)
            lista.append({"tipo": campos["liquidity_type"], "par": campos["pair"], "pool_manager": campos["pool_manager"]})
    return lista


def _enderecos_lp(contexto: Dict[str, Any], dex: List[Dict[str, Any]]) -> Set[str]:
    enderecos: Set[str] = set()
    candidatos = [par.get("endereco_par") for par in _pares_do_contexto(contexto)]
    candidatos += [item.get("par") for item in dex] + [item.get("pool_manager") for item in dex]
    for candidato in candidatos:
        if not candidato:
            continue
        try:
            enderecos.add(normalizar_endereco(candidato))
        except ValueError:
            continue
    return enderecos


def _tem_pool_v2(contexto: Dict[str, Any], dex: List[Dict[str, Any]]) -> bool:
    if any(par.get("versao") == "v2" for par in _pares_do_contexto(contexto)):
        return True
    return any("v2" in str(item.get("tipo") or "").lower() for item in dex)


def _holders_contaveis(holders: List[Dict[str, Any]], enderecos_lp: Set[str]) -> List[Dict[str, Any]]:
    return [
        holder
        for holder in holders
        if holder["travado"] != 1 and holder["endereco"] not in ENDERECOS_QUEIMA and holder["endereco"] not in enderecos_lp
    ]


def _lp_avaliaveis(lp_holders: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [lp for lp in lp_holders if not lp["posicao_nft"] and lp["endereco"] not in ENDERECOS_QUEIMA and lp["travado"] != 1]


def _todas_posicoes_nft(lp_holders: List[Dict[str, Any]]) -> bool:
    return bool(lp_holders) and all(lp["posicao_nft"] for lp in lp_holders)


def _tem_posicao_nft(lp_holders: List[Dict[str, Any]]) -> bool:
    return any(lp["posicao_nft"] for lp in lp_holders)


def _percentual_valido(percentual: Optional[float]) -> bool:
    return percentual is not None and 0 <= percentual <= 100


def _queimada_ou_travada(lp: Dict[str, Any]) -> bool:
    return lp["endereco"] in ENDERECOS_QUEIMA or lp["travado"] == 1


def _total_de_holders_de_lp(bruto: Any, n_listados: int) -> Optional[int]:
    total = numero(bruto)
    if total is None or not total.is_integer() or total < n_listados:
        return None
    return int(total)


def _cobertura_com_nft(lp_holders: List[Dict[str, Any]], limiares: Dict[str, Any]) -> Dict[str, Any]:
    fungiveis = [lp for lp in lp_holders if not lp["posicao_nft"]]
    sem_percentual_valido = [lp for lp in fungiveis if not _percentual_valido(lp["percentual"])]
    conhecida = not sem_percentual_valido
    soma_fungiveis = math.fsum(lp["percentual"] for lp in fungiveis) if conhecida else None
    cobertura = math.fsum(lp["percentual"] for lp in fungiveis if _queimada_ou_travada(lp)) if conhecida else None
    minimo = numero(limiares["lp_fungivel_cobertura_min_pct"])
    maximo = 100.0 + numero(limiares["lp_lista_tolerancia_pct"])
    atinge_minimo = cobertura is not None and atinge_limiar(cobertura, minimo)
    soma_acima_do_maximo = None if soma_fungiveis is None else not atinge_limiar(maximo, soma_fungiveis)
    return {
        "regra": limiares["lp_v2_sem_avaliacao"],
        "regra_cobertura": limiares["lp_cobertura_com_nft"],
        "contagem": CONTAGEM_SO_QUEIMADAS_OU_TRAVADAS,
        "n_fungiveis": len(fungiveis),
        "n_fungiveis_sem_percentual_valido": len(sem_percentual_valido),
        "cobertura_fungivel_pct": soma_fungiveis,
        "cobertura_usada_pct": cobertura,
        "minimo_pct": minimo,
        "maximo_pct": maximo,
        "soma_acima_do_maximo": soma_acima_do_maximo,
        "atinge_minimo": atinge_minimo,
        "avaliado": atinge_minimo and soma_acima_do_maximo is False,
        "efeito": None,
    }


def _cobertura_sem_nft(lp_holders: List[Dict[str, Any]], limiares: Dict[str, Any], lp_holder_count: Any) -> Dict[str, Any]:
    n_listados = len(lp_holders)
    sem_percentual_valido = [lp for lp in lp_holders if not _percentual_valido(lp["percentual"])]
    tolerancia = numero(limiares["lp_lista_tolerancia_pct"])
    minimo = 100.0 - tolerancia
    maximo = 100.0 + tolerancia
    limite_destravado = numero(limiares["lp_destravado_max_pct"])
    tamanho_top_n = int(numero(limiares["lp_holders_top_n"]))
    total = _total_de_holders_de_lp(lp_holder_count, n_listados)
    registro: Dict[str, Any] = {
        "regra": limiares["lp_v2_sem_avaliacao"],
        "regra_cobertura": limiares["lp_cobertura_sem_nft"],
        "contagem": CONTAGEM_TODAS_AS_FUNGIVEIS,
        "n_fungiveis": n_listados,
        "n_fungiveis_sem_percentual_valido": len(sem_percentual_valido),
        "total_lp_holders": total,
        "caso": None,
        "cobertura_fungivel_pct": None,
        "menor_pct": None,
        "teto_pct": None,
        "maximo_fora_pct": None,
        "limite_destravado_pct": limite_destravado,
        "maximo_fora_atinge_limite_destravado": None,
        "tamanho_top_n": tamanho_top_n,
        "lista_curta": None,
        "cobertura_usada_pct": None,
        "tolerancia_pct": tolerancia,
        "minimo_pct": minimo,
        "maximo_pct": maximo,
        "soma_acima_do_maximo": None,
        "atinge_minimo": False,
        "avaliado": False,
        "efeito": None,
    }
    if sem_percentual_valido:
        registro["caso"] = CASO_LP_PERCENTUAL_INVALIDO
        return registro
    percentuais = [lp["percentual"] for lp in lp_holders]
    soma = math.fsum(percentuais)
    menor = min(percentuais)
    soma_acima_do_maximo = not atinge_limiar(maximo, soma)
    registro.update({"cobertura_fungivel_pct": soma, "menor_pct": menor, "soma_acima_do_maximo": soma_acima_do_maximo})
    fora_no_limite_destravado = False
    lista_curta = False
    if total is None or total == n_listados:
        registro["caso"] = CASO_LP_TOTAL_DESCONHECIDO if total is None else CASO_LP_LISTA_COMPLETA
        cobertura = soma
    else:
        registro["caso"] = CASO_LP_TOP_N
        cobertura = soma + (total - n_listados) * menor
        maximo_fora = min(menor, max(0.0, 100.0 - soma))
        fora_no_limite_destravado = atinge_limiar(maximo_fora, limite_destravado)
        lista_curta = n_listados < tamanho_top_n
        registro.update(
            {
                "teto_pct": cobertura,
                "maximo_fora_pct": maximo_fora,
                "maximo_fora_atinge_limite_destravado": fora_no_limite_destravado,
                "lista_curta": lista_curta,
            }
        )
    atinge_minimo = atinge_limiar(cobertura, minimo)
    inconsistente = lista_curta or soma_acima_do_maximo
    registro.update(
        {
            "cobertura_usada_pct": cobertura,
            "atinge_minimo": atinge_minimo,
            "avaliado": atinge_minimo and not fora_no_limite_destravado and not inconsistente,
        }
    )
    return registro


def _cobertura_lp_v2(lp_holders: List[Dict[str, Any]], limiares: Dict[str, Any], lp_holder_count: Any) -> Dict[str, Any]:
    if _tem_posicao_nft(lp_holders):
        return _cobertura_com_nft(lp_holders, limiares)
    return _cobertura_sem_nft(lp_holders, limiares, lp_holder_count)


def _motivo_da_lista_lp(lp_holders: List[Dict[str, Any]], cobertura: Dict[str, Any]) -> str:
    if _tem_posicao_nft(lp_holders):
        if cobertura["n_fungiveis_sem_percentual_valido"]:
            razoes = [MOTIVO_LP_COM_NFT_PERCENTUAL_INVALIDO]
        else:
            razoes = []
            if cobertura["soma_acima_do_maximo"] is True:
                razoes.append(MOTIVO_LP_COM_NFT_SOMA_ACIMA)
            if not cobertura["atinge_minimo"]:
                razoes.append(MOTIVO_LP_COM_NFT_ABAIXO_DO_MINIMO)
    else:
        razoes = []
        if cobertura["soma_acima_do_maximo"] is True:
            razoes.append(MOTIVO_LP_SEM_NFT_SOMA_ACIMA)
        if cobertura["lista_curta"] is True:
            razoes.append(MOTIVO_LP_SEM_NFT_LISTA_CURTA)
        if not cobertura["atinge_minimo"]:
            razoes.append(MOTIVO_LP_SEM_NFT_POR_CASO[cobertura["caso"]])
        if cobertura["maximo_fora_atinge_limite_destravado"] is True:
            razoes.append(MOTIVO_LP_SEM_NFT_HOLDER_FORA_NO_LIMITE)
    return f"{MOTIVO_LP_NAO_AVALIADO} ({'; '.join(razoes)})"


def _avaliar_lp_v2_nao_avaliado(contexto: Dict[str, Any], limiares: Dict[str, Any], lp_holders: List[Dict[str, Any]], cobertura: Dict[str, Any]) -> Dict[str, Any]:
    pares = _pares_do_contexto(contexto)
    materialidade = materialidade_dos_pares(pares, numero(limiares["liq_inflada_fracao_material"]))
    pesos_v2 = [peso for par, peso in zip(pares, materialidade["pares"]) if par.get("versao") == "v2"]
    if not pesos_v2:
        v2_maior_par, motivo_do_par = None, MOTIVO_LP_V2_SO_NO_GOPLUS
    elif any(peso["maior_por_reportada"] is True for peso in pesos_v2):
        v2_maior_par, motivo_do_par = True, MOTIVO_LP_V2_MAIOR_PAR
    elif any(peso["maior_por_reportada"] is None for peso in pesos_v2):
        v2_maior_par, motivo_do_par = None, MOTIVO_LP_V2_SEM_REPORTADA
    else:
        v2_maior_par, motivo_do_par = False, MOTIVO_LP_V2_MENOR
    return {
        "regra": limiares["lp_v2_sem_avaliacao"],
        "todas_posicoes_nft": _todas_posicoes_nft(lp_holders),
        "n_pares_v2_dexscreener": len(pesos_v2),
        "v2_maior_par": v2_maior_par,
        "efeito": ROTULO_LP_V2_SEM_AVALIACAO if v2_maior_par is False else NV_GOPLUS_CAMPOS_NULOS,
        "motivo": f"{_motivo_da_lista_lp(lp_holders, cobertura)}; {motivo_do_par}",
    }


def _algum_sem_percentual(entradas: List[Dict[str, Any]]) -> bool:
    return any(entrada["percentual"] is None for entrada in entradas)


def _maximo_disponivel(*valores: Optional[float]) -> Optional[float]:
    presentes = [valor_atual for valor_atual in valores if valor_atual is not None]
    return max(presentes) if presentes else None


def _code_goplus(dados: Any) -> Optional[float]:
    return numero(dados.get("code")) if isinstance(dados, dict) else None


def _consultar_goplus(cliente: Any, url: str, etapa: _Etapa) -> Any:
    resposta = cliente.get_json(url)
    if not resposta.de_cache:
        return resposta
    code_do_cache = _code_goplus(resposta.dados)
    if code_do_cache not in ORIGEM_POR_CODE_GOPLUS:
        return resposta
    etapa.brutos["code_do_cache_descartado"] = code_do_cache
    return cliente.get_json(url, cache=False)


def _etapa_g3(cliente: Any, contexto: Dict[str, Any], compartilhado: Dict[str, Any], orcamento: Dict[str, Any]) -> _Etapa:
    limiares = contexto["limiares"]
    modo = contexto["modo"]
    rede = contexto["rede"]
    endereco = contexto["endereco"]
    url = url_goplus(rede, endereco)
    etapa = _Etapa(url)
    if cliente.esta_parado(url):
        etapa.brutos["erro"] = "host parado antes da chamada"
        etapa.brutos["erro_http"] = _erro_http(HostParado(provedor_de(url)[0]))
        etapa.nv(NV_GOPLUS_LIMITE)
        return etapa
    restante = numero(orcamento.get("goplus")) if isinstance(orcamento, dict) else None
    etapa.brutos["orcamento_goplus_antes"] = restante
    if restante is None or restante <= 0:
        etapa.nv(NV_GOPLUS_ORCAMENTO)
        return etapa
    try:
        resposta = _consultar_goplus(cliente, url, etapa)
    except HostParado as erro:
        orcamento["goplus"] = int(restante) - 1
        etapa.brutos["erro"] = "limite seguido do GoPlus"
        etapa.brutos["erro_http"] = _erro_http(erro)
        etapa.nv(NV_GOPLUS_LIMITE)
        return etapa
    except RedirecionamentoForaDaAllowlist as erro:
        orcamento["goplus"] = int(restante) - 1
        etapa.falha_de_allowlist(erro)
        return etapa
    except HostNaoPermitido as erro:
        etapa.falha_de_allowlist(erro)
        return etapa
    except ErroHttp as erro:
        orcamento["goplus"] = int(restante) - 1
        etapa.falha_de_rede(erro)
        etapa.nv(NV_ERRO_REDE)
        return etapa
    if not resposta.de_cache:
        orcamento["goplus"] = int(restante) - 1
    etapa.observed_at = resposta.observed_at
    dados = resposta.dados if isinstance(resposta.dados, dict) else {}
    codigo = _code_goplus(dados)
    etapa.brutos["code"] = codigo
    if codigo == 4029:
        etapa.nv(NV_GOPLUS_LIMITE)
        return etapa
    if codigo != 1:
        etapa.nv(NV_GOPLUS_CODIGO)
        return etapa
    resultado = dados.get("result")
    entrada = None
    if isinstance(resultado, dict):
        por_endereco = {str(chave).strip().lower(): conteudo for chave, conteudo in resultado.items()}
        entrada = por_endereco.get(endereco)
    if not isinstance(entrada, dict):
        etapa.nv(NV_GOPLUS_SEM_ENDERECO)
        return etapa
    campos = extrair(entrada, CAMPOS_GOPLUS)
    holders = _holders(entrada.get("holders"))
    lp_holders = _lp_holders(entrada.get("lp_holders"))
    dex = _dex_goplus(entrada.get("dex"))
    estado_owner, owner = _estado_owner(entrada)
    owner_pode_agir = estado_owner in ("ativo", "desconhecido")
    compartilhado["goplus_aberto"] = campos["is_open_source"]
    compartilhado["goplus_fonte"] = {"source_url": etapa.source_url, "observed_at": etapa.observed_at}
    taxas_honeypot = compartilhado.get("honeypot_taxas") or {}
    taxa_compra_goplus = _percentual(campos["buy_tax"])
    taxa_venda_goplus = _percentual(campos["sell_tax"])
    taxa_transferencia_goplus = _percentual(campos["transfer_tax"])
    etapa.brutos.update(
        {
            "flags": {nome: campos[nome] for nome in CAMPOS_GOPLUS if CAMPOS_GOPLUS[nome] == "bool01"},
            "taxa_compra_pct": taxa_compra_goplus,
            "taxa_venda_pct": taxa_venda_goplus,
            "taxa_transferencia_pct": taxa_transferencia_goplus,
            "owner_address": owner,
            "owner_estado": estado_owner,
            "creator_address": campos["creator_address"],
            "owner_percent": campos["owner_percent"],
            "creator_percent": campos["creator_percent"],
            "holder_count": campos["holder_count"],
            "lp_holder_count": campos["lp_holder_count"],
            "total_supply": campos["total_supply"],
            "holders": holders,
            "lp_holders": lp_holders,
            "dex": dex,
        }
    )
    enderecos_lp = _enderecos_lp(contexto, dex)
    nulos = [nome for nome in FLAGS_GOPLUS_OBRIGATORIAS if campos[nome] is None]
    simulacao_honeypot_ok = compartilhado.get("honeypot_simulacao_ok") is True
    tolerados: List[str] = []
    etapa.brutos["simulacao_honeypot_ok"] = simulacao_honeypot_ok
    if campos["cannot_sell_all"] is None:
        etapa.brutos["regra_cannot_sell_all_ausente"] = limiares["cannot_sell_all_ausente"]
        if simulacao_honeypot_ok:
            tolerados.append("cannot_sell_all")
            etapa.rotulo(ROTULO_CANNOT_SELL_ALL_SEM_DADO)
        else:
            nulos.append("cannot_sell_all")
    if holders is None or _algum_sem_percentual(_holders_contaveis(holders, enderecos_lp)):
        nulos.append("holders")
    if _maximo_disponivel(taxa_compra_goplus, taxas_honeypot.get("compra")) is None:
        nulos.append("buy_tax")
    if _maximo_disponivel(taxa_venda_goplus, taxas_honeypot.get("venda")) is None:
        nulos.append("sell_tax")
    if _tem_pool_v2(contexto, dex):
        if not lp_holders or _algum_sem_percentual(_lp_avaliaveis(lp_holders)):
            nulos.append("lp_holders")
        else:
            cobertura = _cobertura_lp_v2(lp_holders, limiares, entrada.get("lp_holder_count"))
            etapa.brutos["lp_v2_cobertura_fungivel"] = cobertura
            if cobertura["avaliado"]:
                cobertura["efeito"] = EFEITO_LP_AVALIADO_PELOS_FUNGIVEIS
            else:
                avaliacao = _avaliar_lp_v2_nao_avaliado(contexto, limiares, lp_holders, cobertura)
                etapa.brutos["lp_v2_sem_avaliacao"] = avaliacao
                cobertura["efeito"] = avaliacao["efeito"]
                if avaliacao["efeito"] == NV_GOPLUS_CAMPOS_NULOS:
                    nulos.append("lp_holders")
                else:
                    etapa.rotulo(ROTULO_LP_V2_SEM_AVALIACAO)
    etapa.brutos["campos_nulos"] = nulos
    etapa.brutos["campos_ausentes_tolerados"] = tolerados
    if nulos:
        etapa.nv(NV_GOPLUS_CAMPOS_NULOS)
    for flag in FLAGS_GOPLUS_VETO:
        if campos[flag] != 1:
            continue
        if modo == MODO_INVESTIGAR and flag in EXPLICAVEIS_NO_INVESTIGAR:
            etapa.requer(EXPLICAVEIS_NO_INVESTIGAR[flag])
        else:
            etapa.veto(CODIGO_FLAG_GOPLUS[flag])
    taxa_maxima = numero(limiares["taxa_max_pct"])
    if any(taxa is not None and taxa > taxa_maxima for taxa in (taxa_compra_goplus, taxa_venda_goplus, taxa_transferencia_goplus)):
        etapa.veto(G_TAXA_ALTA)
    poderes = ((campos["transfer_pausable"], G_PAUSA_COM_OWNER, R_PAUSA_COM_OWNER), (campos["is_blacklisted"], G_BLACKLIST_COM_OWNER, R_BLACKLIST_COM_OWNER))
    for valor_flag, codigo_veto, codigo_explicacao in poderes:
        if valor_flag == 1 and owner_pode_agir:
            if modo == MODO_INVESTIGAR:
                etapa.requer(codigo_explicacao)
            else:
                etapa.veto(codigo_veto)
    if campos["is_mintable"] == 1 and owner_pode_agir:
        etapa.requer(R_MINT_COM_OWNER)
    _checar_lp(etapa, lp_holders, limiares)
    _checar_concentracao(etapa, holders, enderecos_lp, limiares)
    sourcify = compartilhado.get("sourcify") or {}
    eh_proxy = sourcify.get("is_proxy") is True or campos["is_proxy"] == 1
    etapa.brutos["eh_proxy"] = eh_proxy
    if eh_proxy:
        _checar_proxy(etapa, cliente, contexto, estado_owner, owner)
    return etapa


def _checar_lp(etapa: _Etapa, lp_holders: Optional[List[Dict[str, Any]]], limiares: Dict[str, Any]) -> None:
    if not lp_holders:
        return
    maximo = numero(limiares["lp_destravado_max_pct"])
    destravados = []
    for lp in lp_holders:
        if lp["posicao_nft"] or lp["endereco"] in ENDERECOS_QUEIMA or lp["travado"] == 1:
            continue
        if lp["percentual"] is not None and lp["percentual"] >= maximo:
            destravados.append({"endereco": lp["endereco"], "percentual": lp["percentual"], "eh_contrato": lp["eh_contrato"]})
    etapa.brutos["lp_destravado_acima_limite"] = destravados
    if destravados:
        etapa.veto(G_LP_DESTRAVADO)


def _checar_concentracao(etapa: _Etapa, holders: Optional[List[Dict[str, Any]]], enderecos_lp: Set[str], limiares: Dict[str, Any]) -> None:
    if not holders:
        return
    contados = []
    for holder in holders:
        if holder["percentual"] is None or holder["travado"] == 1:
            continue
        if holder["endereco"] in ENDERECOS_QUEIMA or holder["endereco"] in enderecos_lp:
            continue
        contados.append(holder["percentual"])
    contados.sort(reverse=True)
    maior = contados[0] if contados else None
    top10 = sum(contados[:10]) if contados else None
    etapa.brutos["concentracao"] = {"maior_holder_pct": maior, "top10_pct": top10, "n_contados": len(contados)}
    if maior is not None and maior > numero(limiares["holder_unico_max_pct"]):
        etapa.veto(G_CONCENTRACAO)
    if top10 is not None and top10 > numero(limiares["top10_rotulo_pct"]):
        etapa.rotulo(ROTULO_TOP10)


def _checar_proxy(etapa: _Etapa, cliente: Any, contexto: Dict[str, Any], estado_owner: str, owner: Optional[str]) -> None:
    modo = contexto["modo"]
    rede = contexto["rede"]
    controle_eoa: Optional[bool] = None
    detalhes: Dict[str, Any] = {}
    try:
        admin = onchain.admin_proxy(cliente, rede, contexto["endereco"])
        detalhes.update({chave: admin[chave] for chave in ("admin", "implementacao", "admin_eh_eoa", "dono_admin", "dono_admin_eh_eoa", "source_url")})
        if admin["admin"] is not None:
            controle_eoa = bool(admin["admin_eh_eoa"] or admin["dono_admin_eh_eoa"])
        elif estado_owner == "ativo" and owner is not None:
            controle_eoa = onchain.eh_eoa(cliente, rede, owner)
            detalhes["controle_via"] = "owner_address do GoPlus"
    except onchain.ErroOnchain as erro:
        detalhes["erro_rpc"] = _falhas_rpc_com_erro_http(cliente, erro.falhas)
        controle_eoa = None
    detalhes["controle_eoa"] = controle_eoa
    etapa.brutos["proxy"] = detalhes
    if controle_eoa is True:
        if modo == MODO_INVESTIGAR:
            etapa.requer(R_PROXY_ADMIN_EOA)
        else:
            etapa.veto(G_PROXY_ADMIN_EOA)
    elif controle_eoa is None:
        if modo == MODO_INVESTIGAR:
            etapa.requer(R_PROXY_ADMIN_DESCONHECIDO)
        else:
            etapa.nv(NV_PROXY_ADMIN_DESCONHECIDO)


def _finalizar_g5(registro: Dict[str, Any], compartilhado: Dict[str, Any]) -> None:
    if registro["estado"] != ESTADO_PENDENTE:
        return
    sourcify = compartilhado.get("sourcify") or {}
    aberto_goplus = compartilhado.get("goplus_aberto")
    registro["brutos"]["is_open_source_goplus"] = _valor_com_a_fonte(aberto_goplus, compartilhado.get("goplus_fonte"))
    if aberto_goplus == 1:
        registro["estado"] = ESTADO_OK
        registro["brutos"]["prova_codigo"] = "goplus is_open_source"
    elif aberto_goplus == 0 and sourcify.get("respondeu"):
        registro["estado"] = ESTADO_VETO
        registro["vetos"].append(G_CODIGO_NAO_VERIFICADO)
    else:
        registro["estado"] = ESTADO_NAO_VERIFICADO
        registro["nao_verificado"].append(NV_SOURCIFY)


def _origem_do_code_goplus(registro_g3: Dict[str, Any]) -> Optional[str]:
    if NV_GOPLUS_CODIGO not in registro_g3["nao_verificado"]:
        return None
    return ORIGEM_POR_CODE_GOPLUS.get(numero(registro_g3["brutos"].get("code")))


def _g3_falhou_de_forma_reavaliavel(registro_g3: Dict[str, Any]) -> bool:
    if any(codigo in NV_DE_FALHA_DE_REDE for codigo in registro_g3["nao_verificado"]):
        return True
    return _origem_do_code_goplus(registro_g3) is not None


def _nulos_que_o_honeypot_preencheria(registro_g3: Dict[str, Any]) -> bool:
    nulos = registro_g3["brutos"].get("campos_nulos")
    return isinstance(nulos, list) and bool(nulos) and all(campo in CAMPOS_NULOS_QUE_O_HONEYPOT_PREENCHE for campo in nulos)


def _nv_transitorios(etapas: Dict[str, Dict[str, Any]], compartilhado: Dict[str, Any], nao_verificado: List[str]) -> Dict[str, str]:
    registro_g3 = etapas["G3"]
    sourcify = compartilhado.get("sourcify") or {}
    transitorios: Dict[str, str] = {}
    if NV_SOURCIFY in etapas["G5"]["nao_verificado"]:
        if sourcify.get("falha_de_rede") is True:
            transitorios[NV_SOURCIFY] = ORIGEM_SOURCIFY_SEM_RESPOSTA_POR_REDE
        elif sourcify.get("respondeu") is True and compartilhado.get("goplus_aberto") is None and _g3_falhou_de_forma_reavaliavel(registro_g3):
            transitorios[NV_SOURCIFY] = ORIGEM_GOPLUS_SEM_RESPOSTA
    origem_do_code = _origem_do_code_goplus(registro_g3)
    if origem_do_code is not None:
        transitorios[NV_GOPLUS_CODIGO] = origem_do_code
    if NV_GOPLUS_CAMPOS_NULOS in registro_g3["nao_verificado"] and compartilhado.get("honeypot_falha_de_rede") is True and _nulos_que_o_honeypot_preencheria(registro_g3):
        transitorios[NV_GOPLUS_CAMPOS_NULOS] = ORIGEM_HONEYPOT_SEM_RESPOSTA_POR_REDE
    return {codigo: origem for codigo, origem in transitorios.items() if codigo in nao_verificado and codigo not in NV_FORA_DE_NV_TRANSITORIOS}


ETAPAS: Dict[str, Callable[[Any, Dict[str, Any], Dict[str, Any], Dict[str, Any]], _Etapa]] = {
    "G0": _etapa_g0,
    "G1": _etapa_g1,
    "G2": _etapa_g2,
    "G3": _etapa_g3,
    "G4": _etapa_g4,
    "G5": _etapa_g5,
}


def executar_gate(cliente: Any, contexto: Dict[str, Any], orcamento: Dict[str, Any]) -> Dict[str, Any]:
    modo = contexto.get("modo")
    if modo not in MODOS:
        raise ValueError(f"modo invalido: {modo!r}")
    rede, endereco = separar_asset_key(contexto["asset_key"])
    if contexto.get("rede") != rede or contexto.get("endereco") != endereco:
        raise ValueError("contexto inconsistente com asset_key")
    _validar_limiares(contexto.get("limiares") or {})
    contado = _ClienteContado(cliente)
    compartilhado: Dict[str, Any] = {}
    etapas: Dict[str, Dict[str, Any]] = {nome: _registro_nao_executado() for nome in NOMES_ETAPAS}
    for nome in ORDEM_ETAPAS:
        try:
            etapa = ETAPAS[nome](contado, contexto, compartilhado, orcamento)
        except Exception as erro:
            etapa = _Etapa()
            etapa.brutos["erro_interno"] = type(erro).__name__
            etapa.nv(NV_ERRO_INTERNO)
        etapas[nome] = etapa.registro()
        if modo == MODO_DESCOBRIR and etapa.vetos:
            break
    _finalizar_g5(etapas["G5"], compartilhado)
    vetos: List[str] = []
    nao_verificado: List[str] = []
    rotulos: List[str] = []
    requer_explicacao: List[str] = []
    for nome in ORDEM_ETAPAS:
        registro = etapas[nome]
        for codigo in registro["vetos"]:
            _acrescentar(vetos, codigo)
        for codigo in registro["nao_verificado"]:
            _acrescentar(nao_verificado, codigo)
        for codigo in registro["rotulos"]:
            _acrescentar(rotulos, codigo)
        for codigo in registro["requer_explicacao"]:
            _acrescentar(requer_explicacao, codigo)
    if contexto.get("promocao_paga") is True:
        _acrescentar(rotulos, ROTULO_PROMOCAO_PAGA)
    _acrescentar(rotulos, ROTULO_SINAL_NAO_PROVA)
    if vetos:
        veredito = VEREDITO_VETO
    elif nao_verificado:
        veredito = VEREDITO_NAO_VERIFICADO
    else:
        veredito = VEREDITO_APROVADO
    nv_transitorios = _nv_transitorios(etapas, compartilhado, nao_verificado) if veredito == VEREDITO_NAO_VERIFICADO else {}
    return {
        "asset_key": f"{rede}:{endereco}",
        "modo": modo,
        "veredito": veredito,
        "vetos": vetos,
        "nao_verificado": nao_verificado,
        "nv_transitorios": nv_transitorios,
        "rotulos": rotulos,
        "requer_explicacao": requer_explicacao,
        "etapas": etapas,
        "chamadas": dict(contado.chamadas),
        "observed_at": agora_utc(),
    }
