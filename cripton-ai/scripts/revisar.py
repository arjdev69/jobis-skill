from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cadeia
import comum
import ficha as modelo_ficha
import ledger
from ficha import CODIGO_ENTRADA, CODIGO_OK, CODIGO_ORDEM, CODIGO_VALIDACAO, ErroFicha

FONTE_RETORNO = "investidor:revisar.py registrar"
ESTADO_DISPARADA = "disparada"
ESTADO_NAO_DISPARADA = "não disparada"
ESTADO_SEM_DADO = "sem dado"
ESTADO_PRAZO_VENCIDO = "prazo vencido"
COMO_COLETAR = "rode snapshot.py coletar <asset_key> --ficha-id <novo_id>"


def entrada_efetiva(ficha_id: str, lista: Optional[List[dict]] = None) -> dict:
    identificador = modelo_ficha.validar_ficha_id(ficha_id)
    efetivos = ledger.estado_efetivo(ledger.registros() if lista is None else lista)
    if identificador not in efetivos:
        raise ErroFicha(CODIGO_ENTRADA, f"ficha {identificador} não está no livro (ledger.py registrar)")
    return efetivos[identificador]


def revisoes_da_ficha(lista: List[dict], estado: dict) -> List[dict]:
    seqs = set(estado.get("revisoes") or [])
    return [registro for registro in lista if registro.get("tipo") == ledger.TIPO_REVISAO and registro.get("seq") in seqs]


def referencia_do_snapshot_novo(lista: List[dict], estado: dict) -> Tuple[Optional[str], str]:
    referencia = estado["entrada"].get("created_at_utc")
    rotulo = "ao registro da tese"
    for revisao in revisoes_da_ficha(lista, estado):
        if modelo_ficha.anterior(referencia, revisao.get("created_at_utc")):
            referencia = revisao.get("created_at_utc")
            rotulo = f"à última revisão registrada (seq {revisao.get('seq')})"
    return referencia, rotulo


def snapshots_ja_usados(lista: List[dict], estado: dict) -> Dict[str, Any]:
    usados: Dict[str, Any] = {}
    for revisao in revisoes_da_ficha(lista, estado):
        checagem = revisao.get("checagem") if isinstance(revisao.get("checagem"), dict) else {}
        if checagem.get("snapshot_ficha_id"):
            usados[checagem["snapshot_ficha_id"]] = revisao.get("seq")
    return usados


def carregar_snapshot(ficha_id: str) -> dict:
    caminho = modelo_ficha.arquivo_da_ficha(modelo_ficha.validar_ficha_id(ficha_id), "snapshot.json")
    if not caminho.exists():
        raise ErroFicha(CODIGO_ENTRADA, f"snapshot.json ausente para {ficha_id}: rode snapshot.py coletar <asset_key> --ficha-id {ficha_id}")
    try:
        snapshot = comum.ler_json(caminho)
    except (OSError, ValueError):
        raise ErroFicha(CODIGO_VALIDACAO, "snapshot.json ilegível")
    if not isinstance(snapshot, dict):
        raise ErroFicha(CODIGO_VALIDACAO, "snapshot.json ilegível")
    return snapshot


def avaliar_invalidacoes(invalidacoes: List[dict], snapshot: dict) -> List[dict]:
    mercado = snapshot.get("mercado") if isinstance(snapshot.get("mercado"), dict) else {}
    as_of = snapshot.get("as_of") if modelo_ficha.instante_valido(snapshot.get("as_of")) else comum.agora_utc()
    data_snapshot = as_of[:10]
    resultados = []
    for item in invalidacoes or []:
        metrica = item.get("metrica")
        registro = modelo_ficha.copiar_registro(mercado.get(metrica)) if metrica in modelo_ficha.METRICAS_INVALIDACAO else comum.sem_dado("métrica fora da lista fechada")
        atual = comum.numero(registro.get("valor")) if modelo_ficha.eh_valor_rastreavel(registro) else None
        prazo = item.get("prazo")
        vencido = isinstance(prazo, str) and data_snapshot > prazo
        if atual is None:
            estado = ESTADO_SEM_DADO
            condicao = None
        else:
            condicao = modelo_ficha.comparar(atual, item.get("operador"), item.get("limiar"))
            if vencido:
                estado = ESTADO_PRAZO_VENCIDO
            else:
                estado = ESTADO_DISPARADA if condicao else ESTADO_NAO_DISPARADA
        resultados.append(
            {
                "metrica": metrica,
                "operador": item.get("operador"),
                "limiar": item.get("limiar"),
                "prazo": prazo,
                "valor_atual": registro,
                "condicao_verdadeira": condicao,
                "estado": estado,
                "snapshot_as_of": as_of,
            }
        )
    return resultados


