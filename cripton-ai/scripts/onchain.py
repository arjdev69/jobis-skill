from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from comum import REDES, agora_utc, normalizar_endereco
from http_util import ErroHttp, HostNaoPermitido, HostParado
from quarentena import chave_de_comparacao, texto_emissor

SELETOR_NOME = "0x06fdde03"
SELETOR_SIMBOLO = "0x95d89b41"
SELETOR_DECIMAIS = "0x313ce567"
SELETOR_DONO = "0x8da5cb5b"
SLOT_ADMIN_EIP1967 = "0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103"
SLOT_IMPLEMENTACAO_EIP1967 = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
ENDERECO_ZERO = "0x" + "0" * 40
PREFIXO_DELEGACAO_EIP7702 = "0xef0100"
TAMANHO_DELEGACAO_EIP7702 = 2 + 2 * 23
TAMANHO_MAXIMO_STRING_BYTES = 1024
CODIGO_ERRO_REVERT = 3
CODIGOS_RPC_COM_REVERT_NA_MENSAGEM = frozenset({-32000, -32015})

_HEX = re.compile(r"^0x[0-9a-fA-F]*$")


class ErroOnchain(Exception):
    def __init__(self, mensagem: str, falhas: Optional[List[Dict[str, Any]]] = None):
        super().__init__(mensagem)
        self.falhas = list(falhas or [])

    @property
    def so_revertido(self) -> bool:
        return bool(self.falhas) and all(falha.get("tipo") == "rpc" and falha.get("revertido") is True for falha in self.falhas)


