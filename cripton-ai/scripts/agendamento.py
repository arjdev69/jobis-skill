from __future__ import annotations

import argparse
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import cadeia
import comum

CAMINHO_DESTE_SCRIPT = Path(__file__).resolve()
PASTA_SCRIPTS = CAMINHO_DESTE_SCRIPT.parent
INTERPRETADOR_DO_PLIST = "/usr/bin/python3"
PREFIXO_ROTULO = "local.cripton."
AMBIENTE_DO_JOB = {"PYTHONDONTWRITEBYTECODE": "1"}
JOBS = {
    "descoberta": ("descobrir.py", "preparar"),
    "desfechos": ("desfechos.py", "coletar"),
}
DIA_PADRAO = 1
DIA_MINIMO = 1
DIA_MAXIMO = 7
HORA_PADRAO_DESCOBERTA = 7
HORA_PADRAO_DESFECHOS = 8
HORA_MINIMA = 0
HORA_MAXIMA = 23
DIFERENCA_BRASILIA_PARA_UTC_HORAS = 3
HORA_BRASILIA_FIM_DO_DIA_UTC = 24 - DIFERENCA_BRASILIA_PARA_UTC_HORAS
TEMPO_MAXIMO_DO_JOB_SEGUNDOS = 4 * 3600
CODIGO_OK = 0
CODIGO_ENTRADA = 2
CODIGO_PARCIAL = 3
VARIAVEIS_SO_DE_TESTE = ("CRIPTON_DATA", "CRIPTON_AGORA", "CRIPTON_OFFLINE", "CRIPTON_FIXTURES")


def pasta_agendamento() -> Path:
    return comum.raiz_dados() / "agendamento"


def caminho_execucoes() -> Path:
    return comum.caminho_dados("agendamento", "execucoes.jsonl")


def montar_plist(job: str, hora: int, dia: Optional[int] = None) -> Dict[str, Any]:
    intervalo: Dict[str, int] = {"Hour": hora, "Minute": 0}
    if dia is not None:
        intervalo["Day"] = dia
    pasta = pasta_agendamento()
    return {
        "Label": PREFIXO_ROTULO + job,
        "ProgramArguments": [INTERPRETADOR_DO_PLIST, str(CAMINHO_DESTE_SCRIPT), "rodar", job],
        "EnvironmentVariables": dict(AMBIENTE_DO_JOB),
        "StartCalendarInterval": intervalo,
        "StandardOutPath": str(pasta / f"{job}.out.log"),
        "StandardErrorPath": str(pasta / f"{job}.err.log"),
        "WorkingDirectory": str(comum.RAIZ_SKILL),
    }


def aviso_mesmo_dia_utc(hora_brasilia: int) -> str:
    dia_do_prazo = "do mesmo dia" if hora_brasilia < HORA_BRASILIA_FIM_DO_DIA_UTC else "do dia seguinte"
    return (
        f"aviso (M8): gate e exibir precisam rodar no mesmo dia UTC da abertura da run. Com o job às {hora_brasilia:02d}h de "
        f"Brasília (UTC-{DIFERENCA_BRASILIA_PARA_UTC_HORAS}), rode descobrir.py gate e exibir até {HORA_BRASILIA_FIM_DO_DIA_UTC}h "
        f"de Brasília {dia_do_prazo}; depois disso a run é marcada como falhou. O launchd usa o fuso do Mac."
    )


def aviso_desfechos_diario() -> str:
    return (
        "desfechos roda todo dia: a morte exige duas leituras em dias UTC diferentes dentro da tolerância (R2), "
        "com intervalo mínimo de desfechos.morte_intervalo_min_horas entre elas (R2b); "
        "um job mensal faria toda morte virar sem_dado. Sem desfecho devido, desfechos.py coletar não faz nada."
    )


def recusa_por_variaveis_de_teste() -> Optional[str]:
    definidas = [nome for nome in VARIAVEIS_SO_DE_TESTE if os.environ.get(nome)]
    if not definidas:
        return None
    return (
        f"falha: {', '.join(definidas)} definida(s) neste shell. Essas variáveis são só de teste; o job do launchd roda sem elas, "
        "com a pasta de dados padrão, e o plist sairia com caminhos de log que o job não usa. Nenhum plist foi impresso; "
        "gere o plist num shell sem variáveis CRIPTON_*."
    )


def imprimir_plist(plist: Dict[str, Any]) -> None:
    sys.stdout.write(plistlib.dumps(plist, fmt=plistlib.FMT_XML).decode("utf-8"))


