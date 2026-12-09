from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cadeia
import comum
import ficha as modelo_ficha
import validar_ficha
from ficha import CODIGO_DECISAO, CODIGO_ENTRADA, CODIGO_OK, CODIGO_ORDEM, CODIGO_VALIDACAO, ErroFicha

NOME_LIVRO = "ledger.jsonl"
TIPO_TESE = "tese"
TIPO_CORRECAO = "correcao"
TIPO_REVISAO = "revisao"
CAMPO_ANTECIPADA = "antecipada"
CAMPOS_CORRIGIVEIS = ("data_revisao", "invalidacoes", "origem_ideia", "modelo", "nota")
MOTIVOS_NAO_CORRIGIVEIS = {
    "p": "a probabilidade registrada não muda depois; registre uma ficha nova se a visão mudou",
    "status": "o status congelado não muda; registre uma ficha nova",
    "decisao_investidor": "a decisão registrada não muda; a revisão registra o que foi feito depois",
    "preco_t": "dados de mercado em t não mudam",
    "liquidez_t": "dados de mercado em t não mudam",
    "fdv_t": "dados de mercado em t não mudam",
    "contratese_em": "horários da ficha não mudam",
    "tese_em": "horários da ficha não mudam",
    "ficha_sha256": "o hash da ficha congelada não muda",
    "evento_alvo": "o evento-alvo é da metodologia (D3)",
    "horizonte_meses": "o horizonte é da metodologia (D3)",
    "moeda_referencia": "a moeda de referência é da metodologia (D3)",
}


def caminho_livro() -> Path:
    return comum.garantir_em_dados(comum.raiz_dados() / NOME_LIVRO)


def verificar_cadeia(caminho: Path) -> Tuple[bool, List[str]]:
    try:
        return cadeia.verificar(caminho)
    except ValueError as erro:
        return False, [f"livro ilegível: bytes fora de UTF-8 ou cabeça com JSON inválido ({type(erro).__name__})"]


def registros() -> List[dict]:
    caminho = caminho_livro()
    integro, erros = verificar_cadeia(caminho)
    if not integro:
        raise ErroFicha(CODIGO_VALIDACAO, "livro corrompido; nada foi lido nem registrado: " + "; ".join(erros[:3]) + ". Rode ledger.py verify")
    return cadeia.ler(caminho)


def entrada_tese(lista: List[dict], ficha_id: str) -> Optional[dict]:
    for registro in lista:
        if registro.get("tipo") == TIPO_TESE and registro.get("id") == ficha_id:
            return registro
    return None


def estado_efetivo(lista: List[dict]) -> Dict[str, dict]:
    efetivos: Dict[str, dict] = {}
    for registro in lista:
        tipo = registro.get("tipo")
        identificador = registro.get("id")
        if tipo == TIPO_TESE and identificador not in efetivos:
            efetivos[identificador] = {"entrada": dict(registro), "seq_base_revisao": registro.get("seq"), "revisoes": [], "revisoes_agendadas": [], "correcoes": []}
        elif tipo == TIPO_CORRECAO and identificador in efetivos:
            atual = efetivos[identificador]
            for campo, conteudo in (registro.get("campos") or {}).items():
                atual["entrada"][campo] = conteudo
                if campo == "data_revisao":
                    atual["seq_base_revisao"] = registro.get("seq")
            atual["correcoes"].append(registro.get("seq"))
        elif tipo == TIPO_REVISAO and identificador in efetivos:
            efetivos[identificador]["revisoes"].append(registro.get("seq"))
            if not revisao_antecipada(registro):
                efetivos[identificador]["revisoes_agendadas"].append(registro.get("seq"))
    return efetivos


def revisao_antecipada(registro: dict) -> bool:
    return registro.get(CAMPO_ANTECIPADA, False) is not False


def antecipadas_por_ficha(lista: List[dict]) -> Dict[str, List[Any]]:
    resultado: Dict[str, List[Any]] = {}
    for identificador, estado in estado_efetivo(lista).items():
        agendadas = set(estado["revisoes_agendadas"])
        sequencias = [seq for seq in estado["revisoes"] if seq not in agendadas and seq > estado["seq_base_revisao"]]
        if sequencias:
            resultado[identificador] = sequencias
    return resultado


