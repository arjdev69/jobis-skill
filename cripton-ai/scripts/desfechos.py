from __future__ import annotations

import argparse
import calendar
import errno
import fcntl
import gzip
import json
import math
import os
import re
import sys
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import cadeia
import comum
import http_util
import mercado
import protocolo as modulo_protocolo

URL_MARKET_CHART = "https://api.coingecko.com/api/v3/coins/{gecko_id}/market_chart?vs_currency=usd&days={dias}&interval=daily"
URL_DEX_TOKEN_PAIRS = "https://api.dexscreener.com/token-pairs/v1/{chain}/{endereco}"
HOSTS_DESFECHOS = frozenset({"api.coingecko.com", "api.dexscreener.com"})
JANELA_MAXIMA_DIAS = 365
GECKO_ID_BITCOIN = "bitcoin"
ROTULO_DEXSCREENER = "fonte_dexscreener"
ROTULO_MORTO = "morto"
MENSAGEM_PARCIAL = "rode de novo: desfechos.py coletar"
MENSAGEM_DATA_DA_COLETA = "coletar mede sempre na data de hoje ({hoje}); --data só vale para pendentes e resumo; para simular outra data use CRIPTON_AGORA"
MENSAGEM_PROVISORIA = (
    "morte provisória fora de desfechos.jsonl: a confirmação exige outra leitura em outro dia UTC dentro da tolerância, "
    "com intervalo mínimo de {intervalo} desde a leitura anterior usada (desfechos.morte_intervalo_min_horas; rode desfechos.py coletar diariamente)"
)
MENSAGEM_COLETA_EM_ANDAMENTO = "outra coleta de desfechos está em andamento; esta espera ela terminar e só então lê o que já foi gravado"
MORTE_REGRA_SUPORTADA = "conservadora_e_reportada"
ORIGEM_COPIA_NO_INICIO = "copia_no_inicio"
ORIGEM_ARQUIVO_DO_PROTOCOLO = "arquivo_do_protocolo"
TIPO_LEITURA_MORTE = "leitura_morte"
TIPO_LEITURA_MORTE_RECUSADA = "leitura_morte_recusada"
CHAVE_INTERVALO_MORTE = "morte_intervalo_min_horas"
MOTIVO_INICIO_SEM_SHA = "início da coorte sem protocolo_sha256"
SEGUNDOS_POR_MINUTO = 60
SEGUNDOS_POR_HORA = 3600
SEGUNDOS_POR_DIA = 86400
RESOLUCAO_DO_OBSERVED_AT_SEGUNDOS = 1
CAMPOS_DA_LEITURA = ("dia_utc", "lido_em", "source_url", "observed_at", "motivo", "liquidez_conservadora", "liquidez_reportada")
CAMPOS_DA_LEITURA_RECUSADA = CAMPOS_DA_LEITURA + ("motivo_recusa",)
_VERSAO_PROTOCOLO_VALIDA = re.compile(r"[A-Za-z0-9_-]+")


class _Adiar(Exception):
    pass


class _HostEsgotado(Exception):
    pass


class _MorteProvisoria:
    def __init__(self, leitura: Dict[str, Any], util_para_confirmacao: bool, motivo_recusa: Optional[str] = None):
        self.leitura = leitura
        self.util_para_confirmacao = util_para_confirmacao
        self.motivo_recusa = motivo_recusa


def caminho_desfechos() -> Path:
    return comum.caminho_dados("descoberta", "desfechos.jsonl")


def caminho_execucoes() -> Path:
    return comum.caminho_dados("descoberta", "execucoes.jsonl")


def caminho_u_t(run_id: str) -> Path:
    return comum.caminho_dados("descoberta", "u_t", run_id + ".jsonl.gz")


def caminho_provisorios() -> Path:
    return comum.caminho_dados("descoberta", "desfechos_provisorios.jsonl")


def caminho_trava_da_coleta() -> Path:
    return comum.caminho_dados("descoberta", "desfechos_coleta.trava")


