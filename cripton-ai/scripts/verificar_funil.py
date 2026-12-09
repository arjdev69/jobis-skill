from __future__ import annotations

import argparse
import importlib
import json
import math
from collections import Counter
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import cadeia
import comum
import descobrir

CAMPOS_MEMBRO_OBRIGATORIOS = ("asset_key", "gecko_id", "market_cap", "fdv", "liquidez_soma_usd", "idade_dias", "fontes", "observed_at")
SEQUENCIA_FUNIL = (("U1_U4", "U5_U6"), ("U5_U6", "LIGACAO"), ("LIGACAO", "SINAL"))
CHAVE_INTERVALO_MORTE = "morte_intervalo_min_horas"
SEGUNDOS_POR_HORA = 3600


def _importar_sinal_rank() -> Optional[Any]:
    try:
        return importlib.import_module("sinal_rank")
    except ImportError:
        return None


def _ler_cadeia(nome: str, caminho: Any, erros: List[str]) -> List[Dict[str, Any]]:
    try:
        registros = cadeia.ler(caminho)
    except (OSError, ValueError) as erro:
        erros.append(f"{nome}: ilegível ({type(erro).__name__})")
        return []
    return [registro for registro in registros if isinstance(registro, dict)]


def verificar_cadeias(erros: List[str]) -> None:
    for nome, caminho in (
        ("execucoes.jsonl", descobrir.caminho_execucoes()),
        ("candidatos.jsonl", descobrir.caminho_candidatos()),
        ("desfechos.jsonl", descobrir.caminho_desfechos()),
        ("desfechos_provisorios.jsonl", descobrir.caminho_desfechos_provisorios()),
    ):
        try:
            _valido, falhas = cadeia.verificar(caminho)
        except (OSError, ValueError) as erro:
            falhas = [f"ilegível ({type(erro).__name__})"]
        erros.extend(f"{nome}: {falha}" for falha in falhas)


def _funil_fecha(etapa: Dict[str, Any]) -> bool:
    try:
        return int(etapa["entradas"]) == int(etapa["saidas"]) + int(etapa["rejeitados"])
    except (KeyError, TypeError, ValueError):
        return False


def verificar_ordem(prefixo: str, inicio: Dict[str, Any], estagios: Dict[str, Dict[str, Any]], fins: List[Dict[str, Any]]) -> List[str]:
    erros = []
    anterior_seq = inicio.get("seq", 0)
    faltou = None
    for nome in descobrir.ESTAGIOS:
        registro = estagios.get(nome)
        if registro is None:
            faltou = faltou or nome
            continue
        if faltou:
            erros.append(f"{prefixo}estágio {nome} registrado sem o estágio {faltou}")
        if registro.get("seq", 0) <= anterior_seq:
            erros.append(f"{prefixo}estágio {nome} fora de ordem na cadeia")
        anterior_seq = registro.get("seq", 0)
    if len(fins) > 1:
        erros.append(f"{prefixo}mais de um registro fim")
    for fim in fins:
        if fim.get("seq", 0) <= anterior_seq:
            erros.append(f"{prefixo}registro fim antes de um estágio")
        if fim.get("status") == "ok" and len(estagios) != len(descobrir.ESTAGIOS):
            erros.append(f"{prefixo}fim ok sem todos os estágios")
    return erros


def verificar_funil_numerico(prefixo: str, estagios: Dict[str, Dict[str, Any]], n_membros: Optional[int]) -> List[str]:
    erros = []
    etapas: Dict[str, Dict[str, Any]] = {}
    for registro in estagios.values():
        for etapa in registro.get("funil") or []:
            nome = str(etapa.get("etapa"))
            if nome in etapas:
                erros.append(f"{prefixo}etapa {nome} do funil repetida")
            etapas[nome] = etapa
            if not _funil_fecha(etapa):
                erros.append(
                    f"{prefixo}funil não fecha em {nome}: entradas {etapa.get('entradas')} != saídas {etapa.get('saidas')} + rejeitados {etapa.get('rejeitados')}"
                )
    coletar = estagios.get("coletar")
    if coletar and "U1_U4" in etapas and etapas["U1_U4"].get("entradas") != (coletar.get("contagens") or {}).get("lidas"):
        erros.append(f"{prefixo}U1_U4 não começa com as moedas lidas no coletar")
    for anterior, seguinte in SEQUENCIA_FUNIL:
        if anterior in etapas and seguinte in etapas and etapas[anterior].get("saidas") != etapas[seguinte].get("entradas"):
            erros.append(f"{prefixo}funil descontínuo entre {anterior} e {seguinte}")
    if n_membros is not None and "U5_U6" in etapas and etapas["U5_U6"].get("saidas") != n_membros:
        erros.append(f"{prefixo}U5_U6 não termina com |U(t)|")
    sinal = estagios.get("sinal")
    if sinal and "GATE" in etapas:
        esperado = int(sinal.get("n_top_k") or 0) + int(sinal.get("n_controle_pos") or 0)
        if etapas["GATE"].get("entradas") != esperado:
            erros.append(f"{prefixo}entradas do gate diferentes de top k + controle pós")
    gate = estagios.get("gate")
    if gate and "EXIBICAO" in etapas and etapas["EXIBICAO"].get("entradas") != (gate.get("contagens") or {}).get("aprovados_top"):
        erros.append(f"{prefixo}exibição não começa com os aprovados do top")
    return erros


