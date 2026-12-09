from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Any, Iterator, Optional, Tuple

RAIZ_SKILL = Path(__file__).resolve().parent.parent
VERSAO_METODOLOGIA = "cripton-v0.1"
GENESIS = "0" * 64

REDES = {
    "ethereum": {
        "chain_id": 1,
        "coingecko": "ethereum",
        "dexscreener": "ethereum",
        "goplus": "1",
        "honeypot": "1",
        "sourcify": "1",
        "llama": "Ethereum",
        "rpcs": ["https://ethereum-rpc.publicnode.com"],
    },
    "arbitrum": {
        "chain_id": 42161,
        "coingecko": "arbitrum-one",
        "dexscreener": "arbitrum",
        "goplus": "42161",
        "honeypot": None,
        "sourcify": "42161",
        "llama": "Arbitrum",
        "rpcs": ["https://arb1.arbitrum.io/rpc", "https://arbitrum-one-rpc.publicnode.com"],
    },
    "base": {
        "chain_id": 8453,
        "coingecko": "base",
        "dexscreener": "base",
        "goplus": "8453",
        "honeypot": "8453",
        "sourcify": "8453",
        "llama": "Base",
        "rpcs": ["https://mainnet.base.org", "https://base-rpc.publicnode.com"],
    },
    "bsc": {
        "chain_id": 56,
        "coingecko": "binance-smart-chain",
        "dexscreener": "bsc",
        "goplus": "56",
        "honeypot": "56",
        "sourcify": "56",
        "llama": "BSC",
        "rpcs": ["https://bsc-dataseed.bnbchain.org", "https://bsc-rpc.publicnode.com"],
    },
}

REDE_POR_PLATAFORMA_COINGECKO = {dados["coingecko"]: rede for rede, dados in REDES.items()}
REDE_POR_CHAIN_DEXSCREENER = {dados["dexscreener"]: rede for rede, dados in REDES.items()}

_REGEX_ENDERECO = re.compile(r"^0x[0-9a-f]{40}$")
LIMITE_ECO = 42
_FORMATO_UTC = "%Y-%m-%dT%H:%M:%SZ"


class ErroIsolamento(Exception):
    pass


def agora_utc() -> str:
    fixo = os.environ.get("CRIPTON_AGORA")
    if fixo:
        return fixo
    return datetime.now(timezone.utc).strftime(_FORMATO_UTC)


def hoje_utc() -> str:
    return agora_utc()[:10]


def para_datetime(instante_utc: str) -> datetime:
    texto = instante_utc.strip()
    if len(texto) == 10:
        return datetime.strptime(texto, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return datetime.strptime(texto, _FORMATO_UTC).replace(tzinfo=timezone.utc)


def de_epoch(segundos: float) -> str:
    return datetime.fromtimestamp(segundos, tz=timezone.utc).strftime(_FORMATO_UTC)


def raiz_dados() -> Path:
    personalizada = os.environ.get("CRIPTON_DATA")
    if personalizada:
        return Path(personalizada).expanduser().resolve()
    return (RAIZ_SKILL / "data").resolve()


def garantir_em_dados(caminho: Path) -> Path:
    raiz = raiz_dados()
    resolvido = Path(caminho).expanduser().resolve()
    if resolvido != raiz and raiz not in resolvido.parents:
        raise ErroIsolamento(f"gravacao fora de {raiz}: {resolvido}")
    return resolvido


def caminho_dados(*partes: str) -> Path:
    destino = garantir_em_dados(raiz_dados().joinpath(*partes))
    destino.parent.mkdir(parents=True, exist_ok=True)
    return destino


def json_canonico(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha256_bytes(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def sha256_texto(texto: str) -> str:
    return sha256_bytes(texto.encode("utf-8"))


def sha256_arquivo(caminho: Path) -> str:
    return sha256_bytes(Path(caminho).read_bytes())


def eco_curto(bruto: Any) -> str:
    texto = str(bruto)
    if len(texto) > LIMITE_ECO:
        return f"<{len(texto)} caracteres, não repetidos>"
    return repr(texto)


def normalizar_endereco(endereco: str) -> str:
    candidato = str(endereco).strip().lower()
    if not _REGEX_ENDERECO.match(candidato):
        raise ValueError(f"endereco EVM invalido: {eco_curto(endereco)}")
    return candidato


def asset_key(rede: str, endereco: str) -> str:
    rede_normalizada = str(rede).strip().lower()
    if rede_normalizada not in REDES:
        raise ValueError(f"rede fora do v0: {eco_curto(rede)}")
    return f"{rede_normalizada}:{normalizar_endereco(endereco)}"


def separar_asset_key(chave: str) -> Tuple[str, str]:
    if ":" not in str(chave):
        raise ValueError(f"asset_key sem rede: {eco_curto(chave)}")
    rede, endereco = str(chave).split(":", 1)
    normalizada = asset_key(rede, endereco)
    rede_final, endereco_final = normalizada.split(":", 1)
    return rede_final, endereco_final


def numero(bruto: Any) -> Optional[float]:
    if bruto is None or isinstance(bruto, bool):
        return None
    if isinstance(bruto, (int, float)):
        convertido = float(bruto)
    else:
        texto = str(bruto).strip()
        if not texto:
            return None
        try:
            convertido = float(texto)
        except ValueError:
            return None
    if math.isnan(convertido) or math.isinf(convertido):
        return None
    return convertido


def valor(dado: Any, source_url: str, observed_at: str, **extra: Any) -> dict:
    registro = {"valor": dado, "source_url": source_url, "observed_at": observed_at}
    registro.update(extra)
    return registro


def sem_dado(motivo: str, source_url: Optional[str] = None, observed_at: Optional[str] = None) -> dict:
    return {
        "valor": None,
        "estado": "sem_dado",
        "motivo": motivo,
        "source_url": source_url,
        "observed_at": observed_at,
    }


def eh_sem_dado(registro: Any) -> bool:
    return isinstance(registro, dict) and registro.get("estado") == "sem_dado"


def gravar_json(caminho: Path, obj: Any) -> Path:
    destino = garantir_em_dados(caminho)
    destino.parent.mkdir(parents=True, exist_ok=True)
    descritor, temporario = tempfile.mkstemp(dir=str(destino.parent), prefix=".tmp-", suffix=".json")
    with os.fdopen(descritor, "w", encoding="utf-8") as saida:
        json.dump(obj, saida, ensure_ascii=False, indent=1, sort_keys=True)
        saida.write("\n")
    os.replace(temporario, destino)
    return destino


@contextmanager
def substituir_atomicamente(destino: Path, binario: bool = False) -> Iterator[IO[Any]]:
    alvo = Path(destino)
    descritor, temporario = tempfile.mkstemp(dir=str(alvo.parent), prefix=".tmp-", suffix=alvo.suffix)
    try:
        with (os.fdopen(descritor, "wb") if binario else os.fdopen(descritor, "w", encoding="utf-8")) as saida:
            yield saida
        os.replace(temporario, alvo)
    except BaseException:
        if os.path.lexists(temporario):
            os.unlink(temporario)
        raise


def ler_json(caminho: Path) -> Any:
    with open(caminho, "r", encoding="utf-8") as entrada:
        return json.load(entrada)


def imprimir_json(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True))