def aviso_de_antecipadas(sequencias: Optional[List[Any]]) -> str:
    if not sequencias:
        return ""
    return " | revisão antecipada já registrada (seq " + ", ".join(str(seq) for seq in sequencias) + "), não conta como a agendada"


def vencidas(data: str, lista: Optional[List[dict]] = None) -> List[dict]:
    efetivos = estado_efetivo(registros() if lista is None else lista)
    pendentes = []
    for identificador in sorted(efetivos):
        estado = efetivos[identificador]
        entrada = estado["entrada"]
        revisao = entrada.get("data_revisao")
        if not isinstance(revisao, str) or revisao > data:
            continue
        if any(seq > estado["seq_base_revisao"] for seq in estado["revisoes_agendadas"]):
            continue
        pendentes.append(entrada)
    return pendentes


def gravar_temporario(destino: Path, conteudo: bytes) -> Path:
    alvo = comum.garantir_em_dados(destino)
    alvo.parent.mkdir(parents=True, exist_ok=True)
    descritor, nome_temporario = tempfile.mkstemp(dir=str(alvo.parent), prefix=".congelando-", suffix=".json")
    temporario = Path(nome_temporario)
    try:
        with os.fdopen(descritor, "wb") as saida:
            saida.write(conteudo)
            saida.flush()
            os.fsync(saida.fileno())
    except BaseException:
        descartar_temporario(temporario)
        raise
    return temporario


def descartar_temporario(temporario: Path) -> None:
    if os.path.lexists(str(temporario)):
        temporario.unlink()


def promover_congelada(temporario: Path, destino: Path) -> None:
    os.replace(str(temporario), str(comum.garantir_em_dados(destino)))


def gravar_copia(destino: Path, conteudo: bytes) -> None:
    temporario = gravar_temporario(destino, conteudo)
    try:
        promover_congelada(temporario, destino)
    finally:
        descartar_temporario(temporario)


def montar_entrada(dados: dict, sha_congelada: str) -> dict:
    mercado = (dados.get("snapshot") or {}).get("mercado") or {}

    def rastreavel(campo: str) -> dict:
        registro = mercado.get(campo)
        if modelo_ficha.eh_valor_rastreavel(registro) or comum.eh_sem_dado(registro):
            return registro
        return comum.sem_dado("ausente na ficha")

    return {
        "tipo": TIPO_TESE,
        "id": dados.get("ficha_id"),
        "created_at_utc": comum.agora_utc(),
        "asset_key": dados.get("asset_key"),
        "status": dados.get("status"),
        "preco_t": rastreavel("preco_usd"),
        "liquidez_t": rastreavel("liquidez_soma_usd"),
        "fdv_t": rastreavel("fdv_usd"),
        "evento_alvo": dados.get("evento_alvo"),
        "moeda_referencia": dados.get("moeda_referencia"),
        "horizonte_meses": dados.get("horizonte_meses"),
        "p": dados.get("p"),
        "invalidacoes": dados.get("invalidacoes") or [],
        "data_revisao": dados.get("data_revisao"),
        "versao_metodologia": dados.get("versao_metodologia"),
        "modelo": dados.get("modelo"),
        "contratese_em": dados.get("contratese_em"),
        "tese_em": dados.get("tese_em"),
        "ficha_sha256": sha_congelada,
        "origem_ideia": dados.get("origem_ideia"),
        "decisao_investidor": dados.get("decisao_investidor"),
    }


def concluir_congelamento(identificador: str, original: dict) -> dict:
    caminho_ficha = modelo_ficha.arquivo_da_ficha(identificador, "ficha.json")
    caminho_congelada = modelo_ficha.arquivo_da_ficha(identificador, "congelada.json")
    conteudo = caminho_ficha.read_bytes()
    if comum.sha256_bytes(conteudo) != original.get("ficha_sha256"):
        raise ErroFicha(
            CODIGO_VALIDACAO,
            f"ficha.json de {identificador} diverge da entrada do livro (seq {original.get('seq')}); o congelamento não pode ser concluído. Rode ledger.py verify",
        )
    gravar_copia(caminho_congelada, conteudo)
    return dict(original)