def _tem_marca_de_reavaliacao(resultado: Any) -> bool:
    return isinstance(resultado, dict) and ("tentativa_anterior" in resultado or "reavaliacao" in resultado)


def _regra_sem_host_parado(checkpoint: Dict[str, Any]) -> bool:
    resultados = checkpoint.get("resultados") if isinstance(checkpoint.get("resultados"), dict) else {}
    atuais = [resultado for resultado in resultados.values() if isinstance(resultado, dict)]
    tentativas = atuais + [resultado.get("tentativa_anterior") for resultado in atuais]
    if any(isinstance(tentativa, dict) and "nv_transitorios" in tentativa for tentativa in tentativas):
        return True
    nao_reavaliados = checkpoint.get("nao_reavaliados")
    motivos = list(nao_reavaliados.values()) if isinstance(nao_reavaliados, dict) else []
    return any(descobrir.hosts_do_motivo_host_parado(motivo) is not None for motivo in motivos)


def _erros_do_reavaliado(prefixo: str, chave: str, resultado: Any, confere_host_parado: bool) -> List[str]:
    if not isinstance(resultado, dict):
        return [f"{prefixo}reavaliado {chave} sem resultado no gate.json"]
    erros = []
    anterior = resultado.get("tentativa_anterior")
    bloco = resultado.get("reavaliacao")
    if not isinstance(anterior, dict):
        erros.append(f"{prefixo}reavaliado {chave} sem a tentativa anterior")
    elif _tem_marca_de_reavaliacao(anterior):
        erros.append(f"{prefixo}reavaliado {chave} com mais de uma tentativa anterior")
    elif not descobrir.nv_reavaliavel(anterior) or anterior.get("asset_key") != chave:
        erros.append(f"{prefixo}reavaliado {chave} cuja tentativa anterior não era NAO_VERIFICADO reavaliável")
    if not isinstance(bloco, dict):
        erros.append(f"{prefixo}reavaliado {chave} sem o bloco de reavaliação")
    elif isinstance(anterior, dict) and bloco.get("motivos_anteriores") != descobrir.codigos_nao_verificado(anterior):
        erros.append(f"{prefixo}reavaliado {chave} com motivos anteriores diferentes da tentativa anterior")
    if isinstance(bloco, dict) and bloco.get("recuperado") is not descobrir.reavaliacao_recuperou(resultado):
        erros.append(f"{prefixo}reavaliado {chave} com reavaliacao.recuperado diferente do resultado atual")
    if confere_host_parado and isinstance(bloco, dict):
        consultados = set(_hosts_consultados_pela_chave(chave))
        parados = sorted({host for host in _chaves_em_lista(bloco.get("hosts_parados_no_processo")) if host in consultados})
        if parados:
            erros.append(f"{prefixo}reavaliado {chave} com host parado que o gate consulta para o token: {', '.join(parados)}")
    return erros


def _chaves_em_lista(valor: Any) -> List[str]:
    return [chave for chave in valor if isinstance(chave, str)] if isinstance(valor, list) else []


def _hosts_consultados_pela_chave(chave: str) -> List[str]:
    try:
        rede = comum.separar_asset_key(chave)[0]
    except ValueError:
        return []
    return descobrir.hosts_consultados_no_gate(rede)


def _erros_do_motivo_host_parado(prefixo: str, chave: str, motivo: Any, parados_no_registro: List[str]) -> List[str]:
    hosts = descobrir.hosts_do_motivo_host_parado(motivo)
    if hosts is None:
        return []
    if not all(hosts) or motivo != descobrir.motivo_host_parado(hosts):
        return [f"{prefixo}não reavaliado {chave} com motivo de host parado fora do formato"]
    erros = []
    consultados = _hosts_consultados_pela_chave(chave)
    fora = [host for host in hosts if host not in consultados]
    if fora:
        erros.append(f"{prefixo}não reavaliado {chave} com host parado que o gate não consulta para o token: {', '.join(fora)}")
    nao_parados = [host for host in hosts if host not in parados_no_registro]
    if nao_parados:
        erros.append(f"{prefixo}não reavaliado {chave} com host que não consta como parado no registro do gate: {', '.join(nao_parados)}")
    return erros


def _erros_do_motivo_sem_orcamento(prefixo: str, chave: str, checkpoint: Dict[str, Any]) -> List[str]:
    orcamento = checkpoint.get("orcamento_restante")
    restante = comum.numero(orcamento.get("goplus")) if isinstance(orcamento, dict) else None
    if restante is None or restante <= 0:
        return []
    return [f"{prefixo}não reavaliado {chave} por orçamento GoPlus esgotado com orçamento restante de {restante:g}"]