def exigir_snapshot_posterior(
    entrada: dict, snapshot_novo_id: str, snapshot: dict, referencia: Optional[str] = None, rotulo: str = "ao registro da tese", usados: Optional[Dict[str, Any]] = None
) -> None:
    coletar = COMO_COLETAR
    if snapshot_novo_id == entrada.get("id"):
        raise ErroFicha(CODIGO_ENTRADA, f"{snapshot_novo_id} é a própria ficha: o snapshot dela é anterior ao registro da tese e não é snapshot novo; {coletar}")
    if usados and snapshot_novo_id in usados:
        raise ErroFicha(CODIGO_ENTRADA, f"snapshot {snapshot_novo_id} já foi usado na revisão seq {usados[snapshot_novo_id]}; toda revisão exige snapshot novo; {coletar}")
    as_of = snapshot.get("as_of")
    if not modelo_ficha.instante_valido(as_of):
        raise ErroFicha(CODIGO_ENTRADA, f"snapshot {snapshot_novo_id} sem as_of válido: não dá para conferir que é posterior {rotulo}; {coletar}")
    registrado_em = referencia if referencia is not None else entrada.get("created_at_utc")
    if not modelo_ficha.anterior(registrado_em, as_of):
        raise ErroFicha(
            CODIGO_ENTRADA,
            f"snapshot {snapshot_novo_id} (as_of {as_of}) anterior {rotulo} ({registrado_em or 'sem data'}) não é snapshot novo; {coletar}",
        )


def checar(ficha_id: str, snapshot_novo_id: str, lista: Optional[List[dict]] = None) -> Dict[str, Any]:
    registros_do_livro = ledger.registros() if lista is None else lista
    estado = entrada_efetiva(ficha_id, registros_do_livro)
    entrada = estado["entrada"]
    referencia, rotulo = referencia_do_snapshot_novo(registros_do_livro, estado)
    novo_id = modelo_ficha.validar_ficha_id(snapshot_novo_id)
    snapshot = carregar_snapshot(novo_id)
    try:
        chave_nova = comum.asset_key(*comum.separar_asset_key(snapshot.get("asset_key")))
    except ValueError:
        raise ErroFicha(CODIGO_ENTRADA, "snapshot novo sem asset_key válido")
    if chave_nova != entrada.get("asset_key"):
        raise ErroFicha(CODIGO_ENTRADA, f"snapshot novo é de outro ativo ({chave_nova}); esperado {entrada.get('asset_key')}")
    exigir_snapshot_posterior(entrada, novo_id, snapshot, referencia, rotulo, snapshots_ja_usados(registros_do_livro, estado))
    return {
        "id": entrada.get("id"),
        "asset_key": entrada.get("asset_key"),
        "snapshot_ficha_id": novo_id,
        "resultados": avaliar_invalidacoes(entrada.get("invalidacoes") or [], snapshot),
    }


def exigir_snapshot_da_revisao_agendada(entrada: dict, snapshot_novo_id: str) -> None:
    data_revisao = entrada.get("data_revisao")
    as_of = carregar_snapshot(snapshot_novo_id).get("as_of")
    if not modelo_ficha.instante_valido(as_of) or as_of[:10] < data_revisao:
        raise ErroFicha(
            CODIGO_ENTRADA,
            f"snapshot {snapshot_novo_id} (as_of {as_of}) é anterior à data da revisão agendada ({data_revisao}) e não conta como snapshot novo dela; nada foi registrado; {COMO_COLETAR}",
        )


