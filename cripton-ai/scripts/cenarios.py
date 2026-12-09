from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import comum
import ficha as modelo_ficha
import http_util
import linguagem
import quarentena
from comum import eh_sem_dado, numero, sem_dado, valor

URL_CAMBIO_BASE = "https://api.frankfurter.dev/v1/"
HOST_CAMBIO = "api.frankfurter.dev"
MULTIPLOS_PADRAO = [2, 5, 10]
MULTIPLO_MINIMO_COM_TAXA_BASE = 50
MAXIMO_MULTIPLOS = 20
MULTIPLO_MAXIMO = 1_000_000
TAXA_POOL_PADRAO_PCT = 0.3
METODO_V2 = "produto constante (v2)"
METODO_CONCENTRADA = "aproximação v2 para pool concentrada"
TAXA_BASE_INDISPONIVEL = "taxa-base não disponível"
APOS_IR = "não calculado"
ARQUIVO_INVESTIDOR = "arquivo:data/config/investidor.json"

_REGEX_DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_REGEX_FICHA_ID = re.compile(r"^\d{8}T\d{6}Z-[a-z]+-[0-9a-f]{8}$")

CODIGO_OK = 0
CODIGO_FALHA = 1
CODIGO_ENTRADA_INVALIDA = 2
CODIGO_SEM_D5 = 4


class ErroOrdemAusente(ValueError):
    pass


def _num(entrada: Any) -> Optional[float]:
    if isinstance(entrada, dict):
        if eh_sem_dado(entrada):
            return None
        return numero(entrada.get("valor"))
    return numero(entrada)


def _positivo(entrada: Any) -> Optional[float]:
    resultado = _num(entrada)
    if resultado is None or resultado <= 0:
        return None
    return resultado


def _origem(*entradas: Any) -> Dict[str, Any]:
    urls: List[str] = []
    instantes: List[str] = []
    for entrada in entradas:
        if isinstance(entrada, dict) and not eh_sem_dado(entrada):
            url = entrada.get("source_url")
            instante = entrada.get("observed_at")
            if url and url not in urls:
                urls.append(url)
            if instante:
                instantes.append(instante)
    return {
        "source_url": urls[0] if urls else None,
        "observed_at": max(instantes) if instantes else None,
        "fontes": urls,
    }


def _derivado(resultado: Optional[float], motivo: str, *entradas: Any) -> Dict[str, Any]:
    origem = _origem(*entradas)
    if resultado is None:
        return sem_dado(motivo, origem["source_url"], origem["observed_at"])
    return valor(resultado, origem["source_url"], origem["observed_at"], fontes=origem["fontes"])


def _como_instante(texto: Any) -> Optional[Any]:
    if not isinstance(texto, str) or not texto.strip():
        return None
    try:
        return comum.para_datetime(texto)
    except ValueError:
        return None


def _data_valida(texto: Any) -> bool:
    if not isinstance(texto, str) or not _REGEX_DATA.match(texto):
        return False
    return _como_instante(texto) is not None


def cambio(cliente: http_util.Cliente, data_pedida: str) -> Dict[str, Any]:
    if not _data_valida(data_pedida):
        raise ValueError(f"data invalida (esperado YYYY-MM-DD): {data_pedida!r}")
    url = f"{URL_CAMBIO_BASE}{data_pedida}?base=USD&symbols=BRL"
    base = {"data_pedida": data_pedida, "data_efetiva": None, "source_url": url, "observed_at": None}
    try:
        resposta = cliente.get_json(url)
    except (http_util.ErroHttp, http_util.HostParado, http_util.HostNaoPermitido) as erro:
        base["usd_brl"] = sem_dado(f"câmbio indisponível: {type(erro).__name__}", url)
        return base
    base["observed_at"] = resposta.observed_at
    dados = resposta.dados if isinstance(resposta.dados, dict) else {}
    taxa = _positivo((dados.get("rates") or {}).get("BRL") if isinstance(dados.get("rates"), dict) else None)
    data_efetiva = dados.get("date")
    if taxa is None or not _data_valida(data_efetiva):
        base["usd_brl"] = sem_dado("resposta de câmbio sem taxa BRL ou sem data efetiva", url, resposta.observed_at)
        return base
    base["data_efetiva"] = data_efetiva
    if data_efetiva > data_pedida:
        base["usd_brl"] = sem_dado("data efetiva posterior à data pedida", url, resposta.observed_at)
        return base
    base["usd_brl"] = valor(taxa, url, resposta.observed_at)
    return base