def _erros_dos_nao_reavaliados(
    prefixo: str, checkpoint: Dict[str, Any], resultados: Dict[str, Any], reavaliados: List[str], parados_no_registro: List[str]
) -> List[str]:
    nao_reavaliados = checkpoint.get("nao_reavaliados")
    if not isinstance(nao_reavaliados, dict):
        return [f"{prefixo}nao_reavaliados ausente ou fora do formato no gate.json"]
    fila = _chaves_em_lista(checkpoint.get("fila"))
    erros = []
    for chave, motivo in sorted(nao_reavaliados.items()):
        if chave not in fila:
            erros.append(f"{prefixo}não reavaliado fora da fila do gate: {chave}")
        elif chave in reavaliados:
            erros.append(f"{prefixo}token em reavaliados e em nao_reavaliados: {chave}")
        elif not descobrir.nv_reavaliavel(resultados.get(chave)):
            erros.append(f"{prefixo}não reavaliado {chave} sem resultado NAO_VERIFICADO reavaliável")
        if not isinstance(motivo, str) or not motivo.strip():
            erros.append(f"{prefixo}não reavaliado {chave} sem motivo em texto")
        elif motivo == descobrir.MOTIVO_SEM_ORCAMENTO_GOPLUS:
            erros.extend(_erros_do_motivo_sem_orcamento(prefixo, chave, checkpoint))
        elif descobrir.hosts_do_motivo_host_parado(motivo) is not None:
            erros.extend(_erros_do_motivo_host_parado(prefixo, chave, motivo, parados_no_registro))
        else:
            erros.append(f"{prefixo}não reavaliado {chave} com motivo fora dos previstos (orçamento GoPlus esgotado ou host parado no processo)")
    esquecidos = [
        chave for chave in fila if chave not in reavaliados and chave not in nao_reavaliados and descobrir.nv_reavaliavel(resultados.get(chave))
    ]
    if esquecidos:
        erros.append(f"{prefixo}NAO_VERIFICADO reavaliável sem reavaliação e sem motivo em nao_reavaliados: {', '.join(esquecidos)}")
    return erros


def _veredito_de(resultado: Any) -> Any:
    return resultado.get("veredito") if isinstance(resultado, dict) else None


def verificar_contagens_do_gate(prefixo: str, contagens: Dict[str, Any], checkpoint: Dict[str, Any]) -> List[str]:
    resultados = checkpoint.get("resultados") if isinstance(checkpoint.get("resultados"), dict) else {}
    fila = _chaves_em_lista(checkpoint.get("fila"))
    top = _chaves_em_lista(checkpoint.get("top_k"))
    todos = Counter(_veredito_de(resultados.get(chave)) for chave in fila)
    do_top = Counter(_veredito_de(resultados.get(chave)) for chave in top)
    recontadas = {
        "gateados": len(fila),
        "top_k": len(top),
        "controle_pos": len(fila) - len(top),
        "aprovados_top": do_top["APROVADO"],
        "vetos_top": do_top["VETO"],
        "nao_verificados_top": do_top["NAO_VERIFICADO"],
        "aprovados": todos["APROVADO"],
        "vetos": todos["VETO"],
        "nao_verificados": todos["NAO_VERIFICADO"],
    }
    divergentes = [
        f"{campo} {contagens[campo]} no registro e {valor} no gate.json"
        for campo, valor in recontadas.items()
        if campo in contagens and contagens[campo] != valor
    ]
    return [f"{prefixo}contagens do registro do gate diferentes do gate.json: {'; '.join(divergentes)}"] if divergentes else []


def verificar_gate_contra_candidatos(prefixo: str, checkpoint: Dict[str, Any], linhas_run: List[Dict[str, Any]]) -> List[str]:
    encadeados = {
        linha["asset_key"]: linha.get("gate")
        for linha in linhas_run
        if linha.get("tipo") == "candidato" and linha.get("membro_u_t") and isinstance(linha.get("asset_key"), str)
    }
    if not encadeados:
        return []
    resultados = checkpoint.get("resultados") if isinstance(checkpoint.get("resultados"), dict) else {}
    chaves = set(resultados) | set(_chaves_em_lista(checkpoint.get("fila")))
    chaves |= {chave for chave, gate in encadeados.items() if gate is not None}
    divergentes = sorted(
        chave for chave in chaves if comum.json_canonico(resultados.get(chave)) != comum.json_canonico(encadeados.get(chave))
    )
    if not divergentes:
        return []
    return [f"{prefixo}resultado do gate.json diferente do gate encadeado em candidatos.jsonl: {', '.join(divergentes)}"]