def revisao_e_antecipada(entrada: dict, antecipada: bool) -> bool:
    data_revisao = entrada.get("data_revisao")
    hoje = comum.hoje_utc()
    devida = modelo_ficha.data_valida(data_revisao) and hoje >= data_revisao
    if not devida and not antecipada:
        quando = f"a revisão agendada é em {data_revisao}" if modelo_ficha.data_valida(data_revisao) else "a ficha não tem data de revisão válida"
        raise ErroFicha(
            CODIGO_ORDEM,
            f"hoje ({hoje}, UTC) {quando}; nada foi registrado. Para registrar antes, use --antecipada: a revisão fica marcada no livro e a ficha continua na fila de revisões devidas",
        )
    if devida and antecipada:
        raise ErroFicha(CODIGO_ENTRADA, f"--antecipada só vale antes da data de revisão ({data_revisao}); hoje ({hoje}) a revisão já é a agendada")
    return not devida


def registrar_revisao(
    ficha_id: str, desfecho: str, decisao_tomada: str, retorno_vs_btc: Optional[float], snapshot_novo_id: Optional[str], antecipada: bool = False
) -> Dict[str, Any]:
    lista = ledger.registros()
    estado = entrada_efetiva(ficha_id, lista)
    entrada = estado["entrada"]
    texto_desfecho, segredos_desfecho = modelo_ficha.preparar_texto(desfecho, "--desfecho", 1000, checar_vocabulario=False)
    texto_decisao, segredos_decisao = modelo_ficha.preparar_texto(decisao_tomada, "--decisao-tomada", 1000, checar_vocabulario=False)
    if not texto_desfecho or not texto_decisao:
        raise ErroFicha(CODIGO_ENTRADA, "--desfecho e --decisao-tomada não podem ficar vazios")
    agora = comum.agora_utc()
    if retorno_vs_btc is None:
        retorno = comum.sem_dado("retorno contra o BTC não informado")
    else:
        convertido = comum.numero(retorno_vs_btc)
        if convertido is None or convertido < -1.0:
            raise ErroFicha(CODIGO_ENTRADA, "--retorno-vs-btc deve ser fração maior ou igual a -1 (ex.: 0.25 = +25%)")
        retorno = comum.valor(convertido, FONTE_RETORNO, agora)
    if not snapshot_novo_id:
        raise ErroFicha(CODIGO_ENTRADA, f"--snapshot-novo é obrigatório: toda revisão exige snapshot novo, posterior ao registro da tese e à última revisão; {COMO_COLETAR}")
    checagem = checar(ficha_id, snapshot_novo_id, lista)
    marcada_antecipada = revisao_e_antecipada(entrada, antecipada)
    if not marcada_antecipada:
        exigir_snapshot_da_revisao_agendada(entrada, checagem["snapshot_ficha_id"])
    original = ledger.entrada_tese(lista, entrada.get("id"))
    registro = {
        "tipo": ledger.TIPO_REVISAO,
        "id": entrada.get("id"),
        "ref": original.get("hash") if original else None,
        "ref_seq": original.get("seq") if original else None,
        "created_at_utc": agora,
        "data_revisao_prevista": entrada.get("data_revisao"),
        ledger.CAMPO_ANTECIPADA: marcada_antecipada,
        "desfecho": texto_desfecho,
        "decisao_tomada": texto_decisao,
        "retorno_vs_btc": retorno,
        "checagem": checagem,
    }
    try:
        completo = cadeia.acrescentar(comum.caminho_dados(ledger.NOME_LIVRO), registro)
    except ValueError as erro:
        raise ErroFicha(CODIGO_VALIDACAO, f"nada foi registrado: {erro}")
    return {"registro": completo, "segredos": segredos_desfecho + segredos_decisao}


def comando_pendentes(args: argparse.Namespace) -> int:
    data = ledger.data_ou_hoje(args.data)
    lista = ledger.registros()
    pendentes = ledger.vencidas(data, lista)
    if not pendentes:
        print(f"Nenhuma revisão pendente até {data}.")
        return CODIGO_OK
    antecipadas = ledger.antecipadas_por_ficha(lista)
    print(f"{len(pendentes)} revisão(ões) pendente(s) até {data}:")
    for entrada in pendentes:
        print(
            f"- {entrada.get('id')} | {entrada.get('asset_key')} | {entrada.get('status')} | revisão em {entrada.get('data_revisao')}"
            + ledger.aviso_de_antecipadas(antecipadas.get(entrada.get("id")))
        )
    print("Para cada uma: snapshot.py coletar <asset_key> --ficha-id <novo_id>; revisar.py checar <id> <novo_id>; revisar.py registrar <id> --snapshot-novo <novo_id> --desfecho ... --decisao-tomada ...")
    print("Revisão antecipada (--antecipada) fica marcada no livro e não tira a ficha desta fila.")
    return CODIGO_OK