def registrar(ficha_id: str) -> dict:
    identificador = modelo_ficha.validar_ficha_id(ficha_id)
    caminho_ficha = modelo_ficha.arquivo_da_ficha(identificador, "ficha.json")
    caminho_congelada = modelo_ficha.arquivo_da_ficha(identificador, "congelada.json")
    dados = modelo_ficha.carregar_ficha(identificador)
    lista = registros()
    original = entrada_tese(lista, identificador)
    if original is not None:
        if caminho_congelada.exists():
            raise ErroFicha(CODIGO_ORDEM, f"ficha {identificador} já registrada; correção só por ledger.py corrigir")
        return concluir_congelamento(identificador, original)
    if caminho_congelada.exists() and caminho_congelada.read_bytes() != caminho_ficha.read_bytes():
        raise ErroFicha(
            CODIGO_VALIDACAO,
            f"congelada.json de {identificador} existe sem entrada no livro e não confere com ficha.json; nada foi registrado. Rode ledger.py verify",
        )
    if dados.get("status") not in modelo_ficha.STATUS_FINAIS:
        raise ErroFicha(CODIGO_ORDEM, "a ficha ainda é rascunho; defina o status final antes (ficha.py status)")
    try:
        ok, falhas = validar_ficha.validar(identificador)
    except ValueError as erro:
        raise ErroFicha(CODIGO_ENTRADA, f"configuração inválida: {erro}")
    if not ok:
        orientacao = validar_ficha.orientacao_se_barrada(identificador, dados, falhas)
        raise ErroFicha(CODIGO_VALIDACAO, "\n".join(["validar_ficha falhou:"] + [f"- {falha}" for falha in falhas] + (["", orientacao] if orientacao else [])))
    if dados.get("status") == modelo_ficha.STATUS_TESE and (not dados.get("p") or not dados.get("decisao_investidor")):
        raise ErroFicha(CODIGO_DECISAO, "status tese exige p e decisão do investidor (ficha.py decisao, só com o que ele disser)")
    conteudo = caminho_ficha.read_bytes()
    sha_congelada = comum.sha256_bytes(conteudo)
    temporario = gravar_temporario(caminho_congelada, conteudo)
    try:
        try:
            completo = cadeia.acrescentar(comum.caminho_dados(NOME_LIVRO), montar_entrada(dados, sha_congelada))
        except (ValueError, OSError) as erro:
            raise ErroFicha(CODIGO_VALIDACAO, f"nada foi registrado: {erro}")
        promover_congelada(temporario, caminho_congelada)
    finally:
        descartar_temporario(temporario)
    return completo


def congeladas_sem_entrada(ids_tese: set) -> List[str]:
    pasta = comum.raiz_dados() / "fichas"
    if not pasta.is_dir():
        return []
    return sorted(caminho.parent.name for caminho in pasta.glob("*/congelada.json") if caminho.parent.name not in ids_tese)