def verificar_gate(prefixo: str, run_id: str, gate: Dict[str, Any], linhas_run: List[Dict[str, Any]]) -> List[str]:
    try:
        checkpoint = descobrir.ler_checkpoint(run_id, "gate.json")
    except (OSError, ValueError) as erro:
        return [f"{prefixo}gate.json ilegível ({type(erro).__name__})"]
    erros = verificar_reavaliacao(prefixo, gate, checkpoint)
    if isinstance(checkpoint, dict):
        erros.extend(verificar_contagens_do_gate(prefixo, gate.get("contagens") or {}, checkpoint))
        erros.extend(verificar_gate_contra_candidatos(prefixo, checkpoint, linhas_run))
    return erros


def verificar_reavaliacao(prefixo: str, gate: Dict[str, Any], checkpoint: Any) -> List[str]:
    contagens = gate.get("contagens") or {}
    declarou = "reavaliados" in contagens or "recuperados" in contagens
    if not isinstance(checkpoint, dict):
        return [f"{prefixo}gate.json ausente com reavaliação declarada no registro do gate"] if declarou else []
    resultados = checkpoint.get("resultados") if isinstance(checkpoint.get("resultados"), dict) else {}
    marcados = sorted(chave for chave, resultado in resultados.items() if _tem_marca_de_reavaliacao(resultado))
    reavaliados = checkpoint.get("reavaliados")
    if reavaliados is None and checkpoint.get("recuperados") is None and not declarou:
        return [f"{prefixo}resultado reavaliado sem lista de reavaliados no gate.json: {', '.join(marcados)}"] if marcados else []
    listas = (reavaliados, checkpoint.get("recuperados"))
    if not all(isinstance(lista, list) and all(isinstance(chave, str) for chave in lista) for lista in listas):
        return [f"{prefixo}reavaliados ou recuperados ausentes ou fora do formato no gate.json"]
    erros = []
    fila = {chave for chave in checkpoint.get("fila") or [] if isinstance(chave, str)}
    fora = sorted({chave for chave in reavaliados if chave not in fila})
    if fora:
        erros.append(f"{prefixo}reavaliado fora da fila do gate: {', '.join(fora)}")
    repetidos = sorted({chave for chave in reavaliados if reavaliados.count(chave) > 1})
    if repetidos:
        erros.append(f"{prefixo}token reavaliado mais de uma vez: {', '.join(repetidos)}")
    unicos = list(dict.fromkeys(reavaliados))
    confere_host_parado = _regra_sem_host_parado(checkpoint)
    for chave in unicos:
        erros.extend(_erros_do_reavaliado(prefixo, chave, resultados.get(chave), confere_host_parado))
    sem_lista = [chave for chave in marcados if chave not in set(unicos)]
    if sem_lista:
        erros.append(f"{prefixo}resultado reavaliado fora da lista de reavaliados: {', '.join(sem_lista)}")
    parados_no_registro = _chaves_em_lista(gate.get("hosts_parados"))
    erros.extend(_erros_dos_nao_reavaliados(prefixo, checkpoint, resultados, unicos, parados_no_registro))
    recuperados = [chave for chave in unicos if descobrir.reavaliacao_recuperou(resultados.get(chave))]
    if checkpoint.get("recuperados") != recuperados:
        erros.append(f"{prefixo}recuperados do gate.json não conferem com os resultados reavaliados")
    if contagens.get("reavaliados") != len(reavaliados) or contagens.get("recuperados") != len(checkpoint.get("recuperados")):
        erros.append(
            f"{prefixo}contagens de reavaliação do gate ({contagens.get('reavaliados')} reavaliados, {contagens.get('recuperados')} recuperados) "
            f"diferentes do gate.json ({len(reavaliados)}, {len(checkpoint.get('recuperados'))})"
        )
    return erros


def verificar_u_t(prefixo: str, run_id: str, universo: Dict[str, Any], sinal: Optional[Dict[str, Any]]) -> Tuple[List[str], Optional[List[Dict[str, Any]]]]:
    erros = []
    try:
        sha, membros = descobrir.ler_u_t(run_id)
    except FileNotFoundError:
        return [f"{prefixo}u_t/{run_id}.jsonl.gz ausente"], None
    except (OSError, ValueError, EOFError) as erro:
        return [f"{prefixo}u_t ilegível ({type(erro).__name__})"], None
    if sha != universo.get("u_t_sha256"):
        erros.append(f"{prefixo}sha256 do u_t não confere com o registro do estágio universo")
    if len(membros) != universo.get("n_membros"):
        erros.append(f"{prefixo}u_t com {len(membros)} membros, registro diz {universo.get('n_membros')}")
    chaves = [membro.get("asset_key") for membro in membros]
    if chaves != sorted(chaves, key=str) or len(set(chaves)) != len(chaves):
        erros.append(f"{prefixo}u_t fora de ordem ou com asset_key repetido")
    incompletos = [str(membro.get("asset_key")) for membro in membros if any(campo not in membro for campo in CAMPOS_MEMBRO_OBRIGATORIOS)]
    if incompletos:
        erros.append(f"{prefixo}{len(incompletos)} membro(s) de U(t) sem mcap, FDV, liquidez, idade, fonte ou observed_at")
    if sinal is not None and sinal.get("seq", 0) <= universo.get("seq", 0):
        erros.append(f"{prefixo}u_t registrado depois da ordenação")
    return erros, membros