@contextmanager
def _coleta_exclusiva() -> Iterator[None]:
    trava = caminho_trava_da_coleta()
    try:
        descritor = os.open(trava, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError as erro:
        if erro.errno == errno.ELOOP:
            raise comum.ErroIsolamento(f"trava é link simbólico, nada foi coletado: {trava}") from None
        raise
    try:
        try:
            fcntl.flock(descritor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(MENSAGEM_COLETA_EM_ANDAMENTO, file=sys.stderr)
            fcntl.flock(descritor, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(descritor, fcntl.LOCK_UN)
    finally:
        os.close(descritor)


def _data(texto: Any) -> date:
    if isinstance(texto, date):
        return texto
    return comum.para_datetime(str(texto)).date()


def somar_meses(data_base: date, meses: int) -> date:
    indice = data_base.year * 12 + (data_base.month - 1) + meses
    ano, mes = divmod(indice, 12)
    mes += 1
    ultimo_dia = calendar.monthrange(ano, mes)[1]
    return date(ano, mes, min(data_base.day, ultimo_dia))


def _desembrulhar(bruto: Any) -> Any:
    if isinstance(bruto, dict) and "valor" in bruto:
        return bruto["valor"]
    return bruto


def _numero_positivo(bruto: Any) -> Optional[float]:
    convertido = comum.numero(_desembrulhar(bruto))
    if convertido is None or convertido <= 0:
        return None
    return convertido


def _achar_chave(obj: Any, chave: str) -> Any:
    if isinstance(obj, dict):
        if chave in obj:
            return obj[chave]
        for conteudo in obj.values():
            achado = _achar_chave(conteudo, chave)
            if achado is not None:
                return achado
    elif isinstance(obj, list):
        for conteudo in obj:
            achado = _achar_chave(conteudo, chave)
            if achado is not None:
                return achado
    return None


def _marcas(registro: dict) -> List[Any]:
    return [registro.get(campo) for campo in ("tipo", "registro", "evento", "estagio")]


def _eh_inicio(registro: dict) -> bool:
    return "inicio" in _marcas(registro)


def _eh_fim(registro: dict) -> bool:
    return "fim" in _marcas(registro)


def _eh_coletar(registro: dict) -> bool:
    return registro.get("estagio") == "coletar"


def _eh_universo(registro: dict) -> bool:
    return registro.get("tipo") == "estagio" and registro.get("estagio") == "universo"


def _fim_falhou(registro: dict) -> bool:
    if registro.get("falhou") is True or registro.get("ok") is False:
        return True
    return str(registro.get("status", "")).lower() in ("falhou", "erro", "falha")


def _registros_execucoes() -> List[dict]:
    caminho = caminho_execucoes()
    valido, erros = cadeia.verificar(caminho)
    if not valido:
        raise ValueError("execucoes.jsonl com cadeia corrompida: " + "; ".join(erros[:3]))
    return cadeia.ler(caminho)


def _registros_desfechos() -> List[dict]:
    caminho = caminho_desfechos()
    valido, erros = cadeia.verificar(caminho)
    if not valido:
        raise ValueError("desfechos.jsonl com cadeia corrompida: " + "; ".join(erros[:3]) + "; rode verificar_funil.py")
    return cadeia.ler(caminho)


def _livro_provisorio() -> Tuple[Dict[Tuple[Any, Any, Any], List[Dict[str, Any]]], Dict[Tuple[Any, Any, Any], List[Dict[str, Any]]]]:
    caminho = caminho_provisorios()
    valido, erros = cadeia.verificar(caminho)
    if not valido:
        raise ValueError("desfechos_provisorios.jsonl com cadeia corrompida: " + "; ".join(erros[:3]))
    usadas: Dict[Tuple[Any, Any, Any], List[Dict[str, Any]]] = {}
    recusadas: Dict[Tuple[Any, Any, Any], List[Dict[str, Any]]] = {}
    for registro in cadeia.ler(caminho):
        chave = (registro.get("run_id"), registro.get("asset_key"), registro.get("horizonte_meses"))
        if registro.get("tipo") == TIPO_LEITURA_MORTE:
            usadas.setdefault(chave, []).append({campo: registro.get(campo) for campo in CAMPOS_DA_LEITURA})
        elif registro.get("tipo") == TIPO_LEITURA_MORTE_RECUSADA:
            recusadas.setdefault(chave, []).append({campo: registro.get(campo) for campo in CAMPOS_DA_LEITURA_RECUSADA})
    return usadas, recusadas


def leituras_provisorias() -> Dict[Tuple[Any, Any, Any], List[Dict[str, Any]]]:
    return _livro_provisorio()[0]


def runs_de_coorte() -> List[Dict[str, Any]]:
    inicios: Dict[str, dict] = {}
    fins: Dict[str, dict] = {}
    btc: Dict[str, Optional[float]] = {}
    btc_registros: Dict[str, Any] = {}
    universos: Dict[str, dict] = {}
    for registro in _registros_execucoes():
        run_id = registro.get("run_id")
        if not run_id:
            continue
        if _eh_inicio(registro):
            inicios[run_id] = registro
        elif _eh_fim(registro):
            fins[run_id] = registro
        elif _eh_universo(registro):
            universos.setdefault(run_id, registro)
        elif _eh_coletar(registro):
            bruto_btc = _achar_chave(registro, "btc_usd")
            preco_btc = _numero_positivo(bruto_btc)
            if preco_btc is not None:
                btc[run_id] = preco_btc
                btc_registros[run_id] = bruto_btc
    runs = []
    for run_id in sorted(inicios):
        inicio = inicios[run_id]
        fim = fins.get(run_id)
        if fim is None or _fim_falhou(fim):
            continue
        if inicio.get("coorte") is not True and fim.get("coorte") is not True:
            continue
        if (inicio.get("flags") or {}).get("offline"):
            continue
        referencia = inicio.get("as_of_utc") or run_id[:8]
        try:
            data_run = _data(referencia) if "-" in str(referencia) else date(int(referencia[:4]), int(referencia[4:6]), int(referencia[6:8]))
        except (ValueError, TypeError):
            continue
        runs.append(
            {
                "run_id": run_id,
                "data": data_run,
                "btc_usd": btc.get(run_id),
                "btc_usd_registro": btc_registros.get(run_id),
                "as_of_utc": inicio.get("as_of_utc"),
                "u_t_sha256": (universos.get(run_id) or {}).get("u_t_sha256"),
                "protocolo_sha256": inicio.get("protocolo_sha256"),
                "protocolo_versao": inicio.get("protocolo_versao"),
                "parametros_desfechos": inicio.get("parametros_desfechos") if isinstance(inicio.get("parametros_desfechos"), dict) else None,
            }
        )
    return runs


def _sha_u_t_registrado(run_id: str) -> Optional[str]:
    for registro in _registros_execucoes():
        if registro.get("run_id") == run_id and _eh_universo(registro):
            return registro.get("u_t_sha256")
    return None


def _membros_conferidos(run_id: str, sha_esperado: Optional[str]) -> List[Dict[str, Any]]:
    if not sha_esperado:
        raise ValueError(f"coorte {run_id}: execucoes.jsonl sem registro do estágio universo com u_t_sha256; a coorte não pode ser medida; rode verificar_funil.py")
    caminho = caminho_u_t(run_id)
    if not caminho.exists():
        raise ValueError(f"coorte {run_id}: u_t/{run_id}.jsonl.gz ausente; a coorte não pode ser medida; rode verificar_funil.py")
    try:
        with gzip.open(caminho, "rb") as entrada:
            conteudo = entrada.read()
        linhas = conteudo.decode("utf-8").splitlines()
    except (OSError, EOFError, UnicodeDecodeError) as erro:
        raise ValueError(f"coorte {run_id}: u_t ilegível ({type(erro).__name__}); rode verificar_funil.py")
    if comum.sha256_bytes(conteudo) != sha_esperado:
        raise ValueError(f"coorte {run_id}: sha256 do u_t não confere com o registro do estágio universo; rode verificar_funil.py")
    membros = []
    for linha in linhas:
        if not linha.strip():
            continue
        registro = json.loads(linha)
        chave = registro.get("asset_key")
        if not chave:
            continue
        gecko_id = registro.get("gecko_id")
        membros.append(
            {
                "asset_key": chave,
                "gecko_id": gecko_id if isinstance(gecko_id, str) and gecko_id else None,
                "preco_usd": _numero_positivo(registro.get("preco_usd")),
                "preco_usd_registro": registro.get("preco_usd"),
            }
        )
    return sorted(membros, key=lambda membro: membro["asset_key"])


def membros_da_run(run_id: str) -> List[Dict[str, Any]]:
    return _membros_conferidos(run_id, _sha_u_t_registrado(run_id))


def _chaves_gravadas() -> set:
    return {
        (registro.get("run_id"), registro.get("asset_key"), registro.get("horizonte_meses"))
        for registro in _registros_desfechos()
        if registro.get("tipo") == "desfecho"
    }


def _protocolo(protocolo: Optional[dict]) -> dict:
    if protocolo is not None:
        return protocolo
    return modulo_protocolo.carregar()[0]


def _caminho_protocolo_da_versao(versao: Any) -> Optional[Path]:
    if not isinstance(versao, str) or not _VERSAO_PROTOCOLO_VALIDA.fullmatch(versao):
        return None
    return Path(modulo_protocolo.CAMINHO_PADRAO).parent / (versao + ".json")


def _protocolo_da_coorte(run: Dict[str, Any], injetado: Optional[dict], sha_injetado: Optional[str]) -> Tuple[Optional[dict], Optional[str], Optional[str]]:
    esperado = run.get("protocolo_sha256")
    if injetado is not None:
        if sha_injetado is None:
            return None, None, "protocolo informado sem protocolo_sha256; não dá para conferir com o início da coorte"
        if sha_injetado != esperado:
            return None, None, f"protocolo informado ({str(sha_injetado)[:12]}) difere do registrado no início da coorte ({str(esperado)[:12]})"
        return injetado, sha_injetado, None
    if not esperado:
        return None, None, "início da coorte sem protocolo_sha256"
    versao = run.get("protocolo_versao")
    caminho = _caminho_protocolo_da_versao(versao)
    if caminho is None or not caminho.exists():
        return None, None, f"arquivo do protocolo {versao} ausente"
    try:
        config, sha = modulo_protocolo.carregar(caminho)
    except (OSError, ValueError) as erro:
        return None, None, f"protocolo {versao} ilegível ({type(erro).__name__})"
    if sha != esperado:
        return None, None, f"protocolo {versao} tem hoje sha256 {sha[:12]}, a coorte rodou com {str(esperado)[:12]}; mudança de protocolo não é retroativa"
    return config, sha, None


def _horizontes_da_run(run: Dict[str, Any], config: dict) -> List[int]:
    copia = run.get("parametros_desfechos")
    origem = f"cópia no início da coorte {run['run_id']}" if copia is not None else "protocolo"
    secao = ((copia if copia is not None else config) or {}).get("desfechos")
    horizontes = secao.get("horizontes_meses") if isinstance(secao, dict) else None
    validos = isinstance(horizontes, list) and bool(horizontes) and all(
        isinstance(horizonte, int) and not isinstance(horizonte, bool) and horizonte > 0 for horizonte in horizontes
    )
    if not validos:
        raise http_util.ErroConfiguracao(f"desfechos.horizontes_meses inválido ({origem})")
    return list(horizontes)


def pendentes(as_of: Any, protocolo: Optional[dict] = None) -> List[Dict[str, Any]]:
    config = _protocolo(protocolo)
    conferir_parametros_de_desfechos(config)
    gravadas = _chaves_gravadas()
    resultado = []
    for run in runs_de_coorte():
        horizontes = _horizontes_da_run(run, config)
        membros = _membros_conferidos(run["run_id"], run["u_t_sha256"])
        for membro in membros:
            for horizonte in horizontes:
                if (run["run_id"], membro["asset_key"], horizonte) in gravadas:
                    continue
                resultado.append(
                    {
                        "run_id": run["run_id"],
                        "asset_key": membro["asset_key"],
                        "gecko_id": membro["gecko_id"],
                        "horizonte_meses": horizonte,
                        "data_alvo": somar_meses(run["data"], horizonte).isoformat(),
                    }
                )
    resultado.sort(key=lambda item: (item["data_alvo"], item["run_id"], item["asset_key"], item["horizonte_meses"]))
    return resultado


def _custos(config: dict) -> Dict[str, Any]:
    caminho = comum.raiz_dados() / "config" / "investidor.json"
    if caminho.exists():
        try:
            investidor = comum.ler_json(caminho)
            custos_brutos = investidor.get("custos") if isinstance(investidor, dict) else None
            custos = custos_brutos if isinstance(custos_brutos, dict) else {}
            taxa = comum.numero(custos.get("taxa_negociacao_pct"))
            spread = comum.numero(custos.get("spread_pct"))
            if taxa is not None and spread is not None and taxa >= 0 and spread >= 0:
                return {
                    "origem": "investidor.json",
                    "pct_ida_e_volta": 2.0 * (taxa + spread),
                    "taxa_negociacao_pct": taxa,
                    "spread_pct": spread,
                }
        except (ValueError, OSError):
            pass
    return {"origem": "protocolo.custo_fixo_pct", "pct_ida_e_volta": float(config["desfechos"]["custo_fixo_pct"])}


def _dias_entre(alvo: date, hoje: date) -> int:
    return (hoje - alvo).days + 1


def _serie_no_formato(dados: Any) -> bool:
    if not isinstance(dados, dict) or not isinstance(dados.get("prices"), list):
        return False
    return all(isinstance(ponto, (list, tuple)) and len(ponto) >= 2 for ponto in dados["prices"])


def _lista_de_objetos(dados: Any) -> bool:
    return isinstance(dados, list) and all(isinstance(item, dict) for item in dados)


def _lista_de_pares(dados: Any) -> bool:
    return _lista_de_objetos(dados) and all(isinstance(item.get("baseToken"), dict) for item in dados)


def _t0_rastreavel(bruto: Any, artefato: str, observado_padrao: str) -> Optional[Dict[str, Any]]:
    convertido = _numero_positivo(bruto)
    if convertido is None:
        return None
    origem = bruto if isinstance(bruto, dict) else {}
    fonte = origem.get("source_url") if isinstance(origem.get("source_url"), str) and origem.get("source_url") else artefato
    observado = origem.get("observed_at") if isinstance(origem.get("observed_at"), str) and origem.get("observed_at") else observado_padrao
    return comum.valor(convertido, fonte, observado, artefato=artefato)


def _serie_diaria(dados: Any) -> Dict[str, float]:
    serie: Dict[str, float] = {}
    if not isinstance(dados, dict):
        return serie
    for ponto in dados.get("prices") or []:
        if not isinstance(ponto, (list, tuple)) or len(ponto) < 2:
            continue
        instante = comum.numero(ponto[0])
        preco = comum.numero(ponto[1])
        if instante is None or preco is None or preco <= 0:
            continue
        serie[comum.de_epoch(instante / 1000.0)[:10]] = preco
    return serie


def ponto_mais_proximo(serie: Dict[str, float], data_pedida: date, tolerancia_dias: int) -> Optional[Tuple[str, float]]:
    melhor = None
    for deslocamento in range(0, tolerancia_dias + 1):
        for sinal in (-1, 1):
            if deslocamento == 0 and sinal == 1:
                continue
            candidata = (data_pedida + timedelta(days=sinal * deslocamento)).isoformat()
            if candidata in serie:
                melhor = (candidata, serie[candidata])
                return melhor
    return melhor


def _numero_de_configuracao(secao: Any, nome_secao: str, chave: str) -> float:
    convertido = comum.numero(secao.get(chave)) if isinstance(secao, dict) else None
    if convertido is None:
        raise http_util.ErroConfiguracao(f"{nome_secao}.{chave} ausente ou não numérico")
    return convertido


def conferir_regras_de_morte(secao_desfechos: Any) -> int:
    secao = secao_desfechos if isinstance(secao_desfechos, dict) else {}
    regra = secao.get("morte_regra")
    if regra != MORTE_REGRA_SUPORTADA:
        raise http_util.ErroConfiguracao(
            f"desfechos.morte_regra deve ser {MORTE_REGRA_SUPORTADA!r} (único suportado); encontrado {comum.eco_curto(regra)}"
        )
    leituras = secao.get("morte_leituras_min")
    if isinstance(leituras, bool) or not isinstance(leituras, int) or leituras < 1:
        raise http_util.ErroConfiguracao(f"desfechos.morte_leituras_min deve ser inteiro maior ou igual a 1; encontrado {comum.eco_curto(leituras)}")
    return leituras


def conferir_tolerancia(secao_desfechos: Any, morte_leituras_min: int) -> int:
    tolerancia = secao_desfechos.get("tolerancia_dias") if isinstance(secao_desfechos, dict) else None
    if isinstance(tolerancia, bool) or not isinstance(tolerancia, int) or tolerancia < 0:
        raise http_util.ErroConfiguracao(f"desfechos.tolerancia_dias deve ser inteiro maior ou igual a 0; encontrado {comum.eco_curto(tolerancia)}")
    if morte_leituras_min > tolerancia + 1:
        raise http_util.ErroConfiguracao(
            f"desfechos.morte_leituras_min = {morte_leituras_min} exige {morte_leituras_min} dias UTC dentro da janela, "
            f"e com desfechos.tolerancia_dias = {tolerancia} a janela tem {tolerancia + 1}: nenhuma morte poderia ser confirmada"
        )
    return tolerancia


def _atinge(valor: float, minimo: float) -> bool:
    return valor >= minimo or math.isclose(valor, minimo)


def _horas_positivas(bruto: Any) -> Optional[float]:
    if isinstance(bruto, bool) or not isinstance(bruto, (int, float)):
        return None
    try:
        horas = float(bruto)
    except OverflowError:
        return None
    if not math.isfinite(horas) or horas <= 0:
        return None
    return horas


def _texto_das_horas(horas: float) -> str:
    return f"{horas:g} h"


def _texto_da_duracao(segundos: float) -> str:
    horas, resto = divmod(int(segundos), SEGUNDOS_POR_HORA)
    minutos, segundos_restantes = divmod(resto, SEGUNDOS_POR_MINUTO)
    return f"{horas} h {minutos:02d} min {segundos_restantes:02d} s"


def conferir_intervalo_de_morte(secao_desfechos: Any, morte_leituras_min: int, tolerancia: int) -> float:
    secao = secao_desfechos if isinstance(secao_desfechos, dict) else {}
    intervalo = _horas_positivas(secao.get(CHAVE_INTERVALO_MORTE))
    if intervalo is None:
        encontrado = comum.eco_curto(secao.get(CHAVE_INTERVALO_MORTE)) if CHAVE_INTERVALO_MORTE in secao else "ausente"
        raise http_util.ErroConfiguracao(f"desfechos.{CHAVE_INTERVALO_MORTE} deve ser número maior que 0 (horas); encontrado {encontrado}")
    dias_da_janela = tolerancia + 1
    alcance_segundos = dias_da_janela * SEGUNDOS_POR_DIA - RESOLUCAO_DO_OBSERVED_AT_SEGUNDOS
    exigido_horas = (morte_leituras_min - 1) * intervalo
    if not _atinge(alcance_segundos, exigido_horas * SEGUNDOS_POR_HORA):
        raise http_util.ErroConfiguracao(
            f"desfechos.morte_leituras_min = {morte_leituras_min} com desfechos.{CHAVE_INTERVALO_MORTE} = {intervalo:g} exige "
            f"{_texto_das_horas(exigido_horas)} entre a primeira e a última leitura, e com desfechos.tolerancia_dias = {tolerancia} "
            f"as leituras só acontecem de 00:00:00 UTC da data alvo a 23:59:59 UTC de data alvo + {tolerancia} dia(s) "
            f"({dias_da_janela} dia(s) UTC: no máximo {dias_da_janela * 24} h menos 1 s entre a primeira e a última leitura): "
            "nenhuma morte poderia ser confirmada"
        )
    return intervalo


class _Parametros:
    def __init__(self, config: dict, protocolo_sha256: Optional[str], origem: str = ORIGEM_ARQUIVO_DO_PROTOCOLO):
        secao = config.get("desfechos")
        self.morte_leituras_min = conferir_regras_de_morte(secao)
        self.tolerancia = conferir_tolerancia(secao, self.morte_leituras_min)
        self.intervalo_morte_horas = conferir_intervalo_de_morte(secao, self.morte_leituras_min, self.tolerancia)
        self.liquidez_morte = _numero_de_configuracao(secao, "desfechos", "liquidez_morte_usd")
        self.evento_minimo = _numero_de_configuracao(secao, "desfechos", "evento_retorno_min_vs_btc")
        self.razao_v2_maxima = _numero_de_configuracao(config.get("gate"), "gate", "liq_razao_v2_max")
        _numero_de_configuracao(secao, "desfechos", "custo_fixo_pct")
        self.custos = _custos(config)
        self.protocolo_sha256 = protocolo_sha256
        self.origem = origem


def conferir_avaliacao(config: dict) -> None:
    avaliacao = config.get("avaliacao") if isinstance(config.get("avaliacao"), dict) else {}
    if avaliacao.get("h_d_f_confirmatoria") is not False:
        raise http_util.ErroConfiguracao(
            f"avaliacao.h_d_f_confirmatoria deve ser false (único suportado, D9); encontrado {comum.eco_curto(avaliacao.get('h_d_f_confirmatoria'))}"
        )
    motivo = avaliacao.get("h_d_f_motivo")
    if not isinstance(motivo, str) or not motivo.strip():
        raise http_util.ErroConfiguracao("avaliacao.h_d_f_motivo deve ser texto não vazio (D9)")


def conferir_parametros_de_desfechos(config: dict) -> None:
    if not isinstance(config, dict):
        raise http_util.ErroConfiguracao("protocolo fora do formato: esperado objeto JSON")
    _Parametros(config, None)
    _horizontes_da_run({"run_id": None, "parametros_desfechos": None}, config)
    conferir_avaliacao(config)


def _liquidez_reportada(pares: List[Dict[str, Any]]) -> Optional[float]:
    total = 0.0
    for par in pares:
        reportada = comum.numero(par.get("liq_usd"))
        if reportada is None or reportada < 0:
            return None
        total += reportada
    return total


def _conferir_morte(pares: List[Dict[str, Any]], resumo: Dict[str, Any], limite: float) -> Tuple[Optional[str], Optional[float]]:
    soma = resumo["liquidez_soma_usd"]
    fora_da_soma = (len(resumo.get("pares_inflados") or []), len(resumo.get("pares_sem_liquidez") or []))
    if soma is None:
        reportada_total = _liquidez_reportada(pares)
        if reportada_total is not None and reportada_total >= limite:
            return "liquidez dos pares sem dado confiavel (inflados: {}; sem liquidez confiável: {})".format(*fora_da_soma), None
        return "liquidez dos pares sem dado confiavel; morte não confirmada: liquidez conservadora sem dado (inflados: {}; sem liquidez confiável: {})".format(*fora_da_soma), None
    if any(fora_da_soma):
        return "morte não confirmada: pares fora da soma de liquidez (inflados: {}; sem liquidez confiável: {}); liquidez conservadora sem dado".format(*fora_da_soma), None
    reportada = _liquidez_reportada(pares)
    if reportada is None:
        return "morte não confirmada: liquidez conservadora abaixo do limite de morte e liquidez reportada sem dado em algum par", None
    if reportada >= limite:
        return f"morte não confirmada: liquidez conservadora abaixo do limite de morte (US$ {soma:.2f}) e reportada não (US$ {reportada:.2f})", None
    return None, reportada


def _dia_da_observacao(observed_at: Any) -> Optional[str]:
    if not isinstance(observed_at, str):
        return None
    try:
        return comum.para_datetime(observed_at).date().isoformat()
    except (ValueError, TypeError):
        return None


def _dentro_da_janela(dia_utc: Any, data_alvo: date, tolerancia: int) -> bool:
    try:
        dia = _data(dia_utc)
    except (ValueError, TypeError):
        return False
    return abs((dia - data_alvo).days) <= tolerancia


def _instante_da_observacao(observed_at: Any) -> Optional[datetime]:
    if not isinstance(observed_at, str) or "T" not in observed_at:
        return None
    try:
        return comum.para_datetime(observed_at)
    except (ValueError, TypeError):
        return None


def _varredura_de_morte(
    candidatas: List[Dict[str, Any]], data_alvo: date, tolerancia: int, intervalo_horas: float
) -> Tuple[List[int], Dict[int, str]]:
    validas = []
    for posicao, candidata in enumerate(candidatas):
        instante = _instante_da_observacao(candidata.get("observed_at"))
        if instante is not None and _dentro_da_janela(instante.date(), data_alvo, tolerancia):
            validas.append((instante, posicao))
    validas.sort()
    escolhidas: List[Tuple[datetime, int]] = []
    recusadas_pelo_intervalo: Dict[int, str] = {}
    for instante, posicao in validas:
        if escolhidas:
            anterior, posicao_anterior = escolhidas[-1]
            if instante.date() == anterior.date():
                continue
            decorrido = (instante - anterior).total_seconds()
            if not _atinge(decorrido, intervalo_horas * SEGUNDOS_POR_HORA):
                recusadas_pelo_intervalo[posicao] = (
                    f"a {_texto_da_duracao(decorrido)} da leitura usada em {candidatas[posicao_anterior].get('observed_at')}, "
                    f"em outro dia UTC, abaixo do intervalo mínimo de {_texto_das_horas(intervalo_horas)}"
                )
                continue
        escolhidas.append((instante, posicao))
    return [posicao for _instante, posicao in escolhidas], recusadas_pelo_intervalo


def _citacao(leitura: Dict[str, Any]) -> Dict[str, Any]:
    return {"dia_utc": leitura.get("dia_utc"), "source_url": leitura.get("source_url"), "observed_at": leitura.get("observed_at")}


class _Coletor:
    def __init__(self, cliente: Any, as_of: date):
        self.cliente = cliente
        self.as_of = as_of
        self.dias_por_token: Dict[str, int] = {}
        self.series: Dict[str, Optional[dict]] = {}
        self.falhas: set = set()

    def planejar(self, selecionados: List[Dict[str, Any]]) -> None:
        for item in selecionados:
            dias = _dias_entre(_data(item["data_alvo"]), self.as_of)
            if dias > JANELA_MAXIMA_DIAS or dias < 1:
                continue
            for gecko_id in (item["gecko_id"], GECKO_ID_BITCOIN):
                if gecko_id and dias > self.dias_por_token.get(gecko_id, 0):
                    self.dias_por_token[gecko_id] = dias

    def _chamar(self, url: str, aceitar_status: Tuple[int, ...], cache: bool) -> Any:
        try:
            return self.cliente.get_json(url, aceitar_status=aceitar_status, cache=cache)
        except http_util.HostParado as erro:
            raise _HostEsgotado(str(erro))
        except http_util.ErroHttp:
            raise _Adiar(url)

    def _pedir(self, url: str, no_formato: Any, aceitar_status: Tuple[int, ...] = (200,)) -> Any:
        resposta = self._chamar(url, aceitar_status, True)
        if resposta.status == 200 and resposta.de_cache and not no_formato(resposta.dados):
            resposta = self._chamar(url, aceitar_status, False)
        if resposta.status == 200 and not no_formato(resposta.dados):
            raise _Adiar(url)
        return resposta

    def _serie(self, gecko_id: str) -> Optional[dict]:
        if gecko_id in self.series:
            return self.series[gecko_id]
        if gecko_id in self.falhas:
            raise _Adiar(gecko_id)
        dias = self.dias_por_token.get(gecko_id)
        if not dias:
            return None
        url = URL_MARKET_CHART.format(gecko_id=gecko_id, dias=dias)
        try:
            resposta = self._pedir(url, _serie_no_formato, (200, 404))
        except _Adiar:
            self.falhas.add(gecko_id)
            raise
        if resposta.status != 200:
            self.series[gecko_id] = None
            return None
        serie = _serie_diaria(resposta.dados)
        registro = {"serie": serie, "url": url, "observed_at": resposta.observed_at} if serie else None
        self.series[gecko_id] = registro
        return registro

    def _dex(self, rede: str, endereco: str) -> Dict[str, Any]:
        url = URL_DEX_TOKEN_PAIRS.format(chain=comum.REDES[rede]["dexscreener"], endereco=endereco)
        resposta = self._pedir(url, _lista_de_pares)
        pares = [mercado.extrair_par(par) for par in resposta.dados]
        return {
            "pares": mercado.pares_do_token(pares, endereco, rede),
            "n_pares_lidos": len(pares),
            "como_cotacao": any(par.get("cotacao_endereco") == endereco for par in pares),
            "url": url,
            "observed_at": resposta.observed_at,
        }

    def _preco_coingecko(self, gecko_id: Optional[str], data_alvo: date, tolerancia: int) -> Optional[Dict[str, Any]]:
        if not gecko_id:
            return None
        dias = _dias_entre(data_alvo, self.as_of)
        if dias > JANELA_MAXIMA_DIAS or dias < 1:
            return None
        registro = self._serie(gecko_id)
        if registro is None:
            return None
        ponto = ponto_mais_proximo(registro["serie"], data_alvo, tolerancia)
        if ponto is None:
            return None
        return {"data_efetiva": ponto[0], "preco": ponto[1], "url": registro["url"], "observed_at": registro["observed_at"], "fonte": "coingecko"}

    def _btc(self, data_alvo: date, tolerancia: int) -> Optional[Dict[str, Any]]:
        return self._preco_coingecko(GECKO_ID_BITCOIN, data_alvo, tolerancia)

    def _base(self, item: Dict[str, Any], parametros: _Parametros) -> Dict[str, Any]:
        return {
            "tipo": "desfecho",
            "run_id": item["run_id"],
            "asset_key": item["asset_key"],
            "gecko_id": item["gecko_id"],
            "horizonte_meses": item["horizonte_meses"],
            "data_alvo": item["data_alvo"],
            "data_pedida": item["data_alvo"],
            "coletado_em": comum.agora_utc(),
            "custos": dict(parametros.custos),
            "protocolo_sha256": parametros.protocolo_sha256,
            "parametros_origem": parametros.origem,
            "versao_metodologia": comum.VERSAO_METODOLOGIA,
        }

    def _linha_sem_dado(self, base: dict, motivo: str, rotulos: List[str]) -> dict:
        linha = dict(base)
        linha.update(
            {
                "estado": "sem_dado",
                "data_efetiva": None,
                "fonte": None,
                "rotulos": rotulos,
                "motivo": motivo,
                "preco_t0": comum.sem_dado(motivo),
                "preco_t": comum.sem_dado(motivo),
                "btc_t0": comum.sem_dado(motivo),
                "btc_t": comum.sem_dado(motivo),
                "retorno_bruto_vs_btc": comum.sem_dado(motivo),
                "retorno_liquido_vs_btc": comum.sem_dado(motivo),
                "evento": None,
            }
        )
        return linha

    def _leitura_morte(self, dex: dict, motivo: str, conservadora: float, reportada: float) -> Dict[str, Any]:
        return {
            "dia_utc": _dia_da_observacao(dex["observed_at"]) or self.as_of.isoformat(),
            "lido_em": comum.agora_utc(),
            "source_url": dex["url"],
            "observed_at": dex["observed_at"],
            "motivo": motivo,
            "liquidez_conservadora": comum.valor(conservadora, dex["url"], dex["observed_at"]),
            "liquidez_reportada": comum.valor(reportada, dex["url"], dex["observed_at"]),
        }

    def _decidir_morte(
        self, base: dict, leitura: Dict[str, Any], leituras_previas: List[Dict[str, Any]], preco_t0: Optional[dict], parametros: _Parametros
    ) -> Any:
        candidatas = list(leituras_previas) + [leitura]
        posicoes, recusadas_pelo_intervalo = _varredura_de_morte(
            candidatas, _data(base["data_alvo"]), parametros.tolerancia, parametros.intervalo_morte_horas
        )
        if len(posicoes) >= parametros.morte_leituras_min:
            return self._linha_morta(base, [candidatas[posicao] for posicao in posicoes], preco_t0, parametros)
        atual = len(candidatas) - 1
        return _MorteProvisoria(leitura, atual in posicoes, recusadas_pelo_intervalo.get(atual))

    def _linha_morte_nao_confirmada(
        self, base: dict, leituras_previas: List[Dict[str, Any]], leituras_recusadas: List[Dict[str, Any]], parametros: _Parametros
    ) -> dict:
        fim_da_janela = (_data(base["data_alvo"]) + timedelta(days=parametros.tolerancia)).isoformat()
        observacoes = sorted({str(leitura.get("observed_at") or leitura.get("dia_utc")) for leitura in leituras_previas})
        recusas = ""
        if leituras_recusadas:
            citadas = ", ".join(f"{leitura.get('observed_at')} ({leitura.get('motivo_recusa')})" for leitura in leituras_recusadas)
            recusas = f"; leitura(s) de morte recusada(s) pelo intervalo mínimo: {citadas}"
        motivo = (
            f"morte não confirmada dentro da tolerância: leitura(s) de morte em {', '.join(observacoes)}{recusas}; "
            f"nenhuma sequência de {parametros.morte_leituras_min} leituras em dias UTC diferentes com intervalo mínimo de "
            f"{_texto_das_horas(parametros.intervalo_morte_horas)} entre leituras consecutivas até o fim de {fim_da_janela} UTC"
        )
        return self._linha_sem_dado(base, motivo, [ROTULO_DEXSCREENER])

    def _linha_morta(self, base: dict, leituras: List[Dict[str, Any]], preco_t0: Optional[dict], parametros: _Parametros) -> dict:
        linha = dict(base)
        confirmacao = leituras[-1]
        detalhes = "; ".join(f"{leitura.get('observed_at')}: {leitura.get('motivo')}" for leitura in leituras)
        motivo = (
            f"morte confirmada em {len(leituras)} leitura(s) em dias UTC diferentes dentro da tolerância, com intervalo mínimo de "
            f"{_texto_das_horas(parametros.intervalo_morte_horas)} entre leituras consecutivas ({detalhes})"
        )
        morte = comum.valor(-1.0, confirmacao["source_url"], confirmacao["observed_at"], motivo=motivo, leituras=[_citacao(leitura) for leitura in leituras])
        linha.update(
            {
                "estado": "morto",
                "data_efetiva": confirmacao["dia_utc"],
                "fonte": "dexscreener",
                "rotulos": [ROTULO_DEXSCREENER, ROTULO_MORTO],
                "motivo": motivo,
                "leituras_morte": [dict(leitura) for leitura in leituras],
                "preco_t0": dict(preco_t0) if preco_t0 is not None else comum.sem_dado("nao usado: token morto; preco em t0 ausente em U(t)"),
                "preco_t": comum.sem_dado(motivo, confirmacao["source_url"], confirmacao["observed_at"]),
                "btc_t0": comum.sem_dado("nao usado: token morto"),
                "btc_t": comum.sem_dado("nao usado: token morto"),
                "retorno_bruto_vs_btc": dict(morte),
                "retorno_liquido_vs_btc": dict(morte),
                "evento": False,
            }
        )
        return linha

    def _linha_com_preco(
        self, base: dict, preco_t: dict, preco_t0: Optional[dict], btc_t0: Optional[dict], btc_t: Optional[dict], parametros: _Parametros
    ) -> dict:
        rotulos = [ROTULO_DEXSCREENER] if preco_t["fonte"] == "dexscreener" else []
        linha = dict(base)
        linha.update(
            {
                "data_efetiva": preco_t["data_efetiva"],
                "fonte": preco_t["fonte"],
                "rotulos": rotulos,
                "preco_t": comum.valor(preco_t["preco"], preco_t["url"], preco_t["observed_at"]),
            }
        )
        faltas = []
        if preco_t0 is None:
            faltas.append("preco em t0 ausente em U(t)")
        if btc_t0 is None:
            faltas.append("btc em t0 ausente no registro coletar")
        if btc_t is None:
            faltas.append("btc sem ponto dentro da tolerancia")
        if faltas:
            motivo = "; ".join(faltas)
            linha.update(
                {
                    "estado": "sem_dado",
                    "motivo": motivo,
                    "preco_t0": comum.sem_dado(motivo) if preco_t0 is None else dict(preco_t0),
                    "btc_t0": comum.sem_dado(motivo) if btc_t0 is None else dict(btc_t0),
                    "btc_t": comum.sem_dado(motivo) if btc_t is None else comum.valor(btc_t["preco"], btc_t["url"], btc_t["observed_at"]),
                    "retorno_bruto_vs_btc": comum.sem_dado(motivo),
                    "retorno_liquido_vs_btc": comum.sem_dado(motivo),
                    "evento": None,
                }
            )
            return linha
        razao_token = preco_t["preco"] / preco_t0["valor"]
        razao_btc = btc_t["preco"] / btc_t0["valor"]
        bruto = razao_token / razao_btc - 1.0
        liquido = (1.0 + bruto) * (1.0 - parametros.custos["pct_ida_e_volta"] / 100.0) - 1.0
        linha.update(
            {
                "estado": "ok",
                "motivo": None,
                "preco_t0": dict(preco_t0),
                "btc_t0": dict(btc_t0),
                "btc_t": comum.valor(btc_t["preco"], btc_t["url"], btc_t["observed_at"], data_efetiva=btc_t["data_efetiva"]),
                "retorno_bruto_vs_btc": comum.valor(bruto, preco_t["url"], preco_t["observed_at"]),
                "retorno_liquido_vs_btc": comum.valor(liquido, preco_t["url"], preco_t["observed_at"]),
                "evento": liquido >= parametros.evento_minimo,
            }
        )
        return linha

    def resolver(
        self,
        item: Dict[str, Any],
        preco_t0: Optional[dict],
        btc_t0: Optional[dict],
        parametros: _Parametros,
        leituras_previas: Optional[List[Dict[str, Any]]] = None,
        leituras_recusadas: Optional[List[Dict[str, Any]]] = None,
    ) -> Any:
        previas = list(leituras_previas or [])
        data_alvo = _data(item["data_alvo"])
        base = self._base(item, parametros)
        preco_cg = self._preco_coingecko(item["gecko_id"], data_alvo, parametros.tolerancia)
        if preco_cg is not None:
            return self._linha_com_preco(base, preco_cg, preco_t0, btc_t0, self._btc(data_alvo, parametros.tolerancia), parametros)
        atraso = (self.as_of - data_alvo).days
        if atraso > parametros.tolerancia:
            if previas:
                return self._linha_morte_nao_confirmada(base, previas, list(leituras_recusadas or []), parametros)
            return self._linha_sem_dado(base, "sem ponto do CoinGecko dentro da tolerancia e DEX Screener fora da tolerancia", [])
        rede, endereco = comum.separar_asset_key(item["asset_key"])
        dex = self._dex(rede, endereco)
        pares = dex["pares"]
        if not pares:
            if dex["n_pares_lidos"] == 0:
                leitura = self._leitura_morte(dex, "sem par negociavel no DEX Screener", 0.0, 0.0)
                return self._decidir_morte(base, leitura, previas, preco_t0, parametros)
            if dex["como_cotacao"]:
                return self._linha_sem_dado(base, "token só aparece como cotação nos pares do DEX Screener", [ROTULO_DEXSCREENER])
            return self._linha_sem_dado(base, "pares do DEX Screener não trazem o token como base", [ROTULO_DEXSCREENER])
        resumo = mercado.resumo_mercado(pares, parametros.razao_v2_maxima)
        soma = resumo["liquidez_soma_usd"]
        if soma is None or soma < parametros.liquidez_morte:
            motivo_sem_dado, reportada = _conferir_morte(pares, resumo, parametros.liquidez_morte)
            if motivo_sem_dado is not None:
                return self._linha_sem_dado(base, motivo_sem_dado, [ROTULO_DEXSCREENER])
            leitura = self._leitura_morte(dex, "liquidez conservadora e reportada abaixo do limite de morte", soma, reportada)
            return self._decidir_morte(base, leitura, previas, preco_t0, parametros)
        preco_dex = _numero_positivo(resumo["maior_par"].get("preco_usd")) if resumo["maior_par"] else None
        if preco_dex is None:
            return self._linha_sem_dado(base, "preco do maior par sem dado", [ROTULO_DEXSCREENER])
        preco_t = {"data_efetiva": self.as_of.isoformat(), "preco": preco_dex, "url": dex["url"], "observed_at": dex["observed_at"], "fonte": "dexscreener"}
        return self._linha_com_preco(base, preco_t, preco_t0, btc_t0, self._btc(data_alvo, parametros.tolerancia), parametros)


def coletar(
    cliente: Any,
    as_of: Any,
    limite: Optional[int] = None,
    protocolo: Optional[dict] = None,
    protocolo_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    with _coleta_exclusiva():
        return _coletar_com_trava(cliente, as_of, limite, protocolo, protocolo_sha256)


def _parametros_da_copia(copia: dict, sha_inicio: str) -> Tuple[Optional[_Parametros], Optional[str]]:
    try:
        return _Parametros(copia, sha_inicio, ORIGEM_COPIA_NO_INICIO), None
    except http_util.ErroConfiguracao as erro:
        return None, (
            f"cópia parametros_desfechos do início da coorte inválida ({erro}); a coorte é medida só com essa cópia, "
            "que não é completada nem corrigida pelo protocolo atual"
        )


def _bloqueio_pelo_inicio(run: Dict[str, Any]) -> Optional[str]:
    copia = run.get("parametros_desfechos")
    if copia is None:
        return None
    if not run.get("protocolo_sha256"):
        return MOTIVO_INICIO_SEM_SHA
    return _parametros_da_copia(copia, run["protocolo_sha256"])[1]


def _registro_provisorio(tipo: str, item: Dict[str, Any], parametros: _Parametros, leitura: Dict[str, Any]) -> Dict[str, Any]:
    registro = {
        "tipo": tipo,
        "run_id": item["run_id"],
        "asset_key": item["asset_key"],
        "horizonte_meses": item["horizonte_meses"],
        "data_alvo": item["data_alvo"],
        "protocolo_sha256": parametros.protocolo_sha256,
        "versao_metodologia": comum.VERSAO_METODOLOGIA,
    }
    registro.update(leitura)
    return registro


def _coletar_com_trava(
    cliente: Any,
    as_of: Any,
    limite: Optional[int],
    protocolo: Optional[dict],
    protocolo_sha256: Optional[str],
) -> Dict[str, Any]:
    data_as_of = _data(as_of)
    hoje = _data(comum.hoje_utc())
    if data_as_of != hoje:
        raise ValueError(MENSAGEM_DATA_DA_COLETA.format(hoje=hoje.isoformat()) + f"; recebido {data_as_of.isoformat()}")
    config = _protocolo(protocolo)
    todos = pendentes(data_as_of.isoformat(), config)
    devidos = [item for item in todos if _data(item["data_alvo"]) <= data_as_of]
    runs = {run["run_id"]: run for run in runs_de_coorte()} if devidos else {}
    parametros_por_run: Dict[str, _Parametros] = {}
    coortes_bloqueadas: Dict[str, str] = {}
    coortes_com_copia_invalida: Dict[str, str] = {}
    for run_id in sorted({item["run_id"] for item in devidos}):
        copia = runs[run_id].get("parametros_desfechos")
        if copia is not None:
            sha_inicio = runs[run_id].get("protocolo_sha256")
            if not sha_inicio:
                coortes_bloqueadas[run_id] = MOTIVO_INICIO_SEM_SHA
                continue
            parametros_da_copia, motivo_da_copia = _parametros_da_copia(copia, sha_inicio)
            if motivo_da_copia is not None:
                coortes_bloqueadas[run_id] = motivo_da_copia
                coortes_com_copia_invalida[run_id] = motivo_da_copia
            else:
                parametros_por_run[run_id] = parametros_da_copia
            continue
        config_coorte, sha_coorte, motivo = _protocolo_da_coorte(runs[run_id], protocolo, protocolo_sha256)
        if motivo is not None:
            coortes_bloqueadas[run_id] = motivo
        else:
            parametros_por_run[run_id] = _Parametros(config_coorte, sha_coorte)
    devidos_bloqueados = [item for item in devidos if item["run_id"] in coortes_bloqueadas]
    devidos_resolviveis = [item for item in devidos if item["run_id"] in parametros_por_run]
    resolviveis = devidos_resolviveis[:limite] if limite is not None else devidos_resolviveis
    selecionados = devidos_bloqueados + resolviveis
    resumo = {
        "as_of": data_as_of.isoformat(),
        "pendentes_total": len(todos),
        "devidos": len(devidos),
        "tentados": len(selecionados),
        "gravadas": 0,
        "ok": 0,
        "morto": 0,
        "sem_dado": 0,
        "adiadas": 0,
        "provisorias": 0,
        "bloqueadas": len(devidos_bloqueados),
        "coortes_bloqueadas": coortes_bloqueadas,
        "coortes_com_copia_invalida": coortes_com_copia_invalida,
        "parcial": False,
        "host_parado": False,
        "intervalos_morte_provisoria_horas": [],
        "recusadas_pelo_intervalo": 0,
    }
    if not resolviveis:
        return resumo
    coletor = _Coletor(cliente, data_as_of)
    coletor.planejar(resolviveis)
    membros_por_run = {
        run_id: {membro["asset_key"]: membro for membro in _membros_conferidos(run_id, runs[run_id]["u_t_sha256"])}
        for run_id in sorted({item["run_id"] for item in resolviveis})
    }
    caminho = caminho_desfechos()
    gravadas = _chaves_gravadas()
    provisorias, recusadas_por_chave = _livro_provisorio()
    for item in resolviveis:
        chave_item = (item["run_id"], item["asset_key"], item["horizonte_meses"])
        if chave_item in gravadas:
            continue
        run = runs[item["run_id"]]
        parametros = parametros_por_run[item["run_id"]]
        observado_padrao = run.get("as_of_utc") or run["data"].isoformat()
        membro = membros_por_run[item["run_id"]].get(item["asset_key"]) or {}
        preco_t0 = _t0_rastreavel(membro.get("preco_usd_registro"), "u_t/" + item["run_id"], observado_padrao)
        btc_t0 = _t0_rastreavel(run.get("btc_usd_registro"), "execucoes.jsonl:" + item["run_id"], observado_padrao)
        previas = list(provisorias.get(chave_item, []))
        recusadas = list(recusadas_por_chave.get(chave_item, []))
        try:
            linha = coletor.resolver(item, preco_t0, btc_t0, parametros, previas, recusadas)
        except _Adiar:
            resumo["adiadas"] += 1
            resumo["parcial"] = True
            continue
        except _HostEsgotado:
            resumo["host_parado"] = True
            resumo["parcial"] = True
            break
        if isinstance(linha, _MorteProvisoria):
            if linha.util_para_confirmacao:
                cadeia.acrescentar(caminho_provisorios(), _registro_provisorio(TIPO_LEITURA_MORTE, item, parametros, linha.leitura))
                provisorias.setdefault(chave_item, []).append(dict(linha.leitura))
            elif linha.motivo_recusa is not None and linha.leitura.get("observed_at") not in {
                leitura.get("observed_at") for leitura in previas + recusadas
            }:
                recusada = dict(linha.leitura, motivo_recusa=linha.motivo_recusa)
                cadeia.acrescentar(caminho_provisorios(), _registro_provisorio(TIPO_LEITURA_MORTE_RECUSADA, item, parametros, recusada))
                recusadas_por_chave.setdefault(chave_item, []).append(recusada)
                resumo["recusadas_pelo_intervalo"] += 1
            resumo["provisorias"] += 1
            if parametros.intervalo_morte_horas not in resumo["intervalos_morte_provisoria_horas"]:
                resumo["intervalos_morte_provisoria_horas"].append(parametros.intervalo_morte_horas)
            continue
        if previas and "leituras_morte" not in linha:
            linha["leituras_morte_provisorias"] = [dict(previa) for previa in previas]
        if recusadas:
            linha["leituras_morte_recusadas"] = [dict(leitura) for leitura in recusadas]
        cadeia.acrescentar(caminho, linha)
        gravadas.add(chave_item)
        resumo["gravadas"] += 1
        resumo[linha["estado"]] += 1
    if len(resolviveis) < len(devidos_resolviveis):
        resumo["parcial"] = True
    resumo["custos_origem"] = _custos(config)["origem"]
    return resumo


def _fim_da_janela_de_morte(run: Optional[Dict[str, Any]], horizonte: Any, config: dict) -> Optional[date]:
    if run is None or isinstance(horizonte, bool) or not isinstance(horizonte, int):
        return None
    copia = run.get("parametros_desfechos")
    secao = (copia if copia is not None else config).get("desfechos")
    try:
        leituras_min = conferir_regras_de_morte(secao)
        tolerancia = conferir_tolerancia(secao, leituras_min)
        conferir_intervalo_de_morte(secao, leituras_min, tolerancia)
    except ValueError:
        return None
    return somar_meses(run["data"], horizonte) + timedelta(days=tolerancia)


def resumir(as_of: Any, protocolo: Optional[dict] = None) -> Dict[str, Any]:
    config = _protocolo(protocolo)
    data_as_of = _data(as_of)
    por_run: Dict[str, Dict[int, Dict[str, int]]] = {}
    chaves_contadas: set = set()
    linhas_repetidas = 0
    for registro in _registros_desfechos():
        if registro.get("tipo") != "desfecho":
            continue
        chave = (registro.get("run_id"), registro.get("asset_key"), registro.get("horizonte_meses"))
        if chave in chaves_contadas:
            linhas_repetidas += 1
            continue
        chaves_contadas.add(chave)
        grupo = por_run.setdefault(registro["run_id"], {}).setdefault(registro["horizonte_meses"], {"linhas": 0, "ok": 0, "morto": 0, "sem_dado": 0, "eventos": 0})
        grupo["linhas"] += 1
        grupo[registro["estado"]] += 1
        if registro.get("evento") is True:
            grupo["eventos"] += 1
    todos = pendentes(data_as_of.isoformat(), config)
    devidos = [item for item in todos if _data(item["data_alvo"]) <= data_as_of]
    resolvidos_12m = sum(grupo["ok"] + grupo["morto"] for horizontes in por_run.values() for horizonte, grupo in horizontes.items() if horizonte == 12)
    avaliacao = config.get("avaliacao") or {}
    n_poder = avaliacao.get("n_poder")
    sem_poder = n_poder is None or resolvidos_12m < n_poder
    runs = {run["run_id"]: run for run in runs_de_coorte()}
    bloqueios = {run_id: _bloqueio_pelo_inicio(run) for run_id, run in runs.items()}
    runs_devidas = {item["run_id"] for item in devidos}
    chaves_pendentes = {(item["run_id"], item["asset_key"], item["horizonte_meses"]) for item in todos}
    mortes_provisorias = 0
    mortes_provisorias_janela_fechada = 0
    mortes_provisorias_coorte_bloqueada = 0
    mortes_provisorias_fora_das_coortes = 0
    for chave in leituras_provisorias():
        if chave in chaves_contadas:
            continue
        if chave not in chaves_pendentes:
            mortes_provisorias_fora_das_coortes += 1
            continue
        fim_da_janela = _fim_da_janela_de_morte(runs[chave[0]], chave[2], config)
        if bloqueios[chave[0]] is not None or fim_da_janela is None:
            mortes_provisorias_coorte_bloqueada += 1
        elif data_as_of <= fim_da_janela:
            mortes_provisorias += 1
        else:
            mortes_provisorias_janela_fechada += 1
    return {
        "as_of": data_as_of.isoformat(),
        "por_coorte": {run_id: {str(h): grupo for h, grupo in sorted(horizontes.items())} for run_id, horizontes in sorted(por_run.items())},
        "pendentes_total": len(todos),
        "devidos_sem_linha": len(devidos),
        "resolvidos_12m": resolvidos_12m,
        "n_poder": n_poder,
        "sem_poder": sem_poder,
        "mortes_provisorias": mortes_provisorias,
        "mortes_provisorias_janela_fechada": mortes_provisorias_janela_fechada,
        "mortes_provisorias_coorte_bloqueada": mortes_provisorias_coorte_bloqueada,
        "mortes_provisorias_fora_das_coortes": mortes_provisorias_fora_das_coortes,
        "coortes_nao_medidas": {run_id: motivo for run_id, motivo in sorted(bloqueios.items()) if motivo is not None and run_id in runs_devidas},
        "linhas_repetidas": linhas_repetidas,
        "h_d_f_confirmatoria": avaliacao.get("h_d_f_confirmatoria"),
        "h_d_f_motivo": avaliacao.get("h_d_f_motivo"),
    }


def linha_h_d_f(resumo: Dict[str, Any]) -> Optional[str]:
    if resumo.get("h_d_f_confirmatoria") is not False:
        return None
    motivo = resumo.get("h_d_f_motivo")
    texto_motivo = str(motivo) if isinstance(motivo, str) and motivo.strip() else "motivo não registrado no protocolo"
    return (
        "H-D-F exploratória (avaliacao.h_d_f_confirmatoria = false): a descoberta é lista de investigação sem hipótese "
        f"confirmatória; motivo: {texto_motivo}"
    )


def texto_do_resumo(resumo: Dict[str, Any]) -> str:
    linhas = [f"Desfechos em {resumo['as_of']}"]
    if not resumo["por_coorte"]:
        linhas.append("nenhum desfecho gravado ainda")
    for run_id, horizontes in resumo["por_coorte"].items():
        for horizonte, grupo in horizontes.items():
            linhas.append(
                f"coorte {run_id} +{horizonte}m: linhas {grupo['linhas']}, ok {grupo['ok']}, morto {grupo['morto']}, sem_dado {grupo['sem_dado']}, atingiram o evento {grupo['eventos']}"
            )
    linhas.append(f"pendentes: {resumo['pendentes_total']} (devidos sem linha: {resumo['devidos_sem_linha']})")
    if resumo.get("mortes_provisorias"):
        linhas.append(
            f"mortes provisórias aguardando leitura em outro dia UTC, com o intervalo mínimo da coorte (desfechos.{CHAVE_INTERVALO_MORTE}) "
            f"desde a leitura anterior: {resumo['mortes_provisorias']} (fora de desfechos.jsonl)"
        )
    if resumo.get("mortes_provisorias_janela_fechada"):
        linhas.append(
            f"mortes provisórias com a janela de tolerância já fechada, sem confirmação possível: {resumo['mortes_provisorias_janela_fechada']} "
            "(a próxima coleta grava sem_dado)"
        )
    for run_id, motivo in (resumo.get("coortes_nao_medidas") or {}).items():
        linhas.append(f"coorte {run_id} não é medida pelo coletar (a coleta sai com falha e cita a coorte): {motivo}")
    if resumo.get("mortes_provisorias_coorte_bloqueada"):
        linhas.append(
            f"mortes provisórias de coorte que o coletar não mede: {resumo['mortes_provisorias_coorte_bloqueada']} "
            "(nenhuma linha é gravada para elas enquanto a coorte estiver bloqueada)"
        )
    if resumo.get("mortes_provisorias_fora_das_coortes"):
        linhas.append(
            f"mortes provisórias de chave fora dos pendentes das coortes concluídas: {resumo['mortes_provisorias_fora_das_coortes']} "
            "(nenhuma coleta grava linha para elas)"
        )
    if resumo.get("linhas_repetidas"):
        linhas.append(f"linhas repetidas para a mesma chave (run, ativo, horizonte), fora das contagens: {resumo['linhas_repetidas']}; rode verificar_funil.py")
    if resumo["n_poder"] is None:
        linhas.append("n_poder nao registrado no protocolo: sem poder, evidência insuficiente")
    elif resumo["sem_poder"]:
        linhas.append(f"resolvidos em 12 meses: {resumo['resolvidos_12m']} de n_poder {resumo['n_poder']}: sem poder, evidência insuficiente")
    else:
        linhas.append(f"resolvidos em 12 meses: {resumo['resolvidos_12m']} (n_poder {resumo['n_poder']} atingido); este resumo nao avalia eficacia")
    exploratoria = linha_h_d_f(resumo)
    if exploratoria is not None:
        linhas.append(exploratoria)
    linhas.append("contagens descritivas; nenhuma afirmacao de eficacia")
    return "\n".join(linhas)


def _criar_cliente(args: argparse.Namespace) -> http_util.Cliente:
    if args.offline:
        if not args.fixtures:
            raise http_util.ErroConfiguracao("--offline exige --fixtures PASTA com manifest.json")
        return http_util.Cliente(offline=True, fixtures=Path(args.fixtures), hosts_permitidos=HOSTS_DESFECHOS)
    return http_util.Cliente.do_ambiente(hosts_permitidos=HOSTS_DESFECHOS)


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="desfechos.py", description="Desfechos de +3, +6 e +12 meses dos membros de U(t) das coortes")
    sub = parser.add_subparsers(dest="comando", required=True)
    comando_pendentes = sub.add_parser("pendentes", help="lista desfechos ainda sem linha")
    comando_pendentes.add_argument("--data", default=None)
    comando_coletar = sub.add_parser("coletar", help="coleta os desfechos devidos")
    comando_coletar.add_argument("--data", default=None)
    comando_coletar.add_argument("--limite", type=int, default=None)
    comando_coletar.add_argument("--offline", action="store_true")
    comando_coletar.add_argument("--fixtures", default=None)
    sub.add_parser("resumo", help="contagens por coorte e horizonte").add_argument("--data", default=None)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = _construir_parser().parse_args(argv)
    as_of = args.data or comum.hoje_utc()
    try:
        _data(as_of)
    except ValueError:
        print(f"data invalida: {as_of}", file=sys.stderr)
        return 2
    try:
        if args.comando == "pendentes":
            todos = pendentes(as_of)
            data_as_of = _data(as_of)
            devidos = [item for item in todos if _data(item["data_alvo"]) <= data_as_of]
            print(f"pendentes: {len(todos)}; devidos em {data_as_of.isoformat()}: {len(devidos)}")
            for item in devidos[:20]:
                print(f"- {item['run_id']} {item['asset_key']} +{item['horizonte_meses']}m alvo {item['data_alvo']}")
            return 0
        if args.comando == "coletar":
            if args.limite is not None and args.limite < 1:
                print("--limite deve ser >= 1", file=sys.stderr)
                return 2
            hoje = comum.hoje_utc()
            if args.data is not None and _data(args.data) != _data(hoje):
                print(MENSAGEM_DATA_DA_COLETA.format(hoje=hoje), file=sys.stderr)
                return 2
            resumo = coletar(_criar_cliente(args), hoje, args.limite)
            print(
                f"devidos {resumo['devidos']}, tentados {resumo['tentados']}, gravadas {resumo['gravadas']} "
                f"(ok {resumo['ok']}, morto {resumo['morto']}, sem_dado {resumo['sem_dado']}), adiadas {resumo['adiadas']}, "
                f"bloqueadas {resumo['bloqueadas']}, provisórias {resumo['provisorias']}"
            )
            if resumo["provisorias"]:
                intervalos = " ou ".join(_texto_das_horas(horas) for horas in sorted(resumo["intervalos_morte_provisoria_horas"]))
                print(MENSAGEM_PROVISORIA.format(intervalo=intervalos or f"desfechos.{CHAVE_INTERVALO_MORTE}"))
            if resumo["recusadas_pelo_intervalo"]:
                print(
                    f"leituras de morte recusadas pelo intervalo mínimo nesta coleta: {resumo['recusadas_pelo_intervalo']} "
                    f"(gravadas em desfechos_provisorios.jsonl como {TIPO_LEITURA_MORTE_RECUSADA}, fora da confirmação)"
                )
            if resumo["coortes_bloqueadas"]:
                for run_id, motivo in sorted(resumo["coortes_bloqueadas"].items()):
                    print(f"falha: coorte {run_id} não foi medida: {motivo}", file=sys.stderr)
                return 2 if resumo["coortes_com_copia_invalida"] else 1
            if resumo["parcial"]:
                print(MENSAGEM_PARCIAL)
                return 3
            return 0
        print(texto_do_resumo(resumir(as_of)))
        return 0
    except http_util.ErroConfiguracao as erro:
        print(f"falha: {erro}", file=sys.stderr)
        return 2
    except (ValueError, http_util.HostNaoPermitido) as erro:
        print(f"falha: {erro}", file=sys.stderr)
        return 1
    except comum.ErroIsolamento as erro:
        print(f"falha: gravação bloqueada pelo isolamento de data/ ({erro})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