def capitalizacao(
    preco: Any,
    oferta_circulante: Any,
    oferta_total: Any,
    oferta_maxima: Any,
    oferta_futura: Any = None,
) -> Dict[str, Any]:
    preco_valor = _positivo(preco)
    circulante = _positivo(oferta_circulante)
    total = _positivo(oferta_total)
    maxima = _positivo(oferta_maxima)
    futura = _positivo(oferta_futura) if oferta_futura is not None else None

    if preco_valor is not None and circulante is not None:
        market_cap = _derivado(preco_valor * circulante, "", preco, oferta_circulante)
    else:
        market_cap = _derivado(None, "preço ou oferta circulante ausente ou zero", preco, oferta_circulante)

    if preco_valor is not None and maxima is not None:
        base_fdv: Any = "oferta_maxima"
        fdv = _derivado(preco_valor * maxima, "", preco, oferta_maxima)
    elif preco_valor is not None and total is not None:
        base_fdv = "oferta_total (sem max_supply)"
        fdv = _derivado(preco_valor * total, "", preco, oferta_total)
    else:
        base_fdv = sem_dado("sem oferta máxima nem total, ou sem preço")
        fdv = _derivado(None, "sem oferta máxima nem total, ou sem preço", preco, oferta_maxima, oferta_total)

    if oferta_futura is None:
        market_cap_futura = sem_dado("oferta futura não informada")
    elif preco_valor is not None and futura is not None:
        market_cap_futura = _derivado(preco_valor * futura, "", preco, oferta_futura)
    else:
        market_cap_futura = _derivado(None, "preço ou oferta futura ausente ou zero", preco, oferta_futura)

    return {
        "market_cap": market_cap,
        "fdv": fdv,
        "base_fdv": base_fdv,
        "market_cap_oferta_futura": market_cap_futura,
    }


def slippage(
    ordem_usd: Any,
    liquidez_par_usd: Any,
    versao: Optional[str],
    taxa_pool_pct: float = TAXA_POOL_PADRAO_PCT,
) -> Dict[str, Any]:
    taxa = numero(taxa_pool_pct)
    if taxa is None or not 0 <= taxa < 100:
        raise ValueError(f"taxa da pool invalida: {taxa_pool_pct!r}")
    metodo = METODO_V2 if versao == "v2" else METODO_CONCENTRADA
    ordem = _positivo(ordem_usd)
    liquidez = _positivo(liquidez_par_usd)
    resultado: Dict[str, Any] = {
        "metodo": metodo,
        "versao": versao,
        "taxa_pool_pct": taxa,
        "ordem_usd": ordem_usd if isinstance(ordem_usd, dict) else _derivado(ordem, "ordem ausente ou zero"),
        "liquidez_par_usd": liquidez_par_usd if isinstance(liquidez_par_usd, dict) else _derivado(liquidez, "liquidez ausente ou zero"),
    }
    if ordem is None or liquidez is None:
        motivo = "ordem ausente ou zero" if ordem is None else "liquidez do par ausente ou zero"
        resultado["impacto_pct"] = _derivado(None, motivo, ordem_usd, liquidez_par_usd)
        resultado["perda_total_pct"] = _derivado(None, motivo, ordem_usd, liquidez_par_usd)
        return resultado
    reserva_cotacao = liquidez / 2.0
    entrada_efetiva = ordem * (1.0 - taxa / 100.0)
    impacto = 100.0 * entrada_efetiva / (reserva_cotacao + entrada_efetiva)
    perda_total = 100.0 * (1.0 - (1.0 - taxa / 100.0) * (1.0 - impacto / 100.0))
    resultado["impacto_pct"] = _derivado(impacto, "", ordem_usd, liquidez_par_usd)
    resultado["perda_total_pct"] = _derivado(perda_total, "", ordem_usd, liquidez_par_usd)
    return resultado