def comando_checar(args: argparse.Namespace) -> int:
    resultado = checar(args.ficha_id, args.snapshot_novo)
    if args.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=1, sort_keys=True))
        return CODIGO_OK
    print(f"Checagem de {resultado['id']} ({resultado['asset_key']}) com o snapshot {resultado['snapshot_ficha_id']}:")
    if not resultado["resultados"]:
        print("- nenhuma condição de invalidação registrada")
    for item in resultado["resultados"]:
        atual = modelo_ficha.formatar_registro(item["valor_atual"])
        fonte = modelo_ficha.rotulo_fonte(item["valor_atual"].get("source_url"))
        print(
            f"- {item['metrica']} {item['operador']} {modelo_ficha.formatar_numero(item['limiar'])} até {item['prazo']}: "
            f"atual {atual} ({fonte}, {item['valor_atual'].get('observed_at') or 'sem data'}) → {item['estado']}"
        )
    print("Checagem é sinal, não prova; o desfecho e a decisão tomada vêm do investidor (revisar.py registrar).")
    return CODIGO_OK


def comando_registrar(args: argparse.Namespace) -> int:
    resultado = registrar_revisao(args.ficha_id, args.desfecho, args.decisao_tomada, args.retorno_vs_btc, args.snapshot_novo, args.antecipada)
    registro = resultado["registro"]
    print(f"Revisão de {registro['id']} registrada no livro (seq {registro['seq']}); textos do investidor não são repetidos aqui.")
    if registro.get(ledger.CAMPO_ANTECIPADA):
        print(f"Revisão marcada como antecipada: a ficha continua na fila de revisões devidas para {registro.get('data_revisao_prevista')}.")
    return CODIGO_OK


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="revisar.py",
        description="Revisão de teses do livro: pendentes, checagem das condições de invalidação contra um snapshot novo e registro do desfecho.",
    )
    sub = parser.add_subparsers(dest="comando", metavar="comando")
    sub.required = True
    pendentes = sub.add_parser("pendentes", help="lista revisões vencidas sem revisão agendada registrada (revisão antecipada não tira da fila)")
    pendentes.add_argument("--data", help="AAAA-MM-DD (padrão: hoje, UTC)")
    checar_parser = sub.add_parser("checar", help="avalia as invalidações contra o snapshot.json de outra ficha_id")
    checar_parser.add_argument("ficha_id")
    checar_parser.add_argument("snapshot_novo", help="ficha_id cuja pasta tem o snapshot.json novo")
    checar_parser.add_argument("--json", action="store_true")
    registrar_parser = sub.add_parser("registrar", help="acrescenta a revisão ao livro (exige snapshot novo; antes da data de revisão, só com --antecipada)")
    registrar_parser.add_argument("ficha_id")
    registrar_parser.add_argument("--desfecho", required=True)
    registrar_parser.add_argument("--decisao-tomada", required=True)
    registrar_parser.add_argument("--retorno-vs-btc", type=float, help="fração informada pelo investidor (0.25 = +25%%)")
    registrar_parser.add_argument("--snapshot-novo", help="obrigatório: ficha_id do snapshot novo, posterior ao registro da tese e à última revisão")
    registrar_parser.add_argument("--antecipada", action="store_true", help="registra antes da data de revisão; fica marcada e não tira a ficha da fila")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = construir_parser().parse_args(argv)
    comandos = {"pendentes": comando_pendentes, "checar": comando_checar, "registrar": comando_registrar}
    try:
        return comandos[args.comando](args)
    except ErroFicha as erro:
        print(erro.mensagem, file=sys.stderr)
        return erro.codigo
    except comum.ErroIsolamento:
        print("gravação fora de data/ bloqueada", file=sys.stderr)
        return CODIGO_VALIDACAO


if __name__ == "__main__":
    raise SystemExit(main())
