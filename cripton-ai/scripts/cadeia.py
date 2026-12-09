from __future__ import annotations

import errno
import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

from comum import GENESIS, ErroIsolamento, garantir_em_dados, json_canonico, sha256_texto, substituir_atomicamente

CAMPOS_DA_CADEIA = ("seq", "prev_hash", "hash")


def caminho_cabeca(caminho: Path) -> Path:
    return Path(caminho).with_name(Path(caminho).name + ".cabeca")


def _caminho_trava(caminho: Path) -> Path:
    return Path(caminho).with_name(Path(caminho).name + ".trava")


@contextmanager
def _travado(caminho: Path) -> Iterator[None]:
    trava = _caminho_trava(caminho)
    trava.parent.mkdir(parents=True, exist_ok=True)
    try:
        descritor = os.open(trava, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError as erro:
        if erro.errno == errno.ELOOP:
            raise ErroIsolamento(f"trava é link simbólico, nada foi gravado: {trava}") from None
        raise
    try:
        fcntl.flock(descritor, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(descritor, fcntl.LOCK_UN)
    finally:
        os.close(descritor)


def calcular_hash(registro_sem_hash: dict) -> str:
    return sha256_texto(json_canonico(registro_sem_hash))


def ler(caminho: Path) -> List[dict]:
    alvo = Path(caminho)
    if not alvo.exists():
        return []
    registros = []
    with open(alvo, "r", encoding="utf-8") as entrada:
        for linha in entrada:
            if linha.strip():
                registros.append(json.loads(linha))
    return registros


def ultimo(caminho: Path) -> Optional[dict]:
    registros = ler(caminho)
    return registros[-1] if registros else None


def _ler_cabeca(caminho: Path) -> Optional[dict]:
    cabeca = caminho_cabeca(caminho)
    if not cabeca.exists():
        return None
    with open(cabeca, "r", encoding="utf-8") as entrada:
        return json.load(entrada)


def _gravar_cabeca(caminho: Path, seq: int, hash_final: str) -> None:
    with substituir_atomicamente(caminho_cabeca(caminho)) as saida:
        json.dump({"seq": seq, "hash": hash_final}, saida)


def acrescentar_lote(caminho: Path, registros: List[dict]) -> List[dict]:
    if not registros:
        return []
    destino = garantir_em_dados(caminho)
    destino.parent.mkdir(parents=True, exist_ok=True)
    for registro in registros:
        conflitantes = [campo for campo in CAMPOS_DA_CADEIA if campo in registro]
        if conflitantes:
            raise ValueError(f"campos reservados da cadeia: {conflitantes}")
    with _travado(destino):
        valido, erros = verificar(destino)
        if not valido:
            raise ValueError("cadeia corrompida, nada foi acrescentado: " + "; ".join(erros[:3]))
        anterior = ultimo(destino)
        seq = anterior["seq"] if anterior else 0
        prev_hash = anterior["hash"] if anterior else GENESIS
        completos = []
        for registro in registros:
            seq += 1
            completo = dict(registro)
            completo["seq"] = seq
            completo["prev_hash"] = prev_hash
            completo["hash"] = calcular_hash(completo)
            prev_hash = completo["hash"]
            completos.append(completo)
        with open(destino, "a", encoding="utf-8") as saida:
            for completo in completos:
                saida.write(json_canonico(completo) + "\n")
            saida.flush()
            os.fsync(saida.fileno())
        _gravar_cabeca(destino, seq, prev_hash)
    return completos


def acrescentar(caminho: Path, registro: dict) -> dict:
    return acrescentar_lote(caminho, [registro])[0]


def verificar(caminho: Path) -> Tuple[bool, List[str]]:
    alvo = Path(caminho)
    erros: List[str] = []
    cabeca = _ler_cabeca(alvo)
    if caminho_cabeca(alvo).exists() and not isinstance(cabeca, dict):
        erros.append("cabeca nao e objeto JSON")
        cabeca = None
    if not alvo.exists():
        if cabeca is not None:
            erros.append("arquivo ausente com cabeca presente")
        return (not erros, erros)
    esperado_prev = GENESIS
    esperado_seq = 1
    ultimo_hash = None
    ultimo_seq = 0
    with open(alvo, "r", encoding="utf-8") as entrada:
        for numero_linha, linha in enumerate(entrada, start=1):
            if not linha.strip():
                erros.append(f"linha {numero_linha}: vazia")
                continue
            try:
                registro = json.loads(linha)
            except json.JSONDecodeError:
                erros.append(f"linha {numero_linha}: JSON invalido")
                continue
            if not isinstance(registro, dict):
                erros.append(f"linha {numero_linha}: JSON nao e objeto")
                continue
            if linha.rstrip("\n") != json_canonico(registro):
                erros.append(f"linha {numero_linha}: serializacao alterada")
            if registro.get("seq") != esperado_seq:
                erros.append(f"linha {numero_linha}: seq {registro.get('seq')} != {esperado_seq}")
            if registro.get("prev_hash") != esperado_prev:
                erros.append(f"linha {numero_linha}: prev_hash nao confere")
            sem_hash = {chave: conteudo for chave, conteudo in registro.items() if chave != "hash"}
            if calcular_hash(sem_hash) != registro.get("hash"):
                erros.append(f"linha {numero_linha}: hash nao confere")
            esperado_prev = registro.get("hash")
            esperado_seq += 1
            ultimo_hash = registro.get("hash")
            ultimo_seq = registro.get("seq", 0)
    if ultimo_hash is None:
        if cabeca is not None and cabeca.get("seq", 0) != 0:
            erros.append("arquivo vazio com cabeca apontando para registros")
        return (not erros, erros)
    if cabeca is None:
        erros.append("cabeca ausente")
    elif cabeca.get("seq") != ultimo_seq or cabeca.get("hash") != ultimo_hash:
        erros.append("cabeca nao confere com o ultimo registro (linha removida ou acrescentada fora da cadeia)")
    return (not erros, erros)