def verificar_livro() -> Tuple[bool, List[str], int]:
    caminho = caminho_livro()
    integro, erros = verificar_cadeia(caminho)
    erros = list(erros)
    try:
        lista = cadeia.ler(caminho) if caminho.exists() else []
    except ValueError:
        return False, erros, 0
    hashes_tese = {}
    for registro in lista:
        if not isinstance(registro, dict):
            continue
        tipo = registro.get("tipo")
        identificador = registro.get("id")
        if tipo == TIPO_TESE:
            hashes_tese[registro.get("hash")] = identificador
            try:
                congelada = modelo_ficha.arquivo_da_ficha(identificador, "congelada.json")
            except ErroFicha:
                erros.append(f"seq {registro.get('seq')}: id inválido")
                continue
            if not congelada.exists():
                erros.append(f"seq {registro.get('seq')}: congelada.json ausente para {identificador}")
            elif comum.sha256_arquivo(congelada) != registro.get("ficha_sha256"):
                erros.append(f"seq {registro.get('seq')}: congelada.json de {identificador} não confere com ficha_sha256")
            caminho_ficha = modelo_ficha.arquivo_da_ficha(identificador, "ficha.json")
            if not caminho_ficha.exists():
                erros.append(f"seq {registro.get('seq')}: ficha.json ausente para {identificador}")
            elif comum.sha256_arquivo(caminho_ficha) != registro.get("ficha_sha256"):
                erros.append(f"seq {registro.get('seq')}: ficha.json de {identificador} diverge da congelada (ficha_sha256 do livro)")
            if registro.get("tese_em") and not modelo_ficha.anterior(registro.get("contratese_em"), registro.get("tese_em")):
                erros.append(f"seq {registro.get('seq')}: contratese_em não é anterior a tese_em em {identificador}")
        elif tipo in (TIPO_CORRECAO, TIPO_REVISAO):
            if hashes_tese.get(registro.get("ref")) != identificador:
                erros.append(f"seq {registro.get('seq')}: {tipo} referencia entrada inexistente")
        else:
            erros.append(f"seq {registro.get('seq')}: tipo desconhecido")
    ids_tese = {registro.get("id") for registro in lista if isinstance(registro, dict) and registro.get("tipo") == TIPO_TESE}
    for identificador in congeladas_sem_entrada(ids_tese):
        erros.append(
            f"congelada.json de {identificador} sem entrada no livro (registro interrompido); ledger.py registrar {identificador} conclui se ela for igual a ficha.json"
        )
    return not erros, erros, len(lista)


def normalizar_correcao(conteudo: Any) -> Tuple[str, Dict[str, Any], List[str]]:
    if not isinstance(conteudo, dict):
        raise ErroFicha(CODIGO_ENTRADA, "correção: objeto {\"motivo\", \"campos\"} esperado")
    motivo, segredos = modelo_ficha.preparar_texto(conteudo.get("motivo"), "motivo", 500)
    if not motivo:
        raise ErroFicha(CODIGO_ENTRADA, "motivo da correção obrigatório")
    campos = conteudo.get("campos")
    if not isinstance(campos, dict) or not campos:
        raise ErroFicha(CODIGO_ENTRADA, "campos: objeto com ao menos um campo")
    normalizados: Dict[str, Any] = {}
    for campo, novo in campos.items():
        if campo in MOTIVOS_NAO_CORRIGIVEIS:
            raise ErroFicha(CODIGO_ENTRADA, f"campo {campo} não é corrigível: {MOTIVOS_NAO_CORRIGIVEIS[campo]}")
        if campo not in CAMPOS_CORRIGIVEIS:
            raise ErroFicha(CODIGO_ENTRADA, "campo não corrigível; permitidos: " + ", ".join(CAMPOS_CORRIGIVEIS))
        if campo == "data_revisao":
            if not modelo_ficha.data_valida(novo):
                raise ErroFicha(CODIGO_ENTRADA, "data_revisao: use AAAA-MM-DD")
            normalizados[campo] = novo
        elif campo == "invalidacoes":
            normalizados[campo] = modelo_ficha.validar_invalidacoes(novo)
        elif campo == "origem_ideia":
            limpo = modelo_ficha.texto_curto_emissor(novo, "origem_ideia")
            if not limpo:
                raise ErroFicha(CODIGO_ENTRADA, "origem_ideia vazia")
            normalizados[campo] = limpo
        elif campo == "modelo":
            limpo = modelo_ficha.texto_curto_tipado(novo, "modelo")
            if not limpo:
                raise ErroFicha(CODIGO_ENTRADA, "modelo vazio")
            normalizados[campo] = limpo
        else:
            texto, tipos = modelo_ficha.preparar_texto(novo, campo, 1000)
            segredos += tipos
            normalizados[campo] = texto
    return motivo, normalizados, segredos