def verificar_controles(
    prefixo: str,
    inicio: Dict[str, Any],
    sinal: Dict[str, Any],
    chaves_ut: List[str],
    top: List[str],
    pre: set,
    pos: set,
    sinal_rank_modulo: Any,
    origem: str,
) -> List[str]:
    parametros = sinal.get("parametros") or {}
    try:
        recalculados = sinal_rank_modulo.sortear_controles(
            sorted(chaves_ut), list(top), inicio.get("seed"), int(parametros.get("k_pre")), int(parametros.get("k_pos"))
        )
    except (TypeError, ValueError) as erro:
        return [f"{prefixo}controles não recalculáveis ({type(erro).__name__})"]
    erros = []
    if set(recalculados.get("controle_pre") or []) != pre:
        erros.append(f"{prefixo}controle_pre de {origem} não reproduz a partir de seed e hash")
    if set(recalculados.get("controle_pos") or []) != pos:
        erros.append(f"{prefixo}controle_pos de {origem} não reproduz a partir de seed e hash")
    return erros


def verificar_candidatos(
    prefixo: str,
    run_id: str,
    inicio: Dict[str, Any],
    estagios: Dict[str, Dict[str, Any]],
    linhas_run: List[Dict[str, Any]],
    membros: Optional[List[Dict[str, Any]]],
    sinal_rank_modulo: Any,
) -> List[str]:
    erros = []
    candidatos = [linha for linha in linhas_run if linha.get("tipo") == "candidato"]
    if not candidatos:
        return erros
    coletar = estagios.get("coletar") or {}
    lidas = (coletar.get("contagens") or {}).get("lidas")
    if lidas is not None and len(candidatos) != lidas:
        erros.append(f"{prefixo}candidatos.jsonl tem {len(candidatos)} linha(s) para {lidas} moeda(s) lidas")
    membros_linhas = [linha for linha in candidatos if linha.get("membro_u_t")]
    chaves_linhas = [linha.get("asset_key") for linha in membros_linhas]
    if len(set(chaves_linhas)) != len(chaves_linhas):
        erros.append(f"{prefixo}membro de U(t) repetido em candidatos.jsonl")
    if membros is not None and set(chaves_linhas) != {membro.get("asset_key") for membro in membros}:
        erros.append(f"{prefixo}membros em candidatos.jsonl diferentes do u_t")
    sinal = estagios.get("sinal")
    if sinal is not None:
        parametros = sinal.get("parametros") or {}
        em_s = sorted((linha for linha in membros_linhas if linha.get("em_s")), key=lambda linha: (linha.get("posicao") or 0))
        posicoes = [linha.get("posicao") for linha in em_s]
        if posicoes != list(range(1, len(em_s) + 1)):
            erros.append(f"{prefixo}posições de S(t) não são contínuas")
        top = [linha.get("asset_key") for linha in em_s[: int(parametros.get("top_k") or 0)]]
        marcados_top = {linha.get("asset_key") for linha in membros_linhas if linha.get("top_k")}
        if set(top) != marcados_top:
            erros.append(f"{prefixo}top k marcado não corresponde às primeiras posições de S(t)")
        if sinal_rank_modulo is not None:
            erros.extend(
                verificar_controles(
                    prefixo,
                    inicio,
                    sinal,
                    [str(chave) for chave in chaves_linhas],
                    top,
                    {linha.get("asset_key") for linha in membros_linhas if linha.get("controle_pre")},
                    {linha.get("asset_key") for linha in membros_linhas if linha.get("controle_pos")},
                    sinal_rank_modulo,
                    "candidatos.jsonl",
                )
            )
    exibir = estagios.get("exibir") or {}
    n_max = (exibir.get("parametros") or {}).get("n_max")
    mostrados = [linha for linha in membros_linhas if str(linha.get("estagio_final", "")).startswith("MOSTRADO:")]
    if n_max is not None and len(mostrados) > int(n_max):
        erros.append(f"{prefixo}{len(mostrados)} exibidos acima do máximo {n_max}")
    indices = sorted(int(str(linha["estagio_final"]).split(":", 1)[1]) for linha in mostrados if str(linha["estagio_final"]).split(":", 1)[1].isdigit())
    if indices != list(range(1, len(mostrados) + 1)):
        erros.append(f"{prefixo}numeração dos exibidos não é contínua")
    for linha in mostrados:
        if (linha.get("gate") or {}).get("veredito") != "APROVADO":
            erros.append(f"{prefixo}{linha.get('asset_key')} exibido sem veredito APROVADO")
        if (linha.get("reconfirmacao") or {}).get("status") != "OK":
            erros.append(f"{prefixo}{linha.get('asset_key')} exibido sem reconfirmação OK")
        if not linha.get("top_k"):
            erros.append(f"{prefixo}{linha.get('asset_key')} exibido fora do top k")
    return erros