def _fracao_custo(percentual: Any) -> Optional[float]:
    resultado = _num(percentual)
    if resultado is None or not 0 <= resultado < 100:
        return None
    return resultado / 100.0


def _validar_multiplos(bruto: Any) -> List[float]:
    if bruto is None:
        bruto = MULTIPLOS_PADRAO
    if not isinstance(bruto, (list, tuple)) or not bruto:
        raise ValueError("multiplos deve ser uma lista nao vazia")
    if len(bruto) > MAXIMO_MULTIPLOS:
        raise ValueError(f"multiplos demais (maximo {MAXIMO_MULTIPLOS})")
    validados = []
    for item in bruto:
        convertido = numero(item)
        if convertido is None or convertido <= 0 or convertido > MULTIPLO_MAXIMO:
            raise ValueError(f"multiplo invalido: {item!r}")
        validados.append(int(convertido) if convertido == int(convertido) else convertido)
    return sorted(set(validados))


def _descartar_posteriores(entrada: Dict[str, Any], as_of: Any) -> Dict[str, Any]:
    descartadas: List[Dict[str, Any]] = []

    def posterior(rotulo: str, disponivel_em: Any) -> bool:
        instante = _como_instante(disponivel_em)
        if instante is None:
            descartadas.append({"campo": rotulo, "available_at": disponivel_em, "motivo": "available_at ausente ou inválido"})
            return True
        if instante > as_of:
            descartadas.append({"campo": rotulo, "available_at": disponivel_em, "motivo": "available_at posterior ao as_of"})
            return True
        return False

    taxas_aceitas: Dict[str, Any] = {}
    taxas = entrada.get("taxas_base") or {}
    if isinstance(taxas, dict):
        for chave in sorted(taxas, key=str):
            item = taxas[chave]
            disponivel_em = item.get("available_at") if isinstance(item, dict) else None
            if not posterior(f"taxas_base.{chave}", disponivel_em):
                taxas_aceitas[str(chave)] = item

    oferta_aceita = None
    oferta = entrada.get("oferta_futura")
    if isinstance(oferta, dict) and oferta:
        if not posterior("oferta_futura", oferta.get("available_at")):
            oferta_aceita = oferta

    cambio_aceito = entrada.get("cambio")
    if isinstance(cambio_aceito, dict) and cambio_aceito:
        efetiva = cambio_aceito.get("data_efetiva")
        if efetiva is not None and posterior("cambio", efetiva):
            cambio_aceito = None
    else:
        cambio_aceito = None

    return {"taxas_base": taxas_aceitas, "oferta_futura": oferta_aceita, "cambio": cambio_aceito, "descartadas": descartadas}