def corrigir(ficha_id: str, conteudo: Any) -> Tuple[dict, List[str]]:
    identificador = modelo_ficha.validar_ficha_id(ficha_id)
    lista = registros()
    original = entrada_tese(lista, identificador)
    if original is None:
        raise ErroFicha(CODIGO_ENTRADA, f"ficha {identificador} não está no livro")
    motivo, campos, segredos = normalizar_correcao(conteudo)
    registro = {
        "tipo": TIPO_CORRECAO,
        "id": identificador,
        "ref": original.get("hash"),
        "ref_seq": original.get("seq"),
        "created_at_utc": comum.agora_utc(),
        "motivo": motivo,
        "campos": campos,
    }
    try:
        completo = cadeia.acrescentar(comum.caminho_dados(NOME_LIVRO), registro)
    except ValueError as erro:
        raise ErroFicha(CODIGO_VALIDACAO, f"nada foi registrado: {erro}")
    return completo, segredos


def data_ou_hoje(texto: Optional[str]) -> str:
    if texto is None:
        return comum.hoje_utc()
    if not modelo_ficha.data_valida(texto):
        raise ErroFicha(CODIGO_ENTRADA, "--data: use AAAA-MM-DD")
    return texto


def comando_registrar(args: argparse.Namespace) -> int:
    completo = registrar(args.ficha_id)
    print(f"Ficha {completo['id']} registrada no livro (seq {completo['seq']}, status {completo['status']}).")
    print(f"congelada.json sha256 {completo['ficha_sha256'][:16]}…; revisão em {completo['data_revisao']}.")
    return CODIGO_OK


def comando_verify(args: argparse.Namespace) -> int:
    ok, erros, total = verificar_livro()
    if ok:
        print(f"Livro íntegro: {total} entradas; cadeia, cabeça, fichas congeladas (congelada.json e ficha.json) e ordem contratese/tese conferidas.")
        return CODIGO_OK
    print(f"Livro com {len(erros)} problema(s):")
    for erro in erros:
        print(f"- {erro}")
    return CODIGO_VALIDACAO


def comando_list_due(args: argparse.Namespace) -> int:
    data = data_ou_hoje(args.data)
    lista = registros()
    pendentes = vencidas(data, lista)
    if not pendentes:
        print(f"Nenhuma ficha com revisão vencida até {data}.")
        return CODIGO_OK
    antecipadas = antecipadas_por_ficha(lista)
    print(f"{len(pendentes)} ficha(s) com revisão vencida até {data}:")
    for entrada in pendentes:
        print(
            f"- {entrada.get('id')} | {entrada.get('asset_key')} | {entrada.get('status')} | revisão em {entrada.get('data_revisao')} | "
            f"{len(entrada.get('invalidacoes') or [])} invalidação(ões)" + aviso_de_antecipadas(antecipadas.get(entrada.get("id")))
        )
    return CODIGO_OK


def comando_corrigir(args: argparse.Namespace) -> int:
    conteudo = modelo_ficha.ler_arquivo_json(args.arquivo)
    completo, segredos = corrigir(args.ficha_id, conteudo)
    print(f"Correção registrada (seq {completo['seq']}) referenciando a entrada seq {completo['ref_seq']}: campos {', '.join(sorted(completo['campos']))}.")
    return CODIGO_OK


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ledger.py",
        description="Livro de teses só de acréscimo, com cadeia SHA-256: registrar, verify, list-due e corrigir.",
    )
    sub = parser.add_subparsers(dest="comando", metavar="comando")
    sub.required = True
    registrar_parser = sub.add_parser("registrar", help="congela a ficha e acrescenta a entrada ao livro")
    registrar_parser.add_argument("ficha_id")
    sub.add_parser("verify", help="confere a cadeia de hash, as fichas congeladas e a ordem contratese/tese")
    vencidas_parser = sub.add_parser("list-due", help="lista fichas com revisão vencida e sem revisão agendada registrada (revisão antecipada não tira da fila)")
    vencidas_parser.add_argument("--data", help="AAAA-MM-DD (padrão: hoje, UTC)")
    corrigir_parser = sub.add_parser("corrigir", help="acrescenta uma correção que referencia a entrada original")
    corrigir_parser.add_argument("ficha_id")
    corrigir_parser.add_argument("arquivo", help="JSON {\"motivo\": texto, \"campos\": {campo: novo valor}}")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = construir_parser().parse_args(argv)
    comandos = {"registrar": comando_registrar, "verify": comando_verify, "list-due": comando_list_due, "corrigir": comando_corrigir}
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
