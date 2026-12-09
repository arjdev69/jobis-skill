from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import fundamentos
import universo
from comum import agora_utc, json_canonico, numero, para_datetime, sha256_texto
from linguagem import ocorrencias_proibidas

MOTIVO_SEM_CRESCIMENTO = "S_SEM_CRESCIMENTO"
MOTIVO_SEM_BASE = "S_SEM_BASE"
SEGUNDOS_POR_DIA = 86400.0


def seed_de(run_id: str, hash_protocolo: str) -> str:
    return sha256_texto(str(run_id) + str(hash_protocolo))


def _componentes_de(membro: Dict[str, Any]) -> Dict[str, Any]:
    aninhados = membro.get("componentes")
    if isinstance(aninhados, dict):
        return aninhados
    return {"c1": membro.get("c1"), "c2": membro.get("c2"), "c3": membro.get("c3")}


def _c1_valido(membro: Dict[str, Any]) -> Optional[float]:
    c1 = _componentes_de(membro).get("c1") or {}
    if not c1.get("valido"):
        return None
    return numero(c1.get("valor"))


def _c3_valor(membro: Dict[str, Any]) -> Optional[float]:
    c3 = _componentes_de(membro).get("c3") or {}
    if c3.get("estado") == "sem_dado":
        return None
    return numero(c3.get("valor"))


def montar_s(u_f_com_componentes: List[Dict[str, Any]], protocolo: Dict[str, Any]) -> Dict[str, Any]:
    c1_min = float(protocolo["sinal"]["c1_min"])
    selecionados: List[Dict[str, Any]] = []
    fora: List[Dict[str, Any]] = []
    for membro in sorted(u_f_com_componentes, key=lambda item: item["asset_key"]):
        c1 = _c1_valido(membro)
        if c1 is None:
            fora.append({"asset_key": membro["asset_key"], "motivo": MOTIVO_SEM_BASE})
        elif c1 < c1_min:
            fora.append({"asset_key": membro["asset_key"], "motivo": MOTIVO_SEM_CRESCIMENTO})
        else:
            selecionados.append(dict(membro))
    return {"s": selecionados, "fora": fora}


def persistente(asset_key: str, historico_s: Iterable[Dict[str, Any]], as_of: Optional[str], protocolo: Dict[str, Any]) -> bool:
    sinal = protocolo["sinal"]
    minimo = float(sinal["persistencia_dias_min"])
    maximo = float(sinal["persistencia_dias_max"])
    referencia = para_datetime(as_of or agora_utc())
    for run in historico_s or []:
        if run.get("valida_para_persistencia") is not True:
            continue
        if asset_key not in (run.get("asset_keys") or []):
            continue
        try:
            instante = para_datetime(str(run.get("as_of")))
        except ValueError:
            continue
        distancia = (referencia - instante).total_seconds() / SEGUNDOS_POR_DIA
        if minimo <= distancia <= maximo:
            return True
    return False


def ordenar(
    s: List[Dict[str, Any]],
    seed: str,
    historico_s: Iterable[Dict[str, Any]],
    as_of: Optional[str],
    protocolo: Dict[str, Any],
) -> List[Dict[str, Any]]:
    historico = list(historico_s or [])
    chaves = []
    for membro in s:
        chave = membro["asset_key"]
        eh_persistente = persistente(chave, historico, as_of, protocolo)
        c1 = _c1_valido(membro)
        c3 = _c3_valor(membro)
        criterio = (
            0 if eh_persistente else 1,
            -(c1 if c1 is not None else float("-inf")),
            1 if c3 is None else 0,
            -(c3 if c3 is not None else 0.0),
            sha256_texto(seed + chave),
            chave,
        )
        chaves.append((criterio, eh_persistente, membro))
    chaves.sort(key=lambda item: item[0])
    ordenados = []
    for posicao, (_criterio, eh_persistente, membro) in enumerate(chaves, start=1):
        ordenados.append(dict(membro, posicao=posicao, persistente=eh_persistente))
    return ordenados


def _sortear(chaves: Iterable[str], seed: str, rotulo: str, quantidade: int) -> List[str]:
    unicas = sorted(set(chaves))
    unicas.sort(key=lambda chave: (sha256_texto(seed + rotulo + chave), chave))
    return unicas[: max(0, int(quantidade))]


def sortear_controles(
    asset_keys_ut: Iterable[str],
    asset_keys_top_k: Iterable[str],
    seed: str,
    k_pre: int,
    k_pos: int,
) -> Dict[str, List[str]]:
    universo = set(asset_keys_ut)
    topo = set(asset_keys_top_k)
    return {
        "controle_pre": _sortear(universo, seed, "|pre|", k_pre),
        "controle_pos": _sortear(universo - topo, seed, "|pos|", k_pos),
    }