def comando_plist(args: argparse.Namespace) -> int:
    recusa = recusa_por_variaveis_de_teste()
    if recusa is not None:
        print(recusa, file=sys.stderr)
        return CODIGO_ENTRADA
    if not HORA_MINIMA <= args.hora <= HORA_MAXIMA:
        print(f"--hora deve estar entre {HORA_MINIMA} e {HORA_MAXIMA}", file=sys.stderr)
        return CODIGO_ENTRADA
    if args.job == "descoberta":
        if not DIA_MINIMO <= args.dia <= DIA_MAXIMO:
            print(f"--dia deve estar entre {DIA_MINIMO} e {DIA_MAXIMO}", file=sys.stderr)
            return CODIGO_ENTRADA
        imprimir_plist(montar_plist("descoberta", args.hora, args.dia))
        print(aviso_mesmo_dia_utc(args.hora), file=sys.stderr)
    else:
        imprimir_plist(montar_plist("desfechos", args.hora))
        print(aviso_desfechos_diario(), file=sys.stderr)
    print("instalação manual: references/descoberta.md, seção Agendamento", file=sys.stderr)
    return CODIGO_OK


def comando_do_job(job: str) -> List[str]:
    script, acao = JOBS[job]
    return [sys.executable, str(PASTA_SCRIPTS / script), acao]


def executar_subprocesso(comando: List[str]) -> Optional[int]:
    ambiente = dict(os.environ)
    ambiente.update(AMBIENTE_DO_JOB)
    try:
        return subprocess.run(comando, cwd=str(comum.RAIZ_SKILL), env=ambiente, timeout=TEMPO_MAXIMO_DO_JOB_SEGUNDOS).returncode
    except subprocess.TimeoutExpired:
        return None


def rodar(job: str, executar: Optional[Callable[[List[str]], Optional[int]]] = None) -> int:
    comando = comando_do_job(job)
    inicio_utc = comum.agora_utc()
    inicio = time.monotonic()
    codigo = (executar or executar_subprocesso)(comando)
    script, acao = JOBS[job]
    registro = {
        "tipo": "execucao_agendada",
        "job": job,
        "comando": [script, acao],
        "interpretador": sys.executable,
        "inicio_utc": inicio_utc,
        "fim_utc": comum.agora_utc(),
        "duracao_s": round(time.monotonic() - inicio, 3),
        "codigo_saida": codigo,
        "tempo_esgotado": codigo is None,
        "versao_metodologia": comum.VERSAO_METODOLOGIA,
    }
    cadeia.acrescentar(caminho_execucoes(), registro)
    if codigo is None:
        print(f"job {job} passou de {TEMPO_MAXIMO_DO_JOB_SEGUNDOS} s e foi interrompido", file=sys.stderr)
        return CODIGO_PARCIAL
    return codigo


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agendamento.py",
        description=(
            "Agendamento sem LLM e sem gate: imprime plists do launchd como texto e roda os jobs. "
            "Não instala nada; a instalação manual está em references/descoberta.md."
        ),
    )
    sub = parser.add_subparsers(dest="comando", required=True)
    plist = sub.add_parser("plist", help="imprime o plist do launchd na saída padrão")
    jobs = plist.add_subparsers(dest="job", required=True)
    descoberta = jobs.add_parser("descoberta", help="mensal: descobrir.py preparar (coletar, universo, sinal)")
    descoberta.add_argument("--dia", type=int, default=DIA_PADRAO, help=f"dia do mês, {DIA_MINIMO} a {DIA_MAXIMO} (padrão {DIA_PADRAO})")
    descoberta.add_argument("--hora", type=int, default=HORA_PADRAO_DESCOBERTA, help=f"hora local, 0 a 23 (padrão {HORA_PADRAO_DESCOBERTA})")
    desfechos = jobs.add_parser("desfechos", help="diário: desfechos.py coletar")
    desfechos.add_argument("--hora", type=int, default=HORA_PADRAO_DESFECHOS, help=f"hora local, 0 a 23 (padrão {HORA_PADRAO_DESFECHOS})")
    rodar_parser = sub.add_parser("rodar", help="roda o job e registra em <dados>/agendamento/execucoes.jsonl")
    rodar_parser.add_argument("job", choices=sorted(JOBS))
    return parser


def main(argv: Optional[List[str]] = None, executar: Optional[Callable[[List[str]], Optional[int]]] = None) -> int:
    args = construir_parser().parse_args(argv)
    try:
        if args.comando == "plist":
            return comando_plist(args)
        return rodar(args.job, executar)
    except comum.ErroIsolamento as erro:
        print(f"falha: gravação bloqueada pelo isolamento de data/ ({erro})", file=sys.stderr)
        return 1
    except ValueError as erro:
        print(f"falha: {erro}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