def _taxa_base_valida(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    fonte = item.get("fonte")
    fracao = numero(item.get("fracao"))
    return isinstance(fonte, str) and fonte.startswith("https://") and fracao is not None and 0 <= fracao <= 1


def _produto(*fatores: Optional[float]) -> Optional[float]:
    resultado = 1.0
    for fator in fatores:
        if fator is None:
            return None
        resultado *= fator
    return resultado


def calcular(entrada: Dict[str, Any]) -> Dict[str, Any]:
    as_of_texto = entrada.get("as_of")
    as_of = _como_instante(as_of_texto)
    if as_of is None:
        raise ValueError("as_of ausente ou invalido")
    multiplos = _validar_multiplos(entrada.get("multiplos"))
    ordem_v = entrada.get("ordem_usd")
    ordem = _positivo(ordem_v)
    if ordem is None:
        raise ErroOrdemAusente("D5 ausente: informe tamanho de ordem e limite de perda (ficha.py config)")

    filtradas = _descartar_posteriores(entrada, as_of)
    preco_v = entrada.get("preco_usd")
    preco = _positivo(preco_v)

    oferta_futura_v = None
    if filtradas["oferta_futura"] is not None:
        bruta = filtradas["oferta_futura"]
        oferta_futura_v = valor(numero(bruta.get("valor")), bruta.get("fonte"), bruta.get("available_at"))
        if oferta_futura_v["valor"] is None:
            oferta_futura_v = None

    capitalizacao_atual = capitalizacao(
        preco_v,
        entrada.get("oferta_circulante"),
        entrada.get("oferta_total"),
        entrada.get("oferta_maxima"),
        oferta_futura_v,
    )

    maior_par = entrada.get("maior_par") or {}
    liquidez_v = maior_par.get("liquidez_conservadora_usd") if isinstance(maior_par, dict) else None
    versao = maior_par.get("versao") if isinstance(maior_par, dict) else None
    custos = entrada.get("custos") or {}
    taxa_pool = numero(custos.get("taxa_pool_pct")) if numero(custos.get("taxa_pool_pct")) is not None else TAXA_POOL_PADRAO_PCT
    taxa_negociacao = _fracao_custo(custos.get("taxa_negociacao_pct"))
    spread = _fracao_custo(custos.get("spread_pct"))

    slippage_entrada = slippage(ordem_v, liquidez_v, versao, taxa_pool)
    slippage_saida = slippage(ordem_v, liquidez_v, versao, taxa_pool)

    perda_entrada = _num(slippage_entrada["perda_total_pct"])
    fator_entrada = _produto(
        None if taxa_negociacao is None else 1.0 - taxa_negociacao,
        None if spread is None else 1.0 - spread,
        None if perda_entrada is None else 1.0 - perda_entrada / 100.0,
    )

    cambio_aceito = filtradas["cambio"]
    usd_brl = _positivo(cambio_aceito.get("usd_brl")) if cambio_aceito else None
    usd_brl_v = cambio_aceito.get("usd_brl") if cambio_aceito else None

    market_cap = _num(capitalizacao_atual["market_cap"])
    fdv = _num(capitalizacao_atual["fdv"])
    oferta_futura_valor = _num(oferta_futura_v) if oferta_futura_v else None

    linhas: List[Dict[str, Any]] = []
    ocultos: List[Dict[str, Any]] = []
    taxas = filtradas["taxas_base"]
    descartadas_chaves = {item["campo"] for item in filtradas["descartadas"]}

    for multiplo in multiplos:
        chave = str(multiplo)
        taxa_item = taxas.get(chave)
        taxa_ok = _taxa_base_valida(taxa_item)
        if multiplo >= MULTIPLO_MINIMO_COM_TAXA_BASE and not taxa_ok:
            if f"taxas_base.{chave}" in descartadas_chaves:
                motivo = "taxa-base descartada pela fronteira temporal"
            elif taxa_item is not None:
                motivo = "taxa-base sem fonte ou fração inválida"
            else:
                motivo = TAXA_BASE_INDISPONIVEL
            ocultos.append({"multiplo": multiplo, "motivo": motivo})
            continue

        bruto_usd = ordem * multiplo
        preco_alvo = preco * multiplo if preco is not None else None
        slippage_linha = slippage(
            _derivado(bruto_usd * fator_entrada, "", ordem_v) if fator_entrada is not None else _derivado(None, "custos ou slippage de entrada ausentes", ordem_v),
            liquidez_v,
            versao,
            taxa_pool,
        )
        perda_saida = _num(slippage_linha["perda_total_pct"])
        fator_saida = _produto(
            fator_entrada,
            None if taxa_negociacao is None else 1.0 - taxa_negociacao,
            None if spread is None else 1.0 - spread,
            None if perda_saida is None else 1.0 - perda_saida / 100.0,
        )
        apos_custos = bruto_usd * fator_saida if fator_saida is not None else None

        linha = {
            "multiplo": multiplo,
            "preco_alvo": _derivado(preco_alvo, "preço ausente ou zero", preco_v),
            "market_cap_alvo": _derivado(market_cap * multiplo if market_cap is not None else None, "market cap indisponível", preco_v, entrada.get("oferta_circulante")),
            "fdv_alvo": _derivado(fdv * multiplo if fdv is not None else None, "FDV indisponível", preco_v, entrada.get("oferta_maxima"), entrada.get("oferta_total")),
            "market_cap_alvo_oferta_futura": _derivado(
                preco_alvo * oferta_futura_valor if preco_alvo is not None and oferta_futura_valor is not None else None,
                "oferta futura não informada ou descartada",
                preco_v,
                oferta_futura_v,
            ),
            "bruto_usd": _derivado(bruto_usd, "", ordem_v),
            "apos_custos_usd": _derivado(apos_custos, "custos, liquidez ou ordem ausentes: líquido não calculável", ordem_v, liquidez_v),
            "bruto_brl": _derivado(bruto_usd * usd_brl if usd_brl is not None else None, "câmbio ausente", ordem_v, usd_brl_v),
            "apos_custos_brl": _derivado(
                apos_custos * usd_brl if apos_custos is not None and usd_brl is not None else None,
                "câmbio ou líquido ausente",
                ordem_v,
                usd_brl_v,
            ),
            "apos_ir": APOS_IR,
            "slippage_saida_pct": slippage_linha["impacto_pct"],
            "taxa_base": (
                {"fracao": float(numero(taxa_item["fracao"])), "fonte": taxa_item["fonte"], "available_at": taxa_item.get("available_at")}
                if taxa_ok
                else TAXA_BASE_INDISPONIVEL
            ),
        }
        linhas.append(linha)

    rotulos = [
        "custos de negociação e spread aplicados na ida e na volta",
        "slippage de saída calculado com a liquidez atual do par",
        "câmbio da data do snapshot aplicado aos valores de cada cenário",
        "após IR: não calculado",
        "cenário descritivo, não é previsão",
    ]
    if numero(custos.get("taxa_pool_pct")) is None:
        rotulos.append(f"taxa da pool {TAXA_POOL_PADRAO_PCT}% (padrão, não informada)")
    if slippage_entrada["metodo"] == METODO_CONCENTRADA:
        rotulos.append("slippage aproximado: pool concentrada ou versão desconhecida")
    if any(multiplo >= MULTIPLO_MINIMO_COM_TAXA_BASE for multiplo in multiplos) and ocultos:
        rotulos.append("50x e 100x ocultos sem taxa-base com fonte")
    if cambio_aceito is None:
        rotulos.append("sem câmbio: valores em BRL indisponíveis")

    return {
        "as_of": as_of_texto,
        "ordem_usd": ordem_v,
        "capitalizacao": capitalizacao_atual,
        "slippage_entrada": slippage_entrada,
        "slippage_saida": slippage_saida,
        "cambio": cambio_aceito,
        "linhas": linhas,
        "ocultos": ocultos,
        "fronteira_temporal": {"as_of": as_of_texto, "descartadas": filtradas["descartadas"]},
        "rotulos": rotulos,
    }


def _formatar(entrada: Any, casas: int = 2) -> str:
    if isinstance(entrada, dict):
        if eh_sem_dado(entrada):
            return "sem dado"
        entrada = entrada.get("valor")
    convertido = numero(entrada)
    if convertido is None:
        return "sem dado"
    return f"{convertido:,.{casas}f}"


def resumir(saida: Dict[str, Any], ficha_id: Optional[str] = None) -> str:
    linhas_texto: List[str] = []
    if ficha_id:
        linhas_texto.append(f"cenarios {ficha_id}")
    linhas_texto.append(f"as_of: {saida['as_of']}")
    linhas_texto.append(f"ordem simulada (USD): {_formatar(saida['ordem_usd'])}")
    capital = saida["capitalizacao"]
    base_fdv = capital["base_fdv"]
    base_texto = "sem dado" if isinstance(base_fdv, dict) else base_fdv
    linhas_texto.append(
        f"market cap: {_formatar(capital['market_cap'])} | FDV: {_formatar(capital['fdv'])} (base: {base_texto}) | market cap com oferta futura: {_formatar(capital['market_cap_oferta_futura'])}"
    )
    entrada = saida["slippage_entrada"]
    linhas_texto.append(
        f"slippage de entrada: {_formatar(entrada['impacto_pct'])}% ({entrada['metodo']}; taxa da pool {entrada['taxa_pool_pct']}%)"
    )
    linhas_texto.append(f"slippage de saída: {_formatar(saida['slippage_saida']['impacto_pct'])}%")
    cambio_saida = saida["cambio"]
    if cambio_saida:
        linhas_texto.append(
            f"câmbio USD/BRL: {_formatar(cambio_saida['usd_brl'], 4)} (data pedida {cambio_saida.get('data_pedida')}, data efetiva {cambio_saida.get('data_efetiva')})"
        )
    else:
        linhas_texto.append("câmbio USD/BRL: sem dado")
    for linha in saida["linhas"]:
        taxa = linha["taxa_base"]
        taxa_texto = taxa if isinstance(taxa, str) else f"{taxa['fracao']} ({taxa['fonte']})"
        linhas_texto.append(
            f"{linha['multiplo']}x: bruto USD {_formatar(linha['bruto_usd'])} | após custos USD {_formatar(linha['apos_custos_usd'])}"
            f" | bruto BRL {_formatar(linha['bruto_brl'])} | após custos BRL {_formatar(linha['apos_custos_brl'])}"
            f" | após IR: {linha['apos_ir']} | taxa-base: {taxa_texto}"
        )
    for oculto in saida["ocultos"]:
        linhas_texto.append(f"{oculto['multiplo']}x oculto: {oculto['motivo']}")
    for descartada in saida["fronteira_temporal"]["descartadas"]:
        linhas_texto.append(f"descartado: {descartada['campo']} ({descartada['motivo']})")
    linhas_texto.append("rótulos: " + "; ".join(saida["rotulos"]))
    linhas_texto.append(linguagem.AVISO_PADRAO)
    return "\n".join(linhas_texto)


def _ler_investidor() -> Optional[Dict[str, Any]]:
    caminho = comum.raiz_dados() / "config" / "investidor.json"
    if not caminho.exists():
        return None
    try:
        dados = comum.ler_json(caminho)
    except (OSError, ValueError):
        return None
    return dados if isinstance(dados, dict) else None


def _ordem_do_investidor(investidor: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not investidor:
        return None
    ordem = _positivo(investidor.get("ordem_referencia_usd"))
    if ordem is None:
        return None
    return valor(ordem, ARQUIVO_INVESTIDOR, investidor.get("registrado_em") or comum.agora_utc())


def _analisar_multiplos(texto: Optional[str]) -> List[float]:
    if texto is None:
        return list(MULTIPLOS_PADRAO)
    partes = [parte.strip() for parte in texto.split(",") if parte.strip()]
    return _validar_multiplos(partes)


def _textos_aninhados(obj: Any) -> List[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [texto for chave, conteudo in obj.items() for texto in _textos_aninhados(chave) + _textos_aninhados(conteudo)]
    if isinstance(obj, list):
        return [texto for item in obj for texto in _textos_aninhados(item)]
    return []


def _segredos_em(obj: Any) -> List[str]:
    return [tipo for texto in _textos_aninhados(obj) for tipo in quarentena.procurar_segredos(modelo_ficha.sem_hashes_de_transacao(texto))]


def _carregar_taxas_base(caminho: Optional[str]) -> Dict[str, Any]:
    if not caminho:
        return {}
    dados = comum.ler_json(Path(caminho))
    if not isinstance(dados, dict):
        raise ValueError("arquivo de taxas-base deve ser um objeto JSON")
    return dados


def _comando_calcular(argumentos: argparse.Namespace) -> int:
    ficha_id = argumentos.ficha
    if not _REGEX_FICHA_ID.match(ficha_id):
        print(f"ficha_id invalido: {ficha_id}", file=sys.stderr)
        return CODIGO_ENTRADA_INVALIDA
    caminho_snapshot = comum.raiz_dados() / "fichas" / ficha_id / "snapshot.json"
    if not caminho_snapshot.exists():
        print(f"snapshot ausente para {ficha_id}: rode snapshot.py coletar", file=sys.stderr)
        return CODIGO_ENTRADA_INVALIDA
    investidor = _ler_investidor()
    ordem = _ordem_do_investidor(investidor)
    if ordem is None:
        print("D5 ausente: informe tamanho de ordem e limite de perda (ficha.py config)", file=sys.stderr)
        return CODIGO_SEM_D5
    try:
        multiplos = _analisar_multiplos(argumentos.multiplos)
        taxas_base = _carregar_taxas_base(argumentos.taxas_base)
    except (ValueError, OSError) as erro:
        print(f"entrada invalida: {erro}", file=sys.stderr)
        return CODIGO_ENTRADA_INVALIDA
    tipos_nas_taxas = _segredos_em(taxas_base)
    if tipos_nas_taxas:
        print(quarentena.mensagem_recusa_segredo("--taxas-base", tipos_nas_taxas), file=sys.stderr)
        return CODIGO_FALHA
    oferta_futura = None
    if argumentos.oferta_futura is not None:
        quantidade = numero(argumentos.oferta_futura)
        if quantidade is None or quantidade <= 0 or not argumentos.fonte_oferta or not argumentos.oferta_disponivel_em:
            print("oferta futura exige valor positivo, --fonte-oferta e --oferta-disponivel-em", file=sys.stderr)
            return CODIGO_ENTRADA_INVALIDA
        if not str(argumentos.fonte_oferta).startswith("https://") or _como_instante(argumentos.oferta_disponivel_em) is None:
            print("--fonte-oferta deve ser https:// e --oferta-disponivel-em uma data ISO", file=sys.stderr)
            return CODIGO_ENTRADA_INVALIDA
        try:
            modelo_ficha.validar_url(argumentos.fonte_oferta, "--fonte-oferta")
        except modelo_ficha.ErroFicha as erro:
            print(erro.mensagem, file=sys.stderr)
            return erro.codigo
        oferta_futura = {"valor": quantidade, "fonte": argumentos.fonte_oferta, "available_at": argumentos.oferta_disponivel_em}

    snapshot = comum.ler_json(caminho_snapshot)
    mercado_snapshot = snapshot.get("mercado") or {}
    as_of = snapshot.get("as_of")
    maior_par_bruto = mercado_snapshot.get("maior_par") or {}
    liquidez_par = maior_par_bruto.get("liquidez_conservadora_usd") if isinstance(maior_par_bruto, dict) else None
    if liquidez_par is None:
        liquidez_par = mercado_snapshot.get("liquidez_maior_par_usd")
    versao = maior_par_bruto.get("versao") if isinstance(maior_par_bruto, dict) else None

    cambio_resultado = None
    if not argumentos.sem_cambio and _como_instante(as_of) is not None:
        cliente = http_util.Cliente.do_ambiente(hosts_permitidos={HOST_CAMBIO})
        cambio_resultado = cambio(cliente, str(as_of)[:10])

    entrada = {
        "as_of": as_of,
        "preco_usd": mercado_snapshot.get("preco_usd"),
        "oferta_circulante": mercado_snapshot.get("oferta_circulante"),
        "oferta_total": mercado_snapshot.get("oferta_total"),
        "oferta_maxima": mercado_snapshot.get("oferta_maxima"),
        "maior_par": {"liquidez_conservadora_usd": liquidez_par, "versao": versao},
        "ordem_usd": ordem,
        "custos": (investidor or {}).get("custos") or {},
        "cambio": cambio_resultado,
        "multiplos": multiplos,
        "taxas_base": taxas_base,
        "oferta_futura": oferta_futura,
    }
    try:
        saida = calcular(entrada)
    except ErroOrdemAusente as erro:
        print(str(erro), file=sys.stderr)
        return CODIGO_SEM_D5
    except ValueError as erro:
        print(f"entrada invalida: {erro}", file=sys.stderr)
        return CODIGO_ENTRADA_INVALIDA
    saida["ficha_id"] = ficha_id
    saida["gerado_em"] = comum.agora_utc()
    saida["versao_metodologia"] = comum.VERSAO_METODOLOGIA
    comum.gravar_json(comum.caminho_dados("fichas", ficha_id, "cenarios.json"), saida)
    if argumentos.json:
        comum.imprimir_json(saida)
    else:
        print(resumir(saida, ficha_id))
    return CODIGO_OK


def _comando_cambio(argumentos: argparse.Namespace) -> int:
    if not _data_valida(argumentos.data):
        print(f"data invalida (esperado YYYY-MM-DD): {argumentos.data}", file=sys.stderr)
        return CODIGO_ENTRADA_INVALIDA
    cliente = http_util.Cliente.do_ambiente(hosts_permitidos={HOST_CAMBIO})
    resultado = cambio(cliente, argumentos.data)
    if argumentos.json:
        comum.imprimir_json(resultado)
    else:
        print(
            f"USD/BRL: {_formatar(resultado['usd_brl'], 4)} | data pedida {resultado['data_pedida']} | data efetiva {resultado['data_efetiva']} | fonte {resultado['source_url']}"
        )
    return CODIGO_FALHA if eh_sem_dado(resultado["usd_brl"]) else CODIGO_OK


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cenarios.py", description="Cenários de retorno bruto e líquido, descritivos.")
    subcomandos = parser.add_subparsers(dest="comando", required=True)

    calcular_parser = subcomandos.add_parser("calcular", help="calcula cenários de uma ficha")
    calcular_parser.add_argument("--ficha", required=True)
    calcular_parser.add_argument("--multiplos", default=None, help="lista separada por vírgulas, padrão 2,5,10")
    calcular_parser.add_argument("--oferta-futura", default=None)
    calcular_parser.add_argument("--fonte-oferta", default=None)
    calcular_parser.add_argument("--oferta-disponivel-em", default=None)
    calcular_parser.add_argument("--taxas-base", default=None)
    calcular_parser.add_argument("--sem-cambio", action="store_true")
    calcular_parser.add_argument("--json", action="store_true")
    calcular_parser.set_defaults(funcao=_comando_calcular)

    cambio_parser = subcomandos.add_parser("cambio", help="consulta o câmbio USD/BRL de uma data")
    cambio_parser.add_argument("--data", required=True)
    cambio_parser.add_argument("--json", action="store_true")
    cambio_parser.set_defaults(funcao=_comando_cambio)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    argumentos = _construir_parser().parse_args(argv)
    try:
        return argumentos.funcao(argumentos)
    except http_util.ErroConfiguracao as erro:
        print(f"erro: {erro}", file=sys.stderr)
        return CODIGO_ENTRADA_INVALIDA


if __name__ == "__main__":
    raise SystemExit(main())