def verificar_run(run_id: str, registros: List[Dict[str, Any]], linhas: List[Dict[str, Any]], sinal_rank_modulo: Any) -> List[str]:
    prefixo = f"run {run_id}: "
    da_run = [registro for registro in registros if registro.get("run_id") == run_id]
    inicios = [registro for registro in da_run if registro.get("tipo") == "inicio"]
    if len(inicios) != 1:
        return [f"{prefixo}esperado 1 registro inicio, encontrado {len(inicios)}"]
    inicio = inicios[0]
    sha = str(inicio.get("protocolo_sha256"))
    erros = []
    if not run_id.endswith("-" + sha[:8]):
        erros.append(f"{prefixo}run_id não termina com o hash curto do protocolo")
    if any(registro.get("protocolo_sha256") != sha for registro in da_run):
        erros.append(f"{prefixo}registro de execucoes com hash de protocolo diferente")
    linhas_run = [linha for linha in linhas if linha.get("run_id") == run_id]
    if any(linha.get("protocolo_sha256") != sha for linha in linhas_run):
        erros.append(f"{prefixo}linha de candidatos com hash de protocolo diferente")
    if sinal_rank_modulo is None:
        erros.append(f"{prefixo}sinal_rank indisponível: seed e controles não verificados")
    elif sinal_rank_modulo.seed_de(run_id, sha) != inicio.get("seed"):
        erros.append(f"{prefixo}seed não reproduz a partir de run_id e hash do protocolo")
    estagios: Dict[str, Dict[str, Any]] = {}
    for registro in da_run:
        if registro.get("tipo") != "estagio":
            continue
        nome = registro.get("estagio")
        if nome not in descobrir.ESTAGIOS:
            erros.append(f"{prefixo}estágio desconhecido {nome}")
            continue
        if nome in estagios:
            erros.append(f"{prefixo}estágio {nome} registrado mais de uma vez")
            continue
        estagios[nome] = registro
    fins = [registro for registro in da_run if registro.get("tipo") == "fim"]
    erros.extend(verificar_ordem(prefixo, inicio, estagios, fins))
    membros = None
    universo = estagios.get("universo")
    if universo is not None:
        erros_u_t, membros = verificar_u_t(prefixo, run_id, universo, estagios.get("sinal"))
        erros.extend(erros_u_t)
    erros.extend(verificar_funil_numerico(prefixo, estagios, universo.get("n_membros") if universo else None))
    if estagios.get("gate") is not None:
        erros.extend(verificar_gate(prefixo, run_id, estagios["gate"], linhas_run))
    sinal = estagios.get("sinal")
    checkpoint_sinal = descobrir.ler_checkpoint(run_id, "sinal.json")
    if sinal is not None and checkpoint_sinal is not None and membros is not None and sinal_rank_modulo is not None:
        erros.extend(
            verificar_controles(
                prefixo,
                inicio,
                sinal,
                [str(membro.get("asset_key")) for membro in membros],
                list(checkpoint_sinal.get("top_k") or []),
                set(checkpoint_sinal.get("controle_pre") or []),
                set(checkpoint_sinal.get("controle_pos") or []),
                sinal_rank_modulo,
                "sinal.json",
            )
        )
    erros.extend(verificar_candidatos(prefixo, run_id, inicio, estagios, linhas_run, membros, sinal_rank_modulo))
    for fim in fins:
        mostrados = [
            linha
            for linha in linhas_run
            if linha.get("tipo") == "candidato" and str(linha.get("estagio_final", "")).startswith("MOSTRADO:")
        ]
        if fim.get("status") == "ok" and fim.get("n_exibidos") != len(mostrados):
            erros.append(f"{prefixo}fim declara {fim.get('n_exibidos')} exibidos e candidatos.jsonl tem {len(mostrados)}")
    return erros


def verificar_congelamento(registros: List[Dict[str, Any]]) -> List[str]:
    erros = []
    congelamentos: Dict[str, Dict[str, Any]] = {}
    for registro in registros:
        if registro.get("tipo") != "congelamento":
            continue
        versao = str(registro.get("protocolo_versao"))
        if versao in congelamentos and congelamentos[versao].get("protocolo_sha256") != registro.get("protocolo_sha256"):
            erros.append(f"protocolo {versao}: congelado duas vezes com hashes diferentes")
            continue
        congelamentos.setdefault(versao, registro)
    referencia_arquivo: Dict[str, str] = {}
    for registro in registros:
        if registro.get("tipo") != "inicio" or (registro.get("flags") or {}).get("medir"):
            continue
        versao = str(registro.get("protocolo_versao"))
        sha = registro.get("protocolo_sha256")
        congelamento = congelamentos.get(versao)
        if congelamento is not None and registro.get("seq", 0) > congelamento.get("seq", 0) and sha != congelamento.get("protocolo_sha256"):
            erros.append(f"run {registro.get('run_id')}: protocolo {versao} alterado depois do congelamento sem criar v2")
        if registro.get("protocolo_congelado"):
            anterior = referencia_arquivo.setdefault(versao, str(sha))
            if anterior != sha:
                erros.append(f"run {registro.get('run_id')}: protocolo {versao} congelado com hash diferente de runs anteriores")
    return erros