def corpo_rpc(metodo: str, params: List[Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params}


def eh_hex(resultado: Any) -> bool:
    return isinstance(resultado, str) and bool(_HEX.match(resultado)) and len(resultado) % 2 == 0


def _codigo_erro_rpc(erro: Any) -> Optional[int]:
    if isinstance(erro, dict) and isinstance(erro.get("code"), int) and not isinstance(erro.get("code"), bool):
        return erro["code"]
    return None


def _erro_rpc_e_revert(erro: Any) -> bool:
    codigo = _codigo_erro_rpc(erro)
    if codigo == CODIGO_ERRO_REVERT:
        return True
    if codigo is not None and codigo not in CODIGOS_RPC_COM_REVERT_NA_MENSAGEM:
        return False
    mensagem = erro.get("message") if isinstance(erro, dict) else None
    return isinstance(mensagem, str) and "revert" in mensagem.lower()


def chamar(
    cliente: Any,
    rede: str,
    metodo: str,
    params: List[Any],
    validar: Callable[[Any], bool] = eh_hex,
) -> Tuple[Any, str, str]:
    if rede not in REDES:
        raise ErroOnchain(f"rede fora do v0: {rede}")
    falhas: List[Dict[str, Any]] = []
    for url in REDES[rede]["rpcs"]:
        try:
            resposta = cliente.post_json(url, corpo_rpc(metodo, params))
        except (ErroHttp, HostParado, HostNaoPermitido) as erro:
            falhas.append({"tipo": "rede", "url": url, "erro": type(erro).__name__})
            continue
        dados = resposta.dados
        if not isinstance(dados, dict):
            falhas.append({"tipo": "rede", "url": url, "erro": "resposta fora do formato JSON-RPC"})
            continue
        if dados.get("error") is not None:
            erro_rpc = dados.get("error")
            falhas.append({"tipo": "rpc", "url": url, "erro": "erro JSON-RPC", "codigo": _codigo_erro_rpc(erro_rpc), "revertido": _erro_rpc_e_revert(erro_rpc)})
            continue
        if "result" not in dados or not validar(dados.get("result")):
            falhas.append({"tipo": "rede", "url": url, "erro": "resultado ausente ou invalido"})
            continue
        return dados["result"], resposta.url, resposta.observed_at
    raise ErroOnchain(f"{metodo} falhou em todos os RPCs de {rede}", falhas)


def rpc(cliente: Any, rede: str, metodo: str, params: List[Any]) -> Any:
    resultado, _url, _observado = chamar(cliente, rede, metodo, params, validar=lambda _resultado: True)
    return resultado


def _texto_de_bytes(dados: bytes) -> Optional[str]:
    limpo = dados.replace(b"\x00", b"")
    if not limpo:
        return None
    texto = limpo.decode("utf-8", errors="replace").strip()
    return texto or None


def decodificar_string_abi(hexa: Any) -> Optional[str]:
    if not eh_hex(hexa):
        return None
    dados = bytes.fromhex(hexa[2:])
    if not dados:
        return None
    if len(dados) >= 64:
        deslocamento = int.from_bytes(dados[:32], "big")
        if deslocamento % 32 == 0 and deslocamento + 32 <= len(dados):
            tamanho = int.from_bytes(dados[deslocamento : deslocamento + 32], "big")
            inicio = deslocamento + 32
            if tamanho <= TAMANHO_MAXIMO_STRING_BYTES and inicio + tamanho <= len(dados):
                return _texto_de_bytes(dados[inicio : inicio + tamanho])
        return None
    if len(dados) == 32:
        return _texto_de_bytes(dados)
    return None


def decodificar_uint8_abi(hexa: Any) -> Optional[int]:
    if not eh_hex(hexa) or len(hexa) <= 2:
        return None
    convertido = int(hexa, 16)
    if convertido > 255:
        return None
    return convertido


def endereco_de_palavra(hexa: Any) -> Optional[str]:
    if not eh_hex(hexa) or len(hexa) <= 2:
        return None
    convertido = int(hexa, 16)
    if convertido == 0 or convertido >= 2 ** 160:
        return None
    return "0x" + format(convertido, "040x")


def _tem_codigo(codigo: str) -> bool:
    if len(codigo) <= 2:
        return False
    if codigo.lower().startswith(PREFIXO_DELEGACAO_EIP7702) and len(codigo) == TAMANHO_DELEGACAO_EIP7702:
        return False
    return True


def _eth_call(cliente: Any, rede: str, endereco: str, seletor: str) -> Tuple[Any, str, str]:
    return chamar(cliente, rede, "eth_call", [{"to": endereco, "data": seletor}, "latest"])


def ler_token(cliente: Any, rede: str, endereco: str) -> Dict[str, Any]:
    alvo = normalizar_endereco(endereco)
    codigo, url, observado = chamar(cliente, rede, "eth_getCode", [alvo, "latest"])
    tem_codigo = _tem_codigo(codigo)
    registro: Dict[str, Any] = {
        "name": None,
        "symbol": None,
        "symbol_chave": None,
        "decimals": None,
        "tem_codigo": tem_codigo,
        "source_url": url,
        "observed_at": observado,
        "falhas": [],
    }
    if not tem_codigo:
        return registro
    leituras = (
        ("name", SELETOR_NOME, decodificar_string_abi),
        ("symbol", SELETOR_SIMBOLO, decodificar_string_abi),
        ("decimals", SELETOR_DECIMAIS, decodificar_uint8_abi),
    )
    for campo, seletor, decodificar in leituras:
        try:
            bruto, _url, _observado = _eth_call(cliente, rede, alvo, seletor)
        except ErroOnchain as erro:
            registro["falhas"].append({"campo": campo, "so_revertido": erro.so_revertido})
            continue
        registro[campo] = decodificar(bruto)
    registro["symbol_chave"] = chave_de_comparacao(registro["symbol"])
    registro["name"] = texto_emissor(registro["name"])
    registro["symbol"] = texto_emissor(registro["symbol"])
    registro["observed_at"] = agora_utc()
    return registro


def eh_eoa(cliente: Any, rede: str, endereco: str) -> bool:
    codigo, _url, _observado = chamar(cliente, rede, "eth_getCode", [normalizar_endereco(endereco), "latest"])
    return not _tem_codigo(codigo)


def dono_contrato(cliente: Any, rede: str, endereco: str) -> Optional[str]:
    try:
        bruto, _url, _observado = _eth_call(cliente, rede, normalizar_endereco(endereco), SELETOR_DONO)
    except ErroOnchain as erro:
        if erro.so_revertido:
            return None
        raise
    if len(bruto) != 66:
        return None
    return endereco_de_palavra(bruto)


def _ler_slot(cliente: Any, rede: str, endereco: str, slot: str) -> Tuple[Optional[str], str, str]:
    bruto, url, observado = chamar(cliente, rede, "eth_getStorageAt", [endereco, slot, "latest"])
    if len(bruto) > 2 and int(bruto, 16) >= 2 ** 160:
        raise ErroOnchain("slot EIP-1967 com valor que nao e endereco")
    return endereco_de_palavra(bruto), url, observado


def admin_proxy(cliente: Any, rede: str, endereco: str) -> Dict[str, Any]:
    alvo = normalizar_endereco(endereco)
    admin, url, _observado = _ler_slot(cliente, rede, alvo, SLOT_ADMIN_EIP1967)
    implementacao, _url, _observado = _ler_slot(cliente, rede, alvo, SLOT_IMPLEMENTACAO_EIP1967)
    admin_eh_eoa: Optional[bool] = None
    dono_admin: Optional[str] = None
    dono_admin_eh_eoa: Optional[bool] = None
    if admin is not None:
        admin_eh_eoa = eh_eoa(cliente, rede, admin)
        if not admin_eh_eoa:
            dono_admin = dono_contrato(cliente, rede, admin)
            if dono_admin is not None:
                dono_admin_eh_eoa = eh_eoa(cliente, rede, dono_admin)
    return {
        "admin": admin,
        "implementacao": implementacao,
        "admin_eh_eoa": admin_eh_eoa,
        "dono_admin": dono_admin,
        "dono_admin_eh_eoa": dono_admin_eh_eoa,
        "source_url": url,
        "observed_at": agora_utc(),
    }