def executar_sinal(
    u_t: List[Dict[str, Any]],
    defillama: Dict[str, Any],
    protocolo: Dict[str, Any],
    run_id: str,
    hash_protocolo: str,
    historico_s: Optional[Iterable[Dict[str, Any]]] = None,
    as_of: Optional[str] = None,
) -> Dict[str, Any]:
    referencia = as_of or agora_utc()
    seed = seed_de(run_id, hash_protocolo)
    janela_novo = (protocolo.get("sinal") or {}).get("novo_janela_dias", fundamentos.JANELA_NOVO_DIAS)
    ligacao = fundamentos.ligar(u_t, defillama, as_of=referencia, janela_novo_dias=janela_novo)
    u_f = [dict(membro, componentes=fundamentos.componentes(membro, defillama, protocolo)) for membro in ligacao["u_f"]]
    montado = montar_s(u_f, protocolo)
    ordem = ordenar(montado["s"], seed, list(historico_s or []), referencia, protocolo)
    top_k = [membro["asset_key"] for membro in ordem[: int(protocolo["gate"]["top_k"])]]
    controles = sortear_controles(
        [membro["asset_key"] for membro in u_t],
        top_k,
        seed,
        int(protocolo["controles"]["k_pre"]),
        int(protocolo["controles"]["k_pos"]),
    )
    return {
        "run_id": run_id,
        "hash_protocolo": hash_protocolo,
        "seed": seed,
        "as_of": referencia,
        "contagens": {
            "u_t": len(u_t),
            "u_f": len(u_f),
            "conflitos": len(ligacao["conflitos"]),
            "sem_ligacao": len(ligacao["sem_ligacao"]),
            "s": len(montado["s"]),
            "fora_de_s": len(montado["fora"]),
        },
        "u_f": u_f,
        "conflitos": ligacao["conflitos"],
        "sem_ligacao": ligacao["sem_ligacao"],
        "fora_de_s": montado["fora"],
        "ordem": ordem,
        "top_k": top_k,
        "controles": controles,
    }


def _imprimir(linhas: List[str]) -> int:
    texto = "\n".join(linhas)
    if ocorrencias_proibidas(texto):
        print("saida bloqueada: vocabulario proibido detectado", file=sys.stderr)
        return 1
    print(texto)
    return 0


def _ler_chaves(caminho: Path) -> List[str]:
    if str(caminho).endswith(".gz"):
        return [membro["asset_key"] for membro in universo.ler_u_t(caminho)]
    dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    if not isinstance(dados, list):
        raise ValueError("lista de asset_key esperada")
    return [str(item["asset_key"] if isinstance(item, dict) else item) for item in dados]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sinal_rank.py",
        description="Sinal da descoberta: seed da run e sorteio reproduzivel dos controles (pre e pos-gate).",
    )
    subcomandos = parser.add_subparsers(dest="comando")
    semente = subcomandos.add_parser("seed", help="calcula a seed = sha256(run_id + hash do protocolo)")
    semente.add_argument("--run-id", required=True)
    semente.add_argument("--hash-protocolo", required=True)
    controles = subcomandos.add_parser("controles", help="refaz o sorteio dos controles a partir da seed")
    controles.add_argument("--run-id", required=True)
    controles.add_argument("--hash-protocolo", required=True)
    controles.add_argument("--u-t", required=True, help="arquivo u_t (.jsonl.gz) ou JSON com a lista de asset_key de U(t)")
    controles.add_argument("--top", help="JSON com a lista de asset_key do top k (fica fora do controle pos)")
    controles.add_argument("--k-pre", type=int, default=10)
    controles.add_argument("--k-pos", type=int, default=10)
    controles.add_argument("--json", action="store_true", help="imprime em JSON canonico")
    argumentos = parser.parse_args(argv)
    if argumentos.comando == "seed":
        return _imprimir([seed_de(argumentos.run_id, argumentos.hash_protocolo)])
    if argumentos.comando == "controles":
        try:
            chaves_ut = _ler_chaves(Path(argumentos.u_t))
            chaves_top = _ler_chaves(Path(argumentos.top)) if argumentos.top else []
        except (OSError, ValueError, KeyError, EOFError) as erro:
            print(f"entrada invalida: {type(erro).__name__}", file=sys.stderr)
            return 2
        seed = seed_de(argumentos.run_id, argumentos.hash_protocolo)
        sorteio = sortear_controles(chaves_ut, chaves_top, seed, argumentos.k_pre, argumentos.k_pos)
        if argumentos.json:
            print(json_canonico({"seed": seed, **sorteio}))
            return 0
        linhas = [f"seed: {seed}", f"controle_pre ({len(sorteio['controle_pre'])}):"]
        linhas.extend("  " + chave for chave in sorteio["controle_pre"])
        linhas.append(f"controle_pos ({len(sorteio['controle_pos'])}):")
        linhas.extend("  " + chave for chave in sorteio["controle_pos"])
        return _imprimir(linhas)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