def _anotar(achados: Dict[str, List[str]], run_id: Any, artefato: str) -> None:
    if isinstance(run_id, str) and descobrir.REGEX_RUN_ID.match(run_id) and artefato not in achados.setdefault(run_id, []):
        achados[run_id].append(artefato)


def artefatos_por_run() -> Dict[str, List[str]]:
    pasta = descobrir.pasta_descoberta()
    achados: Dict[str, List[str]] = {}
    sufixo = ".jsonl.gz"
    if (pasta / "u_t").is_dir():
        for caminho in sorted((pasta / "u_t").iterdir()):
            if caminho.name.endswith(sufixo):
                _anotar(achados, caminho.name[: -len(sufixo)], f"u_t/{caminho.name}")
    if (pasta / "runs").is_dir():
        for caminho in sorted((pasta / "runs").iterdir()):
            if caminho.is_dir():
                _anotar(achados, caminho.name, f"runs/{caminho.name}/")
    fotos = descobrir.caminho_fotos()
    if fotos.exists():
        with open(fotos, "r", encoding="utf-8") as entrada:
            for linha in entrada:
                try:
                    registro = json.loads(linha)
                except ValueError:
                    continue
                if isinstance(registro, dict):
                    _anotar(achados, registro.get("run_id"), "fotos/liquidez.jsonl")
    return achados


def verificar_orfaos(registros: List[Dict[str, Any]]) -> List[str]:
    com_inicio = {registro.get("run_id") for registro in registros if registro.get("tipo") == "inicio"}
    return [
        f"run {run_id}: artefato órfão sem registro inicio em execucoes.jsonl ({', '.join(artefatos)})"
        for run_id, artefatos in sorted(artefatos_por_run().items())
        if run_id not in com_inicio
    ]


def _secao_desfechos_da_copia(inicio: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    copia = inicio.get("parametros_desfechos") if isinstance(inicio, dict) else None
    secao = copia.get("desfechos") if isinstance(copia, dict) else None
    return secao if isinstance(secao, dict) else None


def _leituras_minimas_da_copia(secao: Optional[Dict[str, Any]]) -> Optional[int]:
    minimo = secao.get("morte_leituras_min") if secao is not None else None
    if isinstance(minimo, bool) or not isinstance(minimo, int):
        return None
    return minimo


def _intervalo_minimo_da_copia(secao: Dict[str, Any]) -> Optional[float]:
    bruto = secao.get(CHAVE_INTERVALO_MORTE)
    if isinstance(bruto, bool) or not isinstance(bruto, (int, float)):
        return None
    try:
        horas = float(bruto)
    except OverflowError:
        return None
    return horas if math.isfinite(horas) and horas > 0 else None


def _instante_completo(observed_at: Any) -> Optional[datetime]:
    if not isinstance(observed_at, str) or "T" not in observed_at:
        return None
    try:
        return comum.para_datetime(observed_at)
    except ValueError:
        return None


def _intervalo_atinge(segundos: float, horas_minimas: float) -> bool:
    exigido = horas_minimas * SEGUNDOS_POR_HORA
    return segundos >= exigido or math.isclose(segundos, exigido)


def _erros_de_intervalo(identificacao: str, leituras: List[Dict[str, Any]], secao: Optional[Dict[str, Any]]) -> List[str]:
    instantes = [_instante_completo(leitura.get("observed_at")) for leitura in leituras]
    erros = []
    sem_hora = sum(1 for instante in instantes if instante is None)
    if sem_hora:
        erros.append(f"{identificacao}: linha morto com {sem_hora} leitura(s) sem observed_at no formato AAAA-MM-DDTHH:MM:SSZ; sem a hora não dá para medir o intervalo entre leituras")
    if secao is None:
        return erros
    intervalo = _intervalo_minimo_da_copia(secao)
    if intervalo is None:
        erros.append(f"{identificacao}: a cópia da coorte não tem desfechos.{CHAVE_INTERVALO_MORTE} válido (número maior que 0); desfechos.py recusa essa cópia")
        return erros
    ordenados = sorted(instante for instante in instantes if instante is not None)
    curtos = sum(1 for anterior, atual in zip(ordenados, ordenados[1:]) if not _intervalo_atinge((atual - anterior).total_seconds(), intervalo))
    if curtos:
        erros.append(f"{identificacao}: linha morto com {curtos} par(es) de leituras consecutivas a menos de {intervalo:g} h; a cópia da coorte exige esse intervalo (desfechos.{CHAVE_INTERVALO_MORTE})")
    return erros


def verificar_linha_morta(identificacao: str, linha: Dict[str, Any], inicio: Optional[Dict[str, Any]]) -> List[str]:
    leituras = [leitura for leitura in (linha.get("leituras_morte") or []) if isinstance(leitura, dict)]
    dias = [str(leitura.get("observed_at") or "")[:10] for leitura in leituras]
    erros = []
    if len(set(dias)) != len(dias):
        erros.append(f"{identificacao}: linha morto com mais de uma leitura no mesmo dia UTC de observed_at")
    secao = _secao_desfechos_da_copia(inicio)
    minimo = _leituras_minimas_da_copia(secao)
    if minimo is not None and len(set(dias)) < minimo:
        erros.append(f"{identificacao}: linha morto com leituras em {len(set(dias))} dia(s) UTC; a cópia da coorte exige {minimo} (desfechos.morte_leituras_min)")
    erros.extend(_erros_de_intervalo(identificacao, leituras, secao))
    return erros


def verificar_desfechos(registros: List[Dict[str, Any]], linhas_desfechos: List[Dict[str, Any]], run_id: Optional[str]) -> List[str]:
    inicio_por_run = {registro.get("run_id"): registro for registro in registros if registro.get("tipo") == "inicio"}
    erros = []
    primeira_por_chave: Dict[Tuple[Any, Any, Any], Any] = {}
    for linha in linhas_desfechos:
        if not isinstance(linha, dict) or linha.get("tipo") != "desfecho":
            continue
        linha_run = linha.get("run_id")
        if run_id is not None and linha_run != run_id:
            continue
        identificacao = f"desfechos.jsonl: seq {linha.get('seq')}"
        if linha_run not in inicio_por_run:
            erros.append(f"{identificacao}: run_id sem registro inicio em execucoes.jsonl")
        elif not inicio_por_run[linha_run].get("protocolo_sha256") or linha.get("protocolo_sha256") != inicio_por_run[linha_run].get("protocolo_sha256"):
            erros.append(f"{identificacao} (run {linha_run}): protocolo_sha256 difere do inicio da coorte")
        chave = (linha_run, linha.get("asset_key"), linha.get("horizonte_meses"))
        if chave in primeira_por_chave:
            erros.append(f"{identificacao} (run {linha_run}): chave (run, asset_key, horizonte) repetida; a primeira linha é a seq {primeira_por_chave[chave]}")
        else:
            primeira_por_chave[chave] = linha.get("seq")
        if linha.get("estado") == "morto":
            erros.extend(verificar_linha_morta(identificacao, linha, inicio_por_run.get(linha_run)))
    return erros


def verificar(run_id: Optional[str] = None, sinal_rank_modulo: Any = None) -> Tuple[bool, List[str]]:
    erros: List[str] = []
    verificar_cadeias(erros)
    registros = _ler_cadeia("execucoes.jsonl", descobrir.caminho_execucoes(), erros)
    linhas = _ler_cadeia("candidatos.jsonl", descobrir.caminho_candidatos(), erros)
    linhas_desfechos = _ler_cadeia("desfechos.jsonl", descobrir.caminho_desfechos(), erros)
    modulo = sinal_rank_modulo if sinal_rank_modulo is not None else _importar_sinal_rank()
    inicios = sorted({registro.get("run_id") for registro in registros if registro.get("tipo") == "inicio"})
    if run_id is not None:
        if not descobrir.REGEX_RUN_ID.match(str(run_id)):
            erros.append("run_id inválido")
            runs: List[str] = []
        elif run_id not in inicios:
            erros.append(f"run {run_id}: registro inicio ausente em execucoes.jsonl")
            runs = []
        else:
            runs = [run_id]
    else:
        runs = [str(item) for item in inicios]
        erros.extend(verificar_orfaos(registros))
    for atual in runs:
        erros.extend(verificar_run(atual, registros, linhas, modulo))
    erros.extend(verificar_desfechos(registros, linhas_desfechos, run_id))
    erros.extend(verificar_congelamento(registros))
    return (not erros, erros)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="verificar_funil.py",
        description="Confere as runs da descoberta: funil fechado, u_t antes da ordenação, cadeias de hash, controles reproduzíveis e hash do protocolo.",
    )
    parser.add_argument("--run-id", help="confere só esta run (padrão: todas)")
    parser.add_argument("--json", action="store_true", help="saída em JSON")
    args = parser.parse_args(argv)
    if args.run_id is not None and not descobrir.REGEX_RUN_ID.match(args.run_id):
        print("erro: run_id inválido")
        return 2
    ok, erros = verificar(args.run_id)
    if args.json:
        comum.imprimir_json({"ok": ok, "erros": erros})
    elif ok:
        print("verificação da descoberta: ok")
    else:
        print(f"verificação da descoberta: {len(erros)} falha(s)")
        for erro in erros:
            print(f"- {erro}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
